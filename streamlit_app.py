from __future__ import annotations

from pathlib import Path

import streamlit as st

try:
    from pypdf import PdfReader, PdfWriter
except Exception:  # pragma: no cover - optional deployment dependency
    PdfReader = None
    PdfWriter = None


try:
    APP_VERSION = (Path(__file__).resolve().parent / "VERSION").read_text(encoding="utf-8").strip()
except OSError:
    APP_VERSION = "1.8.0"

from ui.layout import layout_one

st.set_page_config(
    page_title=f"Periodicity Workbench {APP_VERSION}",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    [data-testid="stSidebar"] {
        height: 100vh !important;
        overflow: hidden !important;
    }
    [data-testid="stSidebar"] > div:first-child,
    [data-testid="stSidebarContent"] {
        height: 100vh !important;
        max-height: 100vh !important;
        overflow-y: auto !important;
        overscroll-behavior: contain;
        padding-bottom: 3rem;
    }
    @media (max-width: 900px) {
        [data-testid="stSidebar"],
        [data-testid="stSidebar"] > div:first-child {
            width: 100vw !important;
            min-width: 100vw !important;
            max-width: 100vw !important;
        }
    }
    [data-testid="stSidebar"] [data-testid="stCheckbox"] label,
    [data-testid="stSidebar"] [data-testid="stCheckbox"] label p {
        white-space: normal !important;
        overflow-wrap: normal !important;
        word-break: normal !important;
        hyphens: none !important;
    }
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] [data-testid="stNumberInput"] label,
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] [data-testid="stTextInput"] label,
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] [data-testid="stSelectbox"] label {
        min-height: 1.35rem !important;
        margin-bottom: 0.05rem !important;
        align-items: flex-start !important;
    }
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] [data-testid="stNumberInput"] label p,
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] [data-testid="stTextInput"] label p,
    [data-testid="stSidebar"] [data-testid="stHorizontalBlock"] [data-testid="stSelectbox"] label p {
        line-height: 1.12 !important;
        margin-bottom: 0 !important;
        white-space: normal !important;
        overflow-wrap: normal !important;
        word-break: normal !important;
        hyphens: none !important;
    }
    [data-testid="stSidebar"] button[kind="primary"],
    [data-testid="stSidebar"] [data-testid="stBaseButton-primary"],
    [data-testid="stSidebar"] div.stButton > button[kind="primary"] {
        background: #2f343b !important;
        border-color: #2f343b !important;
        color: #ffffff !important;
    }
    [data-testid="stSidebar"] button[kind="primary"]:hover,
    [data-testid="stSidebar"] [data-testid="stBaseButton-primary"]:hover,
    [data-testid="stSidebar"] div.stButton > button[kind="primary"]:hover {
        background: #1f2328 !important;
        border-color: #1f2328 !important;
        color: #ffffff !important;
    }
    [data-testid="stSidebar"] [data-testid="stNumberInputStepUp"]:hover,
    [data-testid="stSidebar"] [data-testid="stNumberInputStepDown"]:hover,
    [data-testid="stSidebar"] [data-testid="stNumberInputStepUp"]:focus,
    [data-testid="stSidebar"] [data-testid="stNumberInputStepDown"]:focus,
    [data-testid="stSidebar"] [data-testid="stNumberInputStepUp"]:focus-visible,
    [data-testid="stSidebar"] [data-testid="stNumberInputStepDown"]:focus-visible,
    [data-testid="stSidebar"] [data-testid="stNumberInputStepUp"]:active,
    [data-testid="stSidebar"] [data-testid="stNumberInputStepDown"]:active {
        border-color: #2f343b !important;
        background: #2f343b !important;
        color: #ffffff !important;
        box-shadow: 0 0 0 0.15rem rgba(47, 52, 59, 0.20) !important;
    }
    [data-testid="stSidebar"] [data-testid="stNumberInputStepUp"]:hover svg,
    [data-testid="stSidebar"] [data-testid="stNumberInputStepDown"]:hover svg,
    [data-testid="stSidebar"] [data-testid="stNumberInputStepUp"]:focus svg,
    [data-testid="stSidebar"] [data-testid="stNumberInputStepDown"]:focus svg,
    [data-testid="stSidebar"] [data-testid="stNumberInputStepUp"]:active svg,
    [data-testid="stSidebar"] [data-testid="stNumberInputStepDown"]:active svg {
        color: #ffffff !important;
        fill: #ffffff !important;
        stroke: #ffffff !important;
    }
    [data-testid="stSidebar"] input[type="checkbox"] {
        accent-color: #2f343b !important;
    }
    [data-testid="stSidebar"] [data-testid="stCheckbox"]:has(input:checked) label > span:first-child,
    [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) > div:first-child {
        background: #2f343b !important;
        border-color: #2f343b !important;
    }
    [data-testid="stSidebar"] [data-testid="stCheckbox"]:has(input:checked) svg,
    [data-testid="stSidebar"] [data-testid="stCheckbox"]:has(input:checked) svg path,
    [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) svg,
    [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) svg path {
        color: #2f343b !important;
        fill: #2f343b !important;
        stroke: #2f343b !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.sidebar.header("Analysis controls")

if "app_prewhitening_periods" not in st.session_state:
    st.session_state["app_prewhitening_periods"] = []

layout_one()
