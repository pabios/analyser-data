"""Annexe automatique depuis un dossier (retour client #22).

Le client range ses fichiers d'essai dans un dossier, avec un sous-dossier par axe (« Axe X »,
« Axe Y », « Axe Z »). L'annexe est créée automatiquement : une page par fichier (spécimen),
titrée « date — axe — spécimen », avec un graphe par grandeur : Température, Tension, Courant
pour un essai combiné ; Tension, Courant pour un essai simple. La date est lue dans le nom
des dossiers (sinon des fichiers, sinon dans la mesure elle-même) ; les noms des spécimens sont
donnés par l'utilisateur, dans l'ordre des fichiers de chaque axe.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .channels import CURRENT, QUANTITY_NAMES, TEMPERATURE, VOLTAGE
from .i18n import _
from .multiplot import MultiLayout, Panel

# Ordre des graphes d'une page : température, tension, courant (puis les autres grandeurs)
_ORDER = [TEMPERATURE, VOLTAGE, CURRENT]

FILE_SUFFIXES = (".csv", ".txt", ".dat", ".tsv", ".gbd", ".xlsx", ".xls")


@dataclass
class AxisGroup:
    """Un sous-dossier (un axe d'essai) et ses fichiers, par ordre de nom."""
    name: str  # nom du dossier (« Axe X ») ; vide : fichiers directement dans le dossier choisi
    files: List[Path] = field(default_factory=list)
    date: Optional[date] = None  # date lue dans le nom du dossier (ou du dossier parent)


def _files_of(folder: Path) -> List[Path]:
    return [p for p in sorted(folder.iterdir(), key=lambda p: p.name.lower())
            if p.is_file() and not p.name.startswith((".", "~$")) and p.suffix.lower() in FILE_SUFFIXES
            and "_fusion" not in p.stem.lower()]


def scan_folder(root) -> List[AxisGroup]:
    """Sous-dossiers contenant des fichiers de mesure (un par axe) ; sans sous-dossier, le dossier
    lui-même. ValueError si aucun fichier de mesure n'est trouvé."""
    root = Path(root)
    if not root.is_dir():
        raise ValueError(_("Dossier introuvable : {}").format(root))
    root_date = find_date(root.name)
    groups = []
    for sub in sorted((p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")),
                      key=lambda p: p.name.lower()):
        files = _files_of(sub)
        if files:
            groups.append(AxisGroup(sub.name, files, find_date(sub.name) or root_date))
    if not groups:
        files = _files_of(root)
        if files:
            groups.append(AxisGroup("", files, root_date))
    if not groups:
        raise ValueError(_("Aucun fichier de mesure (CSV, TXT, DAT, GBD, Excel) dans « {} » ni dans ses "
                           "sous-dossiers.").format(root.name))
    return groups


_DATE_PATTERNS = [
    # 2026-12-24, 2026_12_24, 2026.12.24
    (re.compile(r"(?<!\d)(20\d\d)[-_.](\d{1,2})[-_.](\d{1,2})(?!\d)"), ("y", "m", "d")),
    # 24-12-2026, 24_12_2026, 24.12.2026
    (re.compile(r"(?<!\d)(\d{1,2})[-_.](\d{1,2})[-_.](20\d\d)(?!\d)"), ("d", "m", "y")),
    # 20261224
    (re.compile(r"(?<!\d)(20\d\d)(\d\d)(\d\d)(?!\d)"), ("y", "m", "d")),
    # 261224 (fichiers Graphtec « Mes-_261224-164742 » : AAMMJJ)
    (re.compile(r"(?<!\d)(\d\d)(\d\d)(\d\d)(?!\d)"), ("y2", "m", "d")),
]


def find_date(text: str) -> Optional[date]:
    """Première date valide écrite dans un nom de dossier ou de fichier, sinon None."""
    for pattern, order in _DATE_PATTERNS:
        for match in pattern.finditer(text):
            parts = dict(zip(order, (int(g) for g in match.groups())))
            year = parts.get("y") or 2000 + parts["y2"]
            try:
                return date(year, parts["m"], parts["d"])
            except ValueError:
                continue
    return None


def format_date(value: Optional[date]) -> str:
    return value.strftime("%d/%m/%Y") if value else ""


def specimen_names(text: str) -> List[str]:
    """Noms des spécimens saisis : un par ligne (ou séparés par des « ; »), lignes vides ignorées."""
    names = []
    for line in text.replace(";", "\n").splitlines():
        line = line.strip()
        if line:
            names.append(line)
    return names


def graph_title(day: Optional[date], axis: str, specimen: str) -> str:
    """« 24/12/2026 — Axe X — Spécimen 1 » (sans les parties inconnues)."""
    return " — ".join(part for part in (format_date(day), axis, specimen) if part)


def file_date(path: Path, measurement=None) -> Optional[date]:
    """Date d'un fichier : dans son nom, sinon le début de la mesure."""
    found = find_date(path.stem)
    if found is None and measurement is not None and getattr(measurement, "start", None) is not None:
        found = measurement.start.date()
    return found


def build_layout(groups: Sequence[AxisGroup], measurements: Dict[Path, object], specimens: Sequence[str],
                 title: str = "", test_type: str = "combined", orientation: str = "landscape") -> MultiLayout:
    """Annexe : une page par fichier lu (spécimen), titrée « date — axe — spécimen », avec un
    graphe par grandeur admise par le type d'essai (Température, Tension, Courant pour un essai
    combiné ; Tension, Courant pour un essai simple). ``measurements`` : fichier chargé de chaque
    chemin (les fichiers illisibles sont absents et sautés)."""
    layout = MultiLayout(panels=[], orientation=orientation, title=title, test_type=test_type)
    most = 1
    for group in groups:
        for i, path in enumerate(group.files):
            m = measurements.get(path)
            if m is None:
                continue
            by_quantity: Dict[str, list] = {}
            for ch in m.channels:
                if layout.allows(ch.quantity):
                    by_quantity.setdefault(ch.quantity, []).append((m.name, ch.label))
            if not by_quantity:
                continue
            specimen = specimens[i] if i < len(specimens) else path.stem
            day = group.date or file_date(path, m)
            quantities = sorted(by_quantity, key=lambda q: _ORDER.index(q) if q in _ORDER else len(_ORDER))
            for j, quantity in enumerate(quantities):
                name = _(QUANTITY_NAMES[quantity]) if quantity in QUANTITY_NAMES else quantity
                layout.panels.append(Panel(name, by_quantity[quantity], new_page=j == 0,
                                           page_title=graph_title(day, group.name, specimen) if j == 0 else ""))
            most = max(most, len(quantities))
    layout.per_page = min(most, 8)  # tous les graphes d'un spécimen sur sa page
    if not layout.panels:
        raise ValueError(_("Aucune voie à tracer pour ce type d'essai dans les fichiers du dossier."))
    return layout
