from __future__ import annotations

from pathlib import Path

import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots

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

from ui.common import apply_flux_axis, flux_axis_title, flux_is_magnitude, frame
def prewhitening_model_plot(result: dict, show_errors: bool = True) -> go.Figure:
    series = result["series"]
    show_errors = show_errors and bool(result.get("has_error_column", True))
    time = np.asarray(series["time"], dtype=float)
    flux = np.asarray(series["flux"], dtype=float)
    error = np.asarray(series["error"], dtype=float)
    model_key = "prewhitening_display_model_flux" if "prewhitening_display_model_flux" in series else "prewhitening_model_flux"
    model_at_data = np.asarray(series[model_key], dtype=float)
    residual = flux - model_at_data
    terms = result.get("prewhitening_display_terms") or result.get("prewhitening_terms", [])
    display_model = bool(result.get("prewhitening_display_terms"))
    frequencies = [float(term["frequency"]) for term in terms]
    dense_time = np.linspace(float(np.nanmin(time)), float(np.nanmax(time)), 2500)
    dense_model = None
    if frequencies and terms and "cos_coeff" in terms[0]:
        offset = float(terms[0].get("offset", 0.0) or 0.0)
        dense_shifted = dense_time - float(np.nanmin(time))
        dense_model = np.full_like(dense_time, offset, dtype=float)
        for term, freq in zip(terms, frequencies):
            phase = 2.0 * np.pi * freq * dense_shifted
            dense_model += float(term.get("cos_coeff", 0.0) or 0.0) * np.cos(phase)
            dense_model += float(term.get("sin_coeff", 0.0) or 0.0) * np.sin(phase)

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        row_heights=[0.68, 0.32],
        subplot_titles=("Original data and prewhitening model", "Residuals"),
    )
    fig.add_trace(go.Scatter(
        x=time,
        y=flux,
        error_y=dict(type="data", array=error, visible=show_errors),
        mode="markers",
        line=dict(width=0),
        marker=dict(color="#20242a", size=5),
        name="Original data",
        hovertemplate="Time=%{x:.5f}<br>Value=%{y:.6g}<extra></extra>",
    ), row=1, col=1)
    fig.add_trace(go.Scatter(
        x=time,
        y=model_at_data,
        mode="markers",
        marker=dict(color="#2457a6", size=5, symbol="diamond"),
        name="Display model at data" if display_model else "Prewhitening model at data",
        hovertemplate="Time=%{x:.5f}<br>Model=%{y:.6g}<extra></extra>",
    ), row=1, col=1)
    if dense_model is not None:
        fig.add_trace(go.Scatter(
            x=dense_time,
            y=dense_model,
            mode="lines",
            line=dict(color="#2457a6", width=2),
            name="Full display model" if display_model else "Full model",
            hovertemplate="Time=%{x:.5f}<br>Full model=%{y:.6g}<extra></extra>",
        ), row=1, col=1)
    fig.add_trace(go.Scatter(
        x=time,
        y=residual,
        error_y=dict(type="data", array=error, visible=show_errors),
        mode="markers",
        marker=dict(color="#b13b32", size=5),
        name="Residuals",
        hovertemplate="Time=%{x:.5f}<br>Residual=%{y:.6g}<extra></extra>",
    ), row=2, col=1)
    fig.add_hline(y=0.0, line_dash="dash", line_color="#777777", opacity=0.7, row=2, col=1)
    fig.update_layout(
        title="Original light curve with prewhitening model",
        height=620,
        margin=dict(l=20, r=20, t=50, b=80),
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.16,
            xanchor="center",
            x=0.5,
            bgcolor="rgba(255,255,255,0.85)",
        ),
    )
    fig.update_yaxes(title_text=flux_axis_title(result), row=1, col=1)
    apply_flux_axis(fig, result, row=1, col=1)
    fig.update_yaxes(title_text="Residuals", row=2, col=1)
    fig.update_xaxes(title_text=result.get("time_label", "Time [d]"), row=2, col=1)
    return frame(fig)

def advanced_plot(advanced: dict) -> go.Figure:
    metric = advanced.get("metric", "power")
    period = np.asarray(advanced.get("period", []), dtype=float)
    time = np.asarray(advanced.get("time", []), dtype=float)
    values = np.asarray(advanced.get("values", []), dtype=float)
    if values.ndim == 1 and len(time) == 1 and len(period) == values.size:
        values = values.reshape(1, -1)
    if values.ndim == 2 and values.shape == (len(period), len(time)) and values.shape != (len(time), len(period)):
        values = values.T
    if values.size:
        values = np.where(np.isfinite(values), values, np.nan)
    finite = values[np.isfinite(values)] if values.size else np.asarray([])
    if not len(period) or not len(time) or values.shape != (len(time), len(period)) or finite.size == 0:
        fig = go.Figure()
        message = advanced.get("message") or "No finite tomogram values for the selected settings."
        if values.size and values.shape != (len(time), len(period)):
            message = f"Tomogram shape mismatch: values={values.shape}, time={len(time)}, period={len(period)}."
        fig.add_annotation(
            text=message,
            xref="paper",
            yref="paper",
            x=0.5,
            y=0.5,
            showarrow=False,
            font=dict(size=14, color="#5f6673"),
        )
    else:
        zmin = float(np.nanpercentile(finite, 2))
        zmax = float(np.nanpercentile(finite, 98))
        if not np.isfinite(zmin) or not np.isfinite(zmax):
            zmin, zmax = float(np.nanmin(finite)), float(np.nanmax(finite))
        if zmax <= zmin:
            pad = max(abs(zmin) * 0.05, 1e-12)
            zmin -= pad
            zmax += pad
        fig = go.Figure(go.Heatmap(
            x=period,
            y=time,
            z=values,
            zmin=zmin,
            zmax=zmax,
            colorscale="Viridis",
            colorbar=dict(title=metric),
            hovertemplate="Period=%{x:.6g}<br>Time=%{y:.6g}<br>" + str(metric) + "=%{z:.6g}<extra></extra>",
        ))
    if advanced.get("track_min_period") is not None and advanced.get("track_max_period") is not None:
        fig.add_vrect(
            x0=advanced["track_min_period"],
            x1=advanced["track_max_period"],
            fillcolor="white",
            opacity=0.14,
            line_width=0,
        )
    if advanced.get("show_best_track", True) and advanced.get("best_period"):
        fig.add_trace(go.Scatter(x=advanced["best_period"], y=advanced["time"], mode="lines+markers", line=dict(color="white", width=2), marker=dict(color="white", size=4), showlegend=False))
    fig.update_layout(title=advanced.get("method_label", "Advanced map"), xaxis_title=advanced.get("period_label", "Period [d]"), yaxis_title="Window center time", height=520, margin=dict(l=20, r=20, t=50, b=20), showlegend=False)
    return frame(fig)

def model_lab_fourier_plot(model_result: dict, app_result: dict) -> go.Figure:
    phase = np.asarray(model_result.get("phase", []), dtype=float)
    flux = np.asarray(model_result.get("flux", []), dtype=float)
    error = np.asarray(model_result.get("error", []), dtype=float)
    phase_2 = np.concatenate([phase, phase + 1.0]) if len(phase) else phase
    flux_2 = np.concatenate([flux, flux]) if len(flux) else flux
    error_2 = np.concatenate([error, error]) if len(error) else error
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=phase_2,
        y=flux_2,
        error_y=dict(type="data", array=error_2, visible=bool(app_result.get("has_error_column", True))),
        mode="markers",
        marker=dict(color="#20242a", size=7),
        name="Binned folded data",
        hovertemplate="Phase=%{x:.5f}<br>Value=%{y:.6g}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=model_result.get("model_phase", []),
        y=model_result.get("model_flux", []),
        mode="lines",
        line=dict(color="#2457a6", width=2),
        name="Fourier model",
        hovertemplate="Phase=%{x:.5f}<br>Model=%{y:.6g}<extra></extra>",
    ))
    for maximum in model_result.get("maxima", []):
        for offset in [0.0, 1.0]:
            fig.add_vline(x=float(maximum["phase"]) + offset, line_dash="dash", line_color="#2457a6", opacity=0.65)
    fig.update_layout(
        title="Fourier multi-harmonic model",
        xaxis_title="Phase",
        yaxis_title=f"Weighted mean {flux_axis_title(app_result).lower()}",
        height=480,
        margin=dict(l=20, r=20, t=50, b=25),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0),
    )
    fig.update_xaxes(range=[0, 2])
    apply_flux_axis(fig, app_result)
    return frame(fig)

def model_lab_binary_plot(model_result: dict, app_result: dict) -> go.Figure:
    phase = np.asarray(model_result.get("phase", []), dtype=float)
    flux = np.asarray(model_result.get("flux", []), dtype=float)
    error = np.asarray(model_result.get("error", []), dtype=float)
    phase_2 = np.concatenate([phase, phase + 1.0]) if len(phase) else phase
    flux_2 = np.concatenate([flux, flux]) if len(flux) else flux
    error_2 = np.concatenate([error, error]) if len(error) else error
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=phase_2,
        y=flux_2,
        error_y=dict(type="data", array=error_2, visible=bool(app_result.get("has_error_column", True))),
        mode="markers",
        marker=dict(color="#20242a", size=7),
        name="Binned folded data",
        hovertemplate="Phase=%{x:.5f}<br>Value=%{y:.6g}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=model_result.get("model_phase", []),
        y=model_result.get("model_flux", []),
        mode="lines",
        line=dict(color="#2457a6", width=2),
        name="Binary model",
        hovertemplate="Phase=%{x:.5f}<br>Model=%{y:.6g}<extra></extra>",
    ))
    for item in model_result.get("extrema", []):
        color = "#b13b32" if "eclipse" in str(item.get("kind", "")) else "#2457a6"
        for offset in [0.0, 1.0]:
            fig.add_vline(x=float(item["phase"]) + offset, line_dash="dash", line_color=color, opacity=0.65)
    fig.update_layout(
        title="Eclipsing / eccentric binary model",
        xaxis_title="Orbital phase",
        yaxis_title=f"Weighted mean {flux_axis_title(app_result).lower()}",
        height=480,
        margin=dict(l=20, r=20, t=50, b=25),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0),
    )
    fig.update_xaxes(range=[0, 2])
    apply_flux_axis(fig, app_result)
    return frame(fig)

def circular_phase_distance(a: float, b: float) -> float:
    delta = abs((a - b) % 1.0)
    return min(delta, 1.0 - delta)

def binary_interpretation_assistant(result: dict) -> dict:
    phase = np.asarray(result.get("series", {}).get("fold_phase", []), dtype=float)
    flux = np.asarray(result.get("series", {}).get("fold_flux", []), dtype=float)
    error = np.asarray(result.get("series", {}).get("fold_error", []), dtype=float)
    valid = np.isfinite(phase) & np.isfinite(flux)
    phase = phase[valid]
    flux = flux[valid]
    error = error[valid] if len(error) == len(valid) else np.asarray([], dtype=float)
    if len(phase) < 4:
        raise ValueError("The binary assistant needs at least four folded bins.")
    order = np.argsort(phase)
    phase = phase[order]
    flux = flux[order]
    error = error[order] if len(error) == len(order) else error
    brightness = -flux if flux_is_magnitude(result) else flux
    baseline = float(np.nanpercentile(brightness, 90))
    primary_idx = int(np.nanargmin(brightness))
    separated = np.asarray([circular_phase_distance(float(ph), float(phase[primary_idx])) >= 0.20 for ph in phase], dtype=bool)
    if np.any(separated):
        separated_indices = np.flatnonzero(separated)
        secondary_idx = int(separated_indices[int(np.nanargmin(brightness[separated]))])
    else:
        secondary_idx = int(np.nanargmin(np.where(np.arange(len(phase)) == primary_idx, np.inf, brightness)))
    primary_phase = float(phase[primary_idx])
    secondary_phase = float(phase[secondary_idx])
    separation = circular_phase_distance(secondary_phase, primary_phase)
    primary_depth = max(0.0, baseline - float(brightness[primary_idx]))
    secondary_depth = max(0.0, baseline - float(brightness[secondary_idx]))
    depth_ratio = None if primary_depth <= 0.0 else float(secondary_depth / primary_depth)
    asymmetry = abs(separation - 0.5)
    harmonic_rows = result.get("harmonic_diagnostics", [])
    half_period_warning = any(row.get("relation") == "2P" and row.get("detected") for row in harmonic_rows)
    if depth_ratio is not None and depth_ratio > 0.75 and asymmetry < 0.08:
        morphology = "W UMa / contact-like candidate"
    elif depth_ratio is not None and depth_ratio < 0.45:
        morphology = "Algol-like detached candidate"
    else:
        morphology = "Beta Lyrae / ellipsoidal or mixed candidate"
    if asymmetry >= 0.05:
        eccentricity_note = "secondary minimum is not exactly 0.5 in phase from the primary; eccentricity, apsidal orientation, or an imperfect T0 may matter"
    else:
        eccentricity_note = "minimum separation is close to 0.5; a circular or well-phased solution is plausible"
    rows = [
        {"quantity": "primary minimum phase", "value": primary_phase, "interpretation": "deeper/lowest-brightness minimum"},
        {"quantity": "secondary minimum phase", "value": secondary_phase, "interpretation": "next separated minimum"},
        {"quantity": "minimum separation", "value": separation, "interpretation": eccentricity_note},
        {"quantity": "primary depth proxy", "value": primary_depth, "interpretation": "relative to upper folded-profile envelope"},
        {"quantity": "secondary depth proxy", "value": secondary_depth, "interpretation": "relative to upper folded-profile envelope"},
        {"quantity": "secondary / primary depth", "value": depth_ratio, "interpretation": "similar depths favor contact-like systems; very different depths favor Algol-like systems"},
        {"quantity": "possible half-period ambiguity", "value": bool(half_period_warning), "interpretation": "try folding at 2P if LS selected nearly equal minima as one cycle"},
    ]
    summary = {
        "morphology": morphology,
        "minimum_phase_separation": separation,
        "separation_from_0p5": asymmetry,
        "depth_ratio": depth_ratio,
        "half_period_warning": bool(half_period_warning),
        "rms": None,
    }
    hints = [
        "Fold at 2P if the LS peak may represent two similar eclipses per orbit.",
        "If the secondary minimum is not separated by 0.5 in phase, inspect eccentricity or the chosen T0.",
        "Depth ratios alone are not unique mass or radius estimates; inclination, third light, temperatures, and radii are degenerate.",
    ]
    phase_2 = np.concatenate([phase, phase + 1.0])
    flux_2 = np.concatenate([flux, flux])
    return {
        "family": "binary_assistant",
        "period": result.get("folded_period") or result.get("primary_period"),
        "t0": result.get("t0"),
        "phase": phase.tolist(),
        "flux": flux.tolist(),
        "error": error.tolist(),
        "model_phase": phase_2.tolist(),
        "model_flux": flux_2.tolist(),
        "summary": summary,
        "parameters": rows,
        "hints": hints,
        "formula": "Morphological diagnostics from folded minima: phase separation, depth ratio, and harmonic/2P ambiguity checks.",
    }

def model_lab_binary_assistant_plot(model_result: dict, app_result: dict) -> go.Figure:
    phase = np.asarray(model_result.get("phase", []), dtype=float)
    flux = np.asarray(model_result.get("flux", []), dtype=float)
    error = np.asarray(model_result.get("error", []), dtype=float)
    phase_2 = np.concatenate([phase, phase + 1.0]) if len(phase) else phase
    flux_2 = np.concatenate([flux, flux]) if len(flux) else flux
    error_2 = np.concatenate([error, error]) if len(error) else error
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=phase_2,
        y=flux_2,
        error_y=dict(type="data", array=error_2, visible=bool(app_result.get("has_error_column", True))),
        mode="markers",
        marker=dict(color="#20242a", size=8),
        name="Folded data",
        hovertemplate="Phase=%{x:.5f}<br>Value=%{y:.6g}<extra></extra>",
    ))
    for row in model_result.get("parameters", []):
        if row.get("quantity") not in {"primary minimum phase", "secondary minimum phase"}:
            continue
        color = "#b13b32" if row["quantity"].startswith("primary") else "#2457a6"
        for offset in [0.0, 1.0]:
            fig.add_vline(x=float(row["value"]) + offset, line_dash="dash", line_color=color, opacity=0.72)
    fig.update_layout(
        title="Binary interpretation assistant",
        xaxis_title="Orbital phase",
        yaxis_title=f"Weighted mean {flux_axis_title(app_result).lower()}",
        height=440,
        margin=dict(l=20, r=20, t=50, b=25),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0),
    )
    fig.update_xaxes(range=[0, 2])
    apply_flux_axis(fig, app_result)
    return frame(fig)

def model_lab_bondi_hoyle_plot(model_result: dict, app_result: dict) -> go.Figure:
    phase = np.asarray(model_result.get("phase", []), dtype=float)
    flux = np.asarray(model_result.get("flux", []), dtype=float)
    error = np.asarray(model_result.get("error", []), dtype=float)
    phase_2 = np.concatenate([phase, phase + 1.0]) if len(phase) else phase
    flux_2 = np.concatenate([flux, flux]) if len(flux) else flux
    error_2 = np.concatenate([error, error]) if len(error) else error
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=phase_2,
        y=flux_2,
        error_y=dict(type="data", array=error_2, visible=bool(app_result.get("has_error_column", True))),
        mode="markers",
        marker=dict(color="#20242a", size=7),
        name="Binned folded data",
        hovertemplate="Phase=%{x:.5f}<br>Value=%{y:.6g}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=model_result.get("model_phase", []),
        y=model_result.get("model_flux", []),
        mode="lines",
        line=dict(color="#2457a6", width=2),
        name="Observable BHL model",
        hovertemplate="Phase=%{x:.5f}<br>Model=%{y:.6g}<extra></extra>",
    ))
    intrinsic = model_result.get("intrinsic_model_flux", [])
    if len(intrinsic):
        fig.add_trace(go.Scatter(
            x=model_result.get("model_phase", []),
            y=intrinsic,
            mode="lines",
            line=dict(color="#d97706", width=1.7, dash="dash"),
            name="Intrinsic accretion proxy",
            hovertemplate="Phase=%{x:.5f}<br>Intrinsic=%{y:.6g}<extra></extra>",
        ))
    for item in model_result.get("extrema", []):
        for offset in [0.0, 1.0]:
            fig.add_vline(x=float(item["phase"]) + offset, line_dash="dash", line_color="#2457a6", opacity=0.65)
    fig.update_layout(
        title="Bondi-Hoyle wind accretion model",
        xaxis_title="Orbital phase",
        yaxis_title=f"Weighted mean {flux_axis_title(app_result).lower()}",
        height=480,
        margin=dict(l=20, r=20, t=50, b=25),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0),
    )
    fig.update_xaxes(range=[0, 2])
    apply_flux_axis(fig, app_result)
    return frame(fig)

def model_lab_bondi_hoyle_diagnostics_plot(model_result: dict) -> go.Figure:
    phase = model_result.get("model_phase", [])
    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        subplot_titles=("Dimensionless velocity components", "Mach number and accretion radius", "Capture efficiency and density shape"),
        specs=[[{}], [{"secondary_y": True}], [{"secondary_y": True}]],
    )
    velocity_series = [
        ("Wind", "wind_speed_phase", "#2563eb"),
        ("Orbital radial", "orbital_radial_phase", "#dc2626"),
        ("Orbital tangential", "orbital_tangential_phase", "#7c3aed"),
        ("Relative", "relative_speed_phase", "#111827"),
    ]
    for name, key, color in velocity_series:
        fig.add_trace(go.Scatter(x=phase, y=model_result.get(key, []), name=name, line=dict(color=color)), row=1, col=1)
    fig.add_trace(go.Scatter(x=phase, y=model_result.get("mach_phase", []), name="Mach", line=dict(color="#0f766e")), row=2, col=1, secondary_y=False)
    fig.add_trace(go.Scatter(x=phase, y=model_result.get("accretion_radius_over_a_phase", []), name="R_acc / a", line=dict(color="#ea580c")), row=2, col=1, secondary_y=True)
    fig.add_trace(go.Scatter(x=phase, y=model_result.get("efficiency_phase", []), name="Capture efficiency", line=dict(color="#16a34a")), row=3, col=1, secondary_y=False)
    fig.add_trace(go.Scatter(x=phase, y=model_result.get("density_shape_phase", []), name="Density shape", line=dict(color="#9333ea")), row=3, col=1, secondary_y=True)
    fig.update_xaxes(title_text="Orbital phase", range=[0, 2], row=3, col=1)
    fig.update_yaxes(title_text="v / v_o", row=1, col=1)
    fig.update_yaxes(title_text="Mach", row=2, col=1, secondary_y=False)
    fig.update_yaxes(title_text="R_acc / a", row=2, col=1, secondary_y=True)
    fig.update_yaxes(title_text="Efficiency", row=3, col=1, secondary_y=False)
    fig.update_yaxes(title_text="Relative density", row=3, col=1, secondary_y=True)
    fig.update_layout(height=780, margin=dict(l=20, r=20, t=70, b=30), legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0.0))
    return frame(fig)

def model_lab_bondi_hoyle_physical_plot(model_result: dict) -> go.Figure:
    phase = model_result.get("model_phase", [])
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.1,
        subplot_titles=("Physical mass-accretion rate", "Intrinsic accretion luminosity"),
        specs=[[{}], [{"secondary_y": True}]],
    )
    fig.add_trace(
        go.Scatter(x=phase, y=model_result.get("mdot_msun_yr_phase", []), name="Mdot acc [Msun/yr]", line=dict(color="#2563eb")),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(x=phase, y=model_result.get("luminosity_erg_s_phase", []), name="Luminosity [erg/s]", line=dict(color="#dc2626")),
        row=2,
        col=1,
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(x=phase, y=model_result.get("eddington_ratio_phase", []), name="L/L_Edd", line=dict(color="#7c3aed", dash="dash")),
        row=2,
        col=1,
        secondary_y=True,
    )
    fig.update_xaxes(title_text="Orbital phase", range=[0, 2], row=2, col=1)
    fig.update_yaxes(title_text="Msun/yr", row=1, col=1)
    fig.update_yaxes(title_text="erg/s", row=2, col=1, secondary_y=False)
    fig.update_yaxes(title_text="L/L_Edd", row=2, col=1, secondary_y=True)
    fig.update_layout(height=560, margin=dict(l=20, r=20, t=70, b=30), legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0.0))
    return frame(fig)

def model_lab_pulse_profile_plot(model_result: dict, app_result: dict) -> go.Figure:
    phase = np.asarray(model_result.get("phase", []), dtype=float)
    flux = np.asarray(model_result.get("flux", []), dtype=float)
    error = np.asarray(model_result.get("error", []), dtype=float)
    phase_2 = np.concatenate([phase, phase + 1.0]) if len(phase) else phase
    flux_2 = np.concatenate([flux, flux]) if len(flux) else flux
    error_2 = np.concatenate([error, error]) if len(error) else error
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=phase_2,
        y=flux_2,
        error_y=dict(type="data", array=error_2, visible=bool(app_result.get("has_error_column", True))),
        mode="markers",
        marker=dict(color="#20242a", size=7),
        name="Binned pulse profile",
        hovertemplate="Pulse phase=%{x:.5f}<br>Value=%{y:.6g}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=model_result.get("model_phase", []),
        y=model_result.get("model_flux", []),
        mode="lines",
        line=dict(color="#2457a6", width=2),
        name="Pulse-shape model",
        hovertemplate="Pulse phase=%{x:.5f}<br>Model=%{y:.6g}<extra></extra>",
    ))
    for maximum in model_result.get("maxima", []):
        for offset in [0.0, 1.0]:
            fig.add_vline(x=float(maximum["phase"]) + offset, line_dash="dash", line_color="#2457a6", opacity=0.65)
    fig.update_layout(
        title="Pulse profile model",
        xaxis_title="Pulse phase",
        yaxis_title=f"Weighted mean {flux_axis_title(app_result).lower()}",
        height=480,
        margin=dict(l=20, r=20, t=50, b=25),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0),
    )
    fig.update_xaxes(range=[0, 2])
    apply_flux_axis(fig, app_result)
    return frame(fig)

def model_lab_pulse_epoch_plot(model_result: dict, app_result: dict) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=model_result.get("trial_period", []),
        y=model_result.get("epoch_power", []),
        mode="lines",
        line=dict(color="#2457a6", width=2),
        name="Epoch-folding statistic",
        hovertemplate=f"Period=%{{x:.8g}} {app_result.get('period_unit', '')}<br>Statistic=%{{y:.6g}}<extra></extra>",
    ))
    if model_result.get("period") is not None:
        fig.add_vline(x=float(model_result["period"]), line_dash="dash", line_color="#b13b32", opacity=0.8)
    fig.update_layout(
        title="Epoch-folding period refinement",
        xaxis_title=f"Trial period [{app_result.get('period_unit', '')}]",
        yaxis_title="Epoch-folding statistic",
        height=380,
        margin=dict(l=20, r=20, t=50, b=25),
        showlegend=False,
    )
    return frame(fig)

def model_lab_pulse_oc_plot(model_result: dict, app_result: dict) -> go.Figure:
    arrivals = model_result.get("arrivals", [])
    time = [row.get("arrival_time", row.get("time")) for row in arrivals]
    oc = [row.get("spin_model_residual_time", row.get("oc_time")) for row in arrivals]
    err = [row.get("arrival_time_error") for row in arrivals]
    show_errors = bool(app_result.get("has_error_column", True)) and any(value is not None for value in err)
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=time,
        y=oc,
        error_y=dict(type="data", array=err, visible=show_errors),
        mode="markers",
        marker=dict(color="#20242a", size=7),
        name="Candidate TOA residuals",
        hovertemplate="Time=%{x:.6g}<br>O-C=%{y:.6g}<extra></extra>",
    ))
    if model_result.get("oc_model_time"):
        fig.add_trace(go.Scatter(
            x=model_result.get("oc_model_time", []),
            y=model_result.get("oc_model", []),
            mode="lines",
            line=dict(color="#2457a6", width=2),
            name=f"{str(model_result.get('oc_summary', {}).get('model', 'orbital')).title()} delay",
            hovertemplate="Time=%{x:.6g}<br>Model O-C=%{y:.6g}<extra></extra>",
        ))
    fig.add_hline(y=0.0, line_dash="dash", line_color="#777777", opacity=0.6)
    fig.update_layout(
        title="Candidate TOAs after spin ephemeris",
        xaxis_title=app_result.get("time_label", "Time"),
        yaxis_title=f"Timing residual [{app_result.get('baseline_unit', '')}]",
        height=380,
        margin=dict(l=20, r=20, t=50, b=25),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0),
    )
    return frame(fig)

def model_lab_time_plot(model_result: dict, app_result: dict, show_errors: bool = True) -> go.Figure:
    time = np.asarray(model_result.get("data_time", []), dtype=float)
    flux = np.asarray(model_result.get("data_flux", []), dtype=float)
    error = np.asarray(model_result.get("data_error", []), dtype=float)
    model_at_data = np.asarray(model_result.get("model_at_data", []), dtype=float)
    show_errors = show_errors and bool(app_result.get("has_error_column", True))
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=time,
        y=flux,
        error_y=dict(type="data", array=error, visible=show_errors),
        mode="markers",
        marker=dict(color="#20242a", size=5),
        name="Original data",
        hovertemplate="Time=%{x:.6g}<br>Value=%{y:.6g}<extra></extra>",
    ))
    if len(model_at_data):
        fig.add_trace(go.Scatter(
            x=time,
            y=model_at_data,
            mode="markers",
            marker=dict(color="#2457a6", size=5, symbol="diamond"),
            name="Model at data",
            hovertemplate="Time=%{x:.6g}<br>Model=%{y:.6g}<extra></extra>",
        ))
    fig.add_trace(go.Scatter(
        x=model_result.get("model_time", []),
        y=model_result.get("model_time_flux", []),
        mode="lines",
        line=dict(color="#2457a6", width=2),
        name="Full model",
        hovertemplate="Time=%{x:.6g}<br>Model=%{y:.6g}<extra></extra>",
    ))
    fig.update_layout(
        title="Full data set with model",
        xaxis_title=app_result.get("time_label", "Time"),
        yaxis_title=flux_axis_title(app_result),
        height=480,
        margin=dict(l=20, r=20, t=50, b=25),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0.0),
    )
    apply_flux_axis(fig, app_result)
    return frame(fig)
