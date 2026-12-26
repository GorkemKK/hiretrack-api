from __future__ import annotations

import math
import os
from datetime import date, datetime
from typing import Any

import httpx
import pandas as pd
import streamlit as st

API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000").rstrip("/")
REQUEST_TIMEOUT = 10.0

STATUS_ORDER: list[str] = [
    "applied",
    "interview",
    "technical",
    "offer",
    "rejected",
    "ghosted",
]

STATUS_LABELS: dict[str, str] = {
    "applied": "Applied",
    "interview": "Interview",
    "technical": "Technical",
    "offer": "Offer",
    "rejected": "Rejected",
    "ghosted": "Ghosted",
}

ALLOWED_TRANSITIONS: dict[str, list[str]] = {
    "applied": ["interview", "technical", "offer", "rejected", "ghosted"],
    "interview": ["technical", "offer", "rejected", "ghosted"],
    "technical": ["interview", "offer", "rejected", "ghosted"],
    "offer": ["rejected"],
    "rejected": [],
    "ghosted": [],
}

ACTIVE_STATUSES = {"applied", "interview", "technical"}
CLOSED_STATUSES = {"rejected", "ghosted"}


class ApiError(Exception):
    """Error raised when communicating with the Job Tracker API."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def extract_error_detail(response: httpx.Response) -> str:
    """Extract a readable error message from an API error response."""
    try:
        payload = response.json()
    except ValueError:
        text = response.text.strip()
        return text or f"Request failed with status {response.status_code}."

    if isinstance(payload, dict) and "detail" in payload:
        detail = payload["detail"]
        if isinstance(detail, str):
            return detail
        if isinstance(detail, list):
            parts: list[str] = []
            for item in detail:
                if isinstance(item, dict):
                    loc = ".".join(str(x) for x in item.get("loc", []) if x != "body")
                    msg = str(item.get("msg", "Invalid value"))
                    parts.append(f"{loc}: {msg}" if loc else msg)
                else:
                    parts.append(str(item))
            if parts:
                return "; ".join(parts)

    return f"Request failed with status {response.status_code}."


def api_request(
    method: str,
    path: str,
    *,
    token: str | None = None,
    json: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> Any:
    """Perform an HTTP request against the FastAPI backend."""
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        with httpx.Client(base_url=API_BASE_URL, timeout=REQUEST_TIMEOUT) as client:
            response = client.request(
                method,
                path,
                headers=headers,
                json=json,
                params=params,
            )
    except httpx.RequestError as exc:
        raise ApiError(
            f"Unable to reach API at {API_BASE_URL}. Please ensure the backend is running. ({exc})",
            status_code=None,
        ) from exc

    if response.status_code >= 400:
        detail = extract_error_detail(response)
        if response.status_code == 401 and token:
            detail = detail or "Your session has expired. Please log in again."
        raise ApiError(detail, status_code=response.status_code)

    if response.status_code == 204 or not response.content:
        return None

    return response.json()


def format_timestamp(value: str | None) -> str:
    """Format an ISO timestamp for compact display."""
    if not value:
        return "—"
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return value


def format_status(status: str) -> str:
    """Return a display label for a status value."""
    return STATUS_LABELS.get(status, status.capitalize())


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
    if level == "success":
        st.success(message)
    elif level == "warning":
        st.warning(message)
    elif level == "error":
        st.error(message)
    else:
        st.info(message)


def clear_auth(message: tuple[str, str] | None = None) -> None:
    """Clear authentication and user-specific UI state."""
    st.session_state["token"] = None
    st.session_state["user_email"] = None
    st.session_state["page"] = 1
    st.session_state["last_filters"] = None
    st.session_state["confirm_delete_id"] = None
    st.session_state["selected_app_id"] = None
    if message:
        set_flash(*message)


def handle_api_error(exc: ApiError) -> None:
    """Display an API error and clear the session if authentication failed."""
    if exc.status_code == 401 and st.session_state.get("token"):
        clear_auth(("warning", "Your session expired or is invalid. Please log in again."))
        st.rerun()
    st.error(exc.message)


def check_api_health() -> bool:
    """Check whether the backend /health endpoint responds."""
    try:
        api_request("GET", "/health")
        return True
    except ApiError:
        return False


def complete_login(email: str, password: str) -> None:
    """Authenticate a user and store session token and email."""
    token_data = api_request(
        "POST",
        "/auth/login",
        json={"email": email.strip(), "password": password},
    )
    access_token = token_data["access_token"]
    user_email = email.strip().lower()
    try:
        me = api_request("GET", "/auth/me", token=access_token)
        user_email = me.get("email", user_email)
    except ApiError:
        pass

    st.session_state["token"] = access_token
    st.session_state["user_email"] = user_email
    st.session_state["page"] = 1
    st.session_state["last_filters"] = None
    st.session_state["confirm_delete_id"] = None
    st.session_state["selected_app_id"] = None


def render_auth_sidebar() -> None:
    """Render authentication controls in the sidebar."""
    with st.sidebar:
        st.title("Job Tracker")
        st.caption(f"API: `{API_BASE_URL}`")
        st.divider()

        token: str | None = st.session_state.get("token")
        if token:
            st.markdown("**Signed in as**")
            st.write(st.session_state.get("user_email") or "Authenticated user")
            if st.button("Logout", use_container_width=True, type="secondary"):
                clear_auth(("info", "You have been logged out."))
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
                        st.error(exc.message)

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
                        )
                    except ApiError as exc:
                        st.error(exc.message)
                    else:
                        try:
                            complete_login(reg_email, reg_password)
                            set_flash("success", "Account created and signed in.")
                            st.rerun()
                        except ApiError:
                            st.success("Account created! Please switch to the Login tab.")


def render_welcome_view() -> None:
    """Render the unauthenticated landing screen."""
    st.title("Job Application Tracker")
    st.write(
        "Track your job applications, manage interview stages, inspect timeline events, "
        "and monitor your pipeline statistics in one place."
    )

    api_ok = check_api_health()
    if api_ok:
        st.success(f"Backend API is reachable at `{API_BASE_URL}`.")
    else:
        st.warning(
            f"Backend API is currently unreachable at `{API_BASE_URL}`. "
            "Start the API server before signing in."
        )

    st.info("Use the **Login** or **Register** tab in the left sidebar to get started.")


def render_summary_and_charts(token: str) -> None:
    """Fetch and display KPI metrics and pipeline charts."""
    try:
        stats = api_request("GET", "/stats/summary", token=token)
    except ApiError as exc:
        handle_api_error(exc)
        return

    total = int(stats.get("total", 0))
    by_status_raw: dict[str, int] = stats.get("by_status", {}) or {}
    by_status = {status: int(by_status_raw.get(status, 0)) for status in STATUS_ORDER}

    active = sum(by_status[s] for s in ACTIVE_STATUSES)
    offers = by_status["offer"]
    closed = sum(by_status[s] for s in CLOSED_STATUSES)

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Total Applications", total)
    col2.metric("Active Pipeline", active, help="Applied + Interview + Technical")
    col3.metric("Offers", offers)
    col4.metric("Rejected / Ghosted", closed)

    chart_left, chart_right = st.columns(2)

    with chart_left:
        st.subheader("Applications by Status")
        status_df = pd.DataFrame(
            {
                "Status": [format_status(s) for s in STATUS_ORDER],
                "Applications": [by_status[s] for s in STATUS_ORDER],
            }
        ).set_index("Status")
        st.bar_chart(status_df, height=260)

    with chart_right:
        st.subheader("Last 7 Days")
        last_7 = stats.get("last_7_days", []) or []
        if last_7:
            daily_df = pd.DataFrame(
                {
                    "Date": [entry["date"] for entry in last_7],
                    "Applications": [int(entry["count"]) for entry in last_7],
                }
            ).set_index("Date")
            st.bar_chart(daily_df, height=260)
        else:
            st.info("No recent activity to display.")


def render_application_inspector(token: str, item: dict[str, Any]) -> None:
    """Render details, timeline events, status update, and delete controls for one application."""
    app_id = str(item["id"])
    current_status = str(item["status"])

    with st.expander(
        f"Details & actions: {item['company']} — {item['role']} ({format_status(current_status)})",
        expanded=True,
    ):
        info_col1, info_col2, info_col3 = st.columns(3)
        info_col1.markdown(f"**Status:** {format_status(current_status)}")
        info_col1.markdown(f"**Applied:** {item.get('applied_at') or '—'}")
        info_col2.markdown(f"**Salary range:** {item.get('salary_range') or '—'}")
        url = item.get("url")
        if url:
            info_col2.markdown(f"**URL:** [Open posting]({url})")
        else:
            info_col2.markdown("**URL:** —")
        info_col3.markdown(f"**Created:** {format_timestamp(item.get('created_at'))}")
        info_col3.markdown(f"**Updated:** {format_timestamp(item.get('updated_at'))}")

        if item.get("note"):
            st.markdown(f"**Note:** {item['note']}")

        st.divider()
        left_col, right_col = st.columns([3, 2])

        with left_col:
            st.markdown("#### Timeline Events")
            try:
                events = api_request("GET", f"/applications/{app_id}/events", token=token) or []
            except ApiError as exc:
                handle_api_error(exc)
            else:
                if not events:
                    st.caption("No events recorded yet.")
                else:
                    for event in events:
                        ev_type = format_status(str(event.get("type", "")))
                        ev_time = format_timestamp(event.get("created_at"))
                        ev_note = event.get("note")
                        if ev_note:
                            st.markdown(f"- **{ev_type}** · `{ev_time}` — {ev_note}")
                        else:
                            st.markdown(f"- **{ev_type}** · `{ev_time}`")

        with right_col:
            st.markdown("#### Update Status")
            allowed_next = ALLOWED_TRANSITIONS.get(current_status, [])
            if not allowed_next:
                st.caption(
                    f"`{format_status(current_status)}` is a terminal status; "
                    "no further transitions are allowed."
                )
            else:
                with st.form(f"status_form_{app_id}"):
                    next_status = st.selectbox(
                        "New status",
                        options=allowed_next,
                        format_func=format_status,
                    )
                    status_note = st.text_area(
                        "Event note (optional)",
                        placeholder="Add interview feedback or transition context...",
                        height=80,
                    )
                    update_clicked = st.form_submit_button(
                        "Update status",
                        use_container_width=True,
                        type="primary",
                    )
                if update_clicked:
                    payload: dict[str, Any] = {"status": next_status}
                    if status_note.strip():
                        payload["note"] = status_note.strip()
                    try:
                        api_request(
                            "PATCH",
                            f"/applications/{app_id}/status",
                            token=token,
                            json=payload,
                        )
                    except ApiError as exc:
                        handle_api_error(exc)
                    else:
                        set_flash(
                            "success",
                            f"Updated {item['company']} to {format_status(next_status)}.",
                        )
                        st.rerun()

            st.markdown("#### Danger Zone")
            if st.session_state.get("confirm_delete_id") == app_id:
                st.warning(f"Permanently delete **{item['company']} — {item['role']}**?")
                c1, c2 = st.columns(2)
                if c1.button("Confirm delete", key=f"confirm_del_{app_id}", type="primary"):
                    try:
                        api_request("DELETE", f"/applications/{app_id}", token=token)
                    except ApiError as exc:
                        handle_api_error(exc)
                    else:
                        st.session_state["confirm_delete_id"] = None
                        st.session_state["selected_app_id"] = None
                        set_flash(
                            "success",
                            f"Deleted application for {item['company']} — {item['role']}.",
                        )
                        st.rerun()
                if c2.button("Cancel", key=f"cancel_del_{app_id}"):
                    st.session_state["confirm_delete_id"] = None
                    st.rerun()
            else:
                if st.button(
                    "Delete application",
                    key=f"ask_del_{app_id}",
                    use_container_width=True,
                ):
                    st.session_state["confirm_delete_id"] = app_id
                    st.rerun()


def render_applications_tab(token: str) -> None:
    """Render search, filters, paginated applications table, and inspector panel."""
    filter_col1, filter_col2, filter_col3 = st.columns([3, 2, 1])
    with filter_col1:
        company_query = st.text_input(
            "Search company",
            placeholder="e.g. Acme",
        ).strip()
    with filter_col2:
        status_filter = st.selectbox(
            "Filter by status",
            options=["all", *STATUS_ORDER],
            format_func=lambda s: "All statuses" if s == "all" else format_status(s),
        )
    with filter_col3:
        page_size = st.selectbox("Per page", options=[10, 20, 50], index=0)

    current_filters = (company_query, status_filter, page_size)
    if st.session_state.get("last_filters") != current_filters:
        st.session_state["page"] = 1
        st.session_state["last_filters"] = current_filters
        st.session_state["confirm_delete_id"] = None

    params: dict[str, Any] = {
        "page": st.session_state["page"],
        "page_size": page_size,
    }
    if company_query:
        params["company"] = company_query
    if status_filter != "all":
        params["status"] = status_filter

    try:
        data = api_request("GET", "/applications", token=token, params=params)
    except ApiError as exc:
        handle_api_error(exc)
        return

    items: list[dict[str, Any]] = data.get("items", []) or []
    total = int(data.get("total", 0))
    page = int(data.get("page", 1))
    total_pages = max(1, math.ceil(total / page_size))

    if page > total_pages:
        st.session_state["page"] = total_pages
        st.rerun()

    if total == 0:
        st.info(
            "No applications match the current filters. Add one in the **New Application** tab."
        )
        return

    start_idx = (page - 1) * page_size + 1
    end_idx = min(total, page * page_size)

    meta_col, prev_col, page_col, next_col = st.columns([5, 1.2, 1.6, 1.2])
    meta_col.caption(f"Showing {start_idx}–{end_idx} of {total} application(s)")
    if prev_col.button("Previous", disabled=page <= 1, use_container_width=True):
        st.session_state["page"] = page - 1
        st.session_state["confirm_delete_id"] = None
        st.rerun()
    page_col.markdown(
        f"<div style='text-align:center; padding-top:0.35rem;'>Page {page} / {total_pages}</div>",
        unsafe_allow_html=True,
    )
    if next_col.button("Next", disabled=page >= total_pages, use_container_width=True):
        st.session_state["page"] = page + 1
        st.session_state["confirm_delete_id"] = None
        st.rerun()

    table_rows = [
        {
            "Company": item.get("company", ""),
            "Role": item.get("role", ""),
            "Status": format_status(str(item.get("status", ""))),
            "Applied": item.get("applied_at") or "",
            "Salary": item.get("salary_range") or "—",
            "URL": item.get("url") or None,
        }
        for item in items
    ]
    st.dataframe(
        pd.DataFrame(table_rows),
        use_container_width=True,
        hide_index=True,
        column_config={
            "URL": st.column_config.LinkColumn("URL", display_text="Open"),
        },
    )

    items_by_id = {str(item["id"]): item for item in items}
    item_ids = list(items_by_id.keys())
    previous_selected = st.session_state.get("selected_app_id")
    default_index = item_ids.index(previous_selected) if previous_selected in item_ids else 0

    selected_id = st.selectbox(
        "Inspect application",
        options=item_ids,
        index=default_index,
        format_func=lambda app_id: (
            f"{items_by_id[app_id]['company']} — {items_by_id[app_id]['role']} "
            f"[{format_status(str(items_by_id[app_id]['status']))}]"
        ),
    )
    st.session_state["selected_app_id"] = selected_id
    render_application_inspector(token, items_by_id[selected_id])


def render_new_application_tab(token: str) -> None:
    """Render the form for creating a new job application."""
    st.subheader("Add a New Application")
    form_key = f"new_application_form_{st.session_state['create_form_version']}"

    with st.form(form_key):
        col1, col2 = st.columns(2)
        with col1:
            company = st.text_input("Company *", max_chars=200, placeholder="e.g. Acme Corp")
            applied_at = st.date_input("Applied date", value=date.today())
            url = st.text_input(
                "Job posting URL",
                max_chars=500,
                placeholder="https://careers.example.com/jobs/123",
            )
        with col2:
            role = st.text_input("Role *", max_chars=200, placeholder="e.g. Backend Engineer")
            salary_range = st.text_input(
                "Salary range",
                max_chars=100,
                placeholder="e.g. $120k–$150k",
            )
        note = st.text_area(
            "Note",
            placeholder="Referral details, tech stack, recruiter name, etc.",
            height=100,
        )
        submitted = st.form_submit_button("Create application", type="primary")

    if not submitted:
        return

    if not company.strip() or not role.strip():
        st.error("Both Company and Role are required.")
        return

    clean_url = url.strip()
    if clean_url and not clean_url.startswith(("http://", "https://")):
        st.error("Job posting URL must start with http:// or https://.")
        return

    payload: dict[str, Any] = {
        "company": company.strip(),
        "role": role.strip(),
        "applied_at": applied_at.isoformat(),
        "salary_range": salary_range.strip() or None,
        "url": clean_url or None,
        "note": note.strip() or None,
    }

    try:
        created = api_request("POST", "/applications", token=token, json=payload)
    except ApiError as exc:
        handle_api_error(exc)
        return

    st.session_state["create_form_version"] += 1
    st.session_state["page"] = 1
    st.session_state["selected_app_id"] = str(created.get("id")) if created else None
    set_flash(
        "success",
        f"Created application for {payload['company']} — {payload['role']}.",
    )
    st.rerun()


def main() -> None:
    st.set_page_config(
        page_title="Job Tracker Dashboard",
        page_icon="📋",
        layout="wide",
    )
    init_session_state()
    render_auth_sidebar()

    token: str | None = st.session_state.get("token")
    if not token:
        show_flash()
        render_welcome_view()
        return

    st.title("Job Application Dashboard")
    show_flash()
    render_summary_and_charts(token)

    st.divider()
    apps_tab, new_tab = st.tabs(["Applications", "New Application"])
    with apps_tab:
        render_applications_tab(token)
    with new_tab:
        render_new_application_tab(token)


if __name__ == "__main__":
    main()
