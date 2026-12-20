from __future__ import annotations

import hashlib
import io
import logging
import threading
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from astropy.coordinates import SkyCoord
from astropy.coordinates.name_resolve import NameResolveError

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

REPORT_LOGO_PATH = Path(__file__).resolve().parent.parent / "static" / "report_logo.png"

REPORT_LOGO_WIDTH_PX = 150

STATE_KEYS = [
    "app_result",
    "app_file_bytes",
    "app_filename",
    "app_fields",
    "app_prewhitening_periods",
    "app_advanced_result",
    "app_model_lab_result",
    "app_show_model",
    "app_show_help",
    "app_show_bibliography",
    "app_report_previous_pdf",
    "app_report_pdf",
    "app_report_pdf_fingerprint",
    "app_preview_df",
    "app_preview_rendered_signature",
]

HELP_FILE = Path(__file__).resolve().parent.parent / "HELP.md"

def file_signature(uploaded_file) -> tuple[str, int, str]:
    data = uploaded_file.getvalue()
    return uploaded_file.name, len(data), hashlib.sha256(data).hexdigest()

def clear_state(reset_file: bool = False) -> None:
    for key in STATE_KEYS:
        st.session_state.pop(key, None)
    for key in list(st.session_state):
        if key.startswith("evidence_"):
            st.session_state.pop(key, None)
    st.session_state["app_prewhitening_periods"] = []
    if reset_file:
        st.session_state.pop("app_file_signature", None)
        st.session_state["app_upload_key"] = st.session_state.get("app_upload_key", 0) + 1

def pdf_file_name(value: str, default: str = "periodicity_workbench_report.pdf") -> str:
    cleaned = "".join(char if char.isalnum() or char in {"-", "_", ".", " "} else "_" for char in value.strip())
    cleaned = "_".join(cleaned.split())
    if not cleaned:
        cleaned = default
    if not cleaned.lower().endswith(".pdf"):
        cleaned = f"{cleaned}.pdf"
    return cleaned

def parse_periods(text: str) -> list[float]:
    values = []
    for chunk in text.replace(",", " ").replace(";", " ").split():
        value = float(chunk)
        if value <= 0:
            raise ValueError("Periods must be positive")
        values.append(value)
    return values

def unique_periods(periods: list[float], tolerance: float = 1e-5) -> list[float]:
    out = []
    for period in periods:
        if not any(abs(period - old) <= tolerance * max(period, old) for old in out):
            out.append(period)
    return out

def axis_labels(time_unit: str) -> dict[str, str]:
    if (time_unit or "days").lower().startswith("sec"):
        return {"time": "Time [s]", "period": "Period [s]", "frequency": "Frequency [Hz]", "baseline": "s"}
    return {"time": "Time [d]", "period": "Period [d]", "frequency": "Frequency [cycles/day]", "baseline": "d"}

_thread_state = threading.local()


def session_view():
    snapshot = getattr(_thread_state, "snapshot", None)
    return snapshot if snapshot is not None else st.session_state


def run_with_session_snapshot(snapshot: dict, func):
    _thread_state.snapshot = snapshot
    try:
        return func()
    finally:
        _thread_state.snapshot = None


def notify(level: str, message: str) -> None:
    st.session_state["app_notice"] = (level, message)


def request_app_rerun() -> None:
    st.session_state["app_rerun_requested"] = True


def flush_app_rerun() -> None:
    if st.session_state.pop("app_rerun_requested", False):
        st.rerun(scope="app")


def render_notice() -> None:
    if st.session_state.get("app_rerun_requested"):
        return
    notice = st.session_state.pop("app_notice", None)
    if notice:
        getattr(st, notice[0])(notice[1])


def resolve_target_name(name: str) -> tuple[float, float, str]:
    target = name.strip()
    if not target:
        raise ValueError("Enter an object name before resolving coordinates.")
    try:
        coord = SkyCoord.from_name(target).icrs
    except NameResolveError as exc:
        logging.getLogger(__name__).error("Target resolution failed for %s: %s", target, exc)
        raise RuntimeError(f"Could not resolve '{target}' (name service unreachable or unknown object).") from exc
    return float(coord.ra.deg), float(coord.dec.deg), coord.to_string("hmsdms", precision=2)

def optional_state_float(prefix: str, name: str) -> float | None:
    value = str(st.session_state.get(f"{prefix}_{name}", "")).strip()
    if not value:
        return None
    return float(value)

def flux_is_magnitude(result: dict | None = None) -> bool:
    if result is not None and "flux_is_magnitude" in result:
        return bool(result["flux_is_magnitude"])
    return bool(session_view().get("l1_flux_is_magnitude", False))

def flux_axis_title(result: dict | None = None) -> str:
    return "Magnitude" if flux_is_magnitude(result) else "Flux"

def apply_flux_axis(fig: go.Figure, result: dict | None = None, row: int | None = None, col: int | None = None) -> None:
    if flux_is_magnitude(result):
        if row is not None and col is not None:
            fig.update_yaxes(autorange="reversed", row=row, col=col)
        else:
            fig.update_yaxes(autorange="reversed")

def selected_fits_columns(prefix: str) -> tuple[int | None, str | None, str | None, str | None]:
    extension = st.session_state.get(f"{prefix}_fits_extension")
    time_col = st.session_state.get(f"{prefix}_fits_time_col")
    flux_col = st.session_state.get(f"{prefix}_fits_flux_col")
    use_error = bool(st.session_state.get(f"{prefix}_use_error", True))
    error_col = st.session_state.get(f"{prefix}_fits_error_col") if use_error else None
    if extension is None or not time_col or not flux_col:
        return None, None, None, None
    if error_col in {"", "None"}:
        error_col = None
    return int(extension), str(time_col), str(flux_col), None if error_col is None else str(error_col)

@st.cache_data(show_spinner=False, max_entries=8)
def cached_fits_table_metadata(file_bytes: bytes) -> list[dict]:
    return fits_table_metadata(file_bytes)

@st.cache_data(show_spinner=False, max_entries=8)
def cached_fits_timing_metadata(file_bytes: bytes, extension: int, time_col: str):
    return fits_timing_metadata(file_bytes, extension, time_col)

@st.cache_data(show_spinner=False, max_entries=8)
def cached_read_columns(
    file_bytes: bytes,
    filename: str,
    time_col: int,
    flux_col: int,
    error_col: int | None,
    fits_extension: int | None = None,
    fits_time_col: str | None = None,
    fits_flux_col: str | None = None,
    fits_error_col: str | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    return read_columns(
        file_bytes,
        filename,
        time_col,
        flux_col,
        error_col,
        fits_extension=fits_extension,
        fits_time_col=fits_time_col,
        fits_flux_col=fits_flux_col,
        fits_error_col=fits_error_col,
    )

def selected_light_curve(
    file_bytes: bytes,
    filename: str,
    prefix: str,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if is_fits_upload(filename, file_bytes):
        extension, time_col, flux_col, error_col = selected_fits_columns(prefix)
        return cached_read_columns(
            file_bytes,
            filename,
            0,
            1,
            None,
            fits_extension=extension,
            fits_time_col=time_col,
            fits_flux_col=flux_col,
            fits_error_col=error_col,
        )
    time_col = int(st.session_state.get(f"{prefix}_time_col", 1)) - 1
    flux_col = int(st.session_state.get(f"{prefix}_flux_col", 2)) - 1
    use_error = bool(st.session_state.get(f"{prefix}_use_error", True))
    error_col = int(st.session_state.get(f"{prefix}_error_col", 3)) - 1 if use_error else None
    return cached_read_columns(file_bytes, filename, time_col, flux_col, error_col)

def preferred_fits_column(columns: list[str], keywords: list[str], fallback_index: int = 0) -> str:
    upper_map = {column.upper(): column for column in columns}
    for keyword in keywords:
        if keyword.upper() in upper_map:
            return upper_map[keyword.upper()]
    for keyword in keywords:
        for column in columns:
            if keyword.upper() in column.upper():
                return column
    return columns[min(fallback_index, len(columns) - 1)]

def preferred_fits_extension(metadata: list[dict]) -> int:
    def score(row: dict) -> tuple[int, int, int, int, int]:
        column_names = [str(column["name"]).upper() for column in row.get("columns", [])]
        has_time = any(name in column_names for name in ["TIME", "MJD", "JD", "BJD"])
        has_flux = any(
            name in column_names
            for name in ["RATE", "COUNT_RATE", "FLUX", "MAG", "COUNTS", "TOT_COUNTS"]
        )
        has_error = any(
            name in column_names
            for name in ["ERROR", "ERR", "RATE_ERR", "FLUX_ERR", "MAG_ERR", "SIGMA"]
        )
        n_rows = int(row.get("n_rows", 0))
        return (int(n_rows >= 10), int(has_time), int(has_flux), int(has_error), n_rows)

    return int(max(metadata, key=score)["index"])

def render_fits_selector(prefix: str, file_bytes: bytes, filename: str) -> None:
    if not is_fits_upload(filename, file_bytes):
        return
    metadata = cached_fits_table_metadata(file_bytes)
    st.caption("FITS table selection")
    extension_options = [row["index"] for row in metadata]
    extension_by_index = {row["index"]: row for row in metadata}
    preferred_extension = preferred_fits_extension(metadata)
    current_extension = st.session_state.get(f"{prefix}_fits_extension")
    if current_extension not in extension_options:
        current_extension = preferred_extension
        st.session_state[f"{prefix}_fits_extension"] = current_extension
    selected_extension = st.selectbox(
        "FITS extension",
        options=extension_options,
        index=extension_options.index(current_extension),
        format_func=lambda idx: f"{extension_by_index[idx]['label']} ({extension_by_index[idx]['n_rows']} rows)",
        key=f"{prefix}_fits_extension",
    )
    selected_meta = extension_by_index[int(selected_extension)]
    column_rows = selected_meta["columns"]
    column_names = [row["name"] for row in column_rows]
    for key_suffix, keywords, fallback in [
        ("fits_time_col", ["TIME", "MJD", "JD", "BJD"], 0),
        ("fits_flux_col", ["RATE", "COUNT_RATE", "FLUX", "MAG", "COUNTS", "TOT_COUNTS"], 1),
        ("fits_error_col", ["ERROR", "ERR", "RATE_ERR", "FLUX_ERR", "MAG_ERR", "SIGMA"], 2),
    ]:
        key = f"{prefix}_{key_suffix}"
        if st.session_state.get(key) not in column_names:
            st.session_state[key] = preferred_fits_column(column_names, keywords, fallback)
    cols = st.columns(3)
    cols[0].selectbox("Time column", options=column_names, key=f"{prefix}_fits_time_col")
    cols[1].selectbox("Flux column", options=column_names, key=f"{prefix}_fits_flux_col")
    error_options = ["None"] + column_names
    error_value = st.session_state.get(f"{prefix}_fits_error_col", "None")
    if error_value not in error_options:
        st.session_state[f"{prefix}_fits_error_col"] = "None"
    cols[2].selectbox(
        "Error column",
        options=error_options,
        disabled=not bool(st.session_state.get(f"{prefix}_use_error", True)),
        key=f"{prefix}_fits_error_col",
    )
    st.dataframe(
        pd.DataFrame(column_rows),
        width="stretch",
        hide_index=True,
        height=180,
    )
    timing_metadata = cached_fits_timing_metadata(file_bytes, int(selected_extension), str(st.session_state[f"{prefix}_fits_time_col"]))
    timing_rows = [
        {"keyword": key.upper(), "value": str(timing_metadata.get(key))}
        for key in ["timesys", "timeref", "tassign", "timeunit", "mjdref", "mjdrefi", "mjdreff", "plephem"]
        if timing_metadata.get(key) is not None
    ]
    if timing_rows:
        with st.expander("FITS timing metadata", expanded=False):
            st.dataframe(pd.DataFrame(timing_rows), width="stretch", hide_index=True)
    else:
        st.warning("This FITS table does not expose standard barycentric timing keywords. Auto mode will attempt a geocentric approximation after coordinates are provided.")

@st.cache_data(show_spinner=False, max_entries=8)
def cached_suggested_frequency_range(file_bytes: bytes | None, time_column: int, time_unit: str = "days") -> tuple[float, float, str] | None:
    return suggested_frequency_range_from_bytes(file_bytes, time_column, time_unit)

def suggested_frequency_range_from_bytes(file_bytes: bytes | None, time_column: int, time_unit: str = "days") -> tuple[float, float, str] | None:
    if file_bytes is None:
        return None
    try:
        text = file_bytes.decode("ascii")
        numeric_text = "\n".join(
            line for line in text.splitlines()
            if line.strip() and not line.lstrip().startswith(("#", "%"))
        )
        data = np.genfromtxt(io.StringIO(numeric_text.replace(",", " ")), invalid_raise=False)
    except (OSError, TypeError, ValueError):
        return None
    if data.ndim == 1:
        data = data.reshape(1, -1)
    if data.ndim != 2 or data.shape[0] < 3 or time_column < 1 or time_column > data.shape[1]:
        return None
    time = np.sort(np.asarray(data[:, time_column - 1], dtype=float))
    time = time[np.isfinite(time)]
    dt = np.diff(time)
    dt = dt[dt > 0]
    if len(time) < 3 or len(dt) == 0:
        return None
    baseline = float(time[-1] - time[0])
    median_dt = float(np.median(dt))
    if baseline <= 0 or median_dt <= 0:
        return None
    fmin = max(1.0 / baseline, 1e-5)
    fmax = min(0.5 / median_dt, 20.0)
    if fmax <= fmin:
        fmax = fmin * 10.0
    labels = axis_labels(time_unit)
    return fmin, fmax, f"Suggested from time span {baseline:.1f} {labels['baseline']} and median sampling {median_dt:.3g} {labels['baseline']}."

def suggested_frequency_range(uploaded_file, time_column: int, time_unit: str = "days") -> tuple[float, float, str] | None:
    return suggested_frequency_range_from_bytes(None if uploaded_file is None else uploaded_file.getvalue(), time_column, time_unit)

def file_preview_dataframe(file_bytes: bytes, filename: str, prefix: str, max_rows: int = 12) -> pd.DataFrame:
    if not is_fits_upload(filename, file_bytes):
        return cached_text_preview(file_bytes, filename, max_rows)
    if is_fits_upload(filename, file_bytes):
        extension, time_col, flux_col, error_col = selected_fits_columns(prefix)
        if extension is None or time_col is None or flux_col is None:
            return pd.DataFrame()
        time, flux, error = selected_light_curve(file_bytes, filename, prefix)
        data = {
            str(time_col): time[:max_rows],
            str(flux_col): flux[:max_rows],
        }
        if error_col is not None:
            data[str(error_col)] = error[:max_rows]
        return pd.DataFrame(data)

@st.cache_data(show_spinner=False, max_entries=8)
def cached_text_preview(file_bytes: bytes, filename: str, max_rows: int) -> pd.DataFrame:
    text = validate_upload(filename, file_bytes)
    rows = [
        line
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith(("#", "%"))
    ][:max_rows]
    if not rows:
        return pd.DataFrame()
    data = np.genfromtxt(io.StringIO("\n".join(rows).replace(",", " ")), invalid_raise=False)
    if data.ndim == 1:
        data = data.reshape(1, -1)
    if data.ndim != 2:
        return pd.DataFrame()
    return pd.DataFrame(data, columns=[f"Column {index}" for index in range(1, data.shape[1] + 1)])

def raw_preview_figure(
    file_bytes: bytes,
    filename: str,
    prefix: str,
) -> go.Figure:
    use_error = bool(st.session_state.get(f"{prefix}_use_error", True))
    time, flux, error = selected_light_curve(file_bytes, filename, prefix)
    good = np.ones_like(time, dtype=bool)
    for name, op in [("xmin", np.greater_equal), ("xmax", np.less_equal)]:
        value = optional_state_float(prefix, name)
        if value is not None:
            good &= op(time, value)
    for name, op in [("ymin", np.greater_equal), ("ymax", np.less_equal)]:
        value = optional_state_float(prefix, name)
        if value is not None:
            good &= op(flux, value)
    labels = axis_labels(st.session_state.get(f"{prefix}_time_unit", "days"))
    fig = go.Figure()
    fig.add_trace(
        go.Scattergl(
            x=time[good],
            y=flux[good],
            error_y=dict(type="data", array=error[good], visible=use_error and int(good.sum()) <= 5000),
            mode="markers",
            marker=dict(color="#20242a", size=4),
            name="Selected data",
            hovertemplate="Time=%{x:.6g}<br>Value=%{y:.6g}<extra></extra>",
        )
    )
    if np.any(~good):
        fig.add_trace(
            go.Scattergl(
                x=time[~good],
                y=flux[~good],
                mode="markers",
                marker=dict(color="#b8bec8", size=3, opacity=0.45),
                name="Outside limits",
                hovertemplate="Time=%{x:.6g}<br>Value=%{y:.6g}<extra></extra>",
            )
        )
    fig.update_layout(
        title="Uploaded light curve preview",
        xaxis_title=labels["time"],
        yaxis_title=flux_axis_title(),
        height=300,
        margin=dict(l=20, r=20, t=45, b=20),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0),
    )
    apply_flux_axis(fig)
    x_limits = [optional_state_float(prefix, "xmin"), optional_state_float(prefix, "xmax")]
    y_limits = [optional_state_float(prefix, "ymin"), optional_state_float(prefix, "ymax")]
    if x_limits[0] is not None or x_limits[1] is not None:
        x_low = x_limits[0] if x_limits[0] is not None else float(np.nanmin(time))
        x_high = x_limits[1] if x_limits[1] is not None else float(np.nanmax(time))
        fig.update_xaxes(range=[x_low, x_high])
    if y_limits[0] is not None or y_limits[1] is not None:
        y_low = y_limits[0] if y_limits[0] is not None else float(np.nanmin(flux))
        y_high = y_limits[1] if y_limits[1] is not None else float(np.nanmax(flux))
        fig.update_yaxes(range=[y_high, y_low] if flux_is_magnitude() else [y_low, y_high])
    return frame(fig)

def suggested_frequency_range_from_time(time_values: list[float] | np.ndarray, time_unit: str = "days") -> tuple[float, float, str] | None:
    time = np.sort(np.asarray(time_values, dtype=float))
    time = time[np.isfinite(time)]
    dt = np.diff(time)
    dt = dt[dt > 0]
    if len(time) < 3 or len(dt) == 0:
        return None
    baseline = float(time[-1] - time[0])
    median_dt = float(np.median(dt))
    if baseline <= 0 or median_dt <= 0:
        return None
    fmin = max(1.0 / baseline, 1e-5)
    fmax = min(0.5 / median_dt, 20.0)
    if fmax <= fmin:
        fmax = fmin * 10.0
    labels = axis_labels(time_unit)
    return fmin, fmax, f"Suggested from time span {baseline:.1f} {labels['baseline']} and median sampling {median_dt:.3g} {labels['baseline']}."

def clean_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    return df.replace({np.nan: None})

def parallel_series_dataframe(columns: dict[str, object]) -> pd.DataFrame:
    """Build a table from parallel arrays, omitting unavailable optional series."""
    if not columns:
        return pd.DataFrame()
    first_name, first_values = next(iter(columns.items()))
    reference = [] if first_values is None else first_values
    target_length = len(reference)
    aligned = {first_name: reference}
    for name, values in list(columns.items())[1:]:
        series = [] if values is None else values
        if len(series) == target_length:
            aligned[name] = series
    return pd.DataFrame(aligned)

def peaks_dataframe(peaks: list[dict]) -> pd.DataFrame:
    return clean_dataframe(pd.DataFrame([
        {
            "label": peak["label"],
            "period": peak["period"],
            "period_error": peak["period_error"],
            "frequency": peak["frequency"],
            "frequency_error": peak["frequency_error"],
            "power": peak["power"],
            "FAP": f"{float(peak['fap']):.5f}",
            "type": peak["kind"],
            "window_period": peak["window_period"],
        }
        for peak in peaks
    ]))

def harmonic_diagnostics_dataframe(rows: list[dict]) -> pd.DataFrame:
    return clean_dataframe(pd.DataFrame([
        {
            "relation": row.get("relation"),
            "family": row.get("family"),
            "target_period": row.get("target_period"),
            "nearest_period": row.get("nearest_period"),
            "delta_%": row.get("period_delta_percent"),
            "power": row.get("power"),
            "FAP": None if row.get("fap") is None else f"{float(row['fap']):.5f}",
            "window_power": row.get("window_power"),
            "detected": row.get("detected"),
            "note": row.get("note"),
        }
        for row in rows
    ]))

def prewhitening_summary_dataframe(summary: dict) -> pd.DataFrame:
    if not summary:
        return pd.DataFrame()
    return clean_dataframe(pd.DataFrame([
        {
            "terms": summary.get("n_terms"),
            "parameters": summary.get("n_parameters"),
            "RMS before": summary.get("rms_before"),
            "RMS after": summary.get("rms_after"),
            "RMS reduction [%]": summary.get("rms_reduction_percent"),
            "LS peak before": summary.get("max_power_before"),
            "LS peak after": summary.get("max_power_after"),
            "LS peak reduction [%]": summary.get("max_power_reduction_percent"),
            "AIC": summary.get("AIC"),
            "BIC": summary.get("BIC"),
        }
    ]))

def period_options(result: dict | None, key: str) -> dict[float, str]:
    if not result:
        return {}
    period_unit = result.get("period_unit", "d")
    options = {}
    for peak in result.get(key, []):
        period = float(peak["period"])
        options[period] = f"{peak['label']} - {period:.4g} {period_unit} ({peak['kind']})"
    return options

def exclusion_options(result: dict | None) -> dict[float, str]:
    if not result:
        return {}
    period_unit = result.get("period_unit", "d")
    options = {}
    for group, key in [("detected", "peaks"), ("prewhitened", "residual_peaks")]:
        for peak in result.get(key, []):
            period = float(peak["period"])
            options[period] = f"{group}: {peak['label']} - {period:.4g} {period_unit} ({peak['kind']})"
    return options

def dataframe_download(label: str, df: pd.DataFrame, filename: str, key: str) -> None:
    st.download_button(
        label,
        data=df.to_csv(sep="\t", index=False).encode("utf-8"),
        file_name=filename,
        mime="text/plain",
        key=key,
        width="stretch",
        on_click="ignore",
    )

def y_range(values) -> list[float] | None:
    arr = np.asarray([v for v in values if v is not None], dtype=float)
    arr = arr[np.isfinite(arr)]
    if len(arr) == 0:
        return None
    ymax = float(np.max(arr))
    if ymax <= 0:
        return None
    return [0, ymax * 1.25]

def frame(fig: go.Figure) -> go.Figure:
    fig.update_xaxes(showline=True, linewidth=1, linecolor="#20242a", mirror=True, ticks="outside")
    fig.update_yaxes(showline=True, linewidth=1, linecolor="#20242a", mirror=True, ticks="outside")
    return fig

def add_markers(fig: go.Figure, peaks: list[dict], y_key: str = "power", period_unit: str = "d") -> None:
    for peak in peaks:
        color = "#b13b32" if "artefact" in peak["kind"] else "#777777" if "excluded" in peak["kind"] else "#2457a6"
        if peak.get(y_key) is None:
            continue
        fig.add_vline(x=peak["period"], line_dash="dash", line_color=color, opacity=0.7)
        fig.add_trace(go.Scatter(
            x=[peak["period"]],
            y=[peak[y_key]],
            mode="markers+text",
            marker=dict(color=color, size=7),
            text=[f"{peak['period']:.3g} {period_unit}"],
            textposition="top right",
            showlegend=False,
        ))

def periodogram(result: dict, key: str, peaks_key: str, title: str) -> go.Figure:
    series = result["series"]
    fig = go.Figure(go.Scatter(x=series["period"], y=series[key], mode="lines", line=dict(color="#20242a", width=1.2)))
    add_markers(fig, result.get(peaks_key, []), period_unit=result.get("period_unit", "d"))
    yr = y_range([peak.get("power") for peak in result.get(peaks_key, [])]) or y_range(series[key])
    fig.update_layout(title=title, xaxis_title=result.get("period_label", "Period [d]"), yaxis_title="Lomb-Scargle power", height=430, margin=dict(l=20, r=20, t=50, b=20), showlegend=False)
    if yr:
        fig.update_yaxes(range=yr)
    return frame(fig)

def window_plot(result: dict) -> go.Figure:
    series = result["series"]
    peaks = result.get("window_peaks", [])
    fig = go.Figure(go.Scatter(x=series["period"], y=series["window_power"], mode="lines", line=dict(color="#20242a", width=1.2)))
    if peaks:
        fig.add_trace(go.Scatter(x=[p["period"] for p in peaks], y=[p["power"] for p in peaks], mode="markers", marker=dict(color="#b13b32", size=5), showlegend=False))
    for peak in peaks[:50]:
        fig.add_vline(x=peak["period"], line_dash="dash", line_color="#b13b32", opacity=0.2)
    yr = y_range([p["power"] for p in peaks]) or y_range(series["window_power"])
    fig.update_layout(title="Sampling window", xaxis_title=result.get("period_label", "Period [d]"), yaxis_title="Sampling-window power", height=430, margin=dict(l=20, r=20, t=50, b=20), showlegend=False)
    if yr:
        fig.update_yaxes(range=yr)
    return frame(fig)

def folded_plot(result: dict) -> go.Figure:
    series = result["series"]
    fig = go.Figure()
    has_error_column = bool(result.get("has_error_column", True))
    phase = np.asarray(series["fold_phase"], dtype=float)
    flux = np.asarray(series["fold_flux"], dtype=float)
    error = np.asarray(series["fold_error"], dtype=float)
    phase_2 = np.concatenate([phase, phase + 1.0]) if len(phase) else phase
    flux_2 = np.concatenate([flux, flux]) if len(flux) else flux
    error_2 = np.concatenate([error, error]) if len(error) else error
    model_phase = np.asarray(series["fold_model_phase"], dtype=float)
    model_flux = np.asarray(series["fold_model_flux"], dtype=float)
    if len(model_phase) and np.nanmax(model_phase) <= 1.01:
        model_phase = np.concatenate([model_phase, model_phase + 1.0])
        model_flux = np.concatenate([model_flux, model_flux])
    fig.add_trace(go.Scatter(
        x=phase_2,
        y=flux_2,
        error_y=dict(type="data", array=error_2, visible=has_error_column),
        mode="markers",
        marker=dict(color="#20242a", size=7),
    ))
    fig.add_trace(go.Scatter(x=model_phase, y=model_flux, mode="lines", line=dict(color="#2457a6", width=2, dash="dot")))
    for maximum in result.get("folded_maxima", []):
        for offset in [0.0, 1.0]:
            fig.add_vline(x=maximum["phase"] + offset, line_dash="dash", line_color="#2457a6", opacity=0.75)
    fig.update_layout(title="Folded profile", xaxis_title="Orbital phase", yaxis_title=f"Weighted mean {flux_axis_title(result).lower()}", height=430, margin=dict(l=20, r=20, t=50, b=20), showlegend=False)
    fig.update_xaxes(range=[0, 2])
    apply_flux_axis(fig, result)
    return frame(fig)

def folded_period_table(result: dict) -> pd.DataFrame:
    folded_period = result.get("folded_period")
    fit_periods = result.get("fold_fit_periods", [])
    ratios = result.get("fold_fit_ratios", [])
    rows = []
    for index, period in enumerate(fit_periods, start=1):
        rows.append(
            {
                "role": "folding period" if index == 1 and folded_period == period else f"fit period {index}",
                "period": period,
                "frequency_ratio_in_phase": ratios[index - 1] if index - 1 < len(ratios) else None,
            }
        )
    if folded_period is not None and not any(abs(float(folded_period) - float(row["period"])) < 1e-8 for row in rows):
        rows.insert(0, {"role": "folding period", "period": folded_period, "frequency_ratio_in_phase": 1.0})
    return clean_dataframe(pd.DataFrame(rows))

def folded_fit_summary(result: dict) -> pd.DataFrame:
    terms = result.get("fold_fit_terms", [])
    periods = [float(value) for value in result.get("fold_fit_periods", [])]
    if not terms:
        return pd.DataFrame()
    rows = []
    for idx, term in enumerate(terms):
        row = dict(term)
        row["period"] = periods[idx] if idx < len(periods) else None
        rows.append(row)
    return clean_dataframe(pd.DataFrame(rows))

def folded_periods_and_parameters(result: dict) -> pd.DataFrame:
    periods = folded_period_table(result)
    params = folded_fit_summary(result)
    if periods.empty:
        return params
    if params.empty:
        return periods
    merged = periods.reset_index(drop=True).copy()
    params = params.reset_index(drop=True)
    for column in params.columns:
        if column not in merged.columns:
            merged[column] = params[column]
    return clean_dataframe(merged)

def fit_equation_text(terms: list[dict], variable: str = "t") -> str:
    if not terms:
        return ""
    offset = float(terms[0].get("offset", 0.0) or 0.0)
    if len(terms) > 3:
        return f"y({variable}) = C + sum_i [a_i cos(2 pi f_i {variable}) + b_i sin(2 pi f_i {variable})]"
    pieces = [f"y({variable}) = {offset:.6g}"]
    for idx, term in enumerate(terms, start=1):
        freq = term.get("frequency", term.get("frequency_ratio"))
        cos_coeff = float(term.get("cos_coeff", 0.0) or 0.0)
        sin_coeff = float(term.get("sin_coeff", 0.0) or 0.0)
        pieces.append(f"{cos_coeff:+.6g} cos(2 pi * {float(freq):.6g} * {variable})")
        pieces.append(f"{sin_coeff:+.6g} sin(2 pi * {float(freq):.6g} * {variable})")
    return " ".join(pieces)

def global_fit_summary(terms: list[dict]) -> pd.DataFrame:
    if not terms:
        return pd.DataFrame()
    first = terms[0]
    return clean_dataframe(pd.DataFrame([{
        "method": first.get("fit_method"),
        "offset": first.get("offset"),
        "rms": first.get("rms"),
        "weighted_rms": first.get("weighted_rms"),
        "chi2_red": first.get("chi2_red"),
    }]))

def evidence_period_rows(prefix: str, key: str) -> list[dict[str, str]]:
    rows = []
    period = str(session_view().get(f"evidence_{key}_period", "")).strip()
    error = str(session_view().get(f"evidence_{key}_error", "")).strip()
    if period or error:
        rows.append({"period": period, "error": error})
    count = int(session_view().get(f"evidence_{key}_extra_count", 0))
    for index in range(count):
        period = str(session_view().get(f"evidence_{key}_extra_period_{index}", "")).strip()
        error = str(session_view().get(f"evidence_{key}_extra_error_{index}", "")).strip()
        if period or error:
            rows.append({"period": period, "error": error})
    return rows

PERIODICITY_DECISIONS = [
    "Not assessed yet",
    "A reliable periodicity can be determined",
    "No reliable periodicity can be determined",
    "The result is inconclusive",
]

VOLUNTARY_OPTIONS = [
    "None",
    "Iterative prewhitening",
    "Tomography",
    "Model Laboratory",
]
