from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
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

from ui.common import session_view, PERIODICITY_DECISIONS, VOLUNTARY_OPTIONS
def evidence_text(key: str, fallback_key: str | None = None) -> str:
    value = str(session_view().get(key, "") or "").strip()
    if not value and fallback_key:
        value = str(session_view().get(fallback_key, "") or "").strip()
    return value

def student_workflow_status() -> list[dict[str, object]]:
    decision = str(session_view().get("evidence_periodicity_decision", PERIODICITY_DECISIONS[0]))
    periodic = decision == PERIODICITY_DECISIONS[1]
    frequency_complete = (
        decision != PERIODICITY_DECISIONS[0]
        and bool(evidence_text("evidence_frequency_reason", "evidence_frequency_comments"))
        and bool(evidence_text("evidence_frequency_harmonics"))
    )
    if periodic:
        frequency_complete = frequency_complete and bool(
            evidence_text("evidence_frequency_selected") or evidence_text("evidence_frequency_period")
        )
    folded_complete = decision in PERIODICITY_DECISIONS[2:]
    folded_detail = (
        "Not required after a justified non-periodic or inconclusive result"
        if folded_complete
        else "Complete the periodicity decision before assessing this stage"
    )
    if periodic:
        folded_complete = bool(evidence_text("evidence_folded_comments")) and bool(
            evidence_text("evidence_folded_harmonics")
        )
        folded_detail = "Comment on the folded profile and its possible harmonics"
    rows = [
        {
            "step": "1. Light-curve inspection",
            "complete": bool(evidence_text("evidence_lightcurve_appearance")),
            "detail": "Describe the appearance, coverage, gaps, scatter, trends, and outliers",
        },
        {
            "step": "2. Bibliographic review",
            "complete": bool(evidence_text("evidence_bibliography_reviews")),
            "detail": "Record relevant references and concise reviews",
        },
        {
            "step": "3. Frequency analysis",
            "complete": frequency_complete,
            "detail": "Decide whether periodicity is measurable; justify the selected frequency and harmonics",
        },
        {"step": "4. Folded profile", "complete": folded_complete, "detail": folded_detail},
        {
            "step": "5. Final assessment",
            "complete": bool(evidence_text("evidence_final_review"))
            and bool(evidence_text("evidence_final_literature_comparison")),
            "detail": "Summarize the work and compare the conclusion with the literature",
        },
    ]
    return rows

def normalize_voluntary_selections() -> None:
    selected = list(st.session_state.get("evidence_optional_selections", ["None"]))
    previous = set(st.session_state.get("_evidence_optional_previous", ["None"]))
    if not selected:
        selected = ["None"]
    elif "None" in selected and len(selected) > 1:
        selected = ["None"] if "None" not in previous else [item for item in selected if item != "None"]
    st.session_state["evidence_optional_selections"] = selected
    st.session_state["_evidence_optional_previous"] = list(selected)
    st.session_state["report_include_prewhitening"] = "Iterative prewhitening" in selected
    st.session_state["report_include_tomography"] = "Tomography" in selected
    st.session_state["report_include_model_lab"] = "Model Laboratory" in selected

@st.fragment
def render_student_workflow_notebook(result: dict | None) -> None:
    if not result:
        return
    if "evidence_frequency_period" not in st.session_state and result.get("primary_period") is not None:
        st.session_state["evidence_frequency_period"] = f"{float(result['primary_period']):.8g}"
    if "evidence_frequency_selected" not in st.session_state and result.get("primary_period"):
        st.session_state["evidence_frequency_selected"] = f"{1.0 / float(result['primary_period']):.8g}"
    chain = st.session_state.get("app_prewhitening_periods", [])
    if "evidence_prewhitening_periods" not in st.session_state and chain:
        st.session_state["evidence_prewhitening_periods"] = ", ".join(f"{float(period):.8g}" for period in chain)
    if "evidence_tomography_window_width" not in st.session_state:
        st.session_state["evidence_tomography_window_width"] = str(st.session_state.get("l1_advanced_width", ""))
    if "evidence_tomography_window_step" not in st.session_state:
        st.session_state["evidence_tomography_window_step"] = str(st.session_state.get("l1_advanced_step", ""))
    if "evidence_optional_selections" not in st.session_state:
        legacy_choice = str(st.session_state.get("evidence_optional_choice", "None"))
        migrated = []
        if "Tomography" in legacy_choice:
            migrated.append("Tomography")
        if "model" in legacy_choice.lower():
            migrated.append("Model Laboratory")
        st.session_state["evidence_optional_selections"] = migrated or ["None"]
        st.session_state["_evidence_optional_previous"] = list(st.session_state["evidence_optional_selections"])

    st.divider()
    st.subheader("Student workflow and evidence notebook")
    st.caption(
        "Complete the five required stages in order. Notes persist while the app remains open "
        "and are incorporated into the generated PDF."
    )
    status = student_workflow_status()
    completed = sum(bool(row["complete"]) for row in status)
    st.progress(completed / len(status), text=f"Required workflow: {completed}/{len(status)} stages complete")
    st.dataframe(
        pd.DataFrame(
            [{"Status": "Complete" if row["complete"] else "Pending", "Stage": row["step"], "Evidence required": row["detail"]} for row in status]
        ),
        width="stretch",
        hide_index=True,
    )

    with st.expander("1. Upload and inspect the light curve — required", expanded=not status[0]["complete"]):
        st.text_area(
            "Comment on the appearance of the light curve",
            key="evidence_lightcurve_appearance",
            height=140,
            placeholder="Coverage, gaps, variability, scatter, trends, outliers, instrumental features...",
        )
    with st.expander("2. Bibliographic search — required", expanded=not status[1]["complete"]):
        st.caption("Use the Bibliographic Search button in the Input panel, then record the useful references here.")
        st.text_area(
            "Relevant references and short reviews",
            key="evidence_bibliography_reviews",
            height=170,
            placeholder="Citation or URL — relevant published period/result — why it matters for this analysis",
        )
    with st.expander("3. Frequency analysis and periodicity decision — required", expanded=not status[2]["complete"]):
        st.selectbox("Conclusion about periodicity", PERIODICITY_DECISIONS, key="evidence_periodicity_decision")
        units = result.get("frequency_unit", "1/d")
        period_unit = result.get("period_unit", "d")
        cols = st.columns(3)
        cols[0].text_input(f"Selected frequency ({units})", key="evidence_frequency_selected")
        cols[1].text_input(f"Equivalent period ({period_unit})", key="evidence_frequency_period")
        cols[2].text_input(f"Period uncertainty ({period_unit})", key="evidence_frequency_error")
        st.text_area(
            "Justification for the decision and selected frequency",
            key="evidence_frequency_reason",
            height=135,
            placeholder="Significance, sampling window, aliases, signal-to-noise, baseline, peak width...",
        )
        st.text_area(
            "Analysis of possible harmonics",
            key="evidence_frequency_harmonics",
            height=120,
            placeholder="Which peaks are compatible with f, 2f, 3f or subharmonics? Could the apparent period be P/2?",
        )
    decision = str(st.session_state.get("evidence_periodicity_decision", PERIODICITY_DECISIONS[0]))
    periodic = decision == PERIODICITY_DECISIONS[1]
    folded_title = "4. Folded-period study — required when periodicity is reliable"
    with st.expander(folded_title, expanded=periodic and not status[3]["complete"]):
        if decision == PERIODICITY_DECISIONS[0]:
            st.warning("This stage remains pending until the periodicity conclusion is completed.")
        elif not periodic:
            st.info("This stage is not required for the current non-periodic or inconclusive conclusion. You may still add exploratory notes.")
        st.text_area("Interpretation of the folded profile", key="evidence_folded_comments", height=135)
        st.text_area(
            "Harmonics and ambiguities in the folded profile",
            key="evidence_folded_harmonics",
            height=120,
            placeholder="Shape, coherence, maxima/minima, two-cycle symmetry, P versus 2P ambiguity...",
        )
    with st.expander("5. Final assessment and literature comparison — required", expanded=not status[4]["complete"]):
        st.text_area("Final review of the work", key="evidence_final_review", height=140)
        st.text_area(
            "Comparison with the bibliography",
            key="evidence_final_literature_comparison",
            height=140,
            placeholder="Agreement, disagreement, limitations, and what would be needed to resolve ambiguities",
        )
    with st.expander("Voluntary extension — additional analyses", expanded=False):
        st.caption(
            "Select one or several analyses. ‘None’ is exclusive. "
            "In Model Laboratory, report only one model and justify why it is applicable."
        )
        optional_selections = st.multiselect(
            "Voluntary work included",
            VOLUNTARY_OPTIONS,
            key="evidence_optional_selections",
            on_change=normalize_voluntary_selections,
        )
        if "Iterative prewhitening" in optional_selections:
            st.text_area("Periods used in iterative prewhitening", key="evidence_prewhitening_periods", height=90)
            st.text_area(
                "Why prewhitening was used and what remains after each subtraction",
                key="evidence_prewhitening_comments",
                height=130,
            )
        if "Tomography" in optional_selections:
            cols = st.columns(2)
            cols[0].text_input("Tomography window width", key="evidence_tomography_window_width")
            cols[1].text_input("Tomography window step", key="evidence_tomography_window_step")
            st.text_area("Observed time variations and interpretation", key="evidence_tomography_comments", height=125)
        if "Model Laboratory" in optional_selections:
            model_result = st.session_state.get("app_model_lab_result")
            family = str((model_result or {}).get("family", "No fitted model yet")).replace("_", " ")
            st.text_input("Single model reported", value=family, disabled=True)
            st.text_area(
                "Why this model is applicable and what its result means",
                key="evidence_model_lab_comments",
                height=140,
            )

def dataframe_to_lines(df: pd.DataFrame, max_rows: int = 12) -> list[str]:
    if df is None or df.empty:
        return ["Not available."]
    small = df.head(max_rows).copy()
    for column in small.columns:
        small[column] = small[column].map(lambda value: "" if value is None else f"{value:.6g}" if isinstance(value, (float, np.floating)) else str(value))
    return small.to_string(index=False).splitlines()
