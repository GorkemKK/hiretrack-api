"""Session state, cookie persistence, and authentication sidebar for the HireTrack dashboard."""

from __future__ import annotations

import html
import json
from typing import Any

import streamlit as st

try:
    from dashboard.api_client import (
        ApiError,
        _normalize_client_ip,
        api_request,
        clamp_cookie_max_age,
        logger,
    )
    from dashboard.constants import COOKIE_IFRAME_TITLE, COOKIE_MAX_AGE, COOKIE_NAME
    from dashboard.theme import render_inline_alert
except ImportError:
    from api_client import (
        ApiError,
        _normalize_client_ip,
        api_request,
        clamp_cookie_max_age,
        logger,
    )
    from constants import COOKIE_IFRAME_TITLE, COOKIE_MAX_AGE, COOKIE_NAME
    from theme import render_inline_alert


def get_browser_client_ip() -> str | None:
    """Safely read the browser client IP from Streamlit context when available."""
    try:
        ip_address = getattr(st.context, "ip_address", None)
        normalized = _normalize_client_ip(ip_address)
        if normalized:
            return normalized
    except (AttributeError, KeyError, RuntimeError):
        pass

    try:
        headers = st.context.headers
        xff = headers.get("X-Forwarded-For") or headers.get("x-forwarded-for")
        if xff:
            first_ip = str(xff).split(",", 1)[0]
            return _normalize_client_ip(first_ip)
    except (AttributeError, KeyError, RuntimeError):
        pass

    return None


def init_session_state() -> None:
    """Initialize required Streamlit session state keys."""
    defaults: dict[str, Any] = {
        "token": None,
        "user_email": None,
        "page": 1,
        "last_filters": None,
        "flash_message": None,
        "confirm_delete_id": None,
        "selected_app_id": None,
        "create_form_version": 0,
        "pending_cookie_op": None,
        "cookie_max_age": COOKIE_MAX_AGE,
        "logged_out": False,
        "csv_export_data": None,
        "csv_export_filters": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def set_flash(level: str, message: str) -> None:
    """Store a one-shot feedback message to show after rerun."""
    st.session_state["flash_message"] = (level, message)


def show_flash() -> None:
    """Render and clear any pending flash message."""
    flash = st.session_state.get("flash_message")
    if not flash:
        return
    st.session_state["flash_message"] = None
    level, message = flash
    render_inline_alert(level, message)


def clear_auth(message: tuple[str, str] | None = None) -> None:
    """Clear authentication and user-specific UI state."""
    st.session_state["token"] = None
    st.session_state["user_email"] = None
    st.session_state["page"] = 1
    st.session_state["last_filters"] = None
    st.session_state["confirm_delete_id"] = None
    st.session_state["selected_app_id"] = None
    st.session_state["csv_export_data"] = None
    st.session_state["csv_export_filters"] = None
    st.session_state.pop("filter_date_from", None)
    st.session_state.pop("filter_date_to", None)
    st.session_state["cookie_max_age"] = COOKIE_MAX_AGE
    st.session_state["logged_out"] = True
    st.session_state["pending_cookie_op"] = ("clear", None)
    if message:
        set_flash(*message)


def handle_api_error(exc: ApiError) -> None:
    """Display an API error and clear the session if authentication failed."""
    if exc.status_code == 401 and st.session_state.get("token"):
        clear_auth(("warning", "Your session expired or is invalid. Please log in again."))
        st.rerun()
    render_inline_alert("error", exc.message)


def _build_cookie_script(
    action: str,
    token: str | None,
    max_age: int = COOKIE_MAX_AGE,
) -> str:
    """Build a minimal same-origin iframe script that sets or clears the auth cookie."""
    name_js = json.dumps(COOKIE_NAME)
    safe_max_age = clamp_cookie_max_age(max_age)
    if action == "set" and token:
        token_js = json.dumps(token).replace("</", "<\\/")
        assignment = (
            f"{name_js} + '=' + encodeURIComponent({token_js})"
            f" + '; Path=/; Max-Age={safe_max_age}; SameSite=Lax'"
        )
    else:
        assignment = f"{name_js} + '=; Path=/; Max-Age=0; SameSite=Lax'"
    return (
        "<script>"
        "(function(){"
        "try{"
        "var secure = window.location.protocol === 'https:' ? '; Secure' : '';"
        f"window.parent.document.cookie = {assignment} + secure;"
        "}catch(_err){}"
        "})();"
        "</script>"
    )


def flush_pending_cookie_op() -> None:
    """Emit a hidden same-origin iframe on the post-rerun render to sync the auth cookie."""
    op = st.session_state.get("pending_cookie_op")
    if not op:
        return
    action, token = op
    if (action == "set" and token) or action == "clear":
        # Use st.iframe (same-origin srcdoc with allow-same-origin allow-scripts)
        # instead of deprecated st.components.v1.html.
        st.iframe(
            _build_cookie_script(
                action,
                token,
                max_age=st.session_state.get("cookie_max_age", COOKIE_MAX_AGE),
            ),
            width=1,
            height=1,
            tab_index=-1,
            alt=COOKIE_IFRAME_TITLE,
        )
    st.session_state["pending_cookie_op"] = None


def restore_session_from_cookie() -> None:
    """Restore an authenticated session from the browser cookie on fresh loads."""
    if st.session_state.get("token") is not None:
        return
    if st.session_state.get("pending_cookie_op") is not None:
        return

    try:
        cookie_token = st.context.cookies.get(COOKIE_NAME)
    except (AttributeError, KeyError, RuntimeError):
        cookie_token = None

    if not cookie_token:
        return

    if st.session_state.get("logged_out"):
        st.session_state["pending_cookie_op"] = ("clear", None)
        flush_pending_cookie_op()
        return

    try:
        me = api_request(
            "GET",
            "/auth/me",
            token=cookie_token,
            client_ip=get_browser_client_ip(),
        )
    except ApiError as exc:
        if exc.status_code == 401:
            st.session_state["pending_cookie_op"] = ("clear", None)
            flush_pending_cookie_op()
        return

    st.session_state["token"] = cookie_token
    st.session_state["user_email"] = me.get("email")


def complete_login(email: str, password: str) -> None:
    """Authenticate a user and store session token and email."""
    client_ip = get_browser_client_ip()
    token_data = api_request(
        "POST",
        "/auth/login",
        json={"email": email.strip(), "password": password},
        client_ip=client_ip,
    )
    access_token = token_data["access_token"]
    cookie_max_age = clamp_cookie_max_age(token_data.get("expires_in") or COOKIE_MAX_AGE)
    user_email = email.strip().lower()
    try:
        me = api_request("GET", "/auth/me", token=access_token, client_ip=client_ip)
        user_email = me.get("email", user_email)
    except ApiError as exc:
        if exc.status_code in (401, 403):
            raise
        logger.warning("Failed to fetch /auth/me after login (status=%s)", exc.status_code)

    st.session_state["token"] = access_token
    st.session_state["user_email"] = user_email
    st.session_state["page"] = 1
    st.session_state["last_filters"] = None
    st.session_state["confirm_delete_id"] = None
    st.session_state["selected_app_id"] = None
    st.session_state["csv_export_data"] = None
    st.session_state["csv_export_filters"] = None
    st.session_state.pop("filter_date_from", None)
    st.session_state.pop("filter_date_to", None)
    st.session_state["cookie_max_age"] = cookie_max_age
    st.session_state["logged_out"] = False
    st.session_state["pending_cookie_op"] = ("set", access_token)


def render_auth_sidebar() -> None:
    """Render authentication controls in the sidebar."""
    with st.sidebar:
        st.title("HireTrack")
        st.caption("Pipeline Workspace")
        st.divider()

        token: str | None = st.session_state.get("token")
        if token:
            user_email = html.escape(
                str(st.session_state.get("user_email") or "Authenticated user")
            )
            st.html(
                '<div class="th-sidebar-user">'
                '<div class="th-sidebar-user-label">Signed in as</div>'
                f'<div class="th-sidebar-user-email">{user_email}</div>'
                "</div>"
            )
            if st.button("Logout", use_container_width=True, type="secondary"):
                flash: tuple[str, str] = ("info", "You have been logged out.")
                try:
                    api_request(
                        "POST",
                        "/auth/logout",
                        token=token,
                        client_ip=get_browser_client_ip(),
                    )
                except ApiError as exc:
                    logger.warning("Best-effort logout call failed (status=%s)", exc.status_code)
                    flash = (
                        "warning",
                        "Signed out locally, but server session revocation could not be confirmed.",
                    )
                clear_auth(flash)
                st.rerun()
            return

        login_tab, register_tab = st.tabs(["Login", "Register"])

        with login_tab:
            with st.form("login_form"):
                email = st.text_input("Email", placeholder="you@example.com")
                password = st.text_input("Password", type="password")
                submitted = st.form_submit_button("Login", use_container_width=True, type="primary")
            if submitted:
                if not email.strip() or not password:
                    st.error("Please enter both email and password.")
                else:
                    try:
                        complete_login(email, password)
                        set_flash("success", "Welcome back!")
                        st.rerun()
                    except ApiError as exc:
                        render_inline_alert("error", exc.message)

        with register_tab:
            with st.form("register_form"):
                reg_email = st.text_input("Email", key="reg_email", placeholder="you@example.com")
                reg_password = st.text_input(
                    "Password",
                    type="password",
                    key="reg_password",
                    help="Minimum 8 characters.",
                )
                reg_confirm = st.text_input(
                    "Confirm password",
                    type="password",
                    key="reg_confirm",
                )
                reg_submitted = st.form_submit_button(
                    "Create account",
                    use_container_width=True,
                    type="primary",
                )
            if reg_submitted:
                if not reg_email.strip() or not reg_password:
                    st.error("Please enter an email and password.")
                elif len(reg_password) < 8:
                    st.error("Password must be at least 8 characters long.")
                elif reg_password != reg_confirm:
                    st.error("Passwords do not match.")
                else:
                    try:
                        api_request(
                            "POST",
                            "/auth/register",
                            json={"email": reg_email.strip(), "password": reg_password},
                            client_ip=get_browser_client_ip(),
                        )
                    except ApiError as exc:
                        render_inline_alert("error", exc.message)
                    else:
                        try:
                            complete_login(reg_email, reg_password)
                            set_flash("success", "Account created and signed in.")
                            st.rerun()
                        except ApiError:
                            st.success("Account created! Please switch to the Login tab.")
