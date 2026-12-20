from __future__ import annotations

from pathlib import Path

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

from ui.common import clean_dataframe, dataframe_download, file_preview_dataframe, fit_equation_text, folded_periods_and_parameters, folded_plot, global_fit_summary, harmonic_diagnostics_dataframe, parallel_series_dataframe, peaks_dataframe, periodogram, prewhitening_summary_dataframe, raw_preview_figure, render_fits_selector, window_plot
from ui.plots import advanced_plot, model_lab_binary_assistant_plot, model_lab_binary_plot, model_lab_bondi_hoyle_diagnostics_plot, model_lab_bondi_hoyle_physical_plot, model_lab_bondi_hoyle_plot, model_lab_fourier_plot, model_lab_pulse_epoch_plot, model_lab_pulse_oc_plot, model_lab_pulse_profile_plot, model_lab_time_plot, prewhitening_model_plot
def render_barycentric_status(result: dict, pulse_context: bool = False) -> None:
    timing = result.get("barycentric_timing", {})
    if not timing:
        st.warning("Barycentric timing provenance is unavailable. Timing results are demonstrative only.")
        return
    message = str(timing.get("message", timing.get("status", "Timing provenance unavailable")))
    if timing.get("confirmed_barycentric"):
        if not pulse_context:
            st.success(message)
        return
    st.warning(message)

@st.fragment
def render_search_outputs(result: dict | None) -> None:
    if not result:
        st.info("Run an analysis to show plots.")
        return
    st.divider()
    st.subheader("Frequency analysis")
    metric_cols = st.columns(4)
    metric_cols[0].metric("Rows used", f"{result['n_points']}")
    baseline_unit = result.get("baseline_unit", "d")
    period_unit = result.get("period_unit", "d")
    metric_cols[1].metric("Baseline", f"{result['baseline']:.4g} {baseline_unit}")
    primary = result.get("primary_period")
    metric_cols[2].metric("Primary period", "" if primary is None else f"{float(primary):.6g} {period_unit}")
    metric_cols[3].metric("T0", f"{float(result.get('t0', 0.0)):.4f}")
    render_barycentric_status(result)
    cols = st.columns(3)
    cols[0].plotly_chart(periodogram(result, "power", "peaks", "Lomb-Scargle periodogram"), width="stretch")
    cols[1].plotly_chart(window_plot(result), width="stretch")
    with cols[2]:
        st.plotly_chart(folded_plot(result), width="stretch")
    folded_terms = result.get("fold_fit_terms", [])
    if folded_terms:
        st.caption("Folded fit equation")
        st.code(fit_equation_text(folded_terms, variable="phase"), language="text")
        fit_cols = st.columns([0.8, 1.2])
        with fit_cols[0]:
            st.caption("Global fit summary")
            st.dataframe(global_fit_summary(folded_terms), width="stretch", hide_index=True)
        with fit_cols[1]:
            st.caption("Folded periods and fit parameters")
            st.dataframe(folded_periods_and_parameters(result), width="stretch", hide_index=True)
    st.subheader("Detected peaks")
    st.dataframe(peaks_dataframe(result.get("peaks", [])), width="stretch", hide_index=True)
    harmonic_rows = result.get("harmonic_diagnostics", [])
    if harmonic_rows:
        with st.expander("Harmonic diagnostics", expanded=False):
            st.caption("Checks the fundamental, harmonics, and longer multiples of the selected primary period. The 2P row is useful for eclipsing-binary half-period ambiguity.")
            st.dataframe(harmonic_diagnostics_dataframe(harmonic_rows), width="stretch", hide_index=True)
    dl_cols = st.columns(3)
    with dl_cols[0]:
        dataframe_download("Download LS data", pd.DataFrame({"period": result["series"]["period"], "frequency": result["series"]["frequency"], "power": result["series"]["power"]}), "lomb_scargle_periodogram.txt", "app_download_ls")
    with dl_cols[1]:
        dataframe_download("Download window data", pd.DataFrame({"period": result["series"]["period"], "window_power": result["series"]["window_power"]}), "sampling_window.txt", "app_download_window")
    with dl_cols[2]:
        dataframe_download("Download folded data", pd.DataFrame({"phase": result["series"]["fold_phase"], "flux": result["series"]["fold_flux"], "error": result["series"]["fold_error"]}), "folded_profile.txt", "app_download_folded")

@st.fragment
def render_file_preview(prefix: str) -> None:
    if "app_file_bytes" not in st.session_state:
        return
    st.subheader("Uploaded data preview")
    try:
        file_bytes = st.session_state["app_file_bytes"]
        filename = st.session_state["app_filename"]
        render_fits_selector(prefix, file_bytes, filename)
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        st.warning(f"La selección FITS no está disponible: {exc}")
        return

    preview_cols = st.columns([1, 2])
    try:
        preview = file_preview_dataframe(file_bytes, filename, prefix)
        if not preview.empty:
            with preview_cols[0]:
                st.caption("File preview")
                st.dataframe(preview, width="stretch", hide_index=True, height=300)
    except (AttributeError, IndexError, KeyError, OSError, TypeError, ValueError) as exc:
        st.warning(f"La tabla de previsualización no está disponible: {exc}")

    try:
        with preview_cols[1]:
            st.plotly_chart(
                raw_preview_figure(file_bytes, filename, prefix),
                width="stretch",
            )
    except (AttributeError, IndexError, KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
        st.warning(f"La gráfica de previsualización no está disponible: {exc}")

    try:
        preview_df = st.session_state.get("app_preview_df")
        if preview_df is not None:
            st.caption("CSV preview")
            st.dataframe(preview_df.head(12), width="stretch", hide_index=True, height=300)
    except (AttributeError, TypeError, ValueError) as exc:
        st.warning(f"La previsualización CSV no está disponible: {exc}")

@st.fragment
def render_secondary_outputs(result: dict | None) -> None:
    if not result:
        return
    if result.get("has_prewhitening"):
        st.divider()
        st.subheader("Iterative prewhitening")
        summary = result.get("prewhitening_summary", {})
        if summary:
            metric_cols = st.columns(4)
            metric_cols[0].metric("RMS reduction", f"{float(summary.get('rms_reduction_percent', 0.0)):.3g}%")
            metric_cols[1].metric("LS peak reduction", f"{float(summary.get('max_power_reduction_percent', 0.0)):.3g}%")
            metric_cols[2].metric("AIC", f"{float(summary.get('AIC', 0.0)):.5g}")
            metric_cols[3].metric("BIC", f"{float(summary.get('BIC', 0.0)):.5g}")
        cols = st.columns([1.2, 1.0])
        cols[0].plotly_chart(periodogram(result, "residual_power", "residual_peaks", "After prewhitening"), width="stretch")
        with cols[1]:
            st.caption("Prewhitening steps")
            st.dataframe(clean_dataframe(pd.DataFrame(result.get("prewhitening_terms", []))), width="stretch", hide_index=True)
            if result.get("prewhitening_terms"):
                st.caption("Prewhitening fit equation")
                st.code(fit_equation_text(result.get("prewhitening_terms", []), variable="t_shifted"), language="text")
                st.caption("Global prewhitening fit summary")
                st.dataframe(global_fit_summary(result.get("prewhitening_terms", [])), width="stretch", hide_index=True)
                with st.expander("Prewhitening quality diagnostics", expanded=False):
                    st.dataframe(prewhitening_summary_dataframe(result.get("prewhitening_summary", {})), width="stretch", hide_index=True)
            st.caption("Remaining LS peaks after prewhitening")
            st.dataframe(peaks_dataframe(result.get("residual_peaks", [])), width="stretch", hide_index=True)
    if st.session_state.get("app_show_model") and result.get("has_prewhitening"):
        st.plotly_chart(
            prewhitening_model_plot(result, st.session_state.get("l1_show_model_errors", True)),
            width="stretch",
        )
    advanced = st.session_state.get("app_advanced_result")
    if advanced:
        st.divider()
        st.subheader("Period tomography")
        if advanced.get("message"):
            st.warning(str(advanced["message"]))
        st.plotly_chart(advanced_plot(advanced), width="stretch")

def model_parameter_value(model_result: dict, name: str) -> float | None:
    for row in model_result.get("parameters", []):
        if row.get("parameter") == name:
            value = row.get("value")
            return None if value is None else float(value)
    return None

def render_binary_orbital_highlight(model_result: dict, app_result: dict) -> None:
    summary = model_result.get("summary", {})
    period_unit = app_result.get("period_unit", "")
    time_unit = app_result.get("baseline_unit", period_unit)
    model_kind = str(model_result.get("model_kind", "")).replace("_", " ")
    lines = [
        f"<strong>Period:</strong> {float(model_result.get('period', 0.0)):.6g} {period_unit}",
        f"<strong>T0 / reference epoch:</strong> {float(model_result.get('t0', 0.0)):.6g} {time_unit}",
        f"<strong>Model:</strong> {model_kind}",
    ]
    if model_result.get("model_kind") == "physical_eclipse_toy":
        lines.append(f"<strong>Eccentricity:</strong> {float(summary.get('eccentricity', 0.0)):.4g}")
        lines.append(f"<strong>Omega:</strong> {float(summary.get('omega_deg', 0.0)):.5g} deg")
        lines.append(f"<strong>Inclination:</strong> {float(summary.get('inclination_deg', 0.0)):.5g} deg")
        if summary.get("primary_spectral_type") != "manual" or summary.get("secondary_spectral_type") != "manual":
            lines.append(
                "<strong>Stellar presets:</strong> "
                f"primary {summary.get('primary_spectral_type', 'manual')} {summary.get('primary_luminosity_class', '')}, "
                f"secondary {summary.get('secondary_spectral_type', 'manual')} {summary.get('secondary_luminosity_class', '')}"
            )
        lines.append(
            "<strong>Masses / radii:</strong> "
            f"M1={float(summary.get('mass1_msun', 0.0)):.5g} Msun, M2={float(summary.get('mass2_msun', 0.0)):.5g} Msun, "
            f"R1={float(summary.get('radius1_rsun', 0.0)):.5g} Rsun, R2={float(summary.get('radius2_rsun', 0.0)):.5g} Rsun"
        )
        lines.append(f"<strong>Mass ratio q=M2/M1:</strong> {float(summary.get('mass_ratio_q_m2_over_m1', 0.0)):.5g}")
        lines.append(f"<strong>Semi-major axis:</strong> {float(summary.get('semi_major_axis_rsun', 0.0)):.5g} Rsun")
        lines.append(f"<strong>Radii:</strong> R1/a={float(summary.get('radius1_over_a', 0.0)):.5g}, R2/a={float(summary.get('radius2_over_a', 0.0)):.5g}")
        lines.append(f"<strong>Temperature ratio T2/T1:</strong> {float(summary.get('temperature_ratio_t2_over_t1', 0.0)):.5g}")
        lines.append(f"<strong>Luminosity ratio L2/L1:</strong> {float(summary.get('bolometric_luminosity_ratio_l2_over_l1', 0.0)):.5g}")
        lines.append(f"<strong>Surface brightness ratio S2/S1:</strong> {float(summary.get('surface_brightness_ratio_s2_over_s1', 0.0)):.5g}")
        lines.append(f"<strong>Third light fraction:</strong> {float(summary.get('third_light_fraction', 0.0)):.5g}")
        lines.append(f"<strong>Eclipse geometry:</strong> {summary.get('eclipse_possible', 'unknown')}")
        lines.append("<strong>Pedagogical hint:</strong> masses set the orbital scale through Kepler's law, radii and inclination set whether eclipses occur, and luminosities, surface brightness, limb darkening, and third light dilute or deepen the eclipses.")
    elif model_result.get("model_kind") == "eccentric_harmonic":
        eccentricity = summary.get("eccentricity")
        if eccentricity is not None:
            lines.append(f"<strong>Eccentricity:</strong> {float(eccentricity):.4g}")
        lines.append("<strong>Inclination:</strong> not constrained by this empirical fit")
        lines.append("<strong>Mass ratio:</strong> not constrained by this empirical fit")
    else:
        primary_phase = model_parameter_value(model_result, "primary_phase")
        secondary_phase = model_parameter_value(model_result, "secondary_phase")
        primary_depth = model_parameter_value(model_result, "primary_depth")
        secondary_depth = model_parameter_value(model_result, "secondary_depth")
        primary_width = model_parameter_value(model_result, "primary_width_phase")
        secondary_width = model_parameter_value(model_result, "secondary_width_phase")
        if primary_phase is not None:
            lines.append(f"<strong>Primary eclipse phase:</strong> {primary_phase:.5g}")
        if secondary_phase is not None:
            separation = (secondary_phase - primary_phase) % 1.0 if primary_phase is not None else None
            lines.append(f"<strong>Secondary eclipse phase:</strong> {secondary_phase:.5g}")
            if separation is not None:
                lines.append(f"<strong>Eclipse separation:</strong> {separation:.5g} in phase")
                lines.append(f"<strong>Offset from 0.5 separation:</strong> {separation - 0.5:+.5g} in phase")
        if primary_depth is not None:
            lines.append(f"<strong>Primary depth/sign:</strong> {primary_depth:.5g}")
        if secondary_depth is not None:
            lines.append(f"<strong>Secondary depth/sign:</strong> {secondary_depth:.5g}")
        if primary_depth is not None and abs(primary_depth) > 0.0 and secondary_depth is not None:
            lines.append(f"<strong>Depth ratio |secondary/primary|:</strong> {abs(secondary_depth / primary_depth):.5g}")
        if primary_width is not None and abs(primary_width) > 0.0 and secondary_width is not None:
            lines.append(f"<strong>Width ratio secondary/primary:</strong> {secondary_width / primary_width:.5g}")
        lines.append("<strong>Pedagogical hint:</strong> depth and width ratios trace relative brightness/radius geometry, while separation away from 0.5 can suggest eccentric geometry or phase-reference effects.")
        lines.append("<strong>Eccentricity:</strong> not directly constrained by the empirical eclipse model")
        lines.append("<strong>Inclination / mass ratio:</strong> require a physical binary model such as ellc or external constraints")
    if summary.get("BIC") is not None:
        lines.append(f"<strong>BIC:</strong> {float(summary['BIC']):.5g}")
    if summary.get("rms") is not None:
        lines.append(f"<strong>RMS:</strong> {float(summary['rms']):.5g}")
    st.markdown(
        """
        <div style="border: 1px solid #b7c7e6; background: #f3f7ff; padding: 0.85rem 1rem; border-radius: 0.45rem; margin: 0.35rem 0 1rem 0;">
          <div style="font-weight: 800; font-size: 1.02rem; margin-bottom: 0.35rem;">Basic orbital information from this fit</div>
          <div style="line-height: 1.65;">""" + "<br>".join(lines) + """</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

def render_bondi_hoyle_highlight(model_result: dict, app_result: dict) -> None:
    summary = model_result.get("summary", {})
    period_unit = app_result.get("period_unit", "")
    time_unit = app_result.get("baseline_unit", period_unit)
    maxima = model_result.get("extrema", [])
    lines = [
        f"<strong>Orbital period:</strong> {float(model_result.get('period', 0.0)):.6g} {period_unit}",
        f"<strong>T0 / periastron epoch:</strong> {float(model_result.get('t0', 0.0)):.6g} {time_unit}",
        f"<strong>Formulation:</strong> {str(summary.get('formulation', 'classical')).replace('_', ' ').title()}",
        f"<strong>Calculation mode:</strong> {str(summary.get('normalization_mode', 'normalized')).title()}",
        f"<strong>Validity:</strong> {str(summary.get('validity_status', 'not evaluated')).upper()}",
        f"<strong>Eccentricity:</strong> {float(summary.get('eccentricity', 0.0)):.4g}",
        f"<strong>Terminal wind ratio w_inf=v_inf/v_o:</strong> {float(summary.get('wind_terminal_ratio', summary.get('wind_speed_ratio', 0.0))):.4g}",
        f"<strong>Wind beta:</strong> {float(summary.get('wind_beta', 0.0)):.4g}",
        f"<strong>Wind launch radius R_donor/a:</strong> {float(summary.get('donor_radius_over_a', 0.0)):.5g}",
        f"<strong>Sound speed c_s/v_o:</strong> {float(summary.get('sound_speed_ratio', 0.0)):.5g}",
        f"<strong>Response:</strong> {summary.get('response_mode', 'none')} (delay {float(summary.get('response_delay_phase', 0.0)):+.5g} phase)",
        f"<strong>Mach range:</strong> {float(summary.get('mach_min', 0.0)):.4g}–{float(summary.get('mach_max', 0.0)):.4g}",
        f"<strong>Maximum R_acc/r:</strong> {float(summary.get('accretion_radius_over_r_max', 0.0)):.4g}",
        f"<strong>Maximum capture efficiency:</strong> {float(summary.get('capture_efficiency_max', 0.0)):.4g}",
    ]
    if summary.get("donor_spectral_type"):
        lines.append(
            f"<strong>Donor preset:</strong> {summary.get('donor_spectral_type')} {summary.get('donor_luminosity_class', '')}"
        )
    if summary.get("wind_input_mode") == "v_inf":
        lines.extend([
            f"<strong>v_inf:</strong> {float(summary.get('v_inf_km_s', 0.0)):.5g} km/s",
            f"<strong>Masses:</strong> M_donor={float(summary.get('donor_mass_msun', 0.0)):.5g} Msun, M_compact={float(summary.get('compact_mass_msun', 0.0)):.5g} Msun",
            f"<strong>Donor radius:</strong> {float(summary.get('donor_radius_rsun', 0.0)):.5g} Rsun",
            f"<strong>Semi-major axis:</strong> {float(summary.get('semi_major_axis_rsun', 0.0)):.5g} Rsun",
            f"<strong>Orbital speed scale:</strong> {float(summary.get('orbital_speed_km_s', 0.0)):.5g} km/s",
        ])
        if summary.get("radius_periastron_fraction") is not None:
            lines.append(f"<strong>R_donor / r_periastron:</strong> {float(summary.get('radius_periastron_fraction', 0.0)):.5g}")
    if maxima:
        lines.append(f"<strong>Model observable maximum phase:</strong> {float(maxima[0].get('phase', 0.0)):.5g}")
    if summary.get("scale") is not None:
        lines.append(f"<strong>Accretion scale/sign:</strong> {float(summary['scale']):.5g}")
    if summary.get("normalization_mode") == "physical":
        lines.extend([
            f"<strong>Maximum Mdot acc:</strong> {float(summary.get('mdot_accretion_max_msun_yr', 0.0)):.5g} Msun/yr",
            f"<strong>Maximum luminosity:</strong> {float(summary.get('luminosity_max_erg_s', 0.0)):.5g} erg/s",
            f"<strong>Maximum Eddington ratio:</strong> {float(summary.get('eddington_ratio_max', 0.0)):.5g}",
        ])
    if summary.get("BIC") is not None:
        lines.append(f"<strong>BIC:</strong> {float(summary['BIC']):.5g}")
    if summary.get("rms") is not None:
        lines.append(f"<strong>RMS:</strong> {float(summary['rms']):.5g}")
    lines.append("<strong>Interpretation:</strong> validity flags identify where the analytic wind-fed approximation may require hydrodynamics, transient-disc physics, or radiative transfer.")
    st.markdown(
        """
        <div style="border: 1px solid #d4be8a; background: #fff8e8; padding: 0.85rem 1rem; border-radius: 0.45rem; margin: 0.35rem 0 1rem 0;">
          <div style="font-weight: 800; font-size: 1.02rem; margin-bottom: 0.35rem;">Bondi-Hoyle accretion and validity summary</div>
          <div style="line-height: 1.65;">""" + "<br>".join(lines) + """</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    for warning in model_result.get("warnings", []):
        message = f"{warning.get('code', 'diagnostic')}: {warning.get('message', '')}"
        if warning.get("level") == "outside assumptions":
            st.error(message)
        elif warning.get("level") == "caution":
            st.warning(message)
        else:
            st.info(message)

def render_pulse_highlight(model_result: dict, app_result: dict) -> None:
    summary = model_result.get("summary", {})
    period_unit = app_result.get("period_unit", "")
    time_unit = app_result.get("baseline_unit", period_unit)
    maxima = model_result.get("maxima", [])
    epoch_stat = summary.get("epoch_folding_statistic")
    lines = [
        f"<strong>Best pulse period:</strong> {float(model_result.get('period', 0.0)):.8g} {period_unit}",
        f"<strong>Input period guess:</strong> {float(model_result.get('period_guess', 0.0)):.8g} {period_unit}",
        f"<strong>T0:</strong> {float(model_result.get('t0', 0.0)):.6g} {time_unit}",
        f"<strong>Epoch-folding statistic:</strong> {float(epoch_stat):.5g}" if epoch_stat is not None else "<strong>Epoch-folding statistic:</strong> unavailable",
        f"<strong>Pulse arrivals used:</strong> {int(summary.get('n_arrivals', 0))}",
    ]
    if summary.get("peak_to_peak_pulsed_fraction") is not None:
        interval = ""
        if summary.get("peak_to_peak_pulsed_fraction_p16") is not None:
            interval = f" (MC 16-84%: {float(summary['peak_to_peak_pulsed_fraction_p16']):.4g}-{float(summary['peak_to_peak_pulsed_fraction_p84']):.4g})"
        lines.append(f"<strong>Peak-to-peak pulsed fraction:</strong> {float(summary['peak_to_peak_pulsed_fraction']):.5g}{interval}")
    if summary.get("rms_pulsed_fraction") is not None:
        lines.append(f"<strong>RMS pulsed fraction:</strong> {float(summary['rms_pulsed_fraction']):.5g}")
    if maxima:
        lines.append(f"<strong>Main pulse maximum phase:</strong> {float(maxima[0].get('phase', 0.0)):.5g}")
    if summary.get("period_error_mc") is not None:
        lines.append(f"<strong>Monte Carlo period uncertainty:</strong> {float(summary['period_error_mc']):.4g} {period_unit}")
    if summary.get("epoch_empirical_fap") is not None:
        lines.append(f"<strong>Empirical search FAP:</strong> {float(summary['epoch_empirical_fap']):.4g}")
    spin_summary = model_result.get("spin_summary", {})
    if spin_summary:
        lines.append(f"<strong>Spin ephemeris:</strong> {spin_summary.get('model')} — {spin_summary.get('phase_connection')}")
        lines.append(f"<strong>F0:</strong> {float(spin_summary.get('frequency', 0.0)):.8g} cycles/{time_unit}")
        if spin_summary.get("model") == "F0+F1":
            lines.append(f"<strong>F1:</strong> {float(spin_summary.get('frequency_derivative', 0.0)):.5g} cycles/{time_unit}<sup>2</sup>")
    oc_summary = model_result.get("oc_summary", {})
    if oc_summary:
        lines.append(f"<strong>Orbital timing model:</strong> {oc_summary.get('model')} at P={float(oc_summary.get('orbital_period', 0.0)):.6g} {period_unit}")
        lines.append(f"<strong>Projected light-travel time:</strong> {float(oc_summary.get('projected_light_travel_time', 0.0)):.5g} {time_unit}")
    if summary.get("pulsed_fraction_warning"):
        lines.append(f"<strong>Warning:</strong> {summary.get('pulsed_fraction_warning')}")
    lines.append("<strong>Interpretation:</strong> reported TOAs are candidate template phase-zero times. Integer cycle counts are assumed and must be independently validated before a physical timing solution is claimed.")
    st.markdown(
        """
        <div style="border: 1px solid #b8bfd4; background: #f6f7fb; padding: 0.85rem 1rem; border-radius: 0.45rem; margin: 0.35rem 0 1rem 0;">
          <div style="font-weight: 800; font-size: 1.02rem; margin-bottom: 0.35rem;">Pulse timing summary</div>
          <div style="line-height: 1.65;">""" + "<br>".join(lines) + """</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

@st.fragment
def render_model_lab_outputs(result: dict | None) -> None:
    model_result = st.session_state.get("app_model_lab_result")
    if not result or not model_result:
        return
    st.divider()
    st.subheader("Model laboratory")
    if model_result.get("family") == "fourier":
        st.plotly_chart(model_lab_fourier_plot(model_result, result), width="stretch")
        if st.session_state.get("l1_model_lab_show_time_model", True):
            st.plotly_chart(
                model_lab_time_plot(model_result, result, st.session_state.get("l1_show_model_errors", True)),
                width="stretch",
            )
        info_cols = st.columns(4)
        info_cols[0].metric("Model period", f"{float(model_result['period']):.6g} {result.get('period_unit', '')}")
        info_cols[1].metric("Harmonics", f"{int(model_result['selected_harmonics'])}")
        info_cols[2].metric("Selection", str(model_result.get("selection", "manual")).upper())
        info_cols[3].metric("RMS", f"{float(model_result.get('summary', {}).get('rms', 0.0)):.5g}")
        cols = st.columns([1.05, 1.0])
        with cols[0]:
            st.caption("Fourier model equation")
            st.code(fit_equation_text(model_result.get("terms", []), variable="phase"), language="text")
            st.caption("Fit terms")
            st.dataframe(clean_dataframe(pd.DataFrame(model_result.get("terms", []))), width="stretch", hide_index=True)
        with cols[1]:
            st.caption("Global Fourier fit summary")
            st.dataframe(clean_dataframe(pd.DataFrame([model_result.get("summary", {})])), width="stretch", hide_index=True)
            st.caption("Harmonic-order comparison")
            st.dataframe(clean_dataframe(pd.DataFrame(model_result.get("trials", []))), width="stretch", hide_index=True)
            st.caption("Model maxima")
            st.dataframe(clean_dataframe(pd.DataFrame(model_result.get("maxima", []))), width="stretch", hide_index=True)
        prefix_name = "fourier"
    elif model_result.get("family") == "binary":
        st.plotly_chart(model_lab_binary_plot(model_result, result), width="stretch")
        if st.session_state.get("l1_model_lab_show_time_model", True):
            st.plotly_chart(
                model_lab_time_plot(model_result, result, st.session_state.get("l1_show_model_errors", True)),
                width="stretch",
            )
        info_cols = st.columns(4)
        info_cols[0].metric("Model period", f"{float(model_result['period']):.6g} {result.get('period_unit', '')}")
        info_cols[1].metric("Model", str(model_result.get("model_kind", "")).replace("_", " "))
        summary = model_result.get("summary", {})
        info_cols[2].metric("BIC", f"{float(summary.get('BIC', 0.0)):.5g}")
        info_cols[3].metric("RMS", f"{float(summary.get('rms', 0.0)):.5g}")
        render_binary_orbital_highlight(model_result, result)
        cols = st.columns([1.05, 1.0])
        with cols[0]:
            st.caption("Binary model formula")
            st.code(str(model_result.get("formula", "")), language="text")
            st.caption("Fit parameters")
            st.dataframe(clean_dataframe(pd.DataFrame(model_result.get("parameters", []))), width="stretch", hide_index=True)
        with cols[1]:
            st.caption("Global binary fit summary")
            st.dataframe(clean_dataframe(pd.DataFrame([summary])), width="stretch", hide_index=True)
            st.caption("Model extrema / eclipse phases")
            st.dataframe(clean_dataframe(pd.DataFrame(model_result.get("extrema", []))), width="stretch", hide_index=True)
        prefix_name = "binary"
    elif model_result.get("family") == "binary_assistant":
        st.plotly_chart(model_lab_binary_assistant_plot(model_result, result), width="stretch")
        summary = model_result.get("summary", {})
        info_cols = st.columns(4)
        period_value = model_result.get("period")
        period_label = "" if period_value is None else f"{float(period_value):.6g} {result.get('period_unit', '')}"
        info_cols[0].metric("Folded period", period_label)
        info_cols[1].metric("Morphology", str(summary.get("morphology", "not available")))
        info_cols[2].metric("Min. separation", f"{float(summary.get('minimum_phase_separation', 0.0)):.4g}")
        ratio = summary.get("depth_ratio")
        info_cols[3].metric("Depth ratio", "" if ratio is None else f"{float(ratio):.4g}")
        st.caption("Binary interpretation diagnostics")
        st.dataframe(clean_dataframe(pd.DataFrame(model_result.get("parameters", []))), width="stretch", hide_index=True)
        st.caption("Pedagogical hints")
        for hint in model_result.get("hints", []):
            st.markdown(f"- {hint}")
        prefix_name = "binary_assistant"
    elif model_result.get("family") == "bondi_hoyle":
        st.plotly_chart(model_lab_bondi_hoyle_plot(model_result, result), width="stretch")
        with st.expander("Orbital-flow and validity diagnostics", expanded=True):
            st.plotly_chart(model_lab_bondi_hoyle_diagnostics_plot(model_result), width="stretch")
            if model_result.get("mdot_msun_yr_phase"):
                st.plotly_chart(model_lab_bondi_hoyle_physical_plot(model_result), width="stretch")
        if st.session_state.get("l1_model_lab_show_time_model", True):
            st.plotly_chart(
                model_lab_time_plot(model_result, result, st.session_state.get("l1_show_model_errors", True)),
                width="stretch",
            )
        summary = model_result.get("summary", {})
        info_cols = st.columns(5)
        info_cols[0].metric("Model period", f"{float(model_result['period']):.6g} {result.get('period_unit', '')}")
        info_cols[1].metric("Eccentricity", f"{float(summary.get('eccentricity', 0.0)):.4g}")
        info_cols[2].metric("Validity", str(summary.get("validity_status", "unknown")).upper())
        info_cols[3].metric("BIC", f"{float(summary.get('BIC', 0.0)):.5g}")
        info_cols[4].metric("RMS", f"{float(summary.get('rms', 0.0)):.5g}")
        render_bondi_hoyle_highlight(model_result, result)
        cols = st.columns([1.05, 1.0])
        with cols[0]:
            st.caption("Bondi-Hoyle formulation")
            st.code(str(model_result.get("formula", "")), language="text")
            st.caption("Fit parameters")
            st.dataframe(clean_dataframe(pd.DataFrame(model_result.get("parameters", []))), width="stretch", hide_index=True)
        with cols[1]:
            st.caption("Global Bondi-Hoyle fit summary")
            st.dataframe(clean_dataframe(pd.DataFrame([summary])), width="stretch", hide_index=True)
            st.caption("Observable maxima")
            st.dataframe(clean_dataframe(pd.DataFrame(model_result.get("extrema", []))), width="stretch", hide_index=True)
        comparison_cols = st.columns(2)
        with comparison_cols[0]:
            st.caption("Model comparison")
            st.dataframe(clean_dataframe(pd.DataFrame(model_result.get("model_comparison", []))), width="stretch", hide_index=True)
        with comparison_cols[1]:
            names = summary.get("nonlinear_parameter_names", [])
            correlation = summary.get("correlation_matrix", [])
            st.caption("Local parameter correlation")
            if names and correlation:
                st.dataframe(pd.DataFrame(correlation, index=names, columns=names), width="stretch")
            else:
                st.info("No nonlinear covariance matrix is available for this fit.")
            bootstrap_intervals = summary.get("bootstrap_intervals", {})
            if bootstrap_intervals:
                st.caption("Residual-bootstrap intervals")
                bootstrap_rows = [{"parameter": name, **values} for name, values in bootstrap_intervals.items()]
                st.dataframe(clean_dataframe(pd.DataFrame(bootstrap_rows)), width="stretch", hide_index=True)
        prefix_name = "bondi_hoyle"
    elif model_result.get("family") == "pulse":
        render_barycentric_status(result, pulse_context=True)
        st.plotly_chart(model_lab_pulse_profile_plot(model_result, result), width="stretch")
        if st.session_state.get("l1_model_lab_show_time_model", True):
            st.plotly_chart(
                model_lab_time_plot(model_result, result, st.session_state.get("l1_show_model_errors", True)),
                width="stretch",
            )
        cols_plots = st.columns(2)
        with cols_plots[0]:
            st.plotly_chart(model_lab_pulse_epoch_plot(model_result, result), width="stretch")
        with cols_plots[1]:
            st.plotly_chart(model_lab_pulse_oc_plot(model_result, result), width="stretch")
        summary = model_result.get("summary", {})
        info_cols = st.columns(4)
        info_cols[0].metric("Pulse period", f"{float(model_result['period']):.8g} {result.get('period_unit', '')}")
        info_cols[1].metric("Pulsed fraction", "" if summary.get("peak_to_peak_pulsed_fraction") is None else f"{float(summary['peak_to_peak_pulsed_fraction']):.5g}")
        info_cols[2].metric("Arrivals", f"{int(summary.get('n_arrivals', 0))}")
        info_cols[3].metric("RMS", f"{float(summary.get('rms', 0.0)):.5g}")
        render_pulse_highlight(model_result, result)
        cols = st.columns([1.05, 1.0])
        with cols[0]:
            st.caption("Pulse-shape formula")
            st.code(str(model_result.get("formula", "")), language="text")
            st.caption("Pulse-shape terms")
            st.dataframe(clean_dataframe(pd.DataFrame(model_result.get("terms", []))), width="stretch", hide_index=True)
            if model_result.get("oc_formula"):
                st.caption("Orbital Roemer-delay formula")
                st.code(str(model_result.get("oc_formula", "")), language="text")
                st.caption("Orbital timing parameters")
                st.dataframe(clean_dataframe(pd.DataFrame(model_result.get("oc_parameters", []))), width="stretch", hide_index=True)
        with cols[1]:
            st.caption("Global pulse fit summary")
            st.dataframe(clean_dataframe(pd.DataFrame([summary])), width="stretch", hide_index=True)
            if model_result.get("spin_summary"):
                st.caption("Spin ephemeris (candidate phase connection)")
                st.dataframe(clean_dataframe(pd.DataFrame([model_result.get("spin_summary", {})])), width="stretch", hide_index=True)
            st.caption("Pulse maxima")
            st.dataframe(clean_dataframe(pd.DataFrame(model_result.get("maxima", []))), width="stretch", hide_index=True)
            st.caption("Candidate template phase-zero TOAs")
            st.dataframe(clean_dataframe(pd.DataFrame(model_result.get("arrivals", []))), width="stretch", hide_index=True)
        dl_extra_cols = st.columns(2)
        with dl_extra_cols[0]:
            dataframe_download(
                "Download epoch-folding search",
                pd.DataFrame({
                    "trial_period": model_result.get("trial_period", []),
                    "epoch_folding_statistic": model_result.get("epoch_power", []),
                    "degrees_of_freedom": model_result.get("epoch_dof", []),
                }),
                "pulse_epoch_folding_search.txt",
                "app_download_pulse_epoch_search",
            )
        with dl_extra_cols[1]:
            dataframe_download(
                "Download pulse arrivals",
                pd.DataFrame(model_result.get("arrivals", [])),
                "pulse_arrival_times.txt",
                "app_download_pulse_arrivals",
            )
        prefix_name = "pulse"
    else:
        return
    phase_model_download = {
        "phase": model_result.get("model_phase", []),
        "model_flux": model_result.get("model_flux", []),
    }
    if model_result.get("family") == "bondi_hoyle":
        phase_model_download.update(
            {
                "intrinsic_model_flux": model_result.get("intrinsic_model_flux", []),
                "separation_over_a": model_result.get("separation_phase", []),
                "wind_speed_over_vo": model_result.get("wind_speed_phase", []),
                "orbital_radial_over_vo": model_result.get("orbital_radial_phase", []),
                "orbital_tangential_over_vo": model_result.get("orbital_tangential_phase", []),
                "relative_speed_over_vo": model_result.get("relative_speed_phase", []),
                "mach": model_result.get("mach_phase", []),
                "accretion_radius_over_a": model_result.get("accretion_radius_over_a_phase", []),
                "capture_efficiency": model_result.get("efficiency_phase", []),
                "mdot_msun_yr": model_result.get("mdot_msun_yr_phase", []),
                "luminosity_erg_s": model_result.get("luminosity_erg_s_phase", []),
                "eddington_ratio": model_result.get("eddington_ratio_phase", []),
            }
        )
    dl_cols = st.columns(3)
    with dl_cols[0]:
        dataframe_download(
            "Download model folded data",
            parallel_series_dataframe({
                "phase": model_result.get("phase", []),
                "flux": model_result.get("flux", []),
                "error": model_result.get("error", []),
                "counts": model_result.get("counts", []),
            }),
            f"{prefix_name}_folded_profile.txt",
            f"app_download_{prefix_name}_folded",
        )
    with dl_cols[1]:
        dataframe_download(
            "Download phase model",
            parallel_series_dataframe(phase_model_download),
            f"{prefix_name}_phase_model.txt",
            f"app_download_{prefix_name}_phase_model",
        )
    with dl_cols[2]:
        dataframe_download(
            "Download time-domain model",
            parallel_series_dataframe({
                "time": model_result.get("model_time", []),
                "model_flux": model_result.get("model_time_flux", []),
            }),
            f"{prefix_name}_time_model.txt",
            f"app_download_{prefix_name}_time_model",
        )
