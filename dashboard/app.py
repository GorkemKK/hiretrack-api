"""Streamlit entrypoint for the HireTrack dashboard."""

from __future__ import annotations

import streamlit as st

try:
    from dashboard.auth import (
        flush_pending_cookie_op,
        init_session_state,
        render_auth_sidebar,
        restore_session_from_cookie,
        show_flash,
    )
    from dashboard.components import (
        render_applications_tab,
        render_new_application_tab,
        render_summary_and_charts,
        render_welcome_view,
    )
    from dashboard.theme import inject_texthyper_theme, render_hero_banner
except ImportError:
    from auth import (
        flush_pending_cookie_op,
        init_session_state,
        render_auth_sidebar,
        restore_session_from_cookie,
        show_flash,
    )
    from components import (
        render_applications_tab,
        render_new_application_tab,
        render_summary_and_charts,
        render_welcome_view,
    )
    from theme import inject_texthyper_theme, render_hero_banner


def main() -> None:
    st.set_page_config(
        page_title="HireTrack Dashboard",
        page_icon="📋",
        layout="wide",
    )
    inject_texthyper_theme()
    init_session_state()
    flush_pending_cookie_op()
    restore_session_from_cookie()
    render_auth_sidebar()

    token: str | None = st.session_state.get("token")
    if not token:
        show_flash()
        render_welcome_view()
        return

    render_hero_banner(
        kicker="HireTrack · Pipeline Workspace",
        title="HireTrack Dashboard",
        subtitle=(
            "Monitor active interviews, track status transitions, and log every application note."
        ),
        right_tag=str(st.session_state.get("user_email") or "Active Session"),
    )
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
