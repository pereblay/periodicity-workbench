from __future__ import annotations

import io
from pathlib import Path
import textwrap

from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd
from PIL import Image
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

from ui.common import session_view, PERIODICITY_DECISIONS, REPORT_LOGO_PATH, REPORT_LOGO_WIDTH_PX, clean_dataframe, evidence_period_rows, fit_equation_text, flux_axis_title, flux_is_magnitude, folded_periods_and_parameters, global_fit_summary, pdf_file_name, peaks_dataframe
from ui.outputs import model_parameter_value
from ui.workflow import evidence_text, student_workflow_status
def report_metadata() -> dict[str, str]:
    return {
        "object": str(session_view().get("report_object_name", "")).strip(),
        "student": str(session_view().get("report_student_name", "")).strip(),
        "course": str(session_view().get("report_course", "")).strip(),
        "filename": pdf_file_name(str(session_view().get("report_output_name", ""))),
    }

def report_selected_sections() -> dict[str, bool]:
    return {
        "frequency": True,
        "prewhitening": bool(session_view().get("report_include_prewhitening", True)),
        "tomography": bool(session_view().get("report_include_tomography", False)),
        "model_lab": bool(session_view().get("report_include_model_lab", False)),
    }

def workflow_report_lines() -> list[str]:
    lines = []
    for row in student_workflow_status():
        marker = "COMPLETE" if row["complete"] else "PENDING"
        lines.append(f"[{marker}] {row['step']}: {row['detail']}")
    return lines

def add_wrapped_text(ax, lines: list[str] | str, y_start: float = 0.94, size: int = 10, width: int = 95) -> None:
    if isinstance(lines, str):
        raw_lines = lines.splitlines() or [lines]
    else:
        raw_lines = [str(line) for line in lines]
    y = y_start
    for raw in raw_lines:
        wrapped = textwrap.wrap(raw, width=width) or [""]
        for line in wrapped:
            if y < 0.04:
                return
            ax.text(0.04, y, line, transform=ax.transAxes, fontsize=size, va="top", family="monospace")
            y -= 0.035
        y -= 0.012

def add_text_page(pdf: PdfPages, title: str, lines: list[str] | str) -> None:
    fig = Figure(figsize=(8.27, 11.69))
    ax = fig.subplots()
    ax.axis("off")
    ax.text(0.04, 0.985, title, transform=ax.transAxes, fontsize=17, fontweight="bold", va="top")
    add_wrapped_text(ax, lines, y_start=0.93)
    pdf.savefig(fig, bbox_inches="tight")

def add_frequency_plot_page(pdf: PdfPages, result: dict, include_folded: bool = True) -> None:
    series = result["series"]
    fig = Figure(figsize=(11.69, 8.27))
    axes = fig.subplots(1, 2 if include_folded else 1)
    if not isinstance(axes, np.ndarray):
        axes = np.asarray([axes])
    ax = axes[0]
    ax.plot(series["period"], series["power"], color="#20242a", lw=1.0)
    for peak in result.get("peaks", [])[:10]:
        ax.axvline(float(peak["period"]), color="#2457a6", ls="--", alpha=0.45)
    ax.set_title("Lomb-Scargle periodogram")
    ax.set_xlabel(result.get("period_label", "Period"))
    ax.set_ylabel("Power")
    ax.grid(alpha=0.25)
    if include_folded:
        ax = axes[1]
        phase = np.asarray(series.get("fold_phase", []), dtype=float)
        flux = np.asarray(series.get("fold_flux", []), dtype=float)
        error = np.asarray(series.get("fold_error", []), dtype=float)
        model_phase = np.asarray(series.get("fold_model_phase", []), dtype=float)
        model_flux = np.asarray(series.get("fold_model_flux", []), dtype=float)
        if len(phase):
            ax.errorbar(np.r_[phase, phase + 1], np.r_[flux, flux], yerr=np.r_[error, error], fmt="o", ms=3, color="#20242a", ecolor="#8b93a5", lw=0.7)
        if len(model_phase):
            ax.plot(np.r_[model_phase, model_phase + 1], np.r_[model_flux, model_flux], color="#2457a6", ls=":", lw=1.6)
        ax.set_xlim(0, 2)
        ax.set_title("Folded profile")
        ax.set_xlabel("Phase")
        ax.set_ylabel(flux_axis_title(result))
        ax.grid(alpha=0.25)
        if flux_is_magnitude(result):
            ax.invert_yaxis()
    fig.tight_layout()
    pdf.savefig(fig, bbox_inches="tight")

def add_prewhitening_plot_page(pdf: PdfPages, result: dict) -> None:
    series = result["series"]
    fig = Figure(figsize=(11.69, 8.27))
    axes = fig.subplots(2, 1)
    axes[0].plot(series["period"], series["residual_power"], color="#20242a", lw=1.0)
    axes[0].set_title("Residual Lomb-Scargle after prewhitening")
    axes[0].set_xlabel(result.get("period_label", "Period"))
    axes[0].set_ylabel("Power")
    axes[0].grid(alpha=0.25)
    time = np.asarray(series.get("time", []), dtype=float)
    flux = np.asarray(series.get("flux", []), dtype=float)
    model = np.asarray(series.get("prewhitening_display_model_flux", series.get("prewhitening_model_flux", [])), dtype=float)
    if len(time) and len(model) == len(time):
        axes[1].scatter(time, flux, s=6, color="#20242a", label="Original data")
        axes[1].plot(time, model, color="#2457a6", lw=1.0, label="Model at data")
        axes[1].scatter(time, flux - model, s=6, color="#b13b32", label="Residuals")
    axes[1].set_title("Prewhitening model and residuals")
    axes[1].set_xlabel(result.get("time_label", "Time"))
    axes[1].set_ylabel(flux_axis_title(result))
    axes[1].grid(alpha=0.25)
    axes[1].legend(loc="best", fontsize=8)
    if flux_is_magnitude(result):
        axes[1].invert_yaxis()
    fig.tight_layout()
    pdf.savefig(fig, bbox_inches="tight")

def add_tomography_plot_page(pdf: PdfPages, advanced: dict) -> None:
    fig = Figure(figsize=(11.69, 8.27))
    ax = fig.subplots()
    period = np.asarray(advanced.get("period", []), dtype=float)
    centers = np.asarray(advanced.get("centers", []), dtype=float)
    values = np.asarray(advanced.get("values", []), dtype=float)
    if len(period) and len(centers) and values.size:
        mesh = ax.pcolormesh(period, centers, values, shading="auto", cmap="viridis")
        fig.colorbar(mesh, ax=ax, label=str(advanced.get("metric", "power")))
        if advanced.get("show_best_track", True) and advanced.get("best_period"):
            ax.plot(advanced["best_period"], centers, color="white", lw=1.2, alpha=0.9)
    ax.set_title("Period tomography")
    ax.set_xlabel(advanced.get("period_label", "Period"))
    ax.set_ylabel("Time")
    fig.tight_layout()
    pdf.savefig(fig, bbox_inches="tight")

def add_model_lab_plot_page(pdf: PdfPages, model_result: dict, app_result: dict) -> None:
    fig = Figure(figsize=(11.69, 8.27))
    axes = fig.subplots(1, 2)
    phase = np.asarray(model_result.get("phase", []), dtype=float)
    flux = np.asarray(model_result.get("flux", []), dtype=float)
    error = np.asarray(model_result.get("error", []), dtype=float)
    model_phase = np.asarray(model_result.get("model_phase", []), dtype=float)
    model_flux = np.asarray(model_result.get("model_flux", []), dtype=float)
    if len(phase):
        axes[0].errorbar(np.r_[phase, phase + 1], np.r_[flux, flux], yerr=np.r_[error, error], fmt="o", ms=3, color="#20242a", ecolor="#8b93a5", lw=0.7)
    if len(model_phase):
        axes[0].plot(np.r_[model_phase, model_phase + 1], np.r_[model_flux, model_flux], color="#2457a6", lw=1.4)
    axes[0].set_xlim(0, 2)
    axes[0].set_title("Model laboratory folded fit")
    axes[0].set_xlabel("Phase")
    axes[0].set_ylabel(flux_axis_title(app_result))
    axes[0].grid(alpha=0.25)
    time = np.asarray(model_result.get("model_time", []), dtype=float)
    model_time_flux = np.asarray(model_result.get("model_time_flux", []), dtype=float)
    data_time = np.asarray(app_result.get("series", {}).get("time", []), dtype=float)
    data_flux = np.asarray(app_result.get("series", {}).get("flux", []), dtype=float)
    if len(data_time):
        axes[1].scatter(data_time, data_flux, s=5, color="#20242a", alpha=0.65, label="Data")
    if len(time):
        axes[1].plot(time, model_time_flux, color="#2457a6", lw=1.0, label="Model")
    axes[1].set_title("Time-domain model")
    axes[1].set_xlabel(app_result.get("time_label", "Time"))
    axes[1].set_ylabel(flux_axis_title(app_result))
    axes[1].legend(loc="best", fontsize=8)
    axes[1].grid(alpha=0.25)
    if flux_is_magnitude(app_result):
        axes[0].invert_yaxis()
        axes[1].invert_yaxis()
    fig.tight_layout()
    pdf.savefig(fig, bbox_inches="tight")

def pdf_table_frame(df: pd.DataFrame, columns: list[str] | None = None, max_rows: int = 8) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame({"info": ["Not available."]})
    table = df.copy()
    if columns:
        selected = [column for column in columns if column in table.columns]
        if selected:
            table = table[selected]
    table = table.head(max_rows)
    for column in table.columns:
        table[column] = table[column].map(
            lambda value: ""
            if value is None
            else f"{float(value):.5g}"
            if isinstance(value, (float, int, np.floating, np.integer)) and np.isfinite(float(value))
            else str(value)
        )
    return table

def estimate_text_height(text: str, width: int = 92, line_height: float = 0.023) -> float:
    lines = []
    for raw in str(text).splitlines() or [""]:
        lines.extend(textwrap.wrap(raw, width=width) or [""])
    return min(0.36, 0.07 + line_height * max(1, len(lines)))

def split_report_text(text: str, wrap_width: int = 88, line_budget: int = 10) -> list[str]:
    """Split long report prose into blocks that draw without silent clipping."""
    chunks: list[str] = []
    current: list[str] = []
    used_lines = 0
    for raw in str(text).splitlines() or [""]:
        wrapped_lines = max(1, len(textwrap.wrap(raw, width=wrap_width) or [""]))
        if current and used_lines + wrapped_lines > line_budget:
            chunks.append("\n".join(current))
            current = []
            used_lines = 0
        current.append(raw)
        used_lines += wrapped_lines
    if current:
        chunks.append("\n".join(current))
    return chunks

def draw_wrapped_lines(
    fig: Figure,
    x: float,
    y: float,
    width: float,
    height: float,
    text: str,
    size: float = 8.5,
    wrap_width: int = 92,
    line_gap: float = 0.09,
    paragraph_gap: float = 0.03,
) -> None:
    ax = fig.add_axes([x, y, width, height])
    ax.axis("off")
    cursor = 0.98
    for raw in str(text).splitlines() or [""]:
        for line in textwrap.wrap(raw, width=wrap_width) or [""]:
            if cursor < 0.02:
                return
            ax.text(0.0, cursor, line, transform=ax.transAxes, fontsize=size, va="top")
            cursor -= line_gap
        cursor -= paragraph_gap

def draw_table(fig: Figure, x: float, y: float, width: float, height: float, df: pd.DataFrame, font_size: float = 6.2) -> None:
    ax = fig.add_axes([x, y, width, height])
    ax.axis("off")
    table = pdf_table_frame(df)
    mpl_table = ax.table(
        cellText=table.values,
        colLabels=list(table.columns),
        loc="upper left",
        cellLoc="left",
        colLoc="left",
        bbox=[0.0, 0.0, 1.0, 1.0],
    )
    mpl_table.auto_set_font_size(False)
    mpl_table.set_fontsize(font_size)
    for (row, _), cell in mpl_table.get_celld().items():
        cell.PAD = 0.02
        cell.set_edgecolor("#c9ced8")
        cell.set_linewidth(0.35)
        if row == 0:
            cell.set_facecolor("#eef1f6")
            cell.set_text_props(weight="bold")

class CompactPdfReport:
    def __init__(self, pdf: PdfPages, student: str = "", course: str = "") -> None:
        self.pdf = pdf
        self.student = student or "Not provided"
        self.course = course or "Not provided"
        self.logo: np.ndarray | None = None
        if REPORT_LOGO_PATH.exists():
            with Image.open(REPORT_LOGO_PATH) as source:
                source = source.convert("RGBA")
                logo_height = max(1, round(source.height * REPORT_LOGO_WIDTH_PX / source.width))
                resized = source.resize((REPORT_LOGO_WIDTH_PX, logo_height), Image.Resampling.LANCZOS)
                self.logo = np.asarray(resized)
        self.fig: Figure | None = None
        self.page_decorated = False
        self.y = 0.90
        self.page_has_content = False
        self.new_page()

    def decorate_page(self) -> None:
        assert self.fig is not None
        if self.page_decorated:
            return
        if self.logo is not None:
            page_width_px = int(round(self.fig.get_figwidth() * self.fig.dpi))
            page_height_px = int(round(self.fig.get_figheight() * self.fig.dpi))
            logo_height_px, logo_width_px = self.logo.shape[:2]
            x_offset = page_width_px - logo_width_px - int(round(0.06 * page_width_px))
            y_offset = page_height_px - logo_height_px - int(round(0.022 * page_height_px))
            self.fig.figimage(self.logo, xo=x_offset, yo=y_offset, origin="upper", zorder=20)
        self.fig.add_artist(
            Line2D(
                [0.06, 0.94],
                [0.052, 0.052],
                transform=self.fig.transFigure,
                color="#70757d",
                linewidth=0.65,
            )
        )
        self.fig.text(0.06, 0.027, "12MAST AG2", fontsize=8, color="#30343a", ha="left", va="center")
        self.fig.text(
            0.94,
            0.027,
            f"{self.student} - {self.course}",
            fontsize=8,
            color="#30343a",
            ha="right",
            va="center",
        )
        self.page_decorated = True

    def save_page(self) -> None:
        if self.fig is not None and self.page_has_content:
            self.decorate_page()
            self.pdf.savefig(self.fig)

    def new_page(self) -> None:
        self.save_page()
        self.fig = Figure(figsize=(8.27, 11.69), dpi=100)
        self.page_decorated = False
        self.y = 0.90
        self.page_has_content = False
        self.decorate_page()

    def finish(self) -> None:
        self.save_page()

    def block(self, title: str, height: float, drawer) -> None:
        height = min(height, 0.86)
        if self.y - height < 0.085 and self.page_has_content:
            self.new_page()
        assert self.fig is not None
        top = self.y
        bottom = top - height
        self.fig.text(0.06, top, title, fontsize=12, fontweight="bold", va="top")
        drawer(self.fig, 0.06, bottom + 0.02, 0.88, max(0.04, height - 0.065))
        self.y = bottom - 0.025
        self.page_has_content = True

    def text_block(
        self,
        title: str,
        text: str,
        min_height: float = 0.12,
        size: float = 8.5,
        wrap_width: int = 92,
        line_height: float = 0.023,
        line_gap: float = 0.09,
    ) -> None:
        height = max(min_height, estimate_text_height(text, width=wrap_width, line_height=line_height))
        self.block(title, height, lambda fig, x, y, w, h: draw_wrapped_lines(fig, x, y, w, h, text, size=size, wrap_width=wrap_width, line_gap=line_gap))

    def table_block(self, title: str, df: pd.DataFrame, columns: list[str] | None = None, max_rows: int = 8) -> None:
        table = pdf_table_frame(df, columns=columns, max_rows=max_rows)
        height = min(0.28, 0.065 + 0.026 * (len(table) + 1))
        self.block(title, height, lambda fig, x, y, w, h: draw_table(fig, x, y, w, h, table, font_size=5.8))

def draw_frequency_summary_plot(fig: Figure, x: float, y: float, width: float, height: float, result: dict) -> None:
    series = result["series"]
    ax1 = fig.add_axes([x, y, width * 0.48, height])
    ax1.plot(series["period"], series["power"], color="#20242a", lw=0.9)
    for peak in result.get("peaks", [])[:8]:
        ax1.axvline(float(peak["period"]), color="#2457a6", ls="--", alpha=0.35, lw=0.8)
    ax1.set_title("Lomb-Scargle", fontsize=9)
    ax1.set_xlabel(result.get("period_label", "Period"), fontsize=8)
    ax1.set_ylabel("Power", fontsize=8)
    ax1.tick_params(labelsize=7)
    ax1.grid(alpha=0.22)

    ax2 = fig.add_axes([x + width * 0.53, y, width * 0.47, height])
    phase = np.asarray(series.get("fold_phase", []), dtype=float)
    flux = np.asarray(series.get("fold_flux", []), dtype=float)
    error = np.asarray(series.get("fold_error", []), dtype=float)
    model_phase = np.asarray(series.get("fold_model_phase", []), dtype=float)
    model_flux = np.asarray(series.get("fold_model_flux", []), dtype=float)
    if len(phase):
        ax2.errorbar(np.r_[phase, phase + 1], np.r_[flux, flux], yerr=np.r_[error, error], fmt="o", ms=2.4, color="#20242a", ecolor="#8b93a5", lw=0.45)
    if len(model_phase):
        ax2.plot(np.r_[model_phase, model_phase + 1], np.r_[model_flux, model_flux], color="#2457a6", ls=":", lw=1.2)
    ax2.set_xlim(0, 2)
    ax2.set_title("Folded profile", fontsize=9)
    ax2.set_xlabel("Phase", fontsize=8)
    ax2.set_ylabel(flux_axis_title(result), fontsize=8)
    ax2.tick_params(labelsize=7)
    ax2.grid(alpha=0.22)
    if flux_is_magnitude(result):
        ax2.invert_yaxis()

def draw_prewhitening_summary_plot(fig: Figure, x: float, y: float, width: float, height: float, result: dict) -> None:
    series = result["series"]
    ax1 = fig.add_axes([x, y, width * 0.48, height])
    ax1.plot(series["period"], series["residual_power"], color="#20242a", lw=0.9)
    ax1.set_title("Residual LS", fontsize=9)
    ax1.set_xlabel(result.get("period_label", "Period"), fontsize=8)
    ax1.set_ylabel("Power", fontsize=8)
    ax1.tick_params(labelsize=7)
    ax1.grid(alpha=0.22)

    ax2 = fig.add_axes([x + width * 0.53, y, width * 0.47, height])
    time = np.asarray(series.get("time", []), dtype=float)
    flux = np.asarray(series.get("flux", []), dtype=float)
    model = np.asarray(series.get("prewhitening_display_model_flux", series.get("prewhitening_model_flux", [])), dtype=float)
    if len(time):
        ax2.scatter(time, flux, s=4, color="#20242a", alpha=0.55, label="Data")
    if len(time) and len(model) == len(time):
        ax2.plot(time, model, color="#2457a6", lw=0.8, label="Model")
    ax2.set_title("Model at data", fontsize=9)
    ax2.set_xlabel(result.get("time_label", "Time"), fontsize=8)
    ax2.set_ylabel(flux_axis_title(result), fontsize=8)
    ax2.tick_params(labelsize=7)
    ax2.grid(alpha=0.22)
    ax2.legend(loc="best", fontsize=6)
    if flux_is_magnitude(result):
        ax2.invert_yaxis()

def draw_tomography_summary_plot(fig: Figure, x: float, y: float, width: float, height: float, advanced: dict) -> None:
    ax = fig.add_axes([x, y, width, height])
    period = np.asarray(advanced.get("period", []), dtype=float)
    centers = np.asarray(advanced.get("time", []), dtype=float)
    values = np.asarray(advanced.get("values", []), dtype=float)
    if values.size:
        values = np.where(np.isfinite(values), values, np.nan)
    finite = values[np.isfinite(values)]
    if len(period) and len(centers) and values.size and finite.size:
        vmin = float(np.nanpercentile(finite, 2))
        vmax = float(np.nanpercentile(finite, 98))
        if vmax <= vmin:
            pad = max(abs(vmin) * 0.05, 1e-12)
            vmin -= pad
            vmax += pad
        mesh = ax.pcolormesh(period, centers, values, shading="auto", cmap="viridis", vmin=vmin, vmax=vmax)
        fig.colorbar(mesh, ax=ax, label=str(advanced.get("metric", "power")), fraction=0.025, pad=0.015)
        if advanced.get("show_best_track", True) and advanced.get("best_period"):
            ax.plot(advanced["best_period"], centers, color="white", lw=1.0, alpha=0.9)
    else:
        ax.text(
            0.5,
            0.5,
            advanced.get("message") or "No finite tomogram values for the selected settings.",
            transform=ax.transAxes,
            ha="center",
            va="center",
            fontsize=8,
            color="#5f6673",
        )
    ax.set_title("Period tomography", fontsize=9)
    ax.set_xlabel(advanced.get("period_label", "Period"), fontsize=8)
    ax.set_ylabel("Time", fontsize=8)
    ax.tick_params(labelsize=7)

def draw_model_lab_summary_plot(fig: Figure, x: float, y: float, width: float, height: float, model_result: dict, app_result: dict) -> None:
    ax1 = fig.add_axes([x, y, width * 0.48, height])
    phase = np.asarray(model_result.get("phase", []), dtype=float)
    flux = np.asarray(model_result.get("flux", []), dtype=float)
    error = np.asarray(model_result.get("error", []), dtype=float)
    model_phase = np.asarray(model_result.get("model_phase", []), dtype=float)
    model_flux = np.asarray(model_result.get("model_flux", []), dtype=float)
    if len(phase):
        ax1.errorbar(np.r_[phase, phase + 1], np.r_[flux, flux], yerr=np.r_[error, error], fmt="o", ms=2.4, color="#20242a", ecolor="#8b93a5", lw=0.45)
    if len(model_phase):
        if float(np.nanmax(model_phase) - np.nanmin(model_phase)) <= 1.05:
            plotted_phase = np.r_[model_phase, model_phase + 1]
            plotted_flux = np.r_[model_flux, model_flux]
        else:
            plotted_phase = model_phase
            plotted_flux = model_flux
        ax1.plot(plotted_phase, plotted_flux, color="#2457a6", lw=1.1)
    intrinsic_flux = np.asarray(model_result.get("intrinsic_model_flux", []), dtype=float)
    if len(intrinsic_flux) == len(model_phase) and len(model_phase):
        ax1.plot(model_phase, intrinsic_flux, color="#d97706", lw=0.9, ls="--", label="intrinsic")
        ax1.legend(fontsize=6, loc="best")
    ax1.set_xlim(0, 2)
    ax1.set_title("Folded model", fontsize=9)
    ax1.set_xlabel("Phase", fontsize=8)
    ax1.set_ylabel(flux_axis_title(app_result), fontsize=8)
    ax1.tick_params(labelsize=7)
    ax1.grid(alpha=0.22)

    ax2 = fig.add_axes([x + width * 0.53, y, width * 0.47, height])
    time = np.asarray(model_result.get("model_time", []), dtype=float)
    model_time_flux = np.asarray(model_result.get("model_time_flux", []), dtype=float)
    data_time = np.asarray(app_result.get("series", {}).get("time", []), dtype=float)
    data_flux = np.asarray(app_result.get("series", {}).get("flux", []), dtype=float)
    if len(data_time):
        ax2.scatter(data_time, data_flux, s=4, color="#20242a", alpha=0.55)
    if len(time):
        ax2.plot(time, model_time_flux, color="#2457a6", lw=0.8)
    ax2.set_title("Time-domain model", fontsize=9)
    ax2.set_xlabel(app_result.get("time_label", "Time"), fontsize=8)
    ax2.set_ylabel(flux_axis_title(app_result), fontsize=8)
    ax2.tick_params(labelsize=7)
    ax2.grid(alpha=0.22)
    if flux_is_magnitude(app_result):
        ax1.invert_yaxis()
        ax2.invert_yaxis()

def input_summary_frame(result: dict) -> pd.DataFrame:
    filename = str(session_view().get("app_filename", "Not provided"))
    raw = session_view().get("app_file_bytes")
    fields = session_view().get("app_fields", {})
    series = result.get("series", {})
    time = np.asarray(series.get("time", []), dtype=float)
    flux = np.asarray(series.get("flux", []), dtype=float)
    if raw is not None and is_fits_upload(filename, raw):
        file_type = "FITS table"
    elif raw is not None:
        file_type = "ASCII table"
    else:
        file_type = "Unknown"
    object_name = report_metadata().get("object") or fields.get("target_name") or "Not provided"
    rows = [
        ("Object", object_name),
        ("File", filename),
        ("File type", file_type),
        ("Rows used", result.get("n_points", len(time))),
        ("Baseline", f"{float(result.get('baseline', 0.0)):.6g} {result.get('baseline_unit', '')}"),
        ("Time range", "Not available" if len(time) == 0 else f"{float(np.nanmin(time)):.6g} - {float(np.nanmax(time)):.6g}"),
        ("Flux range", "Not available" if len(flux) == 0 else f"{float(np.nanmin(flux)):.6g} - {float(np.nanmax(flux)):.6g}"),
        ("Error column", "yes" if result.get("has_error_column", True) else "no"),
    ]
    timing = result.get("barycentric_timing", {})
    if timing:
        rows.append(("Barycentric timing", timing.get("status", "not assessed")))
        rows.append(("Timing interpretation", "demonstrative only" if timing.get("demonstrative_only", True) else "barycentric provenance confirmed"))
    target_ra = str(fields.get("target_ra_deg", "")).strip()
    target_dec = str(fields.get("target_dec_deg", "")).strip()
    if target_ra and target_dec:
        rows.append(("Target coordinates", f"RA={target_ra} deg, Dec={target_dec} deg"))
    if file_type == "FITS table":
        rows.extend([
            ("FITS extension", fields.get("fits_extension", "Not recorded")),
            ("Time column", fields.get("fits_time_col", "Not recorded")),
            ("Flux column", fields.get("fits_flux_col", "Not recorded")),
            ("Error column name", fields.get("fits_error_col", "None") or "None"),
        ])
    else:
        rows.extend([
            ("Time column", fields.get("time_col", "Not recorded")),
            ("Flux column", fields.get("flux_col", "Not recorded")),
            ("Error column", fields.get("error_col", "None") or "None"),
        ])
    rows.extend([
        ("Frequency range", f"{fields.get('fmin', 'Not recorded')} - {fields.get('fmax', 'Not recorded')} {result.get('frequency_unit', '')}"),
        ("Min. considered period", f"{fields.get('min_considered_period', 'Not recorded')} {result.get('period_unit', '')}"),
    ])
    return pd.DataFrame(rows, columns=["item", "value"])

def draw_input_overview(fig: Figure, x: float, y: float, width: float, height: float, result: dict) -> None:
    table_width = width * 0.39
    draw_table(
        fig,
        x,
        y,
        table_width,
        height,
        input_summary_frame(result),
        font_size=5.6,
    )
    ax = fig.add_axes([x + table_width + width * 0.055, y, width * 0.555, height])
    series = result.get("series", {})
    time = np.asarray(series.get("time", []), dtype=float)
    flux = np.asarray(series.get("flux", []), dtype=float)
    error = np.asarray(series.get("error", []), dtype=float)
    valid = np.isfinite(time) & np.isfinite(flux)
    if len(error) == len(time):
        valid &= np.isfinite(error)
    time = time[valid]
    flux = flux[valid]
    error = error[valid] if len(error) == len(valid) else np.asarray([], dtype=float)
    if len(time):
        if len(time) > 2500:
            step = int(np.ceil(len(time) / 2500))
            time = time[::step]
            flux = flux[::step]
            error = error[::step] if len(error) else error
        if len(error) and result.get("has_error_column", True):
            ax.errorbar(time, flux, yerr=error, fmt="o", ms=1.9, color="#20242a", ecolor="#9aa2b1", elinewidth=0.35, alpha=0.75)
        else:
            ax.scatter(time, flux, s=5, color="#20242a", alpha=0.72)
    ax.set_title("Original light curve", fontsize=9)
    ax.set_xlabel(result.get("time_label", "Time"), fontsize=8)
    ax.set_ylabel(flux_axis_title(result), fontsize=8)
    ax.tick_params(labelsize=7)
    ax.grid(alpha=0.22)
    if flux_is_magnitude(result):
        ax.invert_yaxis()

def fmt_value(value, digits: int = 5, default: str = "not available") -> str:
    if value is None:
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not np.isfinite(number):
        return default
    return f"{number:.{digits}g}"

def model_lab_pedagogical_hint(model_result: dict) -> str:
    family = model_result.get("family")
    if family == "fourier":
        return (
            "Multi-harmonic Fourier models show how non-sinusoidal profiles can be decomposed into a "
            "fundamental period plus harmonics. Extra harmonics improve shape flexibility, but they should "
            "be justified by a clear reduction in residuals or information criteria."
        )
    if family == "binary":
        model_kind = model_result.get("model_kind")
        if model_kind == "physical_eclipse_toy":
            return (
                "Masses set the orbital scale through Kepler's law, radii and inclination set whether "
                "eclipses occur, and luminosities, surface brightness, limb darkening, and third light "
                "dilute or deepen the eclipses."
            )
        if model_kind == "eccentric_harmonic":
            return (
                "Harmonic eccentric-binary fits are useful to explore asymmetric orbital modulation, but "
                "inclination, radii, and masses require a physical binary model or external constraints."
            )
        return (
            "Depth and width ratios trace relative brightness/radius geometry, while separation away from "
            "0.5 can suggest eccentric geometry or phase-reference effects."
        )
    if family == "binary_assistant":
        return (
            "This assistant is morphological: it highlights minima, phase separation, depth ratio, and possible "
            "half-period ambiguity, but does not derive a unique mass, radius, or inclination solution."
        )
    if family == "bondi_hoyle":
        return (
            "The model uses the full vector wind-orbit relative velocity and reports where analytic BHL assumptions fail. "
            "Count-rate fits remain phenomenological when absorption, hydrodynamic gradients, or transient discs are important."
        )
    if family == "pulse":
        return (
            "Epoch folding refines the pulse period, the profile fit estimates pulse shape and pulsed fraction, "
            "and O-C trends can flag Doppler delays before attempting a physical orbital timing solution."
        )
    return "No pedagogical hint is available for this model family."

def model_lab_report_summary(model_result: dict, app_result: dict) -> str:
    family = model_result.get("family")
    summary = model_result.get("summary", {})
    period_unit = app_result.get("period_unit", "")
    time_unit = app_result.get("baseline_unit", period_unit)
    lines: list[str] = []
    if family == "fourier":
        lines.extend([
            f"Model family: Fourier multi-harmonic",
            f"Model period: {fmt_value(model_result.get('period'), 6)} {period_unit}",
            f"Selected harmonics: {model_result.get('selected_harmonics', 'not available')}",
            f"Selection mode: {str(model_result.get('selection', 'manual')).upper()}",
            f"RMS: {fmt_value(summary.get('rms'))}",
            f"Weighted RMS: {fmt_value(summary.get('weighted_rms'))}",
            f"Reduced chi2: {fmt_value(summary.get('chi2_red'))}",
        ])
        for index, term in enumerate(model_result.get("terms", [])[:6], start=1):
            lines.append(
                f"Term {index}: period={fmt_value(term.get('period'), 6)} {period_unit}, "
                f"amplitude={fmt_value(term.get('amplitude'))}, phase of maximum={fmt_value(term.get('phase_of_max'))}"
            )
        lines.append(f"Pedagogical hint: {model_lab_pedagogical_hint(model_result)}")
    elif family == "binary":
        model_kind = str(model_result.get("model_kind", "")).replace("_", " ")
        lines.extend([
            f"Model family: eclipsing / eccentric binary",
            f"Period: {fmt_value(model_result.get('period'), 6)} {period_unit}",
            f"T0 / reference epoch: {fmt_value(model_result.get('t0'), 6)} {time_unit}",
            f"Model: {model_kind}",
        ])
        if model_result.get("model_kind") == "physical_eclipse_toy":
            lines.extend([
                f"Eccentricity: {fmt_value(summary.get('eccentricity'), 4)}",
                f"Omega: {fmt_value(summary.get('omega_deg'))} deg",
                f"Inclination: {fmt_value(summary.get('inclination_deg'))} deg",
                f"Masses / radii: M1={fmt_value(summary.get('mass1_msun'))} Msun, M2={fmt_value(summary.get('mass2_msun'))} Msun, R1={fmt_value(summary.get('radius1_rsun'))} Rsun, R2={fmt_value(summary.get('radius2_rsun'))} Rsun",
                f"Mass ratio q=M2/M1: {fmt_value(summary.get('mass_ratio_q_m2_over_m1'))}",
                f"Semi-major axis: {fmt_value(summary.get('semi_major_axis_rsun'))} Rsun",
                f"Radii: R1/a={fmt_value(summary.get('radius1_over_a'))}, R2/a={fmt_value(summary.get('radius2_over_a'))}",
                f"Temperature ratio T2/T1: {fmt_value(summary.get('temperature_ratio_t2_over_t1'))}",
                f"Luminosity ratio L2/L1: {fmt_value(summary.get('bolometric_luminosity_ratio_l2_over_l1'))}",
                f"Surface brightness ratio S2/S1: {fmt_value(summary.get('surface_brightness_ratio_s2_over_s1'))}",
                f"Third light fraction: {fmt_value(summary.get('third_light_fraction'))}",
                f"Eclipse geometry: {summary.get('eclipse_possible', 'unknown')}",
                f"Pedagogical hint: {model_lab_pedagogical_hint(model_result)}",
            ])
        elif model_result.get("model_kind") == "eccentric_harmonic":
            lines.extend([
                f"Eccentricity: {fmt_value(summary.get('eccentricity'), 4)}",
                "Inclination: not constrained by this empirical fit",
                "Mass ratio: not constrained by this empirical fit",
                f"Pedagogical hint: {model_lab_pedagogical_hint(model_result)}",
            ])
        else:
            primary_phase = model_parameter_value(model_result, "primary_phase")
            secondary_phase = model_parameter_value(model_result, "secondary_phase")
            primary_depth = model_parameter_value(model_result, "primary_depth")
            secondary_depth = model_parameter_value(model_result, "secondary_depth")
            primary_width = model_parameter_value(model_result, "primary_width_phase")
            secondary_width = model_parameter_value(model_result, "secondary_width_phase")
            lines.extend([
                f"Primary eclipse phase: {fmt_value(primary_phase)}",
                f"Secondary eclipse phase: {fmt_value(secondary_phase)}",
            ])
            if primary_phase is not None and secondary_phase is not None:
                separation = (secondary_phase - primary_phase) % 1.0
                lines.append(f"Eclipse separation: {fmt_value(separation)} in phase; offset from 0.5: {fmt_value(separation - 0.5, 4)}")
            lines.extend([
                f"Primary depth/sign: {fmt_value(primary_depth)}",
                f"Secondary depth/sign: {fmt_value(secondary_depth)}",
            ])
            if primary_depth is not None and abs(primary_depth) > 0.0 and secondary_depth is not None:
                lines.append(f"Depth ratio |secondary/primary|: {fmt_value(abs(secondary_depth / primary_depth))}")
            if primary_width is not None and abs(primary_width) > 0.0 and secondary_width is not None:
                lines.append(f"Width ratio secondary/primary: {fmt_value(secondary_width / primary_width)}")
            lines.extend([
                "Eccentricity: not directly constrained by the empirical eclipse model",
                "Inclination / mass ratio: require a physical binary model such as ellc or external constraints",
                f"Pedagogical hint: {model_lab_pedagogical_hint(model_result)}",
            ])
        if summary.get("BIC") is not None:
            lines.append(f"BIC: {fmt_value(summary.get('BIC'))}")
        if summary.get("rms") is not None:
            lines.append(f"RMS: {fmt_value(summary.get('rms'))}")
    elif family == "binary_assistant":
        lines.extend([
            "Model family: binary interpretation assistant",
            f"Folded period: {fmt_value(model_result.get('period'), 6)} {period_unit}",
            f"T0 / reference epoch: {fmt_value(model_result.get('t0'), 6)} {time_unit}",
            f"Morphology: {summary.get('morphology', 'not available')}",
            f"Minimum separation: {fmt_value(summary.get('minimum_phase_separation'))}",
            f"Separation from 0.5: {fmt_value(summary.get('separation_from_0p5'))}",
            f"Depth ratio: {fmt_value(summary.get('depth_ratio'))}",
            f"Possible half-period ambiguity: {summary.get('half_period_warning', False)}",
            f"Pedagogical hint: {model_lab_pedagogical_hint(model_result)}",
        ])
    elif family == "bondi_hoyle":
        maxima = model_result.get("extrema", [])
        lines.extend([
            "Model family: Bondi-Hoyle wind accretion",
            f"Orbital period: {fmt_value(model_result.get('period'), 6)} {period_unit}",
            f"T0 / periastron epoch: {fmt_value(model_result.get('t0'), 6)} {time_unit}",
            f"Formulation: {summary.get('formulation', 'classical')}",
            f"Calculation mode: {summary.get('normalization_mode', 'normalized')}",
            f"Validity status: {summary.get('validity_status', 'not evaluated')}",
            f"Eccentricity: {fmt_value(summary.get('eccentricity'), 4)}",
            f"Terminal wind ratio w_inf=v_inf/v_o: {fmt_value(summary.get('wind_terminal_ratio', summary.get('wind_speed_ratio')), 4)}",
            f"Wind beta: {fmt_value(summary.get('wind_beta'), 4)}",
            f"Sound speed c_s/v_o: {fmt_value(summary.get('sound_speed_ratio'), 4)}",
            f"Wind launch radius R_donor/a: {fmt_value(summary.get('donor_radius_over_a'))}",
            f"Response model: {summary.get('response_mode', 'none')}",
            f"Response delay: {fmt_value(summary.get('response_delay_phase'), 5)} phase",
            f"Mach range: {fmt_value(summary.get('mach_min'))} to {fmt_value(summary.get('mach_max'))}",
            f"Maximum R_acc/r: {fmt_value(summary.get('accretion_radius_over_r_max'))}",
            f"Maximum capture efficiency: {fmt_value(summary.get('capture_efficiency_max'))}",
        ])
        if summary.get("donor_spectral_type"):
            lines.append(f"Donor preset: {summary.get('donor_spectral_type')} {summary.get('donor_luminosity_class', '')}")
        if summary.get("wind_input_mode") == "v_inf":
            lines.extend([
                f"v_inf: {fmt_value(summary.get('v_inf_km_s'))} km/s",
                f"Masses: M_donor={fmt_value(summary.get('donor_mass_msun'))} Msun, M_compact={fmt_value(summary.get('compact_mass_msun'))} Msun",
                f"Donor radius: {fmt_value(summary.get('donor_radius_rsun'))} Rsun",
                f"Semi-major axis: {fmt_value(summary.get('semi_major_axis_rsun'))} Rsun",
                f"Orbital speed scale: {fmt_value(summary.get('orbital_speed_km_s'))} km/s",
            ])
        if maxima:
            lines.append(f"Model observable maximum phase: {fmt_value(maxima[0].get('phase'))}")
        if summary.get("normalization_mode") == "physical":
            lines.extend([
                f"Donor mass-loss rate: {fmt_value(summary.get('mass_loss_msun_yr'))} Msun/yr",
                f"Maximum accretion rate: {fmt_value(summary.get('mdot_accretion_max_msun_yr'))} Msun/yr",
                f"Maximum luminosity: {fmt_value(summary.get('luminosity_max_erg_s'))} erg/s",
                f"Maximum Eddington ratio: {fmt_value(summary.get('eddington_ratio_max'))}",
            ])
        lines.extend([
            f"Accretion scale/sign: {fmt_value(summary.get('scale'))}",
            f"BIC: {fmt_value(summary.get('BIC'))}",
            f"RMS: {fmt_value(summary.get('rms'))}",
            f"Pedagogical hint: {model_lab_pedagogical_hint(model_result)}",
        ])
        for warning in model_result.get("warnings", []):
            lines.append(f"Validity warning [{warning.get('level')}]: {warning.get('message')}")
        for comparison in model_result.get("model_comparison", []):
            lines.append(
                f"Model comparison {comparison.get('model')}: delta AIC={fmt_value(comparison.get('delta_AIC'))}, "
                f"delta BIC={fmt_value(comparison.get('delta_BIC'))}"
            )
    elif family == "pulse":
        maxima = model_result.get("maxima", [])
        epoch_stat = summary.get("epoch_folding_statistic")
        timing = app_result.get("barycentric_timing", {})
        lines.extend([
            "Model family: pulse-period analysis",
            f"Barycentric timing: {timing.get('status', 'not assessed')}",
            f"Physical timing interpretation: {'demonstrative only' if timing.get('demonstrative_only', True) else 'barycentric provenance confirmed'}",
            f"Best pulse period: {fmt_value(model_result.get('period'), 8)} {period_unit}",
            f"Input period guess: {fmt_value(model_result.get('period_guess'), 8)} {period_unit}",
            f"T0: {fmt_value(model_result.get('t0'), 6)} {time_unit}",
            f"Epoch-folding statistic: {fmt_value(epoch_stat)}",
            f"Epoch-folding dof: {fmt_value(summary.get('epoch_folding_dof'))}",
            f"Single-trial p-value: {fmt_value(summary.get('epoch_single_trial_p'))}",
            f"Trials-corrected analytic FAP: {fmt_value(summary.get('epoch_trials_corrected_fap'))}",
            f"Empirical search FAP: {fmt_value(summary.get('epoch_empirical_fap'))}",
            f"Monte Carlo period uncertainty: {fmt_value(summary.get('period_error_mc'))} {period_unit}",
            f"Period grid resolution: {fmt_value(summary.get('period_grid_resolution'))} {period_unit}; boundary maximum={summary.get('period_best_at_boundary')}",
            f"Pulse arrivals used: {int(summary.get('n_arrivals', 0))}",
            f"Peak-to-peak pulsed fraction: {fmt_value(summary.get('peak_to_peak_pulsed_fraction'))} (MC 16-84% {fmt_value(summary.get('peak_to_peak_pulsed_fraction_p16'))}-{fmt_value(summary.get('peak_to_peak_pulsed_fraction_p84'))})",
            f"Noise-bias-corrected RMS pulsed fraction: {fmt_value(summary.get('rms_pulsed_fraction'))} (MC 16-84% {fmt_value(summary.get('rms_pulsed_fraction_p16'))}-{fmt_value(summary.get('rms_pulsed_fraction_p84'))})",
            f"Pulsed-fraction background: {fmt_value(summary.get('pulsed_fraction_background'))}",
            f"TOA template: {summary.get('template_mode')}",
        ])
        spin_summary = model_result.get("spin_summary", {})
        if spin_summary:
            lines.extend([
                f"Spin model: {spin_summary.get('model')}",
                f"F0: {fmt_value(spin_summary.get('frequency'), 9)} +/- {fmt_value(spin_summary.get('frequency_error'))} cycles/{time_unit}",
                f"F1: {fmt_value(spin_summary.get('frequency_derivative'))} +/- {fmt_value(spin_summary.get('frequency_derivative_error'))} cycles/{time_unit}^2",
                f"Spin residual RMS: {fmt_value(spin_summary.get('rms_time_residual'))} {time_unit}",
                f"Phase connection: {spin_summary.get('phase_connection')}",
            ])
        if maxima:
            lines.append(f"Main pulse maximum phase: {fmt_value(maxima[0].get('phase'))}")
        oc_summary = model_result.get("oc_summary", {})
        if oc_summary:
            lines.append(f"Orbital timing model: {oc_summary.get('model')}; period={fmt_value(oc_summary.get('orbital_period'), 6)} {period_unit}")
            lines.append(f"Projected light-travel time: {fmt_value(oc_summary.get('projected_light_travel_time'))} {time_unit}")
        lines.append("TOA status: candidate template phase-zero times; integer cycle counts are assumed and not independently proven.")
        lines.append(f"Pedagogical hint: {model_lab_pedagogical_hint(model_result)}")
    else:
        lines.append("Model summary is not available for this model family.")
    return "\n".join(lines)

def append_pdf_report(previous_pdf: bytes, current_report_pdf: bytes) -> bytes:
    if PdfReader is None or PdfWriter is None:
        raise RuntimeError("pypdf is required to append a previous PDF report.")
    writer = PdfWriter()
    for pdf_bytes in (previous_pdf, current_report_pdf):
        reader = PdfReader(io.BytesIO(pdf_bytes))
        for page in reader.pages:
            writer.add_page(page)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()

def build_periodicity_pdf_report(result: dict | None, metadata: dict[str, str] | None = None) -> bytes:
    metadata = metadata or report_metadata()
    sections = report_selected_sections()
    advanced = session_view().get("app_advanced_result")
    model_result = session_view().get("app_model_lab_result")
    buffer = io.BytesIO()
    with PdfPages(buffer) as pdf:
        report = CompactPdfReport(pdf, student=metadata["student"], course=metadata["course"])
        title_lines = "\n".join([
            f"Object: {metadata['object'] or 'Not provided'}",
            f"Student: {metadata['student'] or 'Not provided'}",
            f"Course: {metadata['course'] or 'Not provided'}",
            f"Input file: {session_view().get('app_filename', 'Not provided')}",
            f"Application: Periodicity Workbench {APP_VERSION}",
        ])
        report.text_block("Periodicity Workbench Report", title_lines, min_height=0.20)
        if result:
            report.block(
                "Input data overview",
                0.31,
                lambda fig, x, y, w, h: draw_input_overview(fig, x, y, w, h, result),
            )
            report.text_block(
                "Student workflow completion",
                "\n".join(workflow_report_lines()),
                min_height=0.20,
            )
            report.text_block(
                "1. Initial light-curve inspection",
                evidence_text("evidence_lightcurve_appearance") or "PENDING — no student commentary was provided.",
                min_height=0.16,
            )
            report.text_block(
                "2. Bibliographic search and relevant reviews",
                evidence_text("evidence_bibliography_reviews") or "PENDING — no bibliography review was provided.",
                min_height=0.18,
            )
        if result and sections["frequency"]:
            report.block(
                "3. Frequency search plots",
                0.31,
                lambda fig, x, y, w, h: draw_frequency_summary_plot(fig, x, y, w, h, result),
            )
            report.text_block(
                "Folded fit equation",
                fit_equation_text(result.get("fold_fit_terms", []), variable="phase") or "Not available.",
                min_height=0.17,
                size=8.0,
                wrap_width=78,
                line_height=0.036,
                line_gap=0.15,
            )
            folded_terms = result.get("fold_fit_terms", [])
            summary_df = global_fit_summary(folded_terms)
            folded_df = folded_periods_and_parameters(result)
            report.block(
                "Global fit summary and folded parameters",
                0.19,
                lambda fig, x, y, w, h: (
                    draw_table(fig, x, y, w * 0.36, h, pdf_table_frame(summary_df, max_rows=3), font_size=6.0),
                    draw_table(
                        fig,
                        x + w * 0.40,
                        y,
                        w * 0.60,
                        h,
                        pdf_table_frame(
                            folded_df,
                            columns=["role", "period", "frequency_ratio_in_phase", "amplitude", "amplitude_error", "phase_of_max", "rms", "chi2_red"],
                            max_rows=6,
                        ),
                        font_size=5.2,
                    ),
                ),
            )
            report.table_block(
                "Detected peaks",
                peaks_dataframe(result.get("peaks", [])),
                columns=["period", "period_error", "frequency", "frequency_error", "power", "FAP", "type", "window_period"],
                max_rows=8,
            )
            period_lines = evidence_period_rows("l1", "frequency")
            period_summary = "; ".join(
                f"{row['period']}" + (f" +/- {row['error']}" if row.get("error") else "")
                for row in period_lines
            ) or "Not provided"
            decision = str(session_view().get("evidence_periodicity_decision", PERIODICITY_DECISIONS[0]))
            selected_frequency = evidence_text("evidence_frequency_selected") or "Not provided"
            frequency_reason = evidence_text("evidence_frequency_reason", "evidence_frequency_comments") or "PENDING"
            harmonic_analysis = evidence_text("evidence_frequency_harmonics") or "PENDING"
            frequency_evidence = "\n".join([
                f"Periodicity conclusion: {decision}",
                f"Selected frequency: {selected_frequency}",
                f"Adopted period(s): {period_summary}",
                f"Decision and selection rationale: {frequency_reason}",
                f"Possible harmonics: {harmonic_analysis}",
            ])
            report.text_block("3. Frequency-analysis evidence", frequency_evidence, min_height=0.24)
            periodic = decision == PERIODICITY_DECISIONS[1]
            if periodic:
                folded_evidence = "\n".join([
                    f"Folded-profile interpretation: {evidence_text('evidence_folded_comments') or 'PENDING'}",
                    f"Harmonics and ambiguities: {evidence_text('evidence_folded_harmonics') or 'PENDING'}",
                ])
            elif decision in PERIODICITY_DECISIONS[2:]:
                folded_evidence = (
                    f"Not required for the current conclusion: {decision}. "
                    "Any exploratory notes entered by the student follow.\n"
                    f"Profile: {evidence_text('evidence_folded_comments') or 'None'}\n"
                    f"Harmonics: {evidence_text('evidence_folded_harmonics') or 'None'}"
                )
            else:
                folded_evidence = (
                    "PENDING - the student must first decide whether a reliable periodicity can be determined.\n"
                    f"Exploratory profile notes: {evidence_text('evidence_folded_comments') or 'None'}\n"
                    f"Exploratory harmonic notes: {evidence_text('evidence_folded_harmonics') or 'None'}"
                )
            report.text_block("4. Folded-period study", folded_evidence, min_height=0.18)
        if result and sections["prewhitening"] and result.get("has_prewhitening"):
            report.block(
                "Voluntary extension - iterative prewhitening",
                0.30,
                lambda fig, x, y, w, h: draw_prewhitening_summary_plot(fig, x, y, w, h, result),
            )
            report.text_block(
                "Prewhitening fit equation",
                fit_equation_text(result.get("prewhitening_terms", []), variable="t_shifted") or "Not available.",
                min_height=0.17,
                size=8.0,
                wrap_width=78,
                line_height=0.036,
                line_gap=0.15,
            )
            report.table_block(
                "Prewhitening steps",
                clean_dataframe(pd.DataFrame(result.get("prewhitening_terms", []))),
                columns=["label", "main_period", "period_error", "frequency", "frequency_error", "amplitude", "amplitude_error", "rms"],
                max_rows=7,
            )
            report.table_block(
                "Remaining LS peaks after prewhitening",
                peaks_dataframe(result.get("residual_peaks", [])),
                columns=["period", "period_error", "frequency", "frequency_error", "FAP", "type"],
                max_rows=7,
            )
            prewhitening_evidence = (
                f"Periods used: {session_view().get('evidence_prewhitening_periods', 'Not provided.')}\n"
                f"{session_view().get('evidence_prewhitening_comments', 'No comments provided.')}"
            )
            report.text_block("Voluntary prewhitening evidence", prewhitening_evidence, min_height=0.14)
        if result:
            final_evidence = "\n".join([
                f"Final review: {evidence_text('evidence_final_review') or 'PENDING'}",
                f"Comparison with the bibliography: {evidence_text('evidence_final_literature_comparison') or 'PENDING'}",
            ])
            report.text_block("5. Final assessment", final_evidence, min_height=0.21)
        if sections["tomography"] and advanced:
            report.block(
                "Voluntary extension — period tomography",
                0.32,
                lambda fig, x, y, w, h: draw_tomography_summary_plot(fig, x, y, w, h, advanced),
            )
            tomography_text = "\n".join([
                f"Method: {advanced.get('method_label', advanced.get('method', 'Not available'))}",
                f"Window width: {session_view().get('evidence_tomography_window_width', advanced.get('window_width', 'Not provided'))}",
                f"Window step: {session_view().get('evidence_tomography_window_step', advanced.get('window_step', 'Not provided'))}",
                f"Comments: {session_view().get('evidence_tomography_comments', 'No comments provided.')}",
            ])
            report.text_block("Voluntary tomography evidence", tomography_text, min_height=0.16)
        if result and sections["model_lab"] and model_result:
            report.block(
                "Voluntary extension — one Model Laboratory model",
                0.30,
                lambda fig, x, y, w, h: draw_model_lab_summary_plot(fig, x, y, w, h, model_result, result),
            )
            formula = str(model_result.get("formula", fit_equation_text(model_result.get("terms", []), variable="phase") or "Not available."))
            report.text_block(
                "Model formula",
                f"Model family: {model_result.get('family', 'Not available')}\n{formula}",
                min_height=0.19,
                size=8.0,
                wrap_width=78,
                line_height=0.036,
                line_gap=0.15,
            )
            summary_chunks = split_report_text(model_lab_report_summary(model_result, result), wrap_width=88, line_budget=10)
            for chunk_index, summary_chunk in enumerate(summary_chunks):
                report.text_block(
                    "Model laboratory summary" if chunk_index == 0 else "Model laboratory summary (continued)",
                    summary_chunk,
                    min_height=0.30,
                    size=8.0,
                    wrap_width=88,
                    line_height=0.027,
                    line_gap=0.055,
                )
            report.text_block(
                "Single-model justification",
                str(session_view().get("evidence_model_lab_comments", "No comments provided.")),
                min_height=0.13,
            )
        report.finish()
    return buffer.getvalue()
