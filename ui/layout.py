from __future__ import annotations

from pathlib import Path

import streamlit as st

try:
    from pypdf import PdfReader, PdfWriter
except ImportError:  # pragma: no cover - optional deployment dependency
    PdfReader = None
    PdfWriter = None

from app import BHL_DONOR_PRESETS, advanced_time_frequency_map, bhl_donor_preset_values, binary_model_lab, bondi_hoyle_model_lab, fits_table_metadata, fits_timing_metadata, fourier_model_lab, is_fits_upload, pulse_period_model_lab, read_columns, run_analysis, update_folded_profile, validate_upload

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

from ui.bibliography import render_bibliography_search, render_help_document
from ui.common import APP_VERSION
from ui.controls import advanced_controls, analysis_status_panel, folded_controls, input_controls, manual_exclusion_controls, model_lab_controls, prewhitening_controls, report_controls, search_controls, uncertainty_controls
from ui.outputs import render_file_preview, render_model_lab_outputs, render_search_outputs, render_secondary_outputs
from ui.workflow import render_student_workflow_notebook
def layout_one() -> None:
    prefix = "l1"
    st.title("Periodicity Workbench")
    st.caption(f"Guided light-curve analysis and student evidence workflow - Version {APP_VERSION}")
    with st.sidebar:
        analysis_status_panel()
        with st.expander("Input", expanded=False):
            with st.container():
                input_controls(prefix, st)
        with st.expander("Frequency Search", expanded=False):
            with st.container():
                search_controls(prefix, st)
                st.divider()
                st.markdown("**Uncertainties**")
                uncertainty_controls(prefix, st)
                st.divider()
                st.markdown("**Manual Exclusions**")
                manual_exclusion_controls(prefix, st)
        with st.expander("Folded Profile", expanded=False):
            with st.container():
                folded_controls(prefix, st)
        with st.expander("Iterative Prewhitening", expanded=False):
            with st.container():
                prewhitening_controls(prefix, st)
        with st.expander("Period Tomography", expanded=False):
            with st.container():
                advanced_controls(prefix, st)
        with st.expander("Model Laboratory", expanded=False):
            with st.container():
                model_lab_controls(prefix, st)
        with st.expander("Generate report", expanded=False):
            with st.container():
                report_controls(prefix, st)
        def _show_help() -> None:
            st.session_state["app_show_help"] = True
            st.session_state["app_show_bibliography"] = False
        st.button("Help", width="stretch", key=f"{prefix}_show_help", on_click=_show_help)
    render_main_content(prefix)


def render_upload_preview(prefix: str) -> None:
    if "app_file_bytes" not in st.session_state:
        return
    with st.container(border=True):
        render_file_preview(prefix)


@st.fragment
def render_main_content(prefix: str) -> None:
    result = st.session_state.get("app_result")
    if st.session_state.get("app_show_help", False):
        with st.container(border=True):
            render_help_document()
        return
    if st.session_state.get("app_show_bibliography", False):
        with st.container(border=True):
            render_bibliography_search(prefix)
        return
    render_upload_preview(prefix)
    with st.container(border=True):
        render_search_outputs(result)
    if not result:
        return
    with st.container(border=True):
        render_secondary_outputs(result)
    if st.session_state.get("app_model_lab_result"):
        with st.container(border=True):
            render_model_lab_outputs(result)
    with st.container(border=True):
        render_student_workflow_notebook(result)
