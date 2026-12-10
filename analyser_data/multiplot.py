"""Mise en page multi-graphes sur une page A4 (issue #21).

Plusieurs graphes titrés sur une même page (ex. Température, Tension, Courant) ; chacun contient
les voies choisies, avec sa légende et un axe Y par unité (multi-axes). La grille est recalculée
d'après le nombre de graphes et l'orientation (portrait ou paysage) : l'ensemble tient toujours
sur une page A4, prête à exporter en PDF ou à imprimer telle quelle. Les polices sont réduites
quand les graphes sont nombreux, sans descendre sous une taille lisible à l'impression.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MaxNLocator
from matplotlib.transforms import offset_copy

from . import APP_NAME, __version__
from .channels import QUANTITY_NAMES, normalize_unit
from .export import Key
from .i18n import _
from .plotting import (CurveStyle, PlotSeries, PlotSettings, TimeLocator, _Trace, _default_colors, _default_dash,
                       axis_title, format_axis_time, format_hms, refresh_trace)

A4_SIZES = {"landscape": (11.69, 8.27), "portrait": (8.27, 11.69)}  # pouces
ORIENTATIONS = {"landscape": "Paysage", "portrait": "Portrait"}
MAX_PANELS = 8
MIN_FONT = 7.0  # taille minimale (points) des graduations et légendes, lisible imprimée
RIGHT_AXIS_STEP = 52  # écart (points) entre deux axes Y supplémentaires à droite


@dataclass
class Panel:
    """Un graphe de la page : son titre et ses voies."""
    title: str = ""
    keys: List[Key] = field(default_factory=list)


@dataclass
class MultiLayout:
    """Page A4 multi-graphes : graphes dans l'ordre (lecture ligne par ligne), orientation, titre."""
    panels: List[Panel] = field(default_factory=lambda: [Panel()])
    orientation: str = "landscape"
    title: str = ""
    in_report: bool = True  # ajoutée au rapport PDF
    same_scales: bool = True  # même échelle Y pour une même unité dans tous les graphes (retour client #21)

    def keys(self) -> List[Key]:
        out: List[Key] = []
        for panel in self.panels:
            out += [k for k in panel.keys if k not in out]
        return out

    def is_empty(self) -> bool:
        return not any(panel.keys for panel in self.panels)

    def resize(self, count: int) -> None:
        """Nombre de graphes (1 à MAX_PANELS) : ceux en trop sont retirés, les nouveaux sont vides."""
        count = max(1, min(MAX_PANELS, int(count)))
        del self.panels[count:]
        while len(self.panels) < count:
            self.panels.append(Panel())

    def keep_only(self, available: Sequence[Key]) -> None:
        """Retire les voies qui ne sont plus chargées (fichier fermé, réinitialisation)."""
        allowed = set(available)
        for panel in self.panels:
            panel.keys = [k for k in panel.keys if k in allowed]

    def rename_key(self, old: Key, new: Key) -> None:
        """Voie renommée (conversion d'unité, issue #20) : elle reste dans ses graphes."""
        for panel in self.panels:
            panel.keys = [new if k == old else k for k in panel.keys]


def grid_shape(count: int, orientation: str) -> Tuple[int, int]:
    """(lignes, colonnes) : les graphes sont empilés (même axe du temps) ; au-delà de 3 en paysage
    (4 en portrait), deux colonnes pour que chaque graphe garde une hauteur lisible."""
    count = max(1, count)
    limit = 3 if orientation == "landscape" else 4
    cols = 1 if count <= limit else 2
    return math.ceil(count / cols), cols


def font_sizes(rows: int, cols: int) -> Dict[str, float]:
    """Polices (points) d'après la taille de chaque graphe ; jamais sous MIN_FONT."""
    scale = max(0.0, 1.0 - 0.08 * (rows - 1) - 0.06 * (cols - 1))
    def size(base):
        return max(MIN_FONT, round(base * scale, 1))
    return {"title": max(8.5, round(11 * scale, 1)), "label": size(9), "tick": size(8.5), "legend": size(8.5)}


def default_layout(session, keys: Sequence[Key]) -> MultiLayout:
    """Proposition de départ : un graphe par grandeur des voies cochées (Température, Tension…)."""
    groups: Dict[str, List[Key]] = {}
    for key in keys:
        ch = session.measurements[key[0]].channel(key[1])
        groups.setdefault(ch.quantity, []).append(key)
    panels = [Panel(_(QUANTITY_NAMES[q]) if q in QUANTITY_NAMES else "", list(ks)) for q, ks in groups.items()]
    if len(panels) > MAX_PANELS:  # trop de grandeurs : le reste dans le dernier graphe
        for extra in panels[MAX_PANELS:]:
            panels[MAX_PANELS - 1].keys += extra.keys
        del panels[MAX_PANELS:]
    return MultiLayout(panels=panels or [Panel()])


def axis_groups(series: Sequence[PlotSeries]) -> List[List[PlotSeries]]:
    """Courbes regroupées par grandeur et unité : un axe Y par groupe (V, A, °C…)."""
    groups: Dict[Tuple[str, str], List[PlotSeries]] = {}
    for s in series:
        groups.setdefault((s.quantity, normalize_unit(s.unit or "")), []).append(s)
    return list(groups.values())


class MultiPlot:
    """Dessine une MultiLayout sur une figure ; garde les courbes pour suivre le zoom (aperçu)."""

    def __init__(self, figure: Figure):
        self.figure = figure
        self.time_offset_min = 0.0
        self.percent_axis = False
        self._traces: List[_Trace] = []
        self.panel_axes = []  # axe principal de chaque graphe
        self.axes_by_panel: List[list] = []  # tous les axes Y de chaque graphe
        self.shared_scales: Dict[Tuple[str, str], Tuple[float, float]] = {}  # échelle commune par unité

    def draw(self, session, layout: MultiLayout, view=None, settings: Optional[PlotSettings] = None) -> None:
        from .theme import C

        fig = self.figure
        fig.clear()
        try:
            fig.set_layout_engine("constrained", w_pad=0.08, h_pad=0.08, hspace=0.06, wspace=0.04)
        except AttributeError:  # pragma: no cover - Matplotlib < 3.6
            fig.set_constrained_layout(True)
        self._traces = []
        self.panel_axes = []
        self.axes_by_panel = []
        self.time_offset_min = session.time_offset_min
        self.percent_axis = session.percent_axis
        settings = settings or PlotSettings()
        panels = layout.panels or [Panel()]
        rows, cols = grid_shape(len(panels), layout.orientation)
        fonts = font_sizes(rows, cols)
        legend_rows = max(2, int(fig.get_figheight() * 72 / rows / (fonts["legend"] * 1.9)) - 1)

        # Couleurs calculées sur toutes les voies de la page : une voie garde sa couleur d'un graphe à l'autre
        loaded = {(m.name, ch.label) for m in session.measurements.values() for ch in m.channels}
        all_series = {s.key: s for s in session.series([k for k in layout.keys() if k in loaded])}
        palette = _default_colors(list(all_series.values()))

        if layout.title:
            fig.suptitle(layout.title, fontsize=fonts["title"] + 2, fontweight="bold", color=C["fg"])
        grid = fig.add_gridspec(rows, cols)
        first = None
        bottom_row = {c: max(i // cols for i in range(len(panels)) if i % cols == c) for c in range(cols)}
        for i, panel in enumerate(panels):
            r, c = divmod(i, cols)
            ax = fig.add_subplot(grid[r, c], sharex=first)
            first = first or ax
            self.panel_axes.append(ax)
            series = [all_series[k] for k in dict.fromkeys(panel.keys) if k in all_series]
            axes = self._draw_panel(ax, series, palette, settings, fonts, legend_rows)
            self.axes_by_panel.append(axes)
            if panel.title:
                ax.set_title(panel.title, loc="left", fontsize=fonts["title"], fontweight="bold", color=C["fg"])
            if r == bottom_row[c]:
                ax.set_xlabel(_("Avancement (% de la durée de chaque fichier)") if self.percent_axis
                              else _("Temps (H:MM:SS)"), fontsize=fonts["label"], color=C["fg_soft"])
            else:
                ax.tick_params(axis="x", labelbottom=False)
        if first is not None:
            if self.percent_axis:
                first.xaxis.set_major_formatter(FuncFormatter(lambda v, _pos=None: _("{:g} %").format(round(v, 1))))
                first.xaxis.set_major_locator(MaxNLocator(nbins=8, steps=[1, 2, 2.5, 5, 10]))
            else:
                first.xaxis.set_major_formatter(FuncFormatter(format_axis_time))
                first.xaxis.set_major_locator(TimeLocator(max_ticks=8 if cols == 1 else 5))
            if view is not None and self._traces:
                first.set_xlim(*view)
                self.refresh()
                for axes in self.axes_by_panel:  # échelles Y d'après la période choisie
                    for a in axes:
                        a.relim()
                        a.autoscale_view(scalex=False)
            if layout.same_scales:
                self._share_scales(settings)
            first.callbacks.connect("xlim_changed", lambda _ax: self.refresh())
        fig.text(0.995, 0.003, "{} v{}".format(APP_NAME, __version__), fontsize=6.5, color=C["muted_fg"],
                 ha="right", va="bottom")
        fig.canvas.draw_idle()

    def _draw_panel(self, ax, series, palette, settings, fonts, legend_rows) -> list:
        from .theme import C

        ax.set_facecolor(C["card"])
        ax.grid(True, color=C["muted"], linewidth=0.8)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        if not series:
            ax.set_yticks([])
            ax.spines["right"].set_visible(False)
            ax.text(0.5, 0.5, _("Aucune voie : choisissez-en dans la fenêtre « Multi-graphes A4 »."),
                    transform=ax.transAxes, ha="center", va="center", fontsize=fonts["label"], color=C["muted_fg"])
            ax.tick_params(labelsize=fonts["tick"], labelcolor=C["muted_fg"])
            return [ax]
        groups = axis_groups(series)
        axes, handles = [], []
        for g, group in enumerate(groups):
            target = ax if g == 0 else ax.twinx()
            if g >= 2:
                target.spines["right"].set_position(("outward", RIGHT_AXIS_STEP * (g - 1)))
            target._unit_group = (group[0].quantity, normalize_unit(group[0].unit or ""))
            axes.append(target)
            colors = []
            for s in group:
                style = settings.curves.get(s.key) or CurveStyle(style=_default_dash(max(0, s.color_index)))
                color = style.color or palette.get(s.gid, C["fg"])
                label = style.name or s.label
                if style.absolute and not style.name:
                    label = "|{}|".format(label)
                (line,) = target.plot([], [], color=color, linewidth=style.width, linestyle=style.style,
                                      marker=style.marker or None, markersize=2.5, label=label, zorder=2)
                trace = _Trace(line, s.x, s.y, s.shiftable, s.index_base, absolute=style.absolute)
                refresh_trace(trace, None, self.time_offset_min)
                self._traces.append(trace)
                handles.append(line)
                colors.append(color)
            # Axe de la couleur de sa courbe s'il n'en porte qu'une : on sait quelle courbe le lit
            axis_color = colors[0] if len(set(colors)) == 1 else C["fg_soft"]
            target.set_ylabel(axis_title(group), fontsize=fonts["label"], color=axis_color)
            target.tick_params(axis="y", labelsize=fonts["tick"], labelcolor=axis_color, length=3,
                               color=C["border_strong"])
            for side in ("left", "bottom", "right"):
                target.spines[side].set_color(C["border_strong"])
                target.spines[side].set_linewidth(0.8)
            target.spines["top"].set_visible(False)
            if g > 0:
                target.spines["left"].set_visible(False)
                target.spines["bottom"].set_visible(False)
        if len(groups) == 1:
            ax.spines["right"].set_visible(False)
        ax.tick_params(axis="x", labelsize=fonts["tick"], labelcolor=C["muted_fg"], length=3,
                       color=C["border_strong"])
        # Légende du graphe, à droite des axes Y supplémentaires : jamais sur les courbes (issue #6)
        right = 0 if len(groups) == 1 else RIGHT_AXIS_STEP * (len(groups) - 1) + 6
        anchor = offset_copy(ax.transAxes, fig=ax.figure, x=right + 4, y=0, units="points")
        ncol = math.ceil(len(handles) / legend_rows)
        legend = ax.legend(handles, [h.get_label() for h in handles], loc="upper left", bbox_to_anchor=(1, 1),
                           bbox_transform=anchor, ncol=ncol, fontsize=fonts["legend"], framealpha=0.95,
                           borderaxespad=0.0, handlelength=1.6, columnspacing=1.0)
        frame = legend.get_frame()
        frame.set_edgecolor(C["border"])
        frame.set_linewidth(0.6)
        for text in legend.get_texts():
            text.set_color(C["fg_soft"])
        for a in axes:
            a.relim()
            a.autoscale_view()
        return axes

    def _share_scales(self, settings: PlotSettings) -> None:
        """Même échelle Y (limites et graduations) pour une même unité dans tous les graphes : on
        compare les graphes d'un coup d'œil. Limites °C / %HR fixées dans « Modifier les axes et les
        courbes » reprises telles quelles ; sinon, limites communes d'après les données."""
        from matplotlib.ticker import MultipleLocator
        from .channels import HUMIDITY, TEMPERATURE

        groups: Dict[Tuple[str, str], list] = {}
        for axes in self.axes_by_panel:
            for a in axes:
                unit = getattr(a, "_unit_group", None)
                if unit is not None:
                    groups.setdefault(unit, []).append(a)
        self.shared_scales = {}
        for (quantity, unit), axes in groups.items():
            fixed = settings.y.get(quantity) if quantity in (TEMPERATURE, HUMIDITY) else None
            lows = [a.dataLim.y0 for a in axes if np.isfinite(a.dataLim.y0)]
            highs = [a.dataLim.y1 for a in axes if np.isfinite(a.dataLim.y1)]
            if not lows or not highs:
                continue
            low, high = min(lows), max(highs)
            if fixed is not None and fixed.min is not None:
                low = fixed.min
            if fixed is not None and fixed.max is not None:
                high = fixed.max
            if high <= low:  # valeur constante : petite marge autour
                pad = abs(low) * 0.05 or 1.0
                low, high = low - pad, high + pad
            elif fixed is None or (fixed.min is None and fixed.max is None):
                margin = (high - low) * 0.05
                low, high = low - margin, high + margin
            ticks = MaxNLocator(nbins=6, steps=[1, 2, 2.5, 5, 10]).tick_values(low, high)
            step = float(ticks[1] - ticks[0]) if len(ticks) > 1 else None
            for a in axes:
                a.set_ylim(low, high)
                if step:
                    a.yaxis.set_major_locator(MultipleLocator(step))
            self.shared_scales[(quantity, unit)] = (low, high)

    def refresh(self) -> None:
        """Points visibles recalculés (zoom, déplacement), puis échelles Y ajustées."""
        if not self.panel_axes:
            return
        view = self.panel_axes[0].get_xlim() if self._traces else None
        for trace in self._traces:
            refresh_trace(trace, view, self.time_offset_min)

    def current_view(self):
        return tuple(self.panel_axes[0].get_xlim()) if self.panel_axes and self._traces else None


def layout_figure(session, layout: MultiLayout, view=None, settings=None) -> Figure:
    """Page A4 (orientation de la mise en page) avec tous les graphes."""
    from .theme import C

    fig = Figure(figsize=A4_SIZES.get(layout.orientation, A4_SIZES["landscape"]), facecolor="white")
    FigureCanvasAgg(fig)
    MultiPlot(fig).draw(session, layout, view, settings)
    engine = fig.get_layout_engine()
    if hasattr(engine, "set") and "rect" in engine.get():
        engine.set(rect=(0.02, 0.02, 0.96, 0.96))  # marges d'impression
    return fig


def save_layout(session, layout: MultiLayout, view, path, settings=None, dpi: int = 200) -> Path:
    """Page multi-graphes enregistrée en PDF, PNG ou SVG (selon l'extension), au format A4."""
    path = Path(path)
    fig = layout_figure(session, layout, view, settings)
    fig.savefig(path, dpi=dpi, facecolor="white")
    session.log(_("Page multi-graphes A4 ({}, {} graphe(s)) exportée : {}{}").format(
        _(ORIENTATIONS.get(layout.orientation, "Paysage")).lower(), len(layout.panels), path.name,
        _(" ; période {} → {}").format(format_hms(view[0]), format_hms(view[1]))
        if view is not None and not session.percent_axis else ""))
    return path
