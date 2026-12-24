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


def _annex(folder, specimens, test_type, orientation="landscape"):
    groups = scan_folder(folder)
    session = Session()
    paths = [p for g in groups for p in g.files]
    loaded, errors = session.load_files(paths)
    assert not errors
    by_path = {m.path: m for m in loaded}
    return session, build_layout(groups, {p: by_path[p] for p in paths}, specimens, "Annexe vibrations",
                                 test_type, orientation)


def test_combined_test_one_page_per_specimen_with_t_v_i(folder, tmp_path):
    """Retour #22 : une page par spécimen, graphes Température, Tension, Courant (essai combiné)."""
    session, layout = _annex(folder, ["Spécimen A", "Spécimen B"], "combined")
    assert len(layout.panels) == 27  # 9 fichiers × 3 grandeurs
    assert layout.pages() == [[i, i + 1, i + 2] for i in range(0, 27, 3)]
    assert [p.title for p in layout.panels[:3]] == ["Température", "Tension", "Courant"]
    pages = [layout.panels[i[0]].page_title for i in layout.pages()]
    assert pages[:3] == ["24/12/2026 — Axe X — Spécimen A", "24/12/2026 — Axe X — Spécimen B",
                         "24/12/2026 — Axe X — essai_3"]  # 3e fichier : pas de nom donné
    assert pages[3] == "24/12/2026 — Axe Y — Spécimen A"
    units = [{session.measurements[k[0]].channel(k[1]).unit for k in p.keys} for p in layout.panels[:3]]
    assert units == [{"°C"}, {"V"}, {"A"}]
    paths = save_layout(session, layout, None, tmp_path / "annexe.pdf")
    data = paths[0].read_bytes()
    assert data.count(b"/Type /Page\n") + data.count(b"/Type /Page ") == 9


def test_simple_test_one_page_per_specimen_with_v_i(folder):
    """Essai simple : Tension et Courant seulement, 2 graphes par page, même en portrait."""
    session, layout = _annex(folder, [], "simple", "portrait")
    assert len(layout.panels) == 18
    assert [p.title for p in layout.panels[:2]] == ["Tension", "Courant"]
    assert layout.pages() == [[i, i + 1] for i in range(0, 18, 2)]


def test_page_title_drawn_under_annex_title(folder):
    from matplotlib.figure import Figure
    from analyser_data.multiplot import A4_SIZES, MultiPlot

    session, layout = _annex(folder, ["S1"], "combined")
    layout.report_style = False
    fig = Figure(figsize=A4_SIZES["landscape"])
    MultiPlot(fig).draw(session, layout, page=3)
    assert fig._suptitle.get_text() == "Annexe vibrations\n24/12/2026 — Axe Y — S1"


def test_report_style_header_figures_and_time_axis_on_every_graph(folder):
    """Retour #22 : mise en forme de rapport d'essai (cartouche Date / Axe / Spécimen / Page,
    figures numérotées, graphes encadrés) et axe des abscisses sous chaque graphe."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from analyser_data.multiplot import A4_SIZES, MultiPlot

    session, layout = _annex(folder, ["S1"], "combined")
    assert layout.report_style  # par défaut
    fig = Figure(figsize=A4_SIZES["landscape"])
    FigureCanvasAgg(fig)
    plot = MultiPlot(fig)
    plot.draw(session, layout, page=3)
    fig.canvas.draw()
    assert fig._suptitle is None
    texts = plot.header_texts
    assert "Annexe vibrations" in texts and "24/12/2026" in texts and "Y" in texts and "S1" in texts
    # Retour #22 : ni numéro de page ni nom du logiciel sur les pages ; pas de répétition
    from analyser_data import APP_NAME
    every = texts + [t.get_text() for t in fig.texts]
    assert not any("/ 9" in t or APP_NAME in t or "Page" in t for t in every), every
    assert "Axe Y" not in texts
    assert "Axe : Y" in texts and "Date : 24/12/2026" in texts and "Spécimen : S1" in texts  # sur une ligne
    # Retour #22 : « Courbe n°10 » à la place du titre, au-dessus du graphe
    assert plot.captions == ["Courbe n°10", "Courbe n°11", "Courbe n°12"]
    assert [a.get_title(loc="left") for a in plot.panel_axes] == plot.captions
    # Température : « Température ambiante », sans numéro
    assert plot.panel_axes[0].get_legend().get_texts()[0].get_text() == "Température ambiante"
    for ax in plot.panel_axes:
        assert ax.get_xlabel() == "Temps (H:MM:SS)"
        assert any(t.get_text() for t in ax.get_xticklabels())  # graduations visibles sous chaque graphe
        assert ax.spines["top"].get_visible() and ax.spines["right"].get_visible()  # graphe encadré


def test_one_page_per_specimen_even_with_one_file_per_axis(folder):
    groups = scan_folder(folder)
    for g in groups:
        del g.files[1:]
    session = Session()
    loaded, _errors = session.load_files([g.files[0] for g in groups])
    layout = build_layout(groups, {m.path: m for m in loaded}, [], "", "combined", "portrait")
    assert layout.pages() == [[0, 1, 2], [3, 4, 5], [6, 7, 8]]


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
    assert len(layout.pages()) == 9  # une page par spécimen
    assert layout.panels[12].page_title == "24/12/2026 — Axe Y — S2"
    assert [p.title for p in layout.panels[12:15]] == ["Température", "Tension", "Courant"]


def test_header_without_repetition():
    from analyser_data.multiplot import page_fields, strip_date

    assert page_fields("24/12/2026 — Axe Z — Spécimen 2") == [("Date", "24/12/2026"), ("Axe", "Z"), ("Spécimen", "2")]
    assert page_fields("24/12/2026 — Axe Z — Éprouvette 7")[2] == ("Spécimen", "Éprouvette 7")
    assert page_fields("24/12/2026 — Axe_Y — Specimen 3")[1:] == [("Axe", "Y"), ("Spécimen", "3")]
    assert page_fields("24/12/2026 — Axes — S1")[1] == ("Axe", "Axes")  # pas un préfixe : inchangé
    from analyser_data import i18n
    i18n.set_language("en", save=False)
    try:  # retour #22 : interface en anglais, dossiers « Axe X » -> « Axis: X »
        assert page_fields("24/12/2026 — Axe X — Spécimen 1") == [("Date", "24/12/2026"), ("Axis", "X"),
                                                                  ("Specimen", "1")]
    finally:
        i18n.set_language("fr", save=False)
    assert strip_date("Annexe — Essai vibrations 24-12-2026") == "Annexe — Essai vibrations"
    assert strip_date("Vibrations 2026-12-24") == "Vibrations"
    assert strip_date("Essai 12") == "Essai 12"


def test_legend_above_each_graph(folder):
    """Retour #22 : légende au-dessus du graphe (pas de colonne blanche à droite)."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from analyser_data.multiplot import A4_SIZES, MultiPlot

    session, layout = _annex(folder, ["S1"], "combined")
    fig = Figure(figsize=A4_SIZES["landscape"])
    FigureCanvasAgg(fig)
    plot = MultiPlot(fig)
    plot.draw(session, layout)
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    for ax in plot.panel_axes:
        box = ax.get_legend().get_window_extent(renderer)
        frame = ax.get_window_extent(renderer)
        assert box.y0 >= frame.y1 - 1 and box.x1 <= frame.x1 + 2  # au-dessus, sans dépasser à droite
        assert frame.width > 0.85 * fig.bbox.width  # le graphe prend presque toute la largeur
