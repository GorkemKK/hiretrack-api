"""TextHyper editorial theme and HTML UI primitives for the HireTrack dashboard."""

from __future__ import annotations

import html
import textwrap

import streamlit as st

try:
    from dashboard.api_client import format_status
    from dashboard.constants import STATUS_BADGE_COLORS
except ImportError:
    from api_client import format_status
    from constants import STATUS_BADGE_COLORS


def render_status_badge(status: str) -> str:
    """Return an HTML TextHyper status highlight pill."""
    bg = STATUS_BADGE_COLORS.get(status, "#EAEAEA")
    label = html.escape(format_status(status), quote=True)
    return f'<span class="th-badge" style="background-color: {bg};">{label}</span>'


def render_inline_alert(level: str, message: str) -> None:
    """Render an escaped inline alert banner without Markdown interpolation."""
    variant = level if level in {"success", "warning", "error", "info"} else "info"
    safe_message = html.escape(str(message), quote=True)
    st.html(f'<div class="th-alert-inline th-alert-{variant}">{safe_message}</div>')


def render_hero_banner(
    kicker: str,
    title: str,
    subtitle: str,
    right_tag: str | None = None,
) -> None:
    """Render the signature TextHyper editorial hero banner."""
    tag_html = f'<div class="th-hero-tag">{html.escape(right_tag)}</div>' if right_tag else ""
    banner_html = (
        '<div class="th-hero">'
        "<div>"
        f'<div class="th-kicker">{html.escape(kicker)}</div>'
        f'<div class="th-hero-title">{html.escape(title)}</div>'
        f'<p class="th-hero-sub">{html.escape(subtitle)}</p>'
        "</div>"
        f"{tag_html}"
        "</div>"
    )
    st.html(banner_html)


def inject_texthyper_theme() -> None:
    """Inject TextHyper editorial design tokens, fonts, and component styling."""
    st.html(
        textwrap.dedent(
            """
            <style>
            @import url('https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Geist:wght@400;500;600;700&display=swap');
            :root {
                --th-yellow: #FFDE4A;
                --th-ink: #111111;
                --th-muted: #4A4A4A;
                --th-paper: #FFFDF4;
                --th-white: #FFFFFF;
                --th-serif: 'Instrument Serif', Georgia, serif;
                --th-sans: 'Geist', 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
            }
            /* App canvas & typography (keep Material icon spans untouched) */
            html, body, .stApp,
            [data-testid="stAppViewContainer"] {
                background-color: var(--th-paper);
                color: var(--th-ink);
                font-family: var(--th-sans);
            }
            p, label, input, textarea, li, td, th,
            [data-testid="stMarkdownContainer"] p,
            [data-testid="stCaptionContainer"] {
                font-family: var(--th-sans);
                color: var(--th-ink);
            }
            [data-testid="stCaptionContainer"] p,
            .stCaption {
                color: var(--th-muted);
            }
            [data-testid="stIconMaterial"],
            .material-symbols-rounded,
            .material-icons {
                font-family: 'Material Symbols Rounded', 'Material Icons' !important;
            }
            /* Hide overlapping form submission hints on inputs */
            [data-testid="InputInstructions"] {
                display: none !important;
            }
            /* Clean top header matching editorial paper */
            [data-testid="stHeader"] {
                background-color: var(--th-paper);
                border-bottom: 1.5px solid rgba(17, 17, 17, 0.12);
            }
            [data-testid="stToolbar"] button,
            [data-testid="collapsedControl"] button {
                color: var(--th-ink);
            }
            .block-container {
                padding-top: 2.25rem;
                padding-bottom: 3rem;
                max-width: 1280px;
            }
            /* Editorial serif headings */
            h1, h2, h3, .th-hero-title {
                font-family: var(--th-serif) !important;
                font-weight: 400 !important;
                letter-spacing: -0.02em;
                color: var(--th-ink) !important;
                line-height: 1.08;
            }
            h2 {
                font-size: 1.85rem !important;
                margin-bottom: 0.45rem !important;
            }
            h3 {
                font-size: 1.45rem !important;
                margin-bottom: 0.35rem !important;
            }
            h4 {
                font-family: var(--th-sans) !important;
                font-weight: 700 !important;
                font-size: 0.85rem !important;
                letter-spacing: 0.06em;
                text-transform: uppercase;
                color: var(--th-ink) !important;
                margin-bottom: 0.5rem !important;
            }
            /* Highlighter-yellow sidebar */
            [data-testid="stSidebar"],
            [data-testid="stSidebar"] > div:first-child {
                background-color: var(--th-yellow);
                color: var(--th-ink);
            }
            [data-testid="stSidebar"] {
                border-right: 2px solid var(--th-ink);
            }
            [data-testid="stSidebar"] h1 {
                font-size: 2.25rem !important;
                margin-bottom: 0.15rem !important;
            }
            [data-testid="stSidebar"] code {
                background-color: #FFFFFF !important;
                color: #111111 !important;
                border: 1.5px solid #111111 !important;
                border-radius: 6px;
                padding: 0.1rem 0.35rem;
                font-size: 0.78rem;
            }
            [data-testid="stSidebar"] hr {
                border-color: var(--th-ink) !important;
                border-top-width: 1.5px !important;
                opacity: 0.35;
            }
            [data-testid="stSidebar"] [data-testid="stForm"] {
                background-color: var(--th-white);
                border: 2px solid var(--th-ink);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                padding: 1rem;
            }
            /* Signature TextHyper hero & badges */
            .th-hero {
                background-color: var(--th-yellow);
                border: 2px solid var(--th-ink);
                box-shadow: 4px 4px 0 var(--th-ink);
                border-radius: 12px;
                padding: 1.5rem 1.75rem;
                margin-bottom: 1.4rem;
                display: flex;
                justify-content: space-between;
                align-items: flex-end;
                gap: 1rem;
                flex-wrap: wrap;
            }
            .th-kicker {
                display: inline-block;
                background-color: var(--th-ink);
                color: var(--th-yellow);
                font-family: var(--th-sans);
                font-size: 0.72rem;
                font-weight: 600;
                letter-spacing: 0.08em;
                text-transform: uppercase;
                padding: 0.22rem 0.65rem;
                border-radius: 999px;
                margin-bottom: 0.6rem;
            }
            .th-hero-title {
                font-size: clamp(2.1rem, 4.2vw, 3.1rem);
                line-height: 1.02;
                margin: 0 0 0.4rem 0;
            }
            .th-hero-sub {
                font-family: var(--th-sans);
                font-size: 0.96rem;
                color: #242424;
                margin: 0;
                max-width: 68ch;
                line-height: 1.48;
            }
            .th-hero-tag {
                background-color: var(--th-white);
                color: var(--th-ink);
                border: 2px solid var(--th-ink);
                box-shadow: 2px 2px 0 var(--th-ink);
                border-radius: 999px;
                padding: 0.32rem 0.85rem;
                font-family: var(--th-sans);
                font-size: 0.78rem;
                font-weight: 600;
                white-space: nowrap;
            }
            .th-badge {
                display: inline-block;
                border: 1.5px solid var(--th-ink);
                border-radius: 999px;
                padding: 0.14rem 0.62rem;
                font-family: var(--th-sans);
                font-size: 0.74rem;
                font-weight: 600;
                letter-spacing: 0.02em;
                color: var(--th-ink);
                line-height: 1.3;
                white-space: nowrap;
            }
            .th-sidebar-user {
                background-color: var(--th-white);
                border: 2px solid var(--th-ink);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                padding: 0.75rem 0.9rem;
                margin-bottom: 0.85rem;
                word-break: break-word;
            }
            .th-sidebar-user-label {
                font-family: var(--th-sans);
                font-size: 0.7rem;
                font-weight: 700;
                text-transform: uppercase;
                letter-spacing: 0.07em;
                color: var(--th-muted);
                margin-bottom: 0.2rem;
            }
            .th-sidebar-user-email {
                font-family: var(--th-sans);
                font-size: 0.92rem;
                font-weight: 600;
                color: var(--th-ink);
            }
            /* Follow-up Reminders editorial card */
            .th-followup-card {
                background-color: var(--th-white);
                border: 2px solid var(--th-ink);
                border-left: 7px solid var(--th-yellow);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                padding: 0.9rem 1.15rem;
                margin: 0.85rem 0 1.05rem 0;
            }
            .th-followup-header {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 0.75rem;
                flex-wrap: wrap;
                margin-bottom: 0.55rem;
            }
            .th-followup-title {
                font-family: var(--th-sans);
                font-size: 0.8rem;
                font-weight: 700;
                text-transform: uppercase;
                letter-spacing: 0.07em;
                color: var(--th-ink);
            }
            .th-followup-pill {
                background-color: var(--th-yellow);
                border: 1.5px solid var(--th-ink);
                border-radius: 999px;
                padding: 0.14rem 0.6rem;
                font-family: var(--th-sans);
                font-size: 0.72rem;
                font-weight: 700;
                color: var(--th-ink);
                white-space: nowrap;
            }
            .th-followup-list {
                display: flex;
                flex-direction: column;
                gap: 0.42rem;
            }
            .th-followup-item {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 0.75rem;
                flex-wrap: wrap;
                padding-top: 0.42rem;
                border-top: 1px dashed rgba(17, 17, 17, 0.22);
                font-family: var(--th-sans);
                font-size: 0.88rem;
                color: var(--th-ink);
            }
            .th-followup-item:first-child {
                padding-top: 0;
                border-top: none;
            }
            .th-followup-item-main {
                font-weight: 600;
                word-break: break-word;
            }
            .th-followup-item-meta {
                display: flex;
                align-items: center;
                gap: 0.55rem;
                flex-wrap: wrap;
            }
            .th-followup-days {
                font-size: 0.78rem;
                font-weight: 600;
                color: var(--th-muted);
                font-variant-numeric: tabular-nums;
                white-space: nowrap;
            }
            .th-event-card {
                background-color: var(--th-white);
                border: 1.5px solid var(--th-ink);
                box-shadow: 2px 2px 0 var(--th-ink);
                border-radius: 8px;
                padding: 0.6rem 0.8rem;
                margin-bottom: 0.55rem;
            }
            .th-event-header {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 0.5rem;
                flex-wrap: wrap;
            }
            .th-event-time {
                font-family: var(--th-sans);
                font-size: 0.76rem;
                font-weight: 500;
                color: var(--th-muted);
                font-variant-numeric: tabular-nums;
            }
            .th-event-note {
                font-family: var(--th-sans);
                font-size: 0.88rem;
                color: #242424;
                margin-top: 0.35rem;
                line-height: 1.4;
            }
            .th-page-pill {
                text-align: center;
                background-color: var(--th-white);
                border: 1.5px solid var(--th-ink);
                border-radius: 8px;
                padding: 0.42rem 0.5rem;
                font-family: var(--th-sans);
                font-size: 0.84rem;
                font-weight: 600;
                color: var(--th-ink);
            }
            .th-meta-grid {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
                gap: 0.65rem 1.25rem;
                margin-bottom: 0.75rem;
                font-family: var(--th-sans);
                font-size: 0.9rem;
                color: var(--th-ink);
            }
            .th-meta-item {
                line-height: 1.5;
                word-break: break-word;
            }
            .th-note-box {
                background-color: var(--th-paper);
                border: 1.5px solid var(--th-ink);
                border-radius: 8px;
                padding: 0.65rem 0.85rem;
                margin: 0.35rem 0 0.75rem 0;
                font-family: var(--th-sans);
                font-size: 0.9rem;
                color: var(--th-ink);
                line-height: 1.45;
                white-space: pre-wrap;
                word-break: break-word;
            }
            .th-alert-inline {
                border: 1.5px solid var(--th-ink);
                border-radius: 8px;
                box-shadow: 2px 2px 0 var(--th-ink);
                padding: 0.7rem 0.95rem;
                margin-bottom: 0.85rem;
                font-family: var(--th-sans);
                font-size: 0.92rem;
                color: var(--th-ink);
                line-height: 1.4;
                word-break: break-word;
            }
            .th-alert-success {
                background-color: #DDFCE0;
            }
            .th-alert-warning {
                background-color: #FFF3BF;
            }
            .th-alert-error {
                background-color: #FFE0E0;
            }
            .th-alert-info {
                background-color: #E3F2FF;
            }
            /* KPI metric cards */
            [data-testid="stMetric"] {
                background-color: var(--th-white);
                border: 2px solid var(--th-ink);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                padding: 0.9rem 1.05rem;
            }
            [data-testid="stMetricLabel"] p {
                font-family: var(--th-sans) !important;
                font-size: 0.76rem !important;
                font-weight: 600 !important;
                text-transform: uppercase;
                letter-spacing: 0.05em;
                color: var(--th-muted) !important;
            }
            [data-testid="stMetricValue"] div {
                font-family: var(--th-serif) !important;
                font-size: 2.4rem !important;
                font-weight: 400 !important;
                color: var(--th-ink) !important;
                line-height: 1.05;
            }
            /* Chart cards */
            [data-testid="stVegaLiteChart"] {
                box-sizing: border-box;
                width: 100%;
                overflow: hidden;
                background-color: var(--th-white);
                border: 2px solid var(--th-ink);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                padding: 0.85rem 0.9rem 0.45rem 0.9rem;
            }
            /* Hide cookie-sync iframe visually while keeping script execution active */
            [data-testid="stElementContainer"]:has(iframe[title="jt-cookie-sync"]),
            .stElementContainer:has(iframe[title="jt-cookie-sync"]) {
                height: 0 !important;
                min-height: 0 !important;
                margin: 0 !important;
                padding: 0 !important;
                overflow: hidden !important;
                position: absolute !important;
                pointer-events: none !important;
            }
            iframe[title="jt-cookie-sync"] {
                position: absolute !important;
                width: 0 !important;
                height: 0 !important;
                border: 0 !important;
                overflow: hidden !important;
                opacity: 0 !important;
                pointer-events: none !important;
            }
            /* Forms & Expanders */
            [data-testid="stForm"] {
                background-color: var(--th-white);
                border: 2px solid var(--th-ink);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                padding: 1.15rem;
            }
            [data-testid="stExpander"] {
                background-color: var(--th-white);
                border: 2px solid var(--th-ink);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                overflow: hidden;
            }
            [data-testid="stExpander"] details summary {
                background-color: var(--th-white);
                color: var(--th-ink);
                font-weight: 600;
                border-bottom: 1.5px solid rgba(17, 17, 17, 0.14);
            }
            [data-testid="stExpander"] details summary p {
                font-family: var(--th-sans);
                font-weight: 600;
                color: var(--th-ink);
            }
            /* Full-width TextHyper editorial HTML table */
            .th-table-wrap {
                width: 100%;
                overflow-x: auto;
                border: 2px solid var(--th-ink);
                box-shadow: 3px 3px 0 var(--th-ink);
                border-radius: 10px;
                background-color: var(--th-white);
                margin: 0.45rem 0 0.9rem 0;
            }
            .th-table {
                width: 100%;
                border-collapse: collapse;
                font-family: var(--th-sans);
                font-size: 0.9rem;
            }
            .th-table thead th {
                background-color: #FFF4B8;
                color: var(--th-ink);
                text-align: left;
                font-size: 0.74rem;
                font-weight: 700;
                text-transform: uppercase;
                letter-spacing: 0.06em;
                padding: 0.72rem 0.95rem;
                border-bottom: 2px solid var(--th-ink);
                white-space: nowrap;
            }
            .th-table tbody td {
                padding: 0.72rem 0.95rem;
                border-bottom: 1.5px solid rgba(17, 17, 17, 0.12);
                color: var(--th-ink);
                vertical-align: middle;
            }
            .th-table tbody tr:last-child td {
                border-bottom: none;
            }
            .th-table tbody tr:hover td {
                background-color: var(--th-paper);
            }
            .th-link {
                color: var(--th-ink);
                font-weight: 600;
                text-decoration: underline;
                text-underline-offset: 2px;
                text-decoration-thickness: 1.5px;
                white-space: nowrap;
            }
            .th-link:hover {
                background-color: var(--th-yellow);
                text-decoration-color: var(--th-ink);
            }
            /* Inputs, selects, textareas (Streamlit >=1.40 BaseWeb & 1.69+ React Aria) */
            [data-baseweb="input"] > div,
            [data-baseweb="textarea"],
            [data-baseweb="select"] > div,
            [data-testid="stTextInputRootElement"],
            [data-testid="stTextAreaRootElement"],
            [data-testid="stSelectbox"] div:has(> input[role="combobox"]) {
                background-color: #FFFFFF !important;
                border: 1.5px solid var(--th-ink) !important;
                border-radius: 8px !important;
                color: #111111 !important;
            }
            [data-baseweb="input"] > div:focus-within,
            [data-baseweb="textarea"]:focus-within,
            [data-baseweb="select"] > div:focus-within,
            [data-testid="stTextInputRootElement"]:focus-within,
            [data-testid="stTextAreaRootElement"]:focus-within,
            [data-testid="stSelectbox"] div:has(> input[role="combobox"]):focus-within {
                border-color: var(--th-ink) !important;
                box-shadow: 2px 2px 0 var(--th-ink) !important;
            }
            input,
            textarea,
            [data-baseweb="input"] input,
            [data-baseweb="textarea"] textarea,
            [data-testid="stTextInputRootElement"] input,
            [data-testid="stTextAreaRootElement"] textarea {
                color: #111111 !important;
                background-color: #FFFFFF !important;
                font-family: var(--th-sans);
            }
            [data-baseweb="input"] button,
            [data-testid="stTextInputRootElement"] button {
                background-color: #FFFFFF !important;
                color: #111111 !important;
                border: none !important;
                box-shadow: none !important;
            }
            input::placeholder,
            textarea::placeholder,
            [data-baseweb="input"] input::placeholder,
            [data-baseweb="textarea"] textarea::placeholder {
                color: #6B6B6B !important;
            }
            /* Buttons */
            button[data-testid="stBaseButton-primary"],
            button[data-testid="stBaseButton-primaryFormSubmit"],
            button[kind="primary"] {
                background-color: var(--th-ink) !important;
                color: var(--th-white) !important;
                border: 2px solid var(--th-ink) !important;
                border-radius: 8px !important;
                box-shadow: 2px 2px 0 var(--th-ink);
                font-weight: 600;
                transition: transform 0.1s ease, box-shadow 0.1s ease, background-color 0.1s ease;
            }
            button[data-testid="stBaseButton-primary"] p,
            button[data-testid="stBaseButton-primaryFormSubmit"] p,
            button[kind="primary"] p {
                color: inherit !important;
                font-weight: 600;
            }
            button[data-testid="stBaseButton-primary"]:hover:not(:disabled),
            button[data-testid="stBaseButton-primaryFormSubmit"]:hover:not(:disabled),
            button[kind="primary"]:hover:not(:disabled) {
                background-color: var(--th-yellow) !important;
                color: var(--th-ink) !important;
                transform: translate(-1px, -1px);
                box-shadow: 3px 3px 0 var(--th-ink);
            }
            button[data-testid="stBaseButton-secondary"],
            button[data-testid="stBaseButton-secondaryFormSubmit"],
            button[kind="secondary"] {
                background-color: var(--th-white) !important;
                color: var(--th-ink) !important;
                border: 2px solid var(--th-ink) !important;
                border-radius: 8px !important;
                box-shadow: 2px 2px 0 var(--th-ink);
                font-weight: 600;
                transition: transform 0.1s ease, box-shadow 0.1s ease, background-color 0.1s ease;
            }
            button[data-testid="stBaseButton-secondary"] p,
            button[data-testid="stBaseButton-secondaryFormSubmit"] p,
            button[kind="secondary"] p {
                color: inherit !important;
                font-weight: 600;
            }
            button[data-testid="stBaseButton-secondary"]:hover:not(:disabled),
            button[data-testid="stBaseButton-secondaryFormSubmit"]:hover:not(:disabled),
            button[kind="secondary"]:hover:not(:disabled) {
                background-color: var(--th-yellow) !important;
                color: var(--th-ink) !important;
                transform: translate(-1px, -1px);
                box-shadow: 3px 3px 0 var(--th-ink);
            }
            button:disabled {
                opacity: 0.45 !important;
                box-shadow: none !important;
            }
            /* Tabs (BaseWeb & Streamlit 1.69+) */
            [data-baseweb="tab-list"],
            [data-testid="stTabs"] [role="tablist"] {
                border-bottom: 2px solid var(--th-ink);
                gap: 0.35rem;
                margin-bottom: 0.75rem;
            }
            [data-baseweb="tab"],
            [data-testid="stTab"] {
                background-color: var(--th-white) !important;
                color: var(--th-muted) !important;
                border: 1.5px solid var(--th-ink) !important;
                border-bottom: none !important;
                border-radius: 8px 8px 0 0 !important;
                padding: 0.45rem 1rem !important;
                font-family: var(--th-sans);
                font-weight: 600;
            }
            [data-baseweb="tab"] p,
            [data-testid="stTab"] p {
                color: inherit !important;
                font-weight: 600;
            }
            [data-baseweb="tab"][aria-selected="true"],
            [data-testid="stTab"][aria-selected="true"] {
                background-color: var(--th-ink) !important;
                color: var(--th-yellow) !important;
            }
            [data-baseweb="tab-highlight"],
            [data-baseweb="tab-border"] {
                display: none !important;
            }
            /* Alerts & Dividers */
            [data-testid="stAlert"] {
                border: 1.5px solid var(--th-ink) !important;
                border-radius: 8px !important;
                box-shadow: 2px 2px 0 var(--th-ink);
                color: var(--th-ink) !important;
            }
            hr {
                border-top: 1.5px solid rgba(17, 17, 17, 0.22) !important;
            }
            </style>
            """
        ).strip()
    )
