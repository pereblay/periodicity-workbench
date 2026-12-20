from __future__ import annotations

import asyncio
from pathlib import Path

import pandas as pd
import streamlit as st

try:
    from pypdf import PdfReader, PdfWriter
except ImportError:  # pragma: no cover - optional deployment dependency
    PdfReader = None
    PdfWriter = None

from app import BHL_DONOR_PRESETS, advanced_time_frequency_map, bhl_donor_preset_values, binary_model_lab, bondi_hoyle_model_lab, fits_table_metadata, fits_timing_metadata, fourier_model_lab, is_fits_upload, pulse_period_model_lab, read_columns, run_analysis, update_folded_profile, validate_upload
from arxiv.arxiv_bibliography import arxiv_query_builder, search_object_in_arxiv_bibliography

try:
    from pypdf import PdfReader, PdfWriter
except ImportError:
    PdfReader = None
    PdfWriter = None

try:
    from app import BHL_DONOR_PRESETS, advanced_time_frequency_map, bhl_donor_preset_values, binary_model_lab, bondi_hoyle_model_lab, fits_table_metadata, fits_timing_metadata, fourier_model_lab, is_fits_upload, pulse_period_model_lab, read_columns, run_analysis, update_folded_profile, validate_upload
except ImportError as exc:
    raise

try:
    APP_VERSION = (Path(__file__).resolve().parent.parent / "VERSION").read_text(encoding="utf-8").strip()
except OSError:
    APP_VERSION = "1.8.0"

from ui.common import HELP_FILE, flush_app_rerun, request_app_rerun
def return_from_help_button(key: str) -> None:
    def _back() -> None:
        st.session_state["app_show_help"] = False
    st.button("Back to analysis", width="stretch", key=key, on_click=_back)

def render_help_document() -> None:
    st.divider()
    return_from_help_button("app_help_back_top")
    st.divider()
    try:
        with open(HELP_FILE, "r", encoding="utf-8") as handle:
            st.markdown(handle.read())
    except OSError:
        st.error("Help documentation is not available in this deployment.")
    st.divider()
    return_from_help_button("app_help_back_bottom")

def return_from_bibliography_button(key: str) -> None:
    def _back() -> None:
        st.session_state["app_show_bibliography"] = False
        request_app_rerun()
    st.button("Back to analysis", width="stretch", key=key, on_click=_back)

def current_object_name(prefix: str = "l1") -> str:
    fields = st.session_state.get("app_fields", {})
    candidates = [
        st.session_state.get(f"{prefix}_target_name", ""),
        fields.get("target_name", "") if isinstance(fields, dict) else "",
        st.session_state.get("report_object_name", ""),
    ]
    for value in candidates:
        text = str(value).strip()
        if text:
            return text
    return ""

def bibliography_search_urls(object_name: str) -> dict[str, str]:
    query = arxiv_query_builder(object_name)
    return {
        "ADS": query.ads,
        "arXiv": query.arxiv_url,
        "arXiv API": query.arxiv_api,
    }

def arxiv_bibliography_search(object_name: str) -> list[dict[str, str]]:
    return asyncio.run(search_object_in_arxiv_bibliography(object_name))

@st.fragment
def render_bibliography_search(prefix: str = "l1") -> None:
    flush_app_rerun()
    st.divider()
    return_from_bibliography_button("app_biblio_back_top")
    st.divider()
    object_name = current_object_name(prefix)
    st.subheader("Bibliographic Search")
    if not object_name:
        st.info("Enter an object name in the Input panel, or in the report metadata, before running the bibliographic search.")
        st.divider()
        return_from_bibliography_button("app_biblio_back_bottom")
        return

    urls = bibliography_search_urls(object_name)
    st.caption(f"Object searched: {object_name}")
    st.markdown(
        f"[Open ADS search]({urls['ADS']}) | [Open arXiv search]({urls['arXiv']})"
    )
    st.caption("The automatic list below uses arXiv results filtered with time-series and periodicity terms. ADS is linked for a fuller astronomy literature search.")
    try:
        rows = arxiv_bibliography_search(object_name)
    except (RuntimeError, ValueError) as exc:
        st.warning(f"Automatic arXiv search is not available right now: {exc}")
        rows = []
    if not rows:
        st.info("No automatic arXiv matches were returned. Use the ADS/arXiv links above to continue the literature search.")
    else:
        table = pd.DataFrame([
            {
                "Date": row["published"],
                "Title": row["title"],
                "Authors": row["authors"],
                "Matched terms": row["matched_terms"],
                "URL": row["url"],
            }
            for row in rows
        ])
        st.dataframe(table, width="stretch", hide_index=True)
        st.markdown("**Abstract snippets**")
        for index, row in enumerate(rows[:10], start=1):
            with st.expander(f"{index}. {row['title']}", expanded=False):
                st.caption(f"{row['published']} | {row['authors']} | {row['matched_terms']}")
                st.write(row["summary"])
                if row["url"]:
                    st.markdown(f"[Open record]({row['url']})")
    st.divider()
    return_from_bibliography_button("app_biblio_back_bottom")
