"""Dashboard views, KPIs, follow-up reminders, tables, and forms for HireTrack."""

from __future__ import annotations

import html
import math
from typing import Any

import pandas as pd
import streamlit as st

try:
    from dashboard.api_client import (
        ApiError,
        api_download_csv,
        api_request,
        check_api_health,
        format_status,
        format_timestamp,
        get_local_today,
        is_safe_http_url,
    )
    from dashboard.auth import get_browser_client_ip, handle_api_error, set_flash
    from dashboard.constants import ACTIVE_STATUSES, ALLOWED_TRANSITIONS, STATUS_ORDER
    from dashboard.theme import render_hero_banner, render_status_badge
except ImportError:
    from api_client import (
        ApiError,
        api_download_csv,
        api_request,
        check_api_health,
        format_status,
        format_timestamp,
        get_local_today,
        is_safe_http_url,
    )
    from auth import get_browser_client_ip, handle_api_error, set_flash
    from constants import ACTIVE_STATUSES, ALLOWED_TRANSITIONS, STATUS_ORDER
    from theme import render_hero_banner, render_status_badge


def _invalidate_csv_export() -> None:
    """Clear any cached CSV export bytes after a mutating action."""
    st.session_state["csv_export_data"] = None
    st.session_state["csv_export_filters"] = None


def render_welcome_view() -> None:
    """Render the unauthenticated landing screen."""
    api_ok = check_api_health()
    render_hero_banner(
        kicker="HireTrack · Editorial Desk",
        title="HireTrack",
        subtitle=(
            "Track your job applications, manage interview stages, inspect timeline events, "
            "and monitor your pipeline statistics in one place."
        ),
        right_tag="API Online" if api_ok else "API Offline",
    )

    if api_ok:
        st.success("API Online")
    else:
        st.warning("API Offline — unable to reach the backend API. Please try again later.")

    st.info("Use the **Login** or **Register** tab in the left sidebar to get started.")


def render_followup_reminders_card(
    stale_applications: list[dict[str, Any]],
    threshold_days: int,
) -> None:
    """Render the TextHyper Follow-up Reminders card when stale items exist."""
    if not stale_applications:
        return

    rows_html: list[str] = []
    for entry in stale_applications:
        company_safe = html.escape(str(entry.get("company") or ""), quote=True)
        role_safe = html.escape(str(entry.get("role") or ""), quote=True)
        badge_html = render_status_badge(str(entry.get("status") or ""))
        days = int(entry.get("days_since_update", threshold_days))
        day_label = "day" if days == 1 else "days"
        rows_html.append(
            '<div class="th-followup-item">'
            f'<div class="th-followup-item-main">{company_safe} — {role_safe}</div>'
            '<div class="th-followup-item-meta">'
            f"{badge_html}"
            f'<span class="th-followup-days">{days} {day_label} since update</span>'
            "</div>"
            "</div>"
        )

    count = len(stale_applications)
    pill_text = html.escape(f"{count} due · ≥{threshold_days}d quiet", quote=True)
    card_html = (
        '<div class="th-followup-card">'
        '<div class="th-followup-header">'
        '<div class="th-followup-title">Follow-up Reminders</div>'
        f'<span class="th-followup-pill">{pill_text}</span>'
        "</div>"
        f'<div class="th-followup-list">{"".join(rows_html)}</div>'
        "</div>"
    )
    st.html(card_html)


def render_summary_and_charts(token: str) -> None:
    """Fetch and display KPI metrics, follow-up reminders, and pipeline charts."""
    try:
        stats = api_request("GET", "/stats/summary", token=token)
    except ApiError as exc:
        handle_api_error(exc)
        return

    total = int(stats.get("total", 0))
    by_status_raw: dict[str, int] = stats.get("by_status", {}) or {}
    by_status = {status: int(by_status_raw.get(status, 0)) for status in STATUS_ORDER}

    active = sum(by_status[s] for s in ACTIVE_STATUSES)
    offers_and_accepted = by_status["offer"] + by_status["accepted"]
    response_rate = float(stats.get("response_rate", 0.0) or 0.0)
    offer_rate = float(stats.get("offer_rate", 0.0) or 0.0)

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Total Applications", total)
    col2.metric("Active Pipeline", active, help="Applied + Interview + Technical")
    col3.metric("Offers / Accepted", offers_and_accepted)
    col4.metric(
        "Response Rate",
        f"{response_rate:.1f}%",
        help="Interview, technical, offer, accepted, or rejected divided by total applications.",
    )
    col5.metric(
        "Offer Rate",
        f"{offer_rate:.1f}%",
        help="Offers and accepted applications divided by total applications.",
    )

    stale_applications = stats.get("stale_applications", []) or []
    stale_threshold = int(stats.get("stale_days_threshold", 14) or 14)
    render_followup_reminders_card(stale_applications, stale_threshold)

    chart_left, chart_right = st.columns(2)

    with chart_left:
        st.subheader("Applications by Status")
        status_df = pd.DataFrame(
            {
                "Status": [format_status(s) for s in STATUS_ORDER],
                "Applications": [by_status[s] for s in STATUS_ORDER],
            }
        ).set_index("Status")
        st.bar_chart(status_df, height=260, color="#111111")

    with chart_right:
        st.subheader("Last 7 Days")
        last_7 = stats.get("last_7_days", []) or []
        if last_7 and any(int(entry.get("count", 0)) > 0 for entry in last_7):
            daily_df = pd.DataFrame(
                {
                    "Date": [entry["date"] for entry in last_7],
                    "Applications": [int(entry["count"]) for entry in last_7],
                }
            ).set_index("Date")
            st.bar_chart(daily_df, height=260, color="#111111")
        else:
            st.info("No applications recorded in the last 7 days.")


def render_application_inspector(
    token: str,
    item: dict[str, Any],
    *,
    is_last_on_page: bool = False,
    page: int = 1,
) -> None:
    """Render details, timeline events, status update, and delete controls for one application."""
    app_id = str(item["id"])
    current_status = str(item["status"])

    with st.expander("Details & actions", expanded=True):
        company_safe = html.escape(str(item.get("company") or ""), quote=True)
        role_safe = html.escape(str(item.get("role") or ""), quote=True)
        applied_safe = html.escape(str(item.get("applied_at") or "—"), quote=True)
        salary_safe = html.escape(str(item.get("salary_range") or "—"), quote=True)
        created_safe = html.escape(format_timestamp(item.get("created_at")), quote=True)
        updated_safe = html.escape(format_timestamp(item.get("updated_at")), quote=True)
        raw_url = str(item.get("url") or "").strip()
        if raw_url and is_safe_http_url(raw_url):
            safe_url = html.escape(raw_url, quote=True)
            url_html = (
                f'<a class="th-link" href="{safe_url}" '
                'target="_blank" rel="noopener noreferrer">Open posting ↗</a>'
            )
        else:
            url_html = "—"

        note_value = item.get("note")
        note_html = (
            f'<div class="th-note-box"><strong>Note:</strong> '
            f"{html.escape(str(note_value), quote=True)}</div>"
            if note_value
            else ""
        )
        st.html(
            '<div class="th-event-header" style="margin-bottom: 0.65rem;">'
            f'<strong style="word-break: break-word;">{company_safe} — {role_safe}</strong>'
            f"{render_status_badge(current_status)}"
            "</div>"
            '<div class="th-meta-grid">'
            f'<div class="th-meta-item"><strong>Applied:</strong> {applied_safe}</div>'
            f'<div class="th-meta-item"><strong>Salary range:</strong> {salary_safe}</div>'
            f'<div class="th-meta-item"><strong>URL:</strong> {url_html}</div>'
            f'<div class="th-meta-item"><strong>Created:</strong> {created_safe}</div>'
            f'<div class="th-meta-item"><strong>Updated:</strong> {updated_safe}</div>'
            "</div>"
            f"{note_html}"
        )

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
                        ev_raw_type = str(event.get("type", ""))
                        ev_time = html.escape(format_timestamp(event.get("created_at")))
                        ev_note = event.get("note")
                        ev_note_html = (
                            f'<div class="th-event-note">{html.escape(str(ev_note))}</div>'
                            if ev_note
                            else ""
                        )
                        st.html(
                            '<div class="th-event-card">'
                            '<div class="th-event-header">'
                            f"{render_status_badge(ev_raw_type)}"
                            f'<span class="th-event-time">{ev_time}</span>'
                            "</div>"
                            f"{ev_note_html}"
                            "</div>"
                        )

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
                        max_chars=5000,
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
                        _invalidate_csv_export()
                        set_flash(
                            "success",
                            f"Updated {item['company']} to {format_status(next_status)}.",
                        )
                        st.rerun()

            st.markdown("#### Danger Zone")
            if st.session_state.get("confirm_delete_id") == app_id:
                safe_company = html.escape(str(item["company"]), quote=True)
                safe_role = html.escape(str(item["role"]), quote=True)
                st.html(
                    '<div class="th-alert-inline th-alert-warning">'
                    f"Permanently delete <strong>{safe_company} — {safe_role}</strong>?"
                    "</div>"
                )
                c1, c2 = st.columns(2)
                if c1.button("Confirm delete", key=f"confirm_del_{app_id}", type="primary"):
                    try:
                        api_request("DELETE", f"/applications/{app_id}", token=token)
                    except ApiError as exc:
                        handle_api_error(exc)
                    else:
                        _invalidate_csv_export()
                        st.session_state["confirm_delete_id"] = None
                        st.session_state["selected_app_id"] = None
                        if is_last_on_page and page > 1:
                            st.session_state["page"] = page - 1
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


def render_applications_table(items: list[dict[str, Any]]) -> None:
    """Render a full-width TextHyper editorial HTML table for applications."""
    rows_html: list[str] = []
    for item in items:
        company = html.escape(str(item.get("company") or ""), quote=True)
        role = html.escape(str(item.get("role") or ""), quote=True)
        status_badge = render_status_badge(str(item.get("status") or ""))
        applied = html.escape(str(item.get("applied_at") or "—"), quote=True)
        salary = html.escape(str(item.get("salary_range") or "—"), quote=True)
        raw_url = str(item.get("url") or "").strip()
        if raw_url and is_safe_http_url(raw_url):
            safe_url = html.escape(raw_url, quote=True)
            url_cell = (
                f'<a class="th-link" href="{safe_url}" '
                'target="_blank" rel="noopener noreferrer">Open ↗</a>'
            )
        else:
            url_cell = "—"
        rows_html.append(
            "<tr>"
            f"<td><strong>{company}</strong></td>"
            f"<td>{role}</td>"
            f"<td>{status_badge}</td>"
            f"<td>{applied}</td>"
            f"<td>{salary}</td>"
            f"<td>{url_cell}</td>"
            "</tr>"
        )
    table_html = (
        '<div class="th-table-wrap">'
        '<table class="th-table">'
        "<thead><tr>"
        "<th>Company</th>"
        "<th>Role</th>"
        "<th>Status</th>"
        "<th>Applied</th>"
        "<th>Salary</th>"
        "<th>URL</th>"
        "</tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody>"
        "</table>"
        "</div>"
    )
    st.html(table_html)


def render_applications_tab(token: str) -> None:
    """Render search, filters, CSV export, paginated table, and inspector panel."""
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

    date_col1, date_col2 = st.columns(2)
    with date_col1:
        date_from = st.date_input("From", value=None, key="filter_date_from")
    with date_col2:
        date_to = st.date_input("To", value=None, key="filter_date_to")

    if date_from and date_to and date_from > date_to:
        st.error("The 'From' date must be on or before the 'To' date.")
        return

    date_from_iso = date_from.isoformat() if date_from else None
    date_to_iso = date_to.isoformat() if date_to else None

    current_filters = (company_query, status_filter, page_size, date_from_iso, date_to_iso)
    if st.session_state.get("last_filters") != current_filters:
        st.session_state["page"] = 1
        st.session_state["last_filters"] = current_filters
        st.session_state["confirm_delete_id"] = None

    export_params: dict[str, Any] = {}
    if company_query:
        export_params["company"] = company_query
    if status_filter != "all":
        export_params["status"] = status_filter
    if date_from_iso:
        export_params["date_from"] = date_from_iso
    if date_to_iso:
        export_params["date_to"] = date_to_iso

    if st.session_state.get("csv_export_filters") != export_params:
        _invalidate_csv_export()

    params: dict[str, Any] = {
        "page": st.session_state["page"],
        "page_size": page_size,
        **export_params,
    }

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

    meta_col, export_col, prev_col, page_col, next_col = st.columns([3.8, 1.8, 1.1, 1.5, 1.1])
    meta_col.caption(f"Showing {start_idx}–{end_idx} of {total} application(s)")
    with export_col:
        cached_csv = st.session_state.get("csv_export_data")
        if cached_csv is not None and st.session_state.get("csv_export_filters") == export_params:
            st.download_button(
                "Download CSV",
                data=cached_csv,
                file_name="hiretrack-applications.csv",
                mime="text/csv",
                use_container_width=True,
                key="download_csv_btn",
            )
        elif st.button("Export CSV", use_container_width=True, key="export_csv_btn"):
            try:
                csv_text = api_download_csv(
                    "/applications/export",
                    token=token,
                    params=export_params or None,
                    client_ip=get_browser_client_ip(),
                )
            except ApiError as exc:
                handle_api_error(exc)
            else:
                st.session_state["csv_export_data"] = csv_text.encode("utf-8")
                st.session_state["csv_export_filters"] = dict(export_params)
                st.rerun()
    if prev_col.button("Previous", disabled=page <= 1, use_container_width=True):
        st.session_state["page"] = page - 1
        st.session_state["confirm_delete_id"] = None
        st.rerun()
    page_col.html(f'<div class="th-page-pill">Page {page} / {total_pages}</div>')
    if next_col.button("Next", disabled=page >= total_pages, use_container_width=True):
        st.session_state["page"] = page + 1
        st.session_state["confirm_delete_id"] = None
        st.rerun()

    render_applications_table(items)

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
    if selected_id != previous_selected:
        st.session_state["confirm_delete_id"] = None
    st.session_state["selected_app_id"] = selected_id
    render_application_inspector(
        token,
        items_by_id[selected_id],
        is_last_on_page=len(items) == 1,
        page=page,
    )


def render_new_application_tab(token: str) -> None:
    """Render the form for creating a new job application."""
    st.subheader("Add a New Application")
    form_key = f"new_application_form_{st.session_state['create_form_version']}"

    with st.form(form_key):
        col1, col2 = st.columns(2)
        with col1:
            company = st.text_input("Company *", max_chars=200, placeholder="e.g. Acme Corp")
            applied_at = st.date_input("Applied date", value=get_local_today())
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
            max_chars=5000,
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
    if clean_url and not is_safe_http_url(clean_url):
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

    _invalidate_csv_export()
    st.session_state["create_form_version"] += 1
    st.session_state["page"] = 1
    st.session_state["selected_app_id"] = str(created.get("id")) if created else None
    set_flash(
        "success",
        f"Created application for {payload['company']} — {payload['role']}.",
    )
    st.rerun()
