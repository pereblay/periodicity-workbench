from __future__ import annotations

from pathlib import Path
import functools
import logging
import queue
import re
import sys
import threading

import numpy as np
import streamlit as st

try:
    from pypdf import PdfReader, PdfWriter
except ImportError:  # pragma: no cover - optional deployment dependency
    PdfReader = None
    PdfWriter = None

from app import BHL_DONOR_PRESETS, advanced_time_frequency_map, bhl_donor_preset_values, binary_model_lab, bondi_hoyle_model_lab, fits_table_metadata, fits_timing_metadata, fourier_model_lab, is_fits_upload, pulse_period_model_lab, read_columns, run_analysis, update_folded_profile, validate_upload
from services.file_upload_service import load_uploaded_file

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

from ui.common import run_with_session_snapshot, flush_app_rerun, notify, render_notice, request_app_rerun, axis_labels, cached_suggested_frequency_range, clear_state, exclusion_options, parse_periods, pdf_file_name, period_options, resolve_target_name, selected_fits_columns, selected_light_curve, suggested_frequency_range_from_bytes, suggested_frequency_range_from_time, unique_periods
from ui.plots import binary_interpretation_assistant
from ui.reports import append_pdf_report, build_periodicity_pdf_report
from ui.workflow import student_workflow_status


@st.cache_resource
def get_upload_state() -> dict:
    return {
        "loading": False,
        "progress": 0,
        "filename": None,
        "error": None,
        "payload": None,
        "cancel_event": threading.Event(),
        "queue": queue.Queue(maxsize=100),
    }


upload_state = get_upload_state()


@st.cache_resource
def get_job_state() -> dict:
    return {
        "running": False,
        "thread": None,
        "progress": 0,
        "stage": "",
        "label": "",
        "error": None,
        "cancel_event": threading.Event(),
        "queue": queue.Queue(maxsize=20),
    }


job_state = get_job_state()
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
if not logger.handlers:
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(_handler)

_RESULT_KEYS = ("app_result", "app_advanced_result", "app_model_lab_result", "app_report_pdf")


_BUTTON_KEYS = frozenset(
    re.findall(r'button\(.*?key=f?"([^"]+)"', Path(__file__).read_text(encoding="utf-8"), re.S)
)


_SYNC_SUFFIXES = frozenset({
    "time_col", "flux_col", "error_col", "use_error", "flux_is_magnitude", "time_unit",
    "fits_extension", "fits_time_col", "fits_flux_col", "fits_error_col",
    "xmin", "xmax", "ymin", "ymax", "show_model_errors", "model_lab_show_time_model",
})


def _snapshot_state(prefix: str) -> tuple:
    items = []
    for key, value in st.session_state.items():
        if key in _RESULT_KEYS:
            items.append((key, id(value)))
        elif key.startswith(f"{prefix}_") and key[len(prefix) + 1:] in _SYNC_SUFFIXES:
            if isinstance(value, (str, int, float, bool, type(None))):
                items.append((key, value))
    return tuple(sorted(items, key=lambda item: item[0]))


def sync_app(func):
    """Rerun the app when the panel changes state consumed by the outputs."""

    @functools.wraps(func)
    def wrapper(prefix: str, *args, **kwargs):
        func(prefix, *args, **kwargs)
        state_key = f"_sync_{func.__name__}"
        current = _snapshot_state(prefix)
        previous = st.session_state.get(state_key)
        st.session_state[state_key] = current
        if previous is not None and previous != current:
            st.rerun(scope="app")
        flush_app_rerun()

    return wrapper


def fields_from_state(prefix: str, bootstrap_override: int | None = None) -> dict[str, str]:
    periods = st.session_state.get(f"{prefix}_selected_periods", [])
    excluded = st.session_state.get(f"{prefix}_excluded_periods", [])
    fields = {
        "time_col": str(st.session_state.get(f"{prefix}_time_col", 1)),
        "flux_col": str(st.session_state.get(f"{prefix}_flux_col", 2)),
        "error_col": str(st.session_state.get(f"{prefix}_error_col", 3)) if st.session_state.get(f"{prefix}_use_error", True) else "",
        "flux_is_magnitude": "true" if st.session_state.get(f"{prefix}_flux_is_magnitude", False) else "false",
        "time_unit": st.session_state.get(f"{prefix}_time_unit", "days"),
        "target_name": str(st.session_state.get(f"{prefix}_target_name", "")).strip(),
        "target_ra_deg": str(st.session_state.get(f"{prefix}_target_ra_deg", "")).strip(),
        "target_dec_deg": str(st.session_state.get(f"{prefix}_target_dec_deg", "")).strip(),
        "barycentric_mode": str(st.session_state.get(f"{prefix}_barycentric_mode", "auto")),
        "xmin": str(st.session_state.get(f"{prefix}_xmin", "")).strip(),
        "xmax": str(st.session_state.get(f"{prefix}_xmax", "")).strip(),
        "ymin": str(st.session_state.get(f"{prefix}_ymin", "")).strip(),
        "ymax": str(st.session_state.get(f"{prefix}_ymax", "")).strip(),
        "fmin": str(st.session_state.get(f"{prefix}_fmin", 0.01)),
        "fmax": str(st.session_state.get(f"{prefix}_fmax", 1.0)),
        "samples_per_peak": str(st.session_state.get(f"{prefix}_samples_per_peak", 10.0)),
        "max_peaks": str(st.session_state.get(f"{prefix}_max_peaks", 6)),
        "min_considered_period": str(st.session_state.get(f"{prefix}_min_period", 2.0)),
        "window_artifact_power": str(st.session_state.get(f"{prefix}_window_threshold", 0.01)),
        "window_artifact_tolerance": str(st.session_state.get(f"{prefix}_window_tolerance", 0.01)),
        "n_bootstrap": str(bootstrap_override if bootstrap_override is not None else st.session_state.get(f"{prefix}_bootstrap", 1000)),
        "bootstrap_width": str(st.session_state.get(f"{prefix}_bootstrap_width", 0.03)),
        "fold_bins": str(st.session_state.get(f"{prefix}_fold_bins", 10)),
        "fold_fit_mode": st.session_state.get(f"{prefix}_fold_mode", "harmonics"),
        "fold_fit_harmonics": str(st.session_state.get(f"{prefix}_fold_harmonics", 1)),
        "model_fit_method": st.session_state.get(f"{prefix}_model_fit_method", "standard"),
        "exclusion_tolerance": str(st.session_state.get(f"{prefix}_exclusion_tolerance", 0.015)),
        "advanced_method": st.session_state.get(f"{prefix}_advanced_method", "v1"),
        "advanced_fmin": str(st.session_state.get(f"{prefix}_advanced_fmin", st.session_state.get(f"{prefix}_fmin", 0.01))),
        "advanced_fmax": str(st.session_state.get(f"{prefix}_advanced_fmax", st.session_state.get(f"{prefix}_fmax", 1.0))),
        "advanced_period_bins": str(st.session_state.get(f"{prefix}_advanced_bins", 200)),
        "advanced_window_width": str(st.session_state.get(f"{prefix}_advanced_width", 100.0)),
        "advanced_window_step": str(st.session_state.get(f"{prefix}_advanced_step", 25.0)),
        "advanced_min_points": str(st.session_state.get(f"{prefix}_advanced_min_points", 30)),
        "advanced_metric": st.session_state.get(f"{prefix}_advanced_metric", "power"),
        "advanced_wwz_decay": str(st.session_state.get(f"{prefix}_advanced_wwz_decay", 0.0125)),
    }
    if st.session_state.get(f"{prefix}_advanced_constrain_track", False):
        track_period = st.session_state.get(f"{prefix}_advanced_track_period")
        if track_period is not None:
            fields["advanced_track_period"] = str(track_period)
            fields["advanced_track_width_fraction"] = str(
                float(st.session_state.get(f"{prefix}_advanced_track_width_percent", 10.0)) / 100.0
            )
    if periods:
        fields["fold_fit_periods"] = ",".join(f"{p:.12g}" for p in periods)
    if excluded:
        fields["excluded_periods"] = ",".join(f"{p:.12g}" for p in excluded)
    fits_extension, fits_time_col, fits_flux_col, fits_error_col = selected_fits_columns(prefix)
    if fits_extension is not None:
        fields["fits_extension"] = str(fits_extension)
        fields["fits_time_col"] = fits_time_col or ""
        fields["fits_flux_col"] = fits_flux_col or ""
        fields["fits_error_col"] = fits_error_col or ""
    chain = st.session_state.get("app_prewhitening_periods", [])
    if chain:
        fields["prewhiten_periods"] = ",".join(f"{p:.12g}" for p in chain)
    t0 = st.session_state.get(f"{prefix}_t0", "").strip()
    if t0:
        fields["t0"] = t0
    return fields

def start_job(label: str, compute, meta: dict) -> bool:
    thread = job_state.get("thread")
    if job_state["running"] and thread is not None and not thread.is_alive():
        job_state["running"] = False
    if job_state["running"]:
        return False
    cancel_event = threading.Event()
    job_state.update(running=True, progress=10, stage="Running", label=label, error=None, cancel_event=cancel_event)

    def progress_callback(percent: int, stage: str) -> None:
        if cancel_event.is_set():
            raise RuntimeError("Analysis cancelled by the user.")
        job_state["progress"] = max(0, min(100, int(percent)))
        job_state["stage"] = stage

    def worker() -> None:
        try:
            value = compute(progress_callback)
            if not cancel_event.is_set():
                job_state["queue"].put(("done", value, meta))
        except (ValueError, RuntimeError, KeyError, IndexError, TypeError, OSError, ArithmeticError, AttributeError, ImportError, np.linalg.LinAlgError) as exc:
            if cancel_event.is_set():
                logger.info("Background job cancelled: %s", label)
            else:
                logger.exception("Background job failed: %s", label)
                job_state["queue"].put(("error", str(exc), meta))
        finally:
            if job_state["cancel_event"] is cancel_event:
                job_state["running"] = False

    thread = threading.Thread(target=worker, name="analysis-job", daemon=True)
    job_state["thread"] = thread
    thread.start()
    return True


def launch_job(label: str, compute, meta: dict) -> None:
    if not start_job(label, compute, meta):
        notify(
            "warning",
            f"'{job_state['label']}' is still running ({job_state['progress']}% - {job_state['stage']}). "
            "Wait for it to finish or cancel it from the sidebar.",
        )


def launch_analysis(prefix: str, label: str, fields: dict[str, str], meta: dict) -> None:
    if "app_file_bytes" not in st.session_state:
        notify("error", "Upload a file and run the analysis first.")
        return
    file_bytes = st.session_state["app_file_bytes"]
    filename = st.session_state["app_filename"]
    meta = {**meta, "fields": fields}
    launch_job(
        label,
        lambda progress: run_analysis(fields, file_bytes, filename, progress_callback=progress),
        meta,
    )


def launch_computation(label: str, compute, target: str, fields: dict[str, str] | None = None, pop: tuple[str, ...] = ()) -> None:
    launch_job(label, lambda progress: compute(), {"mode": "store", "target": target, "fields": fields, "pop": pop})


def run_analysis_action(prefix: str) -> None:
    launch_analysis(prefix, "Running analysis", fields_from_state(prefix), {"mode": "analysis"})


def _apply_job_result(payload: tuple) -> None:
    kind, value, meta = payload
    if kind == "error":
        job_state["error"] = value
        if meta.get("rollback_chain") is not None:
            st.session_state["app_prewhitening_periods"] = meta["rollback_chain"]
        return
    if meta.get("mode") == "store":
        st.session_state[meta["target"]] = value
        if meta.get("fields") is not None:
            st.session_state["app_fields"] = meta["fields"]
        for key in meta.get("pop", ()):
            st.session_state.pop(key, None)
        return
    st.session_state["app_result"] = value
    st.session_state["app_fields"] = meta["fields"]
    st.session_state.pop("app_model_lab_result", None)
    if meta.get("mode") == "analysis":
        st.session_state.pop("app_advanced_result", None)
        st.session_state["app_show_help"] = False
        st.session_state["app_show_bibliography"] = False
    if meta.get("mode") == "analysis" or meta.get("hide_model"):
        st.session_state["app_show_model"] = False
    bump_key = meta.get("bump_key")
    if bump_key:
        st.session_state[bump_key] = st.session_state.get(bump_key, 0) + 1


def render_analysis_status(periodic: bool = False) -> None:
    finished = False
    while True:
        try:
            payload = job_state["queue"].get_nowait()
        except queue.Empty:
            break
        _apply_job_result(payload)
        finished = True
    if finished:
        st.rerun(scope="app")
    if job_state["running"]:
        st.progress(
            job_state["progress"] / 100,
            text=f"{job_state['label']}: {job_state['stage']}... {job_state['progress']}%",
        )
        def _cancel_job() -> None:
            job_state["cancel_event"].set()
            job_state["running"] = False
            job_state["error"] = f"'{job_state['label']}' cancelled."
        st.button("Cancel analysis", width="stretch", key="app_cancel_analysis", on_click=_cancel_job)
        return
    if periodic:
        st.rerun(scope="app")
    if job_state["error"]:
        st.error(job_state["error"])


def analysis_status_panel() -> None:
    render_notice()
    running = job_state["running"]
    st.fragment(run_every="250ms" if running else None)(render_analysis_status)(running)


def render_upload_status(prefix: str, periodic: bool = False) -> None:
    loaded = False
    try:
        payload = upload_state["queue"].get_nowait()
    except queue.Empty:
        payload = None

    if isinstance(payload, tuple) and payload and payload[0] == "progress":
        upload_state["progress"] = payload[1]
    elif isinstance(payload, RuntimeError):
        upload_state["error"] = str(payload)
        upload_state["loading"] = False
    elif payload is not None:
        try:
            clear_state()
            st.session_state["app_file_signature"] = payload.signature
            st.session_state["app_file_bytes"] = payload.file_bytes
            st.session_state["app_filename"] = payload.filename
            st.session_state["app_preview_df"] = None
            if payload.suggested_range:
                st.session_state[f"{prefix}_fmin"] = payload.suggested_range[0]
                st.session_state[f"{prefix}_fmax"] = payload.suggested_range[1]
                st.session_state[f"{prefix}_frequency_suggestion"] = payload.suggested_range
            upload_state["payload"] = payload
            upload_state["error"] = None
            upload_state["loading"] = False
            loaded = True
        except (RuntimeError, ValueError) as exc:
            upload_state["error"] = str(exc)
            upload_state["loading"] = False

    if loaded:
        st.rerun(scope="app")

    if periodic and not upload_state["loading"] and upload_state["queue"].empty():
        st.rerun(scope="app")

    if upload_state["loading"]:
        st.progress(
            upload_state["progress"] / 100,
            text=f"Reading {upload_state['filename']}... {upload_state['progress']}%",
        )
        def _cancel_upload() -> None:
            upload_state["cancel_event"].set()
        st.button("Cancel upload", width="stretch", key=f"{prefix}_cancel_upload", on_click=_cancel_upload)
        return
    if upload_state["error"]:
        st.error(upload_state["error"])


@st.fragment
@sync_app
def input_controls(prefix: str, location=st) -> None:
    if "app_upload_key" not in st.session_state:
        st.session_state["app_upload_key"] = 0
    uploaded = location.file_uploader(
        "ASCII or FITS file",
        type=None,
        accept_multiple_files=False,
        key=f"app_upload_{st.session_state['app_upload_key']}",
        help="Maximum upload size: 200 MB.",
    )
    if uploaded is not None:
        pending_signature = (uploaded.name, getattr(uploaded, "size", 0), "")
        if (
            pending_signature != st.session_state.get("app_upload_pending_signature")
            and not upload_state["loading"]
        ):
            st.session_state["app_upload_pending_signature"] = pending_signature
            time_column = int(st.session_state.get(f"{prefix}_time_col", 1))
            time_unit = st.session_state.get(f"{prefix}_time_unit", "days")
            upload_state["loading"] = True
            upload_state["progress"] = 5
            upload_state["filename"] = uploaded.name
            upload_state["error"] = None
            upload_state["payload"] = None
            upload_state["cancel_event"].clear()
            content = uploaded.getvalue()

            def progress_callback(percent: int) -> None:
                upload_state["progress"] = percent
                if upload_state["cancel_event"].is_set():
                    raise RuntimeError("Upload cancelled by the user.")
                upload_state["queue"].put(("progress", percent))

            def worker() -> None:
                try:
                    payload = load_uploaded_file(
                        uploaded.name,
                        lambda: content,
                        time_column,
                        time_unit,
                        suggested_frequency_range_from_bytes,
                        progress_callback=progress_callback,
                    )
                    upload_state["queue"].put(payload)
                except RuntimeError as exc:
                    upload_state["error"] = str(exc)
                    upload_state["queue"].put(exc)
                finally:
                    upload_state["loading"] = False

            threading.Thread(
                target=worker,
                name=f"upload-{prefix}",
                daemon=True,
            ).start()
    st.fragment(run_every="250ms" if upload_state["loading"] else None)(render_upload_status)(prefix, upload_state["loading"])
    current_bytes = st.session_state.get("app_file_bytes")
    current_filename = st.session_state.get("app_filename", "")
    if current_bytes is not None and is_fits_upload(current_filename, current_bytes):
        location.caption("FITS extension and column selectors are shown in the workspace preview.")
    else:
        cols = location.columns(3)
        st.session_state.setdefault(f"{prefix}_time_col", 1)
        cols[0].number_input("Time", min_value=1, key=f"{prefix}_time_col")
        st.session_state.setdefault(f"{prefix}_flux_col", 2)
        cols[1].number_input("Flux", min_value=1, key=f"{prefix}_flux_col")
        st.session_state.setdefault(f"{prefix}_error_col", 3)
        cols[2].number_input("Error", min_value=1, key=f"{prefix}_error_col")
    option_cols = location.columns([0.40, 0.30, 0.30])
    option_cols[0].selectbox(
        "Time units",
        ["days", "seconds"],
        index=0 if st.session_state.get(f"{prefix}_time_unit", "days") == "days" else 1,
        key=f"{prefix}_time_unit",
    )
    st.session_state.setdefault(f"{prefix}_use_error", True)
    option_cols[1].checkbox("Use error column", key=f"{prefix}_use_error")
    st.session_state.setdefault(f"{prefix}_flux_is_magnitude", False)
    option_cols[2].checkbox("Flux is magnitude", key=f"{prefix}_flux_is_magnitude")
    location.selectbox(
        "Barycentric timing",
        options=["auto", "already_barycentric", "uncorrected"],
        format_func=lambda value: {
            "auto": "Auto-detect; use geocentric approximation if needed",
            "already_barycentric": "Already barycentric (user confirmed)",
            "uncorrected": "Keep input times; mark as demonstrative",
        }[value],
        key=f"{prefix}_barycentric_mode",
        help="Auto mode trusts standard FITS barycentric metadata. Otherwise it attempts an approximate geocenter-to-SSB correction when absolute times and coordinates are available.",
    )
    location.caption("Target identification")
    target_cols = location.columns([0.62, 0.38])
    target_name = target_cols[0].text_input("Object name", key=f"{prefix}_target_name", placeholder="e.g. 4U 2206+54")
    target_cols[1].markdown("<div style='height: 1.78rem'></div>", unsafe_allow_html=True)
    def _on_click_2() -> None:
        request_app_rerun()
        try:
            ra_deg, dec_deg, resolved = resolve_target_name(str(st.session_state.get(f"{prefix}_target_name", "")))
        except (OSError, RuntimeError, ValueError) as exc:
            st.session_state[f"{prefix}_target_resolved"] = False
            st.session_state[f"{prefix}_target_resolved_name"] = ""
            notify("error", f"Could not resolve target name: {exc}")
        else:
            st.session_state[f"{prefix}_target_ra_deg"] = f"{ra_deg:.10f}"
            st.session_state[f"{prefix}_target_dec_deg"] = f"{dec_deg:.10f}"
            st.session_state[f"{prefix}_target_resolved"] = True
            st.session_state[f"{prefix}_target_resolved_name"] = str(st.session_state.get(f"{prefix}_target_name", "")).strip()
            if not st.session_state.get("report_object_name"):
                st.session_state["report_object_name"] = st.session_state.get(f"{prefix}_target_name", "")
            notify("success", f"Resolved coordinates: {resolved}")
    target_cols[1].button("SIMBAD search", width="stretch", key=f"{prefix}_resolve_target", on_click=_on_click_2)
    coord_cols = location.columns(2)
    coord_cols[0].text_input("RA [deg]", key=f"{prefix}_target_ra_deg", placeholder="auto/manual")
    coord_cols[1].text_input("Dec [deg]", key=f"{prefix}_target_dec_deg", placeholder="auto/manual")
    resolved_name = str(st.session_state.get(f"{prefix}_target_resolved_name", "")).strip()
    target_ready = (
        bool(st.session_state.get(f"{prefix}_target_resolved", False))
        and str(target_name).strip()
        and str(target_name).strip() == resolved_name
        and str(st.session_state.get(f"{prefix}_target_ra_deg", "")).strip()
        and str(st.session_state.get(f"{prefix}_target_dec_deg", "")).strip()
    )
    def _on_click_3() -> None:
        request_app_rerun()
        st.session_state["app_show_bibliography"] = True
        st.session_state["app_show_help"] = False
    location.button(
        "Bibliographic Search",
        width="stretch",
        key=f"{prefix}_show_bibliography_input",
        disabled=not target_ready,
        help="Resolve the object with SIMBAD before searching bibliography." if not target_ready else "Search literature mentioning time series, periods, periodicity, timing, or variability.", on_click=_on_click_3)
    location.caption("Analysis limits")
    limit_cols = location.columns(4)
    st.session_state.setdefault(f"{prefix}_xmin", "")
    limit_cols[0].text_input("xmin", key=f"{prefix}_xmin", placeholder="auto")
    st.session_state.setdefault(f"{prefix}_xmax", "")
    limit_cols[1].text_input("xmax", key=f"{prefix}_xmax", placeholder="auto")
    st.session_state.setdefault(f"{prefix}_ymin", "")
    limit_cols[2].text_input("ymin", key=f"{prefix}_ymin", placeholder="auto")
    st.session_state.setdefault(f"{prefix}_ymax", "")
    limit_cols[3].text_input("ymax", key=f"{prefix}_ymax", placeholder="auto")
    def _on_click_4() -> None:
        request_app_rerun()
        clear_state(reset_file=True)
    location.button("Clear workspace", width="stretch", key=f"{prefix}_clear", on_click=_on_click_4)

@st.fragment
@sync_app
def search_controls(prefix: str, location=st) -> None:
    def _on_click_5() -> None:
        request_app_rerun()
        run_analysis_action(prefix)
    location.button("Run analysis", type="primary", width="stretch", key=f"{prefix}_run", on_click=_on_click_5)
    time_unit = st.session_state.get(f"{prefix}_time_unit", "days")
    suggestion = None
    file_bytes = st.session_state.get("app_file_bytes")
    filename = st.session_state.get("app_filename", "")
    if file_bytes is not None and is_fits_upload(filename, file_bytes):
        try:
            time, _, _ = selected_light_curve(file_bytes, filename, prefix)
            suggestion = suggested_frequency_range_from_time(time, time_unit)
        except ValueError:
            suggestion = None
    else:
        suggestion = cached_suggested_frequency_range(
            file_bytes,
            int(st.session_state.get(f"{prefix}_time_col", 1)),
            time_unit,
        )
    if suggestion is None and st.session_state.get("app_result"):
        suggestion = suggested_frequency_range_from_time(st.session_state["app_result"]["series"]["time"], time_unit)
    if suggestion is not None:
        st.session_state[f"{prefix}_frequency_suggestion"] = suggestion
    else:
        suggestion = st.session_state.get(f"{prefix}_frequency_suggestion")
    if suggestion:
        labels = axis_labels(time_unit)
        frequency_unit = "Hz" if labels["baseline"] == "s" else "cycles/day"
        location.info(f"{suggestion[2]}\n\nSuggested range: {suggestion[0]:.6g} - {suggestion[1]:.6g} {frequency_unit}.")
        def _on_click_6() -> None:
            request_app_rerun()
            st.session_state[f"{prefix}_fmin"] = float(suggestion[0])
            st.session_state[f"{prefix}_fmax"] = float(suggestion[1])
        location.button("Use suggested frequency range", width="stretch", key=f"{prefix}_use_suggested_frequency", on_click=_on_click_6)
    cols = location.columns(2)
    frequency_label = axis_labels(time_unit)["frequency"]
    st.session_state.setdefault(f"{prefix}_fmin", 0.01)
    cols[0].number_input(f"Min {frequency_label}", min_value=0.0, step=0.001, format="%.6f", key=f"{prefix}_fmin")
    st.session_state.setdefault(f"{prefix}_fmax", 1.0)
    cols[1].number_input(f"Max {frequency_label}", min_value=0.0, step=0.01, format="%.6f", key=f"{prefix}_fmax")
    st.session_state.setdefault(f"{prefix}_max_peaks", 6)
    location.number_input("Max considered peaks", min_value=1, max_value=20, step=1, key=f"{prefix}_max_peaks")
    cols = location.columns(2)
    st.session_state.setdefault(f"{prefix}_window_threshold", 0.01)
    cols[0].number_input("Sampling-window threshold", min_value=0.0, step=0.005, format="%.4f", key=f"{prefix}_window_threshold")
    st.session_state.setdefault(f"{prefix}_window_tolerance", 0.01)
    cols[1].number_input("Sampling-window tolerance", min_value=0.001, step=0.001, format="%.3f", key=f"{prefix}_window_tolerance")
    cols = location.columns(2)
    st.session_state.setdefault(f"{prefix}_samples_per_peak", 10.0)
    cols[0].number_input("Samples per peak", min_value=1.0, step=1.0, key=f"{prefix}_samples_per_peak")
    st.session_state.setdefault(f"{prefix}_min_period", 2.0)
    cols[1].number_input(f"Min. considered {axis_labels(time_unit)['period']}", min_value=0.0, step=0.1, key=f"{prefix}_min_period")

@st.fragment
@sync_app
def uncertainty_controls(prefix: str, location=st) -> None:
    cols = location.columns(2)
    st.session_state.setdefault(f"{prefix}_bootstrap", 1000)
    cols[0].number_input("Bootstrap iterations", min_value=0, step=50, key=f"{prefix}_bootstrap")
    st.session_state.setdefault(f"{prefix}_bootstrap_width", 0.03)
    cols[1].number_input("Bootstrap local width", min_value=0.001, step=0.001, format="%.3f", key=f"{prefix}_bootstrap_width")
    def _on_click_7() -> None:
        request_app_rerun()
        if "app_file_bytes" not in st.session_state:
            notify("error", "Upload a file and run the analysis first.")
        else:
            launch_analysis(prefix, "Updating bootstrap uncertainties", fields_from_state(prefix), {"mode": "refresh"})
    location.button("Update uncertainties", width="stretch", key=f"{prefix}_update_uncertainties", on_click=_on_click_7)

@st.fragment
@sync_app
def manual_exclusion_controls(prefix: str, location=st) -> None:
    result = st.session_state.get("app_result")
    period_unit = (result or {}).get("period_unit", axis_labels(st.session_state.get(f"{prefix}_time_unit", "days"))["baseline"])
    options = exclusion_options(result)
    selected = location.multiselect(
        "Exclude periods from primary selection",
        options=list(options.keys()),
        format_func=lambda period: options[period],
        key=f"{prefix}_selected_exclusions",
    )
    manual = location.text_input(f"User-specified period(s) [{period_unit}]", key=f"{prefix}_manual_exclusions")
    excluded = list(selected)
    if manual.strip():
        try:
            excluded.extend(parse_periods(manual))
        except ValueError as exc:
            location.error(str(exc))
    st.session_state[f"{prefix}_excluded_periods"] = unique_periods(excluded)
    st.session_state.setdefault(f"{prefix}_exclusion_tolerance", 0.015)
    location.number_input("Manual exclusion tolerance", min_value=0.001, step=0.001, format="%.3f", key=f"{prefix}_exclusion_tolerance")
    if excluded:
        location.caption("Excluded: " + ", ".join(f"{period:.4g} {period_unit}" for period in st.session_state[f"{prefix}_excluded_periods"]))
    def _on_click_8() -> None:
        request_app_rerun()
        if "app_file_bytes" not in st.session_state:
            notify("error", "Upload a file and run the analysis first.")
        else:
            launch_analysis(prefix, "Applying manual exclusions", fields_from_state(prefix, bootstrap_override=0), {"mode": "refresh"})
    location.button("Apply exclusions", width="stretch", key=f"{prefix}_apply_exclusions", on_click=_on_click_8)

@st.fragment
@sync_app
def folded_controls(prefix: str, location=st) -> None:
    result = st.session_state.get("app_result")
    period_unit = (result or {}).get("period_unit", axis_labels(st.session_state.get(f"{prefix}_time_unit", "days"))["baseline"])
    time_label = (result or {}).get("time_label", axis_labels(st.session_state.get(f"{prefix}_time_unit", "days"))["time"])
    cols = location.columns(2)
    st.session_state.setdefault(f"{prefix}_fold_bins", 10)
    cols[0].number_input("Phase bins", min_value=4, max_value=80, key=f"{prefix}_fold_bins")
    st.session_state.setdefault(f"{prefix}_t0", "")
    cols[1].text_input(f"T0 ({time_label})", key=f"{prefix}_t0")
    mode = location.radio("Folded-fit frequencies", ["harmonics", "selected"], horizontal=True, key=f"{prefix}_fold_mode")
    if mode == "harmonics":
        st.session_state.setdefault(f"{prefix}_fold_harmonics", 1)
        location.number_input("Number of harmonics", min_value=1, max_value=8, key=f"{prefix}_fold_harmonics")
        st.session_state[f"{prefix}_selected_periods"] = []
        if result and result.get("folded_period"):
            location.caption(
                "Folding period: "
                + f"{float(result['folded_period']):.6g} {period_unit}; fitted periods: "
                + ", ".join(f"{float(period):.6g} {period_unit}" for period in result.get("fold_fit_periods", []))
            )
    else:
        options = period_options(result, "peaks") | period_options(result, "residual_peaks")
        selected = location.multiselect("Use detected periods", options=list(options.keys()), format_func=lambda p: options[p], key=f"{prefix}_detected_fold_periods")
        manual = location.text_input(f"Additional periods [{period_unit}]", key=f"{prefix}_manual_periods")
        periods = list(selected)
        if manual.strip():
            try:
                periods.extend(parse_periods(manual))
            except ValueError as exc:
                location.error(str(exc))
        st.session_state[f"{prefix}_selected_periods"] = unique_periods(periods)
        if st.session_state[f"{prefix}_selected_periods"]:
            location.caption(
                "Folding on first selected period; fitted periods: "
                + ", ".join(f"{period:.6g} {period_unit}" for period in st.session_state[f"{prefix}_selected_periods"])
            )
    fit_options = ["standard", "robust", "display-optimized"]
    current_fit_method = st.session_state.get(f"{prefix}_model_fit_method", "standard")
    if current_fit_method not in fit_options:
        current_fit_method = "standard"
    fit_method = location.selectbox(
        "Sinusoidal fitting",
        fit_options,
        index=fit_options.index(current_fit_method),
        key=f"{prefix}_model_fit_method",
    )
    fit_help = {
        "standard": "Weighted least-squares fit using the provided errors.",
        "robust": "Robust soft-L1 fit that downweights outliers and over-dominant points.",
        "display-optimized": "Folded-display fit with amplitude and offset matched to an adaptive outer data range; prewhitening subtraction remains standard.",
    }
    location.caption(fit_help[fit_method])
    def _on_click_9() -> None:
        request_app_rerun()
        current_result = st.session_state.get("app_result")
        if not current_result:
            notify("error", "Run an analysis first.")
        else:
            fields = fields_from_state(prefix, bootstrap_override=0)
            launch_computation(
                "Updating folded profile",
                lambda: update_folded_profile(current_result, fields),
                "app_result",
                fields,
                ("app_model_lab_result",),
            )
    location.button("Update folded profile", width="stretch", key=f"{prefix}_update_fold", on_click=_on_click_9)

@st.fragment
@sync_app
def prewhitening_controls(prefix: str, location=st) -> None:
    result = st.session_state.get("app_result")
    frequency_label = (result or {}).get("frequency_unit", axis_labels(st.session_state.get(f"{prefix}_time_unit", "days"))["frequency"])
    period_unit = (result or {}).get("period_unit", axis_labels(st.session_state.get(f"{prefix}_time_unit", "days"))["baseline"])
    location.caption(
        "Residual LS uses the global Frequency Search range: "
        f"{float(st.session_state.get(f'{prefix}_fmin', 0.01)):.6g} - "
        f"{float(st.session_state.get(f'{prefix}_fmax', 1.0)):.6g} {frequency_label}."
    )
    options = period_options(result, "residual_peaks") or period_options(result, "peaks")
    selected_period = None
    if options:
        option_labels = [options[period] for period in options]
        label_to_period = {options[period]: period for period in options}
        select_version = st.session_state.get(f"{prefix}_next_prewhitening_select_version", 0)
        selected_label = location.selectbox(
            "Next period to remove",
            options=option_labels,
            index=None,
            placeholder="Choose a detected period",
            key=f"{prefix}_next_prewhitening_label_{select_version}",
        )
        selected_period = label_to_period.get(selected_label)
        if selected_period is not None:
            location.caption(f"Selected for next step: {float(selected_period):.6g} {period_unit}")
    else:
        location.caption("Run an analysis to populate candidates.")
    st.session_state.setdefault(f"{prefix}_manual_prewhitening_period", "")
    manual_period_text = location.text_input(
        f"Manual period for next step [{period_unit}]",
        key=f"{prefix}_manual_prewhitening_period",
        placeholder="Optional; overrides dropdown",
    )
    if st.session_state.get("app_prewhitening_periods"):
        location.caption("Chain: " + ", ".join(f"{p:.4g} {period_unit}" for p in st.session_state["app_prewhitening_periods"]))
    cols = location.columns(3)
    def _on_click_10() -> None:
        request_app_rerun()
        period_to_add = selected_period
        if manual_period_text.strip():
            try:
                manual_periods = parse_periods(manual_period_text)
            except ValueError as exc:
                notify("error", str(exc))
                return
            if len(manual_periods) != 1:
                notify("error", "Enter one manual period for the next prewhitening step.")
                return
            period_to_add = manual_periods[0]
        if period_to_add is None:
            notify("error", "Choose a detected period or enter one manual period first.")
        else:
            previous_chain = list(st.session_state.get("app_prewhitening_periods", []))
            st.session_state["app_prewhitening_periods"] = unique_periods(
                previous_chain + [float(period_to_add)]
            )
            fields = fields_from_state(prefix, bootstrap_override=0)
            bump_key = f"{prefix}_next_prewhitening_select_version"
            launch_analysis(
                prefix,
                "Running prewhitening step",
                fields,
                {"mode": "refresh", "hide_model": True, "rollback_chain": previous_chain, "bump_key": bump_key},
            )
    cols[0].button("Next step", width="stretch", key=f"{prefix}_next_step", on_click=_on_click_10)
    def _on_click_11() -> None:
        request_app_rerun()
        st.session_state["app_show_model"] = True
    cols[1].button("Show model", width="stretch", key=f"{prefix}_show_model", on_click=_on_click_11)
    location.checkbox("Show errors", value=True, key=f"{prefix}_show_model_errors")
    def _on_click_12() -> None:
        request_app_rerun()
        st.session_state["app_prewhitening_periods"] = []
        st.session_state["app_show_model"] = False
        st.session_state[f"{prefix}_next_prewhitening_select_version"] = (
            st.session_state.get(f"{prefix}_next_prewhitening_select_version", 0) + 1
        )
        if "app_file_bytes" in st.session_state:
            launch_analysis(prefix, "Updating analysis", fields_from_state(prefix, bootstrap_override=0), {"mode": "refresh"})
    cols[2].button("Clear chain", width="stretch", key=f"{prefix}_clear_chain", on_click=_on_click_12)

@st.fragment
@sync_app
def advanced_controls(prefix: str, location=st) -> None:
    result = st.session_state.get("app_result")
    labels = axis_labels(st.session_state.get(f"{prefix}_time_unit", "days"))
    frequency_unit = (result or {}).get("frequency_unit", "Hz" if labels["baseline"] == "s" else "cycles/day")
    time_unit = (result or {}).get("baseline_unit", labels["baseline"])
    method_label = location.radio("Method", ["v1 Sliding LS", "v2 WWZ"], horizontal=True, key=f"{prefix}_advanced_method_label")
    st.session_state[f"{prefix}_advanced_method"] = "v2" if method_label == "v2 WWZ" else "v1"
    cols = location.columns(2)
    advanced_fmin_value = max(
        float(st.session_state.get(f"{prefix}_advanced_fmin", st.session_state.get(f"{prefix}_fmin", 0.01))),
        1e-12,
    )
    advanced_fmax_value = max(
        float(st.session_state.get(f"{prefix}_advanced_fmax", st.session_state.get(f"{prefix}_fmax", 1.0))),
        1e-12,
    )
    st.session_state.setdefault(f"{prefix}_advanced_fmin", advanced_fmin_value)
    st.session_state.setdefault(f"{prefix}_advanced_fmax", advanced_fmax_value)
    cols[0].number_input(
        f"Min. frequency [{frequency_unit}]",
        min_value=1e-12,
        step=0.001,
        format="%.6f",
        key=f"{prefix}_advanced_fmin",
    )
    cols[1].number_input(
        f"Max. frequency [{frequency_unit}]",
        min_value=1e-12,
        step=0.01,
        format="%.6f",
        key=f"{prefix}_advanced_fmax",
    )
    cols = location.columns(3)
    st.session_state.setdefault(f"{prefix}_advanced_bins", 200)
    cols[0].number_input("Period bins", min_value=20, max_value=1000, step=20, key=f"{prefix}_advanced_bins")
    st.session_state.setdefault(f"{prefix}_advanced_width", 100.0)
    cols[1].number_input(f"Window width [{time_unit}]", min_value=0.0, step=10.0, key=f"{prefix}_advanced_width")
    st.session_state.setdefault(f"{prefix}_advanced_step", 25.0)
    cols[2].number_input(f"Window step [{time_unit}]", min_value=0.0, step=5.0, key=f"{prefix}_advanced_step")
    st.session_state.setdefault(f"{prefix}_advanced_min_points", 30)
    location.number_input("Min. points per window", min_value=3, step=5, key=f"{prefix}_advanced_min_points")
    if st.session_state[f"{prefix}_advanced_method"] == "v1":
        location.selectbox("Color metric", ["power", "amplitude"], key=f"{prefix}_advanced_metric")
        st.session_state.setdefault(f"{prefix}_advanced_constrain_track", False)
        constrain_track = location.checkbox(
            "Keep best-period track near a detected period",
            key=f"{prefix}_advanced_constrain_track",
        )
        if constrain_track:
            options = period_options(result, "peaks") | period_options(result, "residual_peaks")
            if options:
                selected_track_period = location.selectbox(
                    "Track reference period",
                    options=list(options.keys()),
                    format_func=lambda period: options[period],
                    key=f"{prefix}_advanced_track_period",
                )
                period_unit = (result or {}).get("period_unit", labels["baseline"])
                st.session_state.setdefault(f"{prefix}_advanced_track_width_percent", 10.0)
                location.number_input(
                    "Track half-width [%]",
                    min_value=0.1,
                    max_value=100.0,
                    step=1.0,
                    format="%.1f",
                    key=f"{prefix}_advanced_track_width_percent",
                )
                half_width = float(st.session_state.get(f"{prefix}_advanced_track_width_percent", 10.0)) / 100.0
                location.caption(
                    f"Track will search around {float(selected_track_period):.6g} {period_unit} "
                    f"within +/- {100.0 * half_width:.1f}%."
                )
            else:
                st.session_state.pop(f"{prefix}_advanced_track_period", None)
                location.caption("Run an analysis with detected periods before constraining the track.")
    else:
        st.session_state[f"{prefix}_advanced_metric"] = "WWZ"
        st.session_state.setdefault(f"{prefix}_advanced_wwz_decay", 0.0125)
        location.number_input("WWZ decay", min_value=0.0001, step=0.0025, format="%.5f", key=f"{prefix}_advanced_wwz_decay")
    show_track = location.checkbox("Show best period track", value=True, key=f"{prefix}_advanced_track")
    def _on_click_13() -> None:
        request_app_rerun()
        if not result:
            notify("error", "Run an analysis first.")
        else:
            fields = fields_from_state(prefix, bootstrap_override=0)
            advanced_fmin = float(fields.get("advanced_fmin", fields.get("fmin", "0.01")))
            advanced_fmax = float(fields.get("advanced_fmax", fields.get("fmax", "1.0")))
            if advanced_fmin <= 0 or advanced_fmax <= advanced_fmin:
                notify("error", "Advanced frequency range must satisfy 0 < min frequency < max frequency.")
                return
            period_label = result.get("period_label", labels["period"])

            def build_tomogram() -> dict:
                advanced = advanced_time_frequency_map(result, fields)
                advanced["show_best_track"] = show_track
                advanced["period_label"] = period_label
                return advanced

            launch_computation("Building tomogram", build_tomogram, "app_advanced_result")
    location.button("Build tomogram", width="stretch", key=f"{prefix}_run_advanced", on_click=_on_click_13)

@st.fragment
@sync_app
def model_lab_controls(prefix: str, location=st) -> None:
    result = st.session_state.get("app_result")
    family = location.selectbox(
        "Model family",
        [
            "Fourier multi-harmonic",
            "Binary interpretation assistant",
            "Eclipsing / eccentric binaries",
            "Bondi-Hoyle accretion",
            "X-ray pulsation timing",
        ],
        key=f"{prefix}_model_lab_family",
    )
    if not result:
        location.caption("Run an analysis first, then fit models here.")
        return
    period_unit = result.get("period_unit", axis_labels(st.session_state.get(f"{prefix}_time_unit", "days"))["baseline"])
    default_period = result.get("folded_period") or result.get("primary_period") or ""
    if family == "Binary interpretation assistant":
        location.caption("Compact folded-profile diagnostics for eclipsing-binary morphology, half-period ambiguity, and minimum spacing.")
        def _on_click_14() -> None:
            request_app_rerun()
            launch_computation("Running binary assistant", lambda: binary_interpretation_assistant(result), "app_model_lab_result")
        location.button("Run binary assistant", width="stretch", key=f"{prefix}_run_binary_assistant", on_click=_on_click_14)
        return

    if family == "X-ray pulsation timing":
        if f"{prefix}_model_lab_pulse_period" not in st.session_state and default_period != "":
            st.session_state[f"{prefix}_model_lab_pulse_period"] = f"{float(default_period):.12g}"
        cols = location.columns(2)
        cols[0].text_input(
            f"Pulse period [{period_unit}]",
            key=f"{prefix}_model_lab_pulse_period",
            placeholder="Default: folded/primary",
        )
        st.session_state.setdefault(f"{prefix}_model_lab_pulse_t0", "")
        cols[1].text_input(
            f"T0 [{result.get('baseline_unit', period_unit)}]",
            key=f"{prefix}_model_lab_pulse_t0",
            placeholder=f"{float(result.get('t0', 0.0)):.6g}",
        )
        cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_pulse_bins", 24)
        cols[0].number_input("Profile bins", min_value=4, max_value=120, key=f"{prefix}_model_lab_pulse_bins")
        st.session_state.setdefault(f"{prefix}_model_lab_pulse_harmonics", 3)
        cols[1].number_input("Profile harmonics", min_value=1, max_value=20, key=f"{prefix}_model_lab_pulse_harmonics")
        cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_pulse_search_width", 2.0)
        cols[0].number_input("Epoch search half-width [%]", min_value=0.0, max_value=50.0, step=0.25, format="%.2f", key=f"{prefix}_model_lab_pulse_search_width")
        st.session_state.setdefault(f"{prefix}_model_lab_pulse_trials", 300)
        cols[1].number_input("Trial periods", min_value=30, max_value=5000, step=10, key=f"{prefix}_model_lab_pulse_trials")
        st.session_state.setdefault(f"{prefix}_model_lab_pulse_epoch_bins", 16)
        location.number_input("Epoch-folding bins", min_value=4, max_value=80, key=f"{prefix}_model_lab_pulse_epoch_bins")
        cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_pulse_segments", 8)
        cols[0].number_input("Pulse-arrival segments", min_value=2, max_value=80, key=f"{prefix}_model_lab_pulse_segments")
        st.session_state.setdefault(f"{prefix}_model_lab_pulse_min_points", 20)
        cols[1].number_input("Min points per segment", min_value=4, max_value=500, key=f"{prefix}_model_lab_pulse_min_points")
        cols = location.columns(2)
        cols[0].selectbox(
            "TOA template",
            ["global_fourier", "leave_one_out", "highest_snr_segment"],
            format_func=lambda value: {"global_fourier": "Global Fourier", "leave_one_out": "Leave-one-segment-out", "highest_snr_segment": "Highest-S/N segment"}[value],
            key=f"{prefix}_model_lab_pulse_template_mode",
        )
        st.session_state.setdefault(f"{prefix}_model_lab_pulse_mc_iterations", 100)
        cols[1].number_input("Monte Carlo iterations", min_value=0, max_value=500, step=25, key=f"{prefix}_model_lab_pulse_mc_iterations")
        cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_pulse_background", "0")
        cols[0].text_input(
            "Background level",
            key=f"{prefix}_model_lab_pulse_background",
            help="Subtracted from the fitted mean when calculating pulsed fractions.",
        )
        st.session_state.setdefault(f"{prefix}_model_lab_pulse_fit_frequency_derivative", True)
        cols[1].checkbox("Test frequency derivative F1", key=f"{prefix}_model_lab_pulse_fit_frequency_derivative")
        location.caption("Candidate TOAs assume the integer cycle count nearest each segment centre; inspect the phase-connection diagnostic before physical interpretation.")
        orbital_model = location.selectbox(
            "O-C orbital model",
            ["none", "circular", "keplerian"],
            format_func=lambda value: {"none": "None", "circular": "Circular Roemer delay", "keplerian": "Keplerian Roemer delay"}[value],
            key=f"{prefix}_model_lab_pulse_orbital_model",
        )
        st.session_state.setdefault(f"{prefix}_model_lab_pulse_orbital_period", "")
        location.text_input(
            f"Trial orbital period [{period_unit}]",
            key=f"{prefix}_model_lab_pulse_orbital_period",
            placeholder="required when an orbital model is selected",
        )
        if orbital_model != "none":
            cols = location.columns(2)
            st.session_state.setdefault(f"{prefix}_model_lab_pulse_orbital_fit_period", False)
            cols[0].checkbox("Fit orbital period locally", key=f"{prefix}_model_lab_pulse_orbital_fit_period")
            st.session_state.setdefault(f"{prefix}_model_lab_pulse_orbital_period_width", 20.0)
            cols[1].number_input("Orbital search half-width [%]", min_value=0.1, max_value=90.0, step=1.0, key=f"{prefix}_model_lab_pulse_orbital_period_width")
        if orbital_model == "keplerian":
            cols = location.columns(2)
            st.session_state.setdefault(f"{prefix}_model_lab_pulse_orbital_eccentricity", 0.1)
            cols[0].number_input("Initial eccentricity", min_value=0.0, max_value=0.9, step=0.05, key=f"{prefix}_model_lab_pulse_orbital_eccentricity")
            st.session_state.setdefault(f"{prefix}_model_lab_pulse_orbital_omega", 0.0)
            cols[1].number_input("Initial omega [deg]", min_value=-360.0, max_value=360.0, step=5.0, key=f"{prefix}_model_lab_pulse_orbital_omega")
        fit_options = ["standard", "robust", "display-optimized"]
        global_fit = st.session_state.get(f"{prefix}_model_fit_method", "standard")
        if global_fit not in fit_options:
            global_fit = "standard"
        current_fit = st.session_state.get(f"{prefix}_model_lab_pulse_fit_method", global_fit)
        if current_fit not in fit_options:
            current_fit = global_fit
        location.selectbox(
            "Pulse-shape fit method",
            fit_options,
            index=fit_options.index(current_fit),
            key=f"{prefix}_model_lab_pulse_fit_method",
        )
        st.session_state.setdefault(f"{prefix}_model_lab_show_time_model", True)
        location.checkbox(
            "Show full data set with model",
            key=f"{prefix}_model_lab_show_time_model",
        )
        def _on_click_15() -> None:
            request_app_rerun()
            fields = fields_from_state(prefix, bootstrap_override=0)
            fields.update({
                "model_lab_pulse_period": str(st.session_state.get(f"{prefix}_model_lab_pulse_period", "")).strip(),
                "model_lab_pulse_t0": str(st.session_state.get(f"{prefix}_model_lab_pulse_t0", "")).strip(),
                "model_lab_pulse_bins": str(st.session_state.get(f"{prefix}_model_lab_pulse_bins", 24)),
                "model_lab_pulse_harmonics": str(st.session_state.get(f"{prefix}_model_lab_pulse_harmonics", 3)),
                "model_lab_pulse_search_width": str(st.session_state.get(f"{prefix}_model_lab_pulse_search_width", 2.0)),
                "model_lab_pulse_trials": str(st.session_state.get(f"{prefix}_model_lab_pulse_trials", 300)),
                "model_lab_pulse_epoch_bins": str(st.session_state.get(f"{prefix}_model_lab_pulse_epoch_bins", 16)),
                "model_lab_pulse_segments": str(st.session_state.get(f"{prefix}_model_lab_pulse_segments", 8)),
                "model_lab_pulse_min_points": str(st.session_state.get(f"{prefix}_model_lab_pulse_min_points", 20)),
                "model_lab_pulse_template_mode": st.session_state.get(f"{prefix}_model_lab_pulse_template_mode", "global_fourier"),
                "model_lab_pulse_mc_iterations": str(st.session_state.get(f"{prefix}_model_lab_pulse_mc_iterations", 100)),
                "model_lab_pulse_background": str(st.session_state.get(f"{prefix}_model_lab_pulse_background", "0")).strip(),
                "model_lab_pulse_fit_frequency_derivative": str(st.session_state.get(f"{prefix}_model_lab_pulse_fit_frequency_derivative", True)),
                "model_lab_pulse_orbital_model": st.session_state.get(f"{prefix}_model_lab_pulse_orbital_model", "none"),
                "model_lab_pulse_orbital_period": str(st.session_state.get(f"{prefix}_model_lab_pulse_orbital_period", "")).strip(),
                "model_lab_pulse_orbital_fit_period": str(st.session_state.get(f"{prefix}_model_lab_pulse_orbital_fit_period", False)),
                "model_lab_pulse_orbital_period_width": str(st.session_state.get(f"{prefix}_model_lab_pulse_orbital_period_width", 20.0)),
                "model_lab_pulse_orbital_eccentricity": str(st.session_state.get(f"{prefix}_model_lab_pulse_orbital_eccentricity", 0.1)),
                "model_lab_pulse_orbital_omega": str(st.session_state.get(f"{prefix}_model_lab_pulse_orbital_omega", 0.0)),
                "model_lab_pulse_fit_method": st.session_state.get(f"{prefix}_model_lab_pulse_fit_method", global_fit),
            })
            launch_computation("Running pulse period analysis", lambda: pulse_period_model_lab(result, fields), "app_model_lab_result")
        location.button("Run pulse analysis", width="stretch", key=f"{prefix}_fit_pulse_model", on_click=_on_click_15)
        return

    if family == "Fourier multi-harmonic":
        if f"{prefix}_model_lab_period" not in st.session_state and default_period != "":
            st.session_state[f"{prefix}_model_lab_period"] = f"{float(default_period):.12g}"
        cols = location.columns(2)
        cols[0].text_input(
            f"Model period [{period_unit}]",
            key=f"{prefix}_model_lab_period",
            placeholder="Default: folded/primary",
        )
        st.session_state.setdefault(f"{prefix}_model_lab_t0", "")
        cols[1].text_input(
            f"T0 [{result.get('baseline_unit', period_unit)}]",
            key=f"{prefix}_model_lab_t0",
            placeholder=f"{float(result.get('t0', 0.0)):.6g}",
        )
        st.session_state.setdefault(f"{prefix}_model_lab_bins", 20)
        location.number_input("Display phase bins", min_value=4, max_value=120, key=f"{prefix}_model_lab_bins")
        selection = location.radio("Harmonic selection", ["manual", "AIC", "BIC"], horizontal=True, key=f"{prefix}_model_lab_selection")
        harmonic_cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_harmonics", 3)
        harmonic_cols[0].number_input("Manual harmonics", min_value=1, max_value=20, key=f"{prefix}_model_lab_harmonics")
        st.session_state.setdefault(f"{prefix}_model_lab_max_harmonics", 8)
        harmonic_cols[1].number_input("Max harmonics for AIC/BIC", min_value=1, max_value=20, key=f"{prefix}_model_lab_max_harmonics")
        fit_options = ["standard", "robust", "display-optimized"]
        global_fit = st.session_state.get(f"{prefix}_model_fit_method", "standard")
        if global_fit not in fit_options:
            global_fit = "standard"
        current_fit = st.session_state.get(f"{prefix}_model_lab_fit_method", global_fit)
        if current_fit not in fit_options:
            current_fit = global_fit
        location.selectbox(
            "Fourier fit method",
            fit_options,
            index=fit_options.index(current_fit),
            key=f"{prefix}_model_lab_fit_method",
        )
        st.session_state.setdefault(f"{prefix}_model_lab_show_time_model", True)
        location.checkbox(
            "Show full data set with model",
            key=f"{prefix}_model_lab_show_time_model",
        )
        def _on_click_16() -> None:
            request_app_rerun()
            fields = fields_from_state(prefix, bootstrap_override=0)
            fields.update({
                "model_lab_period": str(st.session_state.get(f"{prefix}_model_lab_period", "")).strip(),
                "model_lab_t0": str(st.session_state.get(f"{prefix}_model_lab_t0", "")).strip(),
                "model_lab_bins": str(st.session_state.get(f"{prefix}_model_lab_bins", 20)),
                "model_lab_fourier_selection": selection.lower(),
                "model_lab_fourier_harmonics": str(st.session_state.get(f"{prefix}_model_lab_harmonics", 3)),
                "model_lab_fourier_max_harmonics": str(st.session_state.get(f"{prefix}_model_lab_max_harmonics", 8)),
                "model_lab_fit_method": st.session_state.get(f"{prefix}_model_lab_fit_method", global_fit),
            })
            launch_computation("Fitting Fourier model", lambda: fourier_model_lab(result, fields), "app_model_lab_result")
        location.button("Fit Fourier model", width="stretch", key=f"{prefix}_fit_fourier_model", on_click=_on_click_16)
        return

    if family == "Bondi-Hoyle accretion":
        if f"{prefix}_model_lab_bh_period" not in st.session_state and default_period != "":
            st.session_state[f"{prefix}_model_lab_bh_period"] = f"{float(default_period):.12g}"
        cols = location.columns(2)
        cols[0].text_input(
            f"Orbital period [{period_unit}]",
            key=f"{prefix}_model_lab_bh_period",
            placeholder="Default: folded/primary",
        )
        st.session_state.setdefault(f"{prefix}_model_lab_bh_t0", "")
        cols[1].text_input(
            f"T0 / periastron epoch [{result.get('baseline_unit', period_unit)}]",
            key=f"{prefix}_model_lab_bh_t0",
            placeholder=f"{float(result.get('t0', 0.0)):.6g}",
        )
        st.session_state.setdefault(f"{prefix}_model_lab_bh_bins", 24)
        location.number_input("Display phase bins", min_value=4, max_value=120, key=f"{prefix}_model_lab_bh_bins")
        cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_bh_eccentricity", 0.3)
        cols[0].number_input("Initial/fixed eccentricity", min_value=0.0, max_value=0.9, step=0.05, format="%.3f", key=f"{prefix}_model_lab_bh_eccentricity")
        wind_label_key = f"{prefix}_model_lab_bh_wind_input_label"
        if st.session_state.get(wind_label_key) == "v_wind / v_orb":
            st.session_state[wind_label_key] = "w_inf = v_inf / v_o"
        wind_mode = location.radio("Wind speed input", ["v_inf [km/s]", "w_inf = v_inf / v_o"], horizontal=True, key=wind_label_key)
        st.session_state[f"{prefix}_model_lab_bh_wind_input_mode"] = "ratio" if wind_mode == "w_inf = v_inf / v_o" else "v_inf"
        if st.session_state[f"{prefix}_model_lab_bh_wind_input_mode"] == "ratio":
            st.session_state.setdefault(f"{prefix}_model_lab_bh_wind_speed_ratio", 3.0)
            cols[1].number_input("Terminal wind ratio w_inf", min_value=0.05, max_value=20.0, step=0.1, format="%.3f", key=f"{prefix}_model_lab_bh_wind_speed_ratio")
            st.session_state.setdefault(f"{prefix}_model_lab_bh_donor_radius_over_a", 0.15)
            location.number_input("Donor radius / a", min_value=0.001, max_value=0.95, step=0.01, format="%.3f", key=f"{prefix}_model_lab_bh_donor_radius_over_a")
            ratio_cols = location.columns(3)
            st.session_state.setdefault(f"{prefix}_model_lab_bh_donor_mass", 18.0)
            ratio_cols[0].number_input("Donor mass [Msun]", min_value=0.1, max_value=150.0, step=0.5, format="%.2f", key=f"{prefix}_model_lab_bh_donor_mass")
            st.session_state.setdefault(f"{prefix}_model_lab_bh_compact_mass", 1.4)
            ratio_cols[1].number_input("Compact mass [Msun]", min_value=0.1, max_value=50.0, step=0.1, format="%.2f", key=f"{prefix}_model_lab_bh_compact_mass")
            st.session_state.setdefault(f"{prefix}_model_lab_bh_sound_speed_ratio", 0.05)
            ratio_cols[2].number_input("Sound speed c_s / v_o", min_value=0.0, max_value=10.0, step=0.01, format="%.3f", key=f"{prefix}_model_lab_bh_sound_speed_ratio")
        else:
            st.session_state.setdefault(f"{prefix}_model_lab_bh_vinf", 1000.0)
            cols[1].number_input("v_inf [km/s]", min_value=1.0, max_value=5000.0, step=50.0, format="%.1f", key=f"{prefix}_model_lab_bh_vinf")
            donor_options = ["Manual"] + list(BHL_DONOR_PRESETS.keys())
            preset_cols = location.columns(2)
            preset_cols[0].selectbox(
                "Donor spectral type",
                donor_options,
                index=donor_options.index(st.session_state.get(f"{prefix}_model_lab_bh_donor_spectral_type", "Manual"))
                if st.session_state.get(f"{prefix}_model_lab_bh_donor_spectral_type", "Manual") in donor_options
                else 0,
                key=f"{prefix}_model_lab_bh_donor_spectral_type",
            )
            preset_cols[1].selectbox(
                "Luminosity class",
                ["V", "III", "I"],
                index=["V", "III", "I"].index(st.session_state.get(f"{prefix}_model_lab_bh_donor_luminosity_class", "V"))
                if st.session_state.get(f"{prefix}_model_lab_bh_donor_luminosity_class", "V") in ["V", "III", "I"]
                else 0,
                key=f"{prefix}_model_lab_bh_donor_luminosity_class",
            )
            preset = bhl_donor_preset_values(
                st.session_state.get(f"{prefix}_model_lab_bh_donor_spectral_type", "Manual"),
                st.session_state.get(f"{prefix}_model_lab_bh_donor_luminosity_class", "V"),
            )
            if preset is not None:
                st.session_state[f"{prefix}_model_lab_bh_donor_mass"] = float(preset["mass_msun"])
                st.session_state[f"{prefix}_model_lab_bh_donor_radius"] = float(preset["radius_rsun"])
                location.caption(
                    "Typical donor values loaded: "
                    f"M={float(preset['mass_msun']):.4g} Msun, R={float(preset['radius_rsun']):.4g} Rsun. "
                    "Switch spectral type to Manual to edit them freely."
                )
            physical_cols = location.columns(3)
            preset_active = preset is not None
            st.session_state.setdefault(f"{prefix}_model_lab_bh_donor_mass", 18.0)
            physical_cols[0].number_input("Donor mass [Msun]", min_value=0.1, max_value=150.0, step=0.5, format="%.2f", key=f"{prefix}_model_lab_bh_donor_mass", disabled=preset_active)
            st.session_state.setdefault(f"{prefix}_model_lab_bh_compact_mass", 1.4)
            physical_cols[1].number_input("Compact mass [Msun]", min_value=0.1, max_value=50.0, step=0.1, format="%.2f", key=f"{prefix}_model_lab_bh_compact_mass")
            st.session_state.setdefault(f"{prefix}_model_lab_bh_donor_radius", 8.0)
            physical_cols[2].number_input("Donor radius [Rsun]", min_value=0.1, max_value=2000.0, step=0.5, format="%.2f", key=f"{prefix}_model_lab_bh_donor_radius", disabled=preset_active)
            st.session_state.setdefault(f"{prefix}_model_lab_bh_sound_speed_km_s", 10.0)
            location.number_input("Sound speed c_s [km/s]", min_value=0.0, max_value=2000.0, step=5.0, format="%.2f", key=f"{prefix}_model_lab_bh_sound_speed_km_s")
        model_cols = location.columns(3)
        st.session_state.setdefault(f"{prefix}_model_lab_bh_wind_beta", 0.8)
        model_cols[0].number_input("Wind beta", min_value=0.0, max_value=5.0, step=0.1, format="%.2f", key=f"{prefix}_model_lab_bh_wind_beta")
        formulation_label = model_cols[1].selectbox(
            "Accretion formulation",
            ["Classical pressure-aware BHL", "Revised binary BHL"],
            key=f"{prefix}_model_lab_bh_formulation_label",
        )
        st.session_state[f"{prefix}_model_lab_bh_formulation"] = "revised" if formulation_label.startswith("Revised") else "classical"
        normalization_options = (
            ["Normalized teaching curve"]
            if st.session_state[f"{prefix}_model_lab_bh_wind_input_mode"] == "ratio"
            else ["Normalized teaching curve", "Physical Mdot and luminosity"]
        )
        normalization_label = model_cols[2].selectbox(
            "Calculation mode",
            normalization_options,
            key=f"{prefix}_model_lab_bh_normalization_label",
        )
        st.session_state[f"{prefix}_model_lab_bh_normalization_mode"] = "physical" if normalization_label.startswith("Physical") else "normalized"
        if st.session_state[f"{prefix}_model_lab_bh_wind_input_mode"] == "ratio":
            st.session_state[f"{prefix}_model_lab_bh_normalization_mode"] = "normalized"
        if st.session_state[f"{prefix}_model_lab_bh_normalization_mode"] == "physical":
            with location.expander("Physical accretion and luminosity", expanded=True):
                physical_output_cols = st.columns(3)
                st.session_state.setdefault(f"{prefix}_model_lab_bh_mass_loss_msun_yr", 1e-6)
                physical_output_cols[0].number_input("Donor mass-loss [Msun/yr]", min_value=0.0, format="%.3e", key=f"{prefix}_model_lab_bh_mass_loss_msun_yr")
                st.session_state.setdefault(f"{prefix}_model_lab_bh_compact_radius_km", 10.0)
                physical_output_cols[1].number_input("Compact radius [km]", min_value=0.001, format="%.3f", key=f"{prefix}_model_lab_bh_compact_radius_km")
                st.session_state.setdefault(f"{prefix}_model_lab_bh_radiative_efficiency", 0.1)
                physical_output_cols[2].number_input("Radiative efficiency", min_value=0.0, max_value=1.0, step=0.01, format="%.3f", key=f"{prefix}_model_lab_bh_radiative_efficiency")
                luminosity_label = st.radio("Luminosity prescription", ["G M Mdot / R", "eta_rad Mdot c^2"], horizontal=True, key=f"{prefix}_model_lab_bh_luminosity_label")
                st.session_state[f"{prefix}_model_lab_bh_luminosity_mode"] = "efficiency" if luminosity_label.startswith("eta") else "radius"
                st.session_state.setdefault(f"{prefix}_model_lab_bh_eddington_cap", False)
                st.checkbox("Apply an explicit Eddington cap", key=f"{prefix}_model_lab_bh_eddington_cap")
        with location.expander("Observable transfer and inference", expanded=False):
            transfer_cols = st.columns(3)
            response_label = transfer_cols[0].selectbox("Response model", ["None", "Phase delay", "Causal exponential"], key=f"{prefix}_model_lab_bh_response_label")
            response_map = {"None": "none", "Phase delay": "delay", "Causal exponential": "exponential"}
            st.session_state[f"{prefix}_model_lab_bh_response_mode"] = response_map[response_label]
            st.session_state.setdefault(f"{prefix}_model_lab_bh_response_timescale", 0.05)
            transfer_cols[1].number_input("Response timescale [phase]", min_value=0.0, max_value=1.0, step=0.01, format="%.3f", key=f"{prefix}_model_lab_bh_response_timescale", disabled=response_label != "Causal exponential")
            st.session_state.setdefault(f"{prefix}_model_lab_bh_attenuation_tau", 0.0)
            transfer_cols[2].number_input("Effective attenuation tau", min_value=0.0, max_value=20.0, step=0.05, format="%.3f", key=f"{prefix}_model_lab_bh_attenuation_tau")
            st.caption("Attenuation is a phenomenological wind-column proxy, not full energy-dependent radiative transfer.")
            st.session_state.setdefault(f"{prefix}_model_lab_bh_bootstrap", 0)
            st.number_input("Residual bootstrap iterations", min_value=0, max_value=500, step=25, key=f"{prefix}_model_lab_bh_bootstrap")
        cols = location.columns(3)
        st.session_state.setdefault(f"{prefix}_model_lab_bh_fit_eccentricity", True)
        cols[0].checkbox("Fit eccentricity", key=f"{prefix}_model_lab_bh_fit_eccentricity")
        st.session_state.setdefault(f"{prefix}_model_lab_bh_fit_wind_speed", True)
        cols[1].checkbox("Fit wind speed", disabled=st.session_state[f"{prefix}_model_lab_bh_wind_input_mode"] == "v_inf", key=f"{prefix}_model_lab_bh_fit_wind_speed")
        st.session_state.setdefault(f"{prefix}_model_lab_bh_phase_lag", False)
        cols[2].checkbox("Fit response delay", key=f"{prefix}_model_lab_bh_phase_lag", disabled=st.session_state.get(f"{prefix}_model_lab_bh_response_mode", "none") == "none")
        st.session_state.setdefault(f"{prefix}_model_lab_show_time_model", True)
        location.checkbox(
            "Show full data set with model",
            key=f"{prefix}_model_lab_show_time_model",
        )
        def _on_click_17() -> None:
            request_app_rerun()
            fields = fields_from_state(prefix, bootstrap_override=0)
            fields.update({
                "model_lab_bh_period": str(st.session_state.get(f"{prefix}_model_lab_bh_period", "")).strip(),
                "model_lab_bh_t0": str(st.session_state.get(f"{prefix}_model_lab_bh_t0", "")).strip(),
                "model_lab_bh_bins": str(st.session_state.get(f"{prefix}_model_lab_bh_bins", 24)),
                "model_lab_bh_eccentricity": str(st.session_state.get(f"{prefix}_model_lab_bh_eccentricity", 0.3)),
                "model_lab_bh_wind_input_mode": st.session_state.get(f"{prefix}_model_lab_bh_wind_input_mode", "v_inf"),
                "model_lab_bh_wind_speed_ratio": str(st.session_state.get(f"{prefix}_model_lab_bh_wind_speed_ratio", 3.0)),
                "model_lab_bh_donor_radius_over_a": str(st.session_state.get(f"{prefix}_model_lab_bh_donor_radius_over_a", 0.15)),
                "model_lab_bh_vinf": str(st.session_state.get(f"{prefix}_model_lab_bh_vinf", 1000.0)),
                "model_lab_bh_donor_spectral_type": st.session_state.get(f"{prefix}_model_lab_bh_donor_spectral_type", "Manual"),
                "model_lab_bh_donor_luminosity_class": st.session_state.get(f"{prefix}_model_lab_bh_donor_luminosity_class", "V"),
                "model_lab_bh_donor_mass": str(st.session_state.get(f"{prefix}_model_lab_bh_donor_mass", 18.0)),
                "model_lab_bh_compact_mass": str(st.session_state.get(f"{prefix}_model_lab_bh_compact_mass", 1.4)),
                "model_lab_bh_donor_radius": str(st.session_state.get(f"{prefix}_model_lab_bh_donor_radius", 8.0)),
                "model_lab_bh_wind_beta": str(st.session_state.get(f"{prefix}_model_lab_bh_wind_beta", 0.8)),
                "model_lab_bh_sound_speed_ratio": str(st.session_state.get(f"{prefix}_model_lab_bh_sound_speed_ratio", 0.05)),
                "model_lab_bh_sound_speed_km_s": str(st.session_state.get(f"{prefix}_model_lab_bh_sound_speed_km_s", 10.0)),
                "model_lab_bh_formulation": st.session_state.get(f"{prefix}_model_lab_bh_formulation", "classical"),
                "model_lab_bh_normalization_mode": st.session_state.get(f"{prefix}_model_lab_bh_normalization_mode", "normalized"),
                "model_lab_bh_response_mode": st.session_state.get(f"{prefix}_model_lab_bh_response_mode", "none"),
                "model_lab_bh_response_timescale": str(st.session_state.get(f"{prefix}_model_lab_bh_response_timescale", 0.05)),
                "model_lab_bh_attenuation_tau": str(st.session_state.get(f"{prefix}_model_lab_bh_attenuation_tau", 0.0)),
                "model_lab_bh_bootstrap": str(st.session_state.get(f"{prefix}_model_lab_bh_bootstrap", 0)),
                "model_lab_bh_mass_loss_msun_yr": str(st.session_state.get(f"{prefix}_model_lab_bh_mass_loss_msun_yr", 1e-6)),
                "model_lab_bh_compact_radius_km": str(st.session_state.get(f"{prefix}_model_lab_bh_compact_radius_km", 10.0)),
                "model_lab_bh_radiative_efficiency": str(st.session_state.get(f"{prefix}_model_lab_bh_radiative_efficiency", 0.1)),
                "model_lab_bh_luminosity_mode": st.session_state.get(f"{prefix}_model_lab_bh_luminosity_mode", "radius"),
                "model_lab_bh_eddington_cap": "true" if st.session_state.get(f"{prefix}_model_lab_bh_eddington_cap", False) else "false",
                "model_lab_bh_fit_eccentricity": "true" if st.session_state.get(f"{prefix}_model_lab_bh_fit_eccentricity", True) else "false",
                "model_lab_bh_fit_wind_speed": "true" if st.session_state.get(f"{prefix}_model_lab_bh_fit_wind_speed", True) else "false",
                "model_lab_bh_phase_lag": "true" if st.session_state.get(f"{prefix}_model_lab_bh_phase_lag", True) else "false",
            })
            launch_computation("Fitting Bondi-Hoyle model", lambda: bondi_hoyle_model_lab(result, fields), "app_model_lab_result")
        location.button("Fit Bondi-Hoyle model", width="stretch", key=f"{prefix}_fit_bh_model", on_click=_on_click_17)
        return

    if f"{prefix}_model_lab_binary_period" not in st.session_state and default_period != "":
        st.session_state[f"{prefix}_model_lab_binary_period"] = f"{float(default_period):.12g}"
    cols = location.columns(2)
    cols[0].text_input(
        f"Binary period [{period_unit}]",
        key=f"{prefix}_model_lab_binary_period",
        placeholder="Default: folded/primary",
    )
    st.session_state.setdefault(f"{prefix}_model_lab_binary_t0", "")
    cols[1].text_input(
        f"T0 / periastron epoch [{result.get('baseline_unit', period_unit)}]",
        key=f"{prefix}_model_lab_binary_t0",
        placeholder=f"{float(result.get('t0', 0.0)):.6g}",
    )
    st.session_state.setdefault(f"{prefix}_model_lab_binary_bins", 24)
    location.number_input("Display phase bins", min_value=4, max_value=120, key=f"{prefix}_model_lab_binary_bins")
    binary_kind = location.radio(
        "Binary model",
        ["eccentric harmonic", "empirical eclipses", "physical eclipse toy"],
        horizontal=True,
        key=f"{prefix}_model_lab_binary_kind_label",
    )
    if binary_kind == "physical eclipse toy":
        st.session_state[f"{prefix}_model_lab_binary_kind"] = "physical_eclipse_toy"
    elif binary_kind == "empirical eclipses":
        st.session_state[f"{prefix}_model_lab_binary_kind"] = "empirical_eclipses"
    else:
        st.session_state[f"{prefix}_model_lab_binary_kind"] = "eccentric_harmonic"
    if st.session_state[f"{prefix}_model_lab_binary_kind"] == "eccentric_harmonic":
        cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_harmonics", 2)
        cols[0].number_input("True-anomaly harmonics", min_value=1, max_value=8, key=f"{prefix}_model_lab_binary_harmonics")
        st.session_state.setdefault(f"{prefix}_model_lab_binary_eccentricity", 0.2)
        cols[1].number_input("Initial/fixed eccentricity", min_value=0.0, max_value=0.9, step=0.05, format="%.3f", key=f"{prefix}_model_lab_binary_eccentricity")
        st.session_state.setdefault(f"{prefix}_model_lab_binary_fit_eccentricity", True)
        location.checkbox("Fit eccentricity", key=f"{prefix}_model_lab_binary_fit_eccentricity")
    elif st.session_state[f"{prefix}_model_lab_binary_kind"] == "empirical_eclipses":
        st.session_state.setdefault(f"{prefix}_model_lab_binary_secondary", True)
        location.checkbox("Include secondary eclipse", key=f"{prefix}_model_lab_binary_secondary")
        cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_primary_phase", "")
        cols[0].text_input("Primary phase guess", key=f"{prefix}_model_lab_binary_primary_phase", placeholder="auto")
        st.session_state.setdefault(f"{prefix}_model_lab_binary_secondary_phase", "")
        cols[1].text_input("Secondary phase guess", key=f"{prefix}_model_lab_binary_secondary_phase", placeholder="auto")
    else:
        cols = location.columns(3)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_physical_eccentricity", 0.0)
        cols[0].number_input("Eccentricity", min_value=0.0, max_value=0.9, step=0.05, format="%.3f", key=f"{prefix}_model_lab_binary_physical_eccentricity")
        st.session_state.setdefault(f"{prefix}_model_lab_binary_omega", 90.0)
        cols[1].number_input("Omega [deg]", min_value=0.0, max_value=360.0, step=5.0, format="%.1f", key=f"{prefix}_model_lab_binary_omega")
        st.session_state.setdefault(f"{prefix}_model_lab_binary_inclination", 85.0)
        cols[2].number_input("Inclination [deg]", min_value=0.0, max_value=90.0, step=1.0, format="%.1f", key=f"{prefix}_model_lab_binary_inclination")
        spectral_options = ["Manual"] + list(BHL_DONOR_PRESETS.keys())
        class_options = ["V", "III", "I"]
        location.caption("Optional stellar presets provide typical pedagogical M, R, L, and Teff values.")
        cols = location.columns(2)
        cols[0].selectbox(
            "Primary spectral type",
            spectral_options,
            index=spectral_options.index(st.session_state.get(f"{prefix}_model_lab_binary_primary_spectral_type", "Manual"))
            if st.session_state.get(f"{prefix}_model_lab_binary_primary_spectral_type", "Manual") in spectral_options
            else 0,
            key=f"{prefix}_model_lab_binary_primary_spectral_type",
        )
        cols[1].selectbox(
            "Primary luminosity class",
            class_options,
            index=class_options.index(st.session_state.get(f"{prefix}_model_lab_binary_primary_luminosity_class", "V"))
            if st.session_state.get(f"{prefix}_model_lab_binary_primary_luminosity_class", "V") in class_options
            else 0,
            key=f"{prefix}_model_lab_binary_primary_luminosity_class",
        )
        cols = location.columns(2)
        cols[0].selectbox(
            "Secondary spectral type",
            spectral_options,
            index=spectral_options.index(st.session_state.get(f"{prefix}_model_lab_binary_secondary_spectral_type", "Manual"))
            if st.session_state.get(f"{prefix}_model_lab_binary_secondary_spectral_type", "Manual") in spectral_options
            else 0,
            key=f"{prefix}_model_lab_binary_secondary_spectral_type",
        )
        cols[1].selectbox(
            "Secondary luminosity class",
            class_options,
            index=class_options.index(st.session_state.get(f"{prefix}_model_lab_binary_secondary_luminosity_class", "V"))
            if st.session_state.get(f"{prefix}_model_lab_binary_secondary_luminosity_class", "V") in class_options
            else 0,
            key=f"{prefix}_model_lab_binary_secondary_luminosity_class",
        )
        primary_preset = bhl_donor_preset_values(
            st.session_state.get(f"{prefix}_model_lab_binary_primary_spectral_type", "Manual"),
            st.session_state.get(f"{prefix}_model_lab_binary_primary_luminosity_class", "V"),
        )
        secondary_preset = bhl_donor_preset_values(
            st.session_state.get(f"{prefix}_model_lab_binary_secondary_spectral_type", "Manual"),
            st.session_state.get(f"{prefix}_model_lab_binary_secondary_luminosity_class", "V"),
        )
        if primary_preset is not None:
            st.session_state[f"{prefix}_model_lab_binary_mass1"] = float(primary_preset["mass_msun"])
            st.session_state[f"{prefix}_model_lab_binary_radius1"] = float(primary_preset["radius_rsun"])
            st.session_state[f"{prefix}_model_lab_binary_temperature1"] = float(primary_preset["teff_k"])
            st.session_state[f"{prefix}_model_lab_binary_luminosity1"] = float(primary_preset["luminosity_lsun"])
        if secondary_preset is not None:
            st.session_state[f"{prefix}_model_lab_binary_mass2"] = float(secondary_preset["mass_msun"])
            st.session_state[f"{prefix}_model_lab_binary_radius2"] = float(secondary_preset["radius_rsun"])
            st.session_state[f"{prefix}_model_lab_binary_temperature2"] = float(secondary_preset["teff_k"])
            st.session_state[f"{prefix}_model_lab_binary_luminosity2"] = float(secondary_preset["luminosity_lsun"])
        active_presets = []
        if primary_preset is not None:
            active_presets.append(
                f"primary M={float(primary_preset['mass_msun']):.4g} Msun, R={float(primary_preset['radius_rsun']):.4g} Rsun, "
                f"L={float(primary_preset['luminosity_lsun']):.4g} Lsun, Teff={float(primary_preset['teff_k']):.5g} K"
            )
        if secondary_preset is not None:
            active_presets.append(
                f"secondary M={float(secondary_preset['mass_msun']):.4g} Msun, R={float(secondary_preset['radius_rsun']):.4g} Rsun, "
                f"L={float(secondary_preset['luminosity_lsun']):.4g} Lsun, Teff={float(secondary_preset['teff_k']):.5g} K"
            )
        if active_presets:
            location.caption("Loaded preset values: " + "; ".join(active_presets) + ". Switch the corresponding spectral type to Manual to edit freely.")
        cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_mass1", 10.0)
        cols[0].number_input("M1 [Msun]", min_value=0.05, max_value=150.0, step=0.5, format="%.2f", key=f"{prefix}_model_lab_binary_mass1", disabled=primary_preset is not None)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_mass2", 1.4)
        cols[1].number_input("M2 [Msun]", min_value=0.05, max_value=150.0, step=0.1, format="%.2f", key=f"{prefix}_model_lab_binary_mass2", disabled=secondary_preset is not None)
        cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_radius1", 6.0)
        cols[0].number_input("R1 [Rsun]", min_value=0.01, max_value=2000.0, step=0.5, format="%.2f", key=f"{prefix}_model_lab_binary_radius1", disabled=primary_preset is not None)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_radius2", 1.0)
        cols[1].number_input("R2 [Rsun]", min_value=0.01, max_value=2000.0, step=0.1, format="%.2f", key=f"{prefix}_model_lab_binary_radius2", disabled=secondary_preset is not None)
        cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_temperature1", 20000.0)
        cols[0].number_input("T1 [K]", min_value=1.0, max_value=100000.0, step=500.0, format="%.0f", key=f"{prefix}_model_lab_binary_temperature1", disabled=primary_preset is not None)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_temperature2", 8000.0)
        cols[1].number_input("T2 [K]", min_value=1.0, max_value=100000.0, step=500.0, format="%.0f", key=f"{prefix}_model_lab_binary_temperature2", disabled=secondary_preset is not None)
        cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_luminosity1", 10000.0)
        cols[0].number_input("L1 [Lsun]", min_value=1e-6, max_value=1e7, step=10.0, format="%.6g", key=f"{prefix}_model_lab_binary_luminosity1", disabled=primary_preset is not None)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_luminosity2", 10.0)
        cols[1].number_input("L2 [Lsun]", min_value=1e-6, max_value=1e7, step=1.0, format="%.6g", key=f"{prefix}_model_lab_binary_luminosity2", disabled=secondary_preset is not None)
        cols = location.columns(3)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_limb_u1", 0.4)
        cols[0].number_input("u1", min_value=0.0, max_value=1.0, step=0.05, format="%.2f", key=f"{prefix}_model_lab_binary_limb_u1")
        st.session_state.setdefault(f"{prefix}_model_lab_binary_limb_u2", 0.4)
        cols[1].number_input("u2", min_value=0.0, max_value=1.0, step=0.05, format="%.2f", key=f"{prefix}_model_lab_binary_limb_u2")
        st.session_state.setdefault(f"{prefix}_model_lab_binary_third_light", 0.0)
        cols[2].number_input("Third light", min_value=0.0, max_value=20.0, step=0.05, format="%.2f", key=f"{prefix}_model_lab_binary_third_light")
        cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_include_ellipsoidal", True)
        cols[0].checkbox("Ellipsoidal", key=f"{prefix}_model_lab_binary_include_ellipsoidal")
        st.session_state.setdefault(f"{prefix}_model_lab_binary_ellipsoidal_amp", 0.02)
        cols[1].number_input("Ellip. amp", min_value=-1.0, max_value=1.0, step=0.005, format="%.4f", key=f"{prefix}_model_lab_binary_ellipsoidal_amp")
        cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_include_reflection", True)
        cols[0].checkbox("Reflection", key=f"{prefix}_model_lab_binary_include_reflection")
        st.session_state.setdefault(f"{prefix}_model_lab_binary_reflection_amp", 0.01)
        cols[1].number_input("Refl. amp", min_value=-1.0, max_value=1.0, step=0.005, format="%.4f", key=f"{prefix}_model_lab_binary_reflection_amp")
        cols = location.columns(2)
        st.session_state.setdefault(f"{prefix}_model_lab_binary_include_beaming", False)
        cols[0].checkbox("Beaming", key=f"{prefix}_model_lab_binary_include_beaming")
        st.session_state.setdefault(f"{prefix}_model_lab_binary_beaming_amp", 0.0)
        cols[1].number_input("Beam amp", min_value=-1.0, max_value=1.0, step=0.001, format="%.4f", key=f"{prefix}_model_lab_binary_beaming_amp")
    st.session_state.setdefault(f"{prefix}_model_lab_show_time_model", True)
    location.checkbox(
        "Show full data set with model",
        key=f"{prefix}_model_lab_show_time_model",
    )
    def _on_click_18() -> None:
        request_app_rerun()
        fields = fields_from_state(prefix, bootstrap_override=0)
        fields.update({
            "model_lab_binary_period": str(st.session_state.get(f"{prefix}_model_lab_binary_period", "")).strip(),
            "model_lab_binary_t0": str(st.session_state.get(f"{prefix}_model_lab_binary_t0", "")).strip(),
            "model_lab_binary_bins": str(st.session_state.get(f"{prefix}_model_lab_binary_bins", 24)),
            "model_lab_binary_kind": st.session_state.get(f"{prefix}_model_lab_binary_kind", "eccentric_harmonic"),
            "model_lab_binary_harmonics": str(st.session_state.get(f"{prefix}_model_lab_binary_harmonics", 2)),
            "model_lab_binary_eccentricity": str(st.session_state.get(f"{prefix}_model_lab_binary_eccentricity", 0.2)),
            "model_lab_binary_fit_eccentricity": "true" if st.session_state.get(f"{prefix}_model_lab_binary_fit_eccentricity", True) else "false",
            "model_lab_binary_secondary": "true" if st.session_state.get(f"{prefix}_model_lab_binary_secondary", True) else "false",
            "model_lab_binary_primary_phase": str(st.session_state.get(f"{prefix}_model_lab_binary_primary_phase", "")).strip(),
            "model_lab_binary_secondary_phase": str(st.session_state.get(f"{prefix}_model_lab_binary_secondary_phase", "")).strip(),
            "model_lab_binary_physical_eccentricity": str(st.session_state.get(f"{prefix}_model_lab_binary_physical_eccentricity", 0.0)),
            "model_lab_binary_omega": str(st.session_state.get(f"{prefix}_model_lab_binary_omega", 90.0)),
            "model_lab_binary_inclination": str(st.session_state.get(f"{prefix}_model_lab_binary_inclination", 85.0)),
            "model_lab_binary_primary_spectral_type": st.session_state.get(f"{prefix}_model_lab_binary_primary_spectral_type", "Manual"),
            "model_lab_binary_primary_luminosity_class": st.session_state.get(f"{prefix}_model_lab_binary_primary_luminosity_class", "V"),
            "model_lab_binary_secondary_spectral_type": st.session_state.get(f"{prefix}_model_lab_binary_secondary_spectral_type", "Manual"),
            "model_lab_binary_secondary_luminosity_class": st.session_state.get(f"{prefix}_model_lab_binary_secondary_luminosity_class", "V"),
            "model_lab_binary_mass1": str(st.session_state.get(f"{prefix}_model_lab_binary_mass1", 10.0)),
            "model_lab_binary_mass2": str(st.session_state.get(f"{prefix}_model_lab_binary_mass2", 1.4)),
            "model_lab_binary_radius1": str(st.session_state.get(f"{prefix}_model_lab_binary_radius1", 6.0)),
            "model_lab_binary_radius2": str(st.session_state.get(f"{prefix}_model_lab_binary_radius2", 1.0)),
            "model_lab_binary_temperature1": str(st.session_state.get(f"{prefix}_model_lab_binary_temperature1", 20000.0)),
            "model_lab_binary_temperature2": str(st.session_state.get(f"{prefix}_model_lab_binary_temperature2", 8000.0)),
            "model_lab_binary_luminosity1": str(st.session_state.get(f"{prefix}_model_lab_binary_luminosity1", 10000.0)),
            "model_lab_binary_luminosity2": str(st.session_state.get(f"{prefix}_model_lab_binary_luminosity2", 10.0)),
            "model_lab_binary_limb_u1": str(st.session_state.get(f"{prefix}_model_lab_binary_limb_u1", 0.4)),
            "model_lab_binary_limb_u2": str(st.session_state.get(f"{prefix}_model_lab_binary_limb_u2", 0.4)),
            "model_lab_binary_third_light": str(st.session_state.get(f"{prefix}_model_lab_binary_third_light", 0.0)),
            "model_lab_binary_include_ellipsoidal": "true" if st.session_state.get(f"{prefix}_model_lab_binary_include_ellipsoidal", True) else "false",
            "model_lab_binary_ellipsoidal_amp": str(st.session_state.get(f"{prefix}_model_lab_binary_ellipsoidal_amp", 0.02)),
            "model_lab_binary_include_reflection": "true" if st.session_state.get(f"{prefix}_model_lab_binary_include_reflection", True) else "false",
            "model_lab_binary_reflection_amp": str(st.session_state.get(f"{prefix}_model_lab_binary_reflection_amp", 0.01)),
            "model_lab_binary_include_beaming": "true" if st.session_state.get(f"{prefix}_model_lab_binary_include_beaming", False) else "false",
            "model_lab_binary_beaming_amp": str(st.session_state.get(f"{prefix}_model_lab_binary_beaming_amp", 0.0)),
        })
        launch_computation("Fitting binary model", lambda: binary_model_lab(result, fields), "app_model_lab_result")
    location.button("Fit binary model", width="stretch", key=f"{prefix}_fit_binary_model", on_click=_on_click_18)

@st.fragment
@sync_app
def report_controls(prefix: str, location=st) -> None:
    result = st.session_state.get("app_result")
    report_object = location.text_input("Object name", key="report_object_name")
    report_student = location.text_input("Student name", key="report_student_name")
    report_course = location.text_input("Course", key="report_course")
    st.session_state.setdefault("report_output_name", "periodicity_workbench_report.pdf")
    report_output_name = location.text_input(
        "Output PDF file name",
        key="report_output_name",
    )
    current_metadata = {
        "object": str(report_object).strip(),
        "student": str(report_student).strip(),
        "course": str(report_course).strip(),
        "filename": pdf_file_name(str(report_output_name)),
    }
    previous_report_pdf = location.file_uploader(
        "Previous PDF report",
        type=["pdf"],
        key=f"{prefix}_previous_report_pdf",
        help="Optional. If provided, the current report is appended as additional pages.",
    )
    if not result:
        location.info("Run an analysis before generating a report.")
        return

    status = student_workflow_status()
    missing = [str(row["step"]) for row in status if not row["complete"]]
    location.markdown("**Required student workflow**")
    location.progress((len(status) - len(missing)) / len(status))
    if missing:
        location.warning("Draft report. Pending evidence: " + "; ".join(missing))
    else:
        location.success("All required evidence stages are complete.")
    location.checkbox(
        "Core workflow: light curve, bibliography, frequency analysis, folded-profile decision, and final review",
        value=True,
        disabled=True,
        key="report_include_core_workflow",
    )

    optional_selections = list(st.session_state.get("evidence_optional_selections", ["None"]))
    if "report_include_tomography" not in st.session_state:
        st.session_state["report_include_tomography"] = "Tomography" in optional_selections
    if "report_include_model_lab" not in st.session_state:
        st.session_state["report_include_model_lab"] = "Model Laboratory" in optional_selections
    if "report_include_prewhitening" not in st.session_state:
        st.session_state["report_include_prewhitening"] = "Iterative prewhitening" in optional_selections
    location.markdown("**Voluntary sections**")
    location.checkbox(
        "Iterative prewhitening (voluntary)",
        key="report_include_prewhitening",
        disabled=not bool(result.get("has_prewhitening")),
        help="Include only when the student selected periods, performed the iterative subtraction, and discussed the residual spectrum.",
    )
    location.checkbox(
        "Period tomography (voluntary)",
        key="report_include_tomography",
        disabled=st.session_state.get("app_advanced_result") is None,
        help="Include only when the student has performed and discussed the tomography.",
    )
    location.checkbox(
        "One Model Laboratory model (voluntary)",
        key="report_include_model_lab",
        disabled=st.session_state.get("app_model_lab_result") is None,
        help="The report includes only the currently fitted model. The student must justify why it is applicable.",
    )

    previous_pdf_signature = None
    if previous_report_pdf is not None:
        previous_pdf_signature = (
            previous_report_pdf.name,
            previous_report_pdf.size,
        )
    report_fingerprint = (
        id(result),
        current_metadata["object"],
        current_metadata["student"],
        current_metadata["course"],
        current_metadata["filename"],
        st.session_state.get("report_include_prewhitening", False),
        st.session_state.get("report_include_tomography", False),
        st.session_state.get("report_include_model_lab", False),
        previous_pdf_signature,
    )
    if st.session_state.get("app_report_pdf_fingerprint") != report_fingerprint:
        st.session_state.pop("app_report_pdf", None)
        st.session_state["app_report_pdf_fingerprint"] = report_fingerprint

    def _on_click_19() -> None:
        request_app_rerun()
        snapshot = dict(st.session_state.items())
        previous_pdf_bytes = previous_report_pdf.getvalue() if previous_report_pdf is not None else None

        def build_pdf() -> bytes:
            def build() -> bytes:
                pdf_report = build_periodicity_pdf_report(result, metadata=current_metadata)
                if previous_pdf_bytes is not None:
                    return append_pdf_report(previous_pdf_bytes, pdf_report)
                return pdf_report

            return run_with_session_snapshot(snapshot, build)

        launch_computation("Generating PDF report", build_pdf, "app_report_pdf")
    location.button(
        "Generate PDF report",
        type="primary",
        width="stretch",
        key=f"{prefix}_generate_pdf_report", on_click=_on_click_19)

    pdf_download = st.session_state.get("app_report_pdf")
    if pdf_download is not None:
        button_label = "Download final PDF report" if not missing else "Download draft PDF report"
        if previous_report_pdf is not None:
            button_label = "Download appended final PDF report" if not missing else "Download appended draft PDF report"
        location.download_button(
            button_label,
            data=pdf_download,
            file_name=current_metadata["filename"],
            mime="application/pdf",
            type="primary",
            width="stretch",
            key=f"{prefix}_download_pdf_report",
            on_click="ignore",
        )
