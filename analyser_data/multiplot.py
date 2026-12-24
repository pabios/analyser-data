"""Mise en page multi-graphes sur une page A4 (issue #21) et annexe PDF de plusieurs pages (issue #22).

Plusieurs graphes titrés sur une même page (ex. Température, Tension, Courant) ; chacun contient
les voies choisies, avec sa légende et un axe Y par unité (multi-axes). La grille est recalculée
d'après le nombre de graphes et l'orientation (portrait ou paysage) : l'ensemble tient toujours
sur une page A4, prête à exporter en PDF ou à imprimer telle quelle. Les polices sont réduites
quand les graphes sont nombreux, sans descendre sous une taille lisible à l'impression.

Annexe (issue #22) : autant de graphes que voulu, répartis automatiquement sur plusieurs pages A4
(jamais de graphe supprimé ni rapetissé au point d'être illisible), type d'essai « combiné »
(°C, V, A) ou « simple » (V, A), titre de l'annexe repris en tête de chaque page.
Données de même nature (retour client #21) : exprimées dans la même unité (mA et A -> A).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import re
from dataclasses import replace

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MaxNLocator

from . import APP_NAME, __version__
from .channels import (CURRENT, HUMIDITY, QUANTITY_NAMES, TEMPERATURE, VOLTAGE, compatible_units,
                       conversion_factor, normalize_unit)
from .export import Key
from .i18n import _
from .plotting import (CurveStyle, PlotSeries, PlotSettings, TimeLocator, _Trace, _default_colors, _default_dash,
                       axis_title, format_axis_time, format_hms, refresh_trace, set_page_margins,
                       use_constrained_layout)

A4_SIZES = {"landscape": (11.69, 8.27), "portrait": (8.27, 11.69)}  # pouces
ORIENTATIONS = {"landscape": "Paysage", "portrait": "Portrait"}
MAX_PANELS = 60  # annexe : les graphes en trop pour une page passent sur les suivantes
MAX_PER_PAGE = 8
TEST_TYPES = {"free": "Libre (toutes les grandeurs)", "combined": "Essai combiné (°C, V, A)",
              "simple": "Essai simple (V, A)"}
_ALLOWED = {"combined": {TEMPERATURE, VOLTAGE, CURRENT}, "simple": {VOLTAGE, CURRENT}}
MIN_FONT = 7.0  # taille minimale (points) des graduations et légendes, lisible imprimée
RIGHT_AXIS_STEP = 52  # écart (points) entre deux axes Y supplémentaires à droite


@dataclass
class Panel:
    """Un graphe de la page : son titre et ses voies."""
    title: str = ""
    keys: List[Key] = field(default_factory=list)
    new_page: bool = False  # commence une nouvelle page (annexe automatique : une page par spécimen)
    page_title: str = ""  # titre de la page qu'il commence (« 24/12/2026 — Axe X — Spécimen A »)


@dataclass
class MultiLayout:
    """Page A4 multi-graphes : graphes dans l'ordre (lecture ligne par ligne), orientation, titre."""
    panels: List[Panel] = field(default_factory=lambda: [Panel()])
    orientation: str = "landscape"
    title: str = ""
    in_report: bool = True  # ajoutée au rapport PDF
    same_scales: bool = True  # même échelle Y pour une même unité dans tous les graphes (retour client #21)
    same_units: bool = True  # données de même nature dans la même unité (mA et A -> A), retour client #21
    test_type: str = "free"  # TEST_TYPES (issue #22)
    per_page: int = 0  # graphes par page ; 0 : automatique (3 en paysage, 4 en portrait)
    centered: bool = True  # courbes centrées dans chaque graphe, même amplitude d'axe partout (retour #22)
    report_style: bool = True  # mise en forme de rapport d'essai : cadre, cartouche, figures numérotées (#22)

    def allows(self, quantity: str) -> bool:
        """Grandeur admise par le type d'essai (combiné : °C, V, A ; simple : V, A)."""
        allowed = _ALLOWED.get(self.test_type)
        return allowed is None or quantity in allowed

    def page_size(self) -> int:
        if self.per_page:
            return max(1, min(MAX_PER_PAGE, int(self.per_page)))
        return 3 if self.orientation == "landscape" else 4

    def pages(self) -> List[List[int]]:
        """Indices des graphes de chaque page, dans l'ordre ; au moins une page."""
        size = self.page_size()
        pages: List[List[int]] = []
        for i, panel in enumerate(self.panels):
            if not pages or len(pages[-1]) >= size or (panel.new_page and pages[-1]):
                pages.append([])
            pages[-1].append(i)
        return pages or [[0]]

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


# Mise en forme « rapport d'essai » (retour #22) : encre noire, traits fins, fond blanc
REPORT_INK = "#111111"
REPORT_SOFT = "#444444"
REPORT_GRID = "#d4d4d4"
REPORT_MINOR = "#ececec"
REPORT_HEAD = "#eef1f5"
HEADER_IN = 0.78  # hauteur du cartouche (pouces)
_NUMBERED_TEMPERATURE = re.compile(r"^(Température ambiante|Ambient temperature) \d+")
LEGEND_COLUMNS = 4  # légende au-dessus de chaque graphe : 4 voies par ligne au plus
PAGE_MARGIN = 0.012  # cadre de page (fraction de la page)


# Mots déjà écrits dans l'étiquette de la case, en français comme en anglais (dossiers « Axe X »
# même avec l'interface en anglais)
_LABEL_WORDS = {"Axe": ("axe", "axis"), "Spécimen": ("spécimen", "specimen")}


def _without_label(value: str, label: str) -> str:
    """« Axe Z » sous la case Axe -> « Z » ; « Spécimen 2 » sous Spécimen -> « 2 » (retour #22 :
    pas de répétition dans le cartouche), quelle que soit la langue de l'interface."""
    words = set(_LABEL_WORDS.get(label, ())) | {_(label).lower(), label.lower()}
    for word in sorted(words, key=len, reverse=True):
        rest = value[len(word):]
        if value.lower().startswith(word) and rest[:1] in (" ", "_", "-") and rest.strip(" _-"):
            return rest.strip(" _-")
    return value


_DATE_IN_TITLE = re.compile(r"\s*[-—–(]?\s*(?<!\d)(\d{1,2}[-_./]\d{1,2}[-_./](19|20)\d\d|(19|20)\d\d[-_./]\d{1,2}"
                            r"[-_./]\d{1,2})(?!\d)\s*\)?")


def strip_date(title: str) -> str:
    """Titre sans la date (déjà dans la case DATE du cartouche) : « Essai vibrations 24-12-2026 »
    -> « Essai vibrations »."""
    return _DATE_IN_TITLE.sub(" ", title).strip(" -—–_") or title


def page_fields(page_title: str) -> List[Tuple[str, str]]:
    """Cases du cartouche : « 24/12/2026 — Axe X — Spécimen A » -> Date / Axe / Spécimen ;
    sinon une seule case « Objet »."""
    parts = [p.strip() for p in page_title.split("—")] if page_title else []
    if len(parts) == 3 and re.match(r"^\d{2}/\d{2}/\d{4}$", parts[0]):
        return [(_("Date"), parts[0]), (_("Axe"), _without_label(parts[1], "Axe")),
                (_("Spécimen"), _without_label(parts[2], "Spécimen"))]
    return [(_("Objet"), page_title)] if page_title else []


def font_sizes(rows: int, cols: int) -> Dict[str, float]:
    """Polices (points) d'après la taille de chaque graphe ; jamais sous MIN_FONT."""
    scale = max(0.0, 1.0 - 0.08 * (rows - 1) - 0.06 * (cols - 1))
    def size(base):
        return max(MIN_FONT, round(base * scale, 1))
    return {"title": max(8.5, round(11 * scale, 1)), "label": size(9), "tick": size(8.5), "legend": size(8.5)}


def default_layout(session, keys: Sequence[Key], test_type: str = "free") -> MultiLayout:
    """Proposition de départ : un graphe par grandeur des voies cochées (Température, Tension…)."""
    groups: Dict[str, List[Key]] = {}
    for key in keys:
        ch = session.measurements[key[0]].channel(key[1])
        if test_type in _ALLOWED and ch.quantity not in _ALLOWED[test_type]:
            continue
        groups.setdefault(ch.quantity, []).append(key)
    panels = [Panel(_(QUANTITY_NAMES[q]) if q in QUANTITY_NAMES else "", list(ks)) for q, ks in groups.items()]
    if len(panels) > MAX_PANELS:  # trop de grandeurs : le reste dans le dernier graphe
        for extra in panels[MAX_PANELS:]:
            panels[MAX_PANELS - 1].keys += extra.keys
        del panels[MAX_PANELS:]
    order = {TEMPERATURE: 0, VOLTAGE: 1, CURRENT: 2}
    if test_type in _ALLOWED:  # ordre habituel d'une annexe : Température, Tension, Courant
        panels.sort(key=lambda p: order.get(session.measurements[p.keys[0][0]].channel(p.keys[0][1]).quantity, 9))
    return MultiLayout(panels=panels or [Panel()], test_type=test_type)


def _with_unit(label: str, old: str, new: str) -> str:
    """« Channel 4 (mA) » -> « Channel 4 (A) » ; sans unité dans le nom : « I_s1 (A) »."""
    if old and re.search(r"\(\s*{}\s*\)\s*$".format(re.escape(old)), label):
        return re.sub(r"\(\s*{}\s*\)\s*$".format(re.escape(old)), "({})".format(new), label)
    return "{} ({})".format(label, new)


def common_units(series: Sequence[PlotSeries]) -> Dict[str, str]:
    """Unité commune de chaque grandeur convertible (retour client #21) : la plus fréquente parmi
    les voies (à égalité, celle de la première). {grandeur: unité}"""
    counts: Dict[str, Dict[str, int]] = {}
    for s in series:
        unit = normalize_unit(s.unit or "")
        if compatible_units(unit):
            counts.setdefault(s.quantity, {}).setdefault(unit, 0)
            counts[s.quantity][unit] += 1
    return {q: max(units, key=lambda u: (units[u], -list(units).index(u))) for q, units in counts.items()
            if len(units) > 1}


def harmonize(series: Sequence[PlotSeries]) -> Tuple[List[PlotSeries], List[str]]:
    """Voies de même nature exprimées dans la même unité (affichage seulement, données intactes).
    Renvoie les courbes et la liste des conversions faites (« Channel 4 : mA -> A »)."""
    targets = common_units(series)
    out, notes = [], []
    for s in series:
        unit = normalize_unit(s.unit or "")
        target = targets.get(s.quantity)
        try:
            factor = conversion_factor(unit, target) if target and target != unit else None
        except ValueError:  # unités de familles différentes : laissées telles quelles
            factor = None
        if factor is None:
            out.append(s)
            continue
        out.append(replace(s, y=np.asarray(s.y, dtype=float) * factor, unit=target,
                           label=_with_unit(s.label, unit, target)))
        notes.append("{} : {} -> {}".format(s.label, unit, target))
    return out, notes


def axis_groups(series: Sequence[PlotSeries]) -> List[List[PlotSeries]]:
    """Courbes regroupées par grandeur et unité : un axe Y par groupe (V, A, °C…)."""
    groups: Dict[Tuple[str, str], List[PlotSeries]] = {}
    for s in series:
        groups.setdefault((s.quantity, normalize_unit(s.unit or "")), []).append(s)
    return list(groups.values())


def _ranges(series, view, settings, time_offset_min: float) -> Dict[Tuple[str, str], Tuple[float, float]]:
    """Min / max des valeurs de chaque unité sur la période affichée, toutes pages confondues."""
    out: Dict[Tuple[str, str], Tuple[float, float]] = {}
    for s in series:
        y = np.asarray(s.y, dtype=float)
        style = settings.curves.get(s.key)
        if style is not None and style.absolute:
            y = np.abs(y)
        if view is not None:
            x = np.asarray(s.x, dtype=float) + (time_offset_min if s.shiftable else 0.0)
            y = y[(x >= view[0]) & (x <= view[1])]
        y = y[np.isfinite(y)]
        if not len(y):
            continue
        key = (s.quantity, normalize_unit(s.unit or ""))
        low, high = float(y.min()), float(y.max())
        if key in out:
            low, high = min(low, out[key][0]), max(high, out[key][1])
        out[key] = (low, high)
    return out


def _nice_step(span: float) -> Optional[float]:
    """Pas de graduation « rond » (1, 2, 2,5, 5 × 10^n) pour environ 6 graduations."""
    if not (span > 0 and math.isfinite(span)):
        return None
    ticks = MaxNLocator(nbins=6, steps=[1, 2, 2.5, 5, 10]).tick_values(0, span)
    return float(ticks[1] - ticks[0]) if len(ticks) > 1 else None


def _x_range(series, time_offset_min: float):
    """Début et fin de l'axe du temps sur toute l'annexe (même axe X sur toutes les pages)."""
    lows, highs = [], []
    for s in series:
        x = np.asarray(s.x, dtype=float)
        x = x[np.isfinite(x)]
        if len(x):
            offset = time_offset_min if s.shiftable else 0.0
            lows.append(float(x.min()) + offset)
            highs.append(float(x.max()) + offset)
    return (min(lows), max(highs)) if lows else None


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
        self.global_ranges: Dict[Tuple[str, str], Tuple[float, float]] = {}
        self.unit_notes: List[str] = []
        self.page = 0
        self.page_count = 1

    def draw(self, session, layout: MultiLayout, view=None, settings: Optional[PlotSettings] = None,
             page: int = 0) -> None:
        from .theme import C

        fig = self.figure
        fig.clear()
        use_constrained_layout(fig, w_pad=0.08, h_pad=0.08, hspace=0.06, wspace=0.04)
        self._traces = []
        self.panel_axes = []
        self.axes_by_panel = []
        self.time_offset_min = session.time_offset_min
        self.percent_axis = session.percent_axis
        settings = settings or PlotSettings()
        pages = layout.pages()
        self.page_count = len(pages)
        self.page = max(0, min(page, len(pages) - 1))
        panels = [layout.panels[i] for i in pages[self.page] if i < len(layout.panels)] or [Panel()]
        rows, cols = grid_shape(len(panels), layout.orientation)
        fonts = font_sizes(rows, cols)
        legend_rows = max(2, int(fig.get_figheight() * 72 / rows / (fonts["legend"] * 1.9)) - 1)

        # Couleurs calculées sur toutes les voies de la page : une voie garde sa couleur d'un graphe à l'autre
        # Calculées sur toute l'annexe (toutes les pages) : couleurs, unités communes et échelles
        # identiques d'une page à l'autre
        loaded = {(m.name, ch.label) for m in session.measurements.values() for ch in m.channels}
        series = [s for s in session.series([k for k in layout.keys() if k in loaded]) if layout.allows(s.quantity)]
        palette = _default_colors(series)
        self.unit_notes = []
        if layout.same_units:
            series, self.unit_notes = harmonize(series)
        all_series = {s.key: s for s in series}
        self.global_ranges = _ranges(all_series.values(), view, settings, self.time_offset_min)
        # Plage des données de chaque graphe de l'annexe (courbes centrées, même amplitude partout)
        self.panel_ranges = [_ranges([all_series[k] for k in dict.fromkeys(p.keys) if k in all_series], view,
                                     settings, self.time_offset_min) for p in layout.panels]
        self.centered = layout.centered
        x_range = _x_range(all_series.values(), self.time_offset_min)

        page_title = next((p.page_title for p in panels if p.page_title), "")
        self.report_style = layout.report_style
        self.header_texts = []
        self.captions = []
        if layout.report_style:
            fig.set_facecolor("white")
            usable = fig.get_figheight() * (1 - 2 * PAGE_MARGIN) - 0.55
            ratio = HEADER_IN / max(0.5, (usable - HEADER_IN) / rows)
            grid = fig.add_gridspec(rows + 1, cols, height_ratios=[ratio] + [1] * rows)
            head = fig.add_subplot(grid[0, :])
            self._draw_header(head, layout, page_title, fonts)
            grid = grid[1:, :].subgridspec(rows, cols)
        else:
            heading = "\n".join(part for part in (layout.title, page_title) if part)
            if heading:
                fig.suptitle(heading, fontsize=fonts["title"] + 2, fontweight="bold", color=C["fg"])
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
            for a in axes:
                a._panel_index = pages[self.page][i] if i < len(pages[self.page]) else -1
            self.axes_by_panel.append(axes)
            number = (pages[self.page][i] if i < len(pages[self.page]) else i) + 1
            if layout.report_style:
                # Retour #22 : « Courbe n°1 » à la place du titre, au-dessus du graphe, numéroté
                # sur toute l'annexe ; la légende des voies est à droite sur la même ligne
                caption = _("Courbe n°{}").format(number)
                ax.set_title(caption, loc="left", fontsize=fonts["title"], fontweight="bold", color=REPORT_INK)
                self.captions.append(caption)
            elif panel.title:
                ax.set_title(panel.title, loc="left", fontsize=fonts["title"], fontweight="bold", color=C["fg"])
            # Retour #22 : axe des abscisses (graduations et titre) sous chaque graphe
            ax.tick_params(axis="x", labelbottom=True)
            ax.set_xlabel(_("Avancement (% de la durée de chaque fichier)") if self.percent_axis
                          else _("Temps (H:MM:SS)"), fontsize=fonts["label"],
                          color=REPORT_SOFT if layout.report_style else C["fg_soft"])
        if first is not None:
            if self.percent_axis:
                first.xaxis.set_major_formatter(FuncFormatter(lambda v, _pos=None: _("{:g} %").format(round(v, 1))))
                first.xaxis.set_major_locator(MaxNLocator(nbins=8, steps=[1, 2, 2.5, 5, 10]))
            else:
                first.xaxis.set_major_formatter(FuncFormatter(format_axis_time))
                first.xaxis.set_major_locator(TimeLocator(max_ticks=8 if cols == 1 else 5))
            if view is None and x_range is not None and self.page_count > 1:
                view = x_range  # même axe du temps sur toutes les pages de l'annexe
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
        if layout.report_style:
            self._draw_page_frame(layout)
            fig.canvas.draw_idle()
            return
        footer = []  # retour #22 : ni numéro de page ni nom du logiciel sur les pages de l'annexe
        if self.unit_notes:
            footer.append(_("Unités harmonisées : {}").format(", ".join(self.unit_notes)))
        if footer:
            fig.text(0.005, 0.003, "   ·   ".join(footer), fontsize=6.5, color=C["muted_fg"], ha="left",
                     va="bottom", wrap=True)
        fig.canvas.draw_idle()

    def _draw_header(self, head, layout: MultiLayout, page_title: str, fonts) -> None:
        """Cartouche du rapport d'essai : titre de l'annexe sur toute la largeur, puis les cases
        Date / Axe / Spécimen (ou Objet) et Page i / n."""
        from matplotlib.patches import Rectangle

        head.set_axis_off()
        head.set_xlim(0, 1)
        head.set_ylim(0, 1)
        size = fonts["title"]

        def box(x, y, w, h, fill="white"):
            head.add_patch(Rectangle((x, y), w, h, facecolor=fill, edgecolor=REPORT_INK, linewidth=0.8,
                                     clip_on=False))

        def text(x, y, value, **kw):
            item = head.text(x, y, value, va="center", clip_on=True, color=kw.pop("color", REPORT_INK), **kw)
            self.header_texts.append(item.get_text())

        cells = page_fields(page_title)
        title = layout.title or _("Annexe")
        if cells and cells[0][0] == _("Date"):
            title = strip_date(title)  # date déjà dans la case DATE
        if not cells:  # pas de cases : le titre occupe tout le cartouche
            box(0, 0, 1, 1, REPORT_HEAD)
            text(0.012, 0.5, title, fontsize=size + 1.5, fontweight="bold")
            return
        box(0, 0.5, 1, 0.5, REPORT_HEAD)
        text(0.012, 0.75, title, fontsize=size + 1.5, fontweight="bold")
        widths = [0.25, 0.25, 0.5] if len(cells) == 3 else [1.0]
        x = 0.0
        for (label, value), w in zip(cells, widths):
            box(x, 0, w, 0.5)
            # Retour #22 : étiquette et valeur alignées sur une ligne, « Axe : X »
            label_text = head.text(x + 0.008, 0.25, _("{} :").format(label), va="center", fontsize=size,
                                   color=REPORT_SOFT)
            item = head.annotate(value, xy=(1, 0.5), xycoords=label_text, xytext=(4, 0), textcoords="offset points",
                                 va="center", ha="left", fontsize=size, fontweight="bold", color=REPORT_INK)
            item.set_clip_box(head.bbox)
            self.header_texts += [label_text.get_text(), value, "{} {}".format(label_text.get_text(), value)]
            x += w

    def _draw_page_frame(self, layout: MultiLayout) -> None:
        """Cadre de page ; en pied de page, seulement les unités harmonisées s'il y en a (retour #22 :
        ni numéro de page ni nom du logiciel sur les pages de l'annexe)."""
        from matplotlib.patches import Rectangle

        fig = self.figure
        m = PAGE_MARGIN
        fig.patches.append(Rectangle((m * 0.5, m * 0.5), 1 - m, 1 - m, transform=fig.transFigure, fill=False,
                                     edgecolor=REPORT_INK, linewidth=0.9, zorder=-1))
        if self.unit_notes:
            fig.text(m, m * 0.5 + 0.002, _("Unités harmonisées : {}").format(", ".join(self.unit_notes)),
                     fontsize=6.5, color=REPORT_SOFT, ha="left", va="bottom")

    def _draw_panel(self, ax, series, palette, settings, fonts, legend_rows) -> list:
        from .theme import C

        report = getattr(self, "report_style", False)
        ax.set_facecolor("white" if report else C["card"])
        if report:  # graphe encadré, graduations vers l'intérieur, grille fine
            ax.minorticks_on()
            ax.grid(True, which="major", color=REPORT_GRID, linewidth=0.6)
            ax.grid(True, which="minor", color=REPORT_MINOR, linewidth=0.4)
        else:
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
        single_temperature = sum(1 for s in series if s.quantity == TEMPERATURE) == 1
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
                if not style.name and single_temperature:
                    # Retour #22 : « Température ambiante », sans numéro (un seul fichier par graphe)
                    label = _NUMBERED_TEMPERATURE.sub(_("Température ambiante"), label)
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
        if report:
            for a in axes:
                a.tick_params(which="both", direction="in", color=REPORT_INK)
                a.tick_params(which="minor", length=2)
                for side in ("left", "bottom", "right", "top"):
                    a.spines[side].set_color(REPORT_INK)
                    a.spines[side].set_linewidth(0.8)
            ax.spines["top"].set_visible(True)
            ax.spines["right"].set_visible(True)
            ax.tick_params(axis="x", labelcolor=REPORT_INK)
            if len(groups) == 1:
                ax.tick_params(axis="y", which="both", right=True)
                ax.tick_params(axis="x", which="both", top=True)
        # Légende au-dessus du graphe, sur la ligne de son titre, alignée à droite (retour #22 :
        # pas de colonne blanche à droite, le graphe prend toute la largeur) ; jamais sur les courbes
        ncol = min(len(handles), LEGEND_COLUMNS)
        legend = ax.legend(handles, [h.get_label() for h in handles], loc="lower right",
                           bbox_to_anchor=(1, 1.01), bbox_transform=ax.transAxes, ncol=ncol,
                           fontsize=fonts["legend"], frameon=False, borderaxespad=0.0, borderpad=0.1,
                           handlelength=1.6, columnspacing=1.2, handletextpad=0.5)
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
            known = getattr(self, "global_ranges", {}).get((quantity, unit))
            if known is not None:  # toute l'annexe : même échelle sur toutes les pages
                low, high = known
            else:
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
            free = fixed is None or (fixed.min is None and fixed.max is None)
            spans = [r[(quantity, unit)][1] - r[(quantity, unit)][0] for r in getattr(self, "panel_ranges", [])
                     if (quantity, unit) in r]
            if getattr(self, "centered", False) and free and spans:
                # Retour #22 : chaque courbe centrée dans son graphe, avec la même amplitude d'axe
                # (même hauteur, mêmes graduations) dans tous les graphes de l'annexe
                span = max(spans) * 1.2 or (abs(high) * 0.1 or 2.0)
                step = _nice_step(span)
                for a in axes:
                    own = self.panel_ranges[a._panel_index].get((quantity, unit)) \
                        if 0 <= getattr(a, "_panel_index", -1) < len(self.panel_ranges) else None
                    center = (own[0] + own[1]) / 2 if own else (low + high) / 2
                    a.set_ylim(center - span / 2, center + span / 2)
                    a.yaxis.set_major_locator(MultipleLocator(step))
                self.shared_scales[(quantity, unit)] = (-span / 2, span / 2)
                continue
            step = _nice_step(high - low)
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


def layout_figure(session, layout: MultiLayout, view=None, settings=None, page: int = 0) -> Figure:
    """Une page A4 (orientation de la mise en page) avec ses graphes."""
    fig = Figure(figsize=A4_SIZES.get(layout.orientation, A4_SIZES["landscape"]), facecolor="white")
    FigureCanvasAgg(fig)
    MultiPlot(fig).draw(session, layout, view, settings, page=page)
    set_page_margins(fig, (0.02, 0.025, 0.96, 0.955))  # marges d'impression
    return fig


def layout_figures(session, layout: MultiLayout, view=None, settings=None) -> List[Figure]:
    """Toutes les pages de l'annexe."""
    return [layout_figure(session, layout, view, settings, page=i) for i in range(len(layout.pages()))]


def save_layout(session, layout: MultiLayout, view, path, settings=None, dpi: int = 200) -> List[Path]:
    """Annexe enregistrée : PDF (toutes les pages dans un seul document), ou PNG / SVG (une image
    par page : « nom.png », puis « nom_page2.png »…). Renvoie les fichiers écrits."""
    from matplotlib.backends.backend_pdf import PdfPages

    path = Path(path)
    figures = layout_figures(session, layout, view, settings)
    written: List[Path] = []
    if path.suffix.lower() == ".pdf":
        with PdfPages(path) as pdf:
            for fig in figures:
                pdf.savefig(fig, facecolor="white")
            info = pdf.infodict()
            info["Title"] = layout.title or _("Annexe")
            info["Creator"] = "{} v{}".format(APP_NAME, __version__)
        written.append(path)
    else:
        for i, fig in enumerate(figures):
            target = path if i == 0 else path.with_name("{}_page{}{}".format(path.stem, i + 1, path.suffix))
            fig.savefig(target, dpi=dpi, facecolor="white")
            written.append(target)
    session.log(_("Annexe multi-graphes A4 ({}, {} graphe(s), {} page(s)) exportée : {}{}").format(
        _(ORIENTATIONS.get(layout.orientation, "Paysage")).lower(), len(layout.panels), len(figures),
        ", ".join(p.name for p in written),
        _(" ; période {} → {}").format(format_hms(view[0]), format_hms(view[1]))
        if view is not None and not session.percent_axis else ""))
    return written
