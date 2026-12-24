"""Retour client #22 : annexe automatique depuis un dossier (un sous-dossier par axe)."""
from datetime import date

import pandas as pd
import pytest

from analyser_data.annex_folder import (build_layout, find_date, graph_title, scan_folder, specimen_names)
from analyser_data.multiplot import save_layout
from analyser_data.session import Session


def make_file(path, start="2026-12-24 10:00:00", n=120, amp=1.0):
    t0 = pd.Timestamp(start)
    rows = ["{};{:.3f};{:.3f};{:.2f}".format((t0 + pd.Timedelta(seconds=i)).strftime("%d/%m/%Y %H:%M:%S"),
                                             amp * (i % 10) / 10, 12.0, 25 + i / 100) for i in range(n)]
    path.write_text("\n".join(["Date;I (A);U (V);T (°C)"] + rows) + "\n", encoding="utf-8")


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "Vibrations 2026-12-24"
    for axis in ("Axe X", "Axe Y", "Axe Z"):
        (root / axis).mkdir(parents=True)
        for i in range(3):
            make_file(root / axis / "essai_{}.csv".format(i + 1), amp=i + 1)
    (root / "Axe Z" / "notes.docx").write_text("x")  # pas un fichier de mesure : ignoré
    (root / "vide").mkdir()  # sous-dossier sans fichier : ignoré
    return root


@pytest.mark.parametrize("text, expected", [
    ("Vibrations 2026-12-24", date(2026, 12, 24)),
    ("essai_24-12-2026", date(2026, 12, 24)),
    ("Axe X 24.12.2026", date(2026, 12, 24)),
    ("run20261224", date(2026, 12, 24)),
    ("Mes-_260921-164742", date(2026, 9, 21)),  # fichier Graphtec : AAMMJJ
    ("Axe X", None),
    ("essai_1", None),
])
def test_find_date(text, expected):
    assert find_date(text) == expected


def test_scan_folder_one_group_per_axis(folder):
    groups = scan_folder(folder)
    assert [g.name for g in groups] == ["Axe X", "Axe Y", "Axe Z"]
    assert all(len(g.files) == 3 for g in groups)
    assert all(g.date == date(2026, 12, 24) for g in groups)  # date du dossier parent


def test_scan_folder_without_subfolders(tmp_path):
    make_file(tmp_path / "a.csv")
    groups = scan_folder(tmp_path)
    assert len(groups) == 1 and groups[0].name == "" and len(groups[0].files) == 1
    with pytest.raises(ValueError):
        scan_folder(tmp_path / "nulle_part")
    (tmp_path / "vide").mkdir()
    with pytest.raises(ValueError):
        scan_folder(tmp_path / "vide")


def test_specimen_names_and_titles():
    assert specimen_names("S1\n\n  S2 \nS3;S4") == ["S1", "S2", "S3", "S4"]
    assert graph_title(date(2026, 12, 24), "Axe X", "S1") == "24/12/2026 — Axe X — S1"
    assert graph_title(None, "", "S1") == "S1"


def test_build_annex_one_page_per_axis(folder, tmp_path):
    groups = scan_folder(folder)
    session = Session()
    paths = [p for g in groups for p in g.files]
    loaded, errors = session.load_files(paths)
    assert not errors
    by_path = {m.path: m for m in loaded}
    layout = build_layout(groups, {p: by_path[p] for p in paths}, ["Spécimen A", "Spécimen B"],
                          "Annexe vibrations", "simple")
    titles = [p.title for p in layout.panels]
    assert titles[:3] == ["24/12/2026 — Axe X — Spécimen A", "24/12/2026 — Axe X — Spécimen B",
                          "24/12/2026 — Axe X — essai_3"]  # 3e fichier : pas de nom donné
    assert len(layout.panels) == 9
    assert layout.pages() == [[0, 1, 2], [3, 4, 5], [6, 7, 8]]  # une page par axe
    # Essai simple : V et A seulement
    for panel in layout.panels:
        assert all(session.measurements[k[0]].channel(k[1]).unit in ("V", "A") for k in panel.keys)
    (pdf,) = save_layout(session, layout, None, tmp_path / "annexe.pdf")
    data = pdf.read_bytes()
    assert data.count(b"/Type /Page\n") + data.count(b"/Type /Page ") == 3


def test_new_page_per_axis_even_with_few_files(folder):
    groups = scan_folder(folder)
    for g in groups:
        del g.files[1:]
    session = Session()
    loaded, _errors = session.load_files([g.files[0] for g in groups])
    layout = build_layout(groups, {m.path: m for m in loaded}, [], "", "combined", "portrait")
    assert layout.pages() == [[0], [1], [2]]


def test_example_folder_gives_one_page_per_axis():
    """Dossier d'exemple livré (exemples/annexe) : 3 axes, 3 spécimens, °C + V + A."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "exemples" / "annexe" / "Essai vibrations 24-12-2026"
    groups = scan_folder(root)
    assert [g.name for g in groups] == ["Axe X", "Axe Y", "Axe Z"]
    assert all(len(g.files) == 3 and g.date == date(2026, 12, 24) for g in groups)
    session = Session()
    loaded, errors = session.load_files([p for g in groups for p in g.files])
    assert not errors
    assert {ch.unit for m in loaded for ch in m.channels} == {"°C", "V", "A"}
    layout = build_layout(groups, {m.path: m for m in loaded}, ["S1", "S2", "S3"], "", "combined")
    assert layout.pages() == [[0, 1, 2], [3, 4, 5], [6, 7, 8]]
    assert layout.panels[4].title == "24/12/2026 — Axe Y — S2"
