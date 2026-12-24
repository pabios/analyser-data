"""Issue #21 : plusieurs graphes titrés sur une page A4 (portrait / paysage), un axe Y par unité."""
import pandas as pd
import pytest

from analyser_data.loader import load_measurement
from analyser_data.multiplot import (A4_SIZES, MAX_PANELS, MAX_PER_PAGE, MIN_FONT, MultiLayout, Panel, default_layout, font_sizes,
                                     grid_shape, layout_figure, save_layout)
from analyser_data.report import build_report
from analyser_data.session import Session


def make_file(path, n=600):
    t0 = pd.Timestamp("2026-12-10 10:00:00")
    rows = ["{};{:.3f};{:.3f};{:.2f};{:.1f}".format(
        (t0 + pd.Timedelta(seconds=i)).strftime("%d/%m/%Y %H:%M:%S"), 2.5 + (i % 10) / 100, 1.2, 12.0 - i / 1000,
        25 + i / 100) for i in range(n)]
    path.write_text("\n".join(["Date;I1 (A);I2 (A);U (V);T (°C)"] + rows) + "\n", encoding="utf-8")


@pytest.fixture
def session(tmp_path):
    make_file(tmp_path / "essai.csv")
    s = Session()
    s.add_measurements([load_measurement(tmp_path / "essai.csv")])
    return s


def all_keys(session):
    return [(m.name, c.label) for m in session.measurements.values() for c in m.channels]


def key_of(session, start):
    return next(k for k in all_keys(session) if k[1].startswith(start))


def test_grid_follows_count_and_orientation():
    assert grid_shape(1, "landscape") == (1, 1)
    assert grid_shape(2, "landscape") == (2, 1)  # 50 % / 50 % en hauteur (exemple du ticket)
    assert grid_shape(3, "landscape") == (3, 1)
    assert grid_shape(4, "landscape") == (2, 2)
    assert grid_shape(4, "portrait") == (4, 1)
    assert grid_shape(5, "portrait") == (3, 2)
    assert grid_shape(MAX_PER_PAGE, "landscape") == (4, 2)


def test_fonts_never_below_readable_size():
    for rows in range(1, 5):
        for cols in (1, 2):
            sizes = font_sizes(rows, cols)
            assert min(sizes.values()) >= MIN_FONT
    assert font_sizes(1, 1)["tick"] > font_sizes(4, 2)["tick"]


def test_default_layout_one_graph_per_quantity(session):
    layout = default_layout(session, all_keys(session))
    assert [p.title for p in layout.panels] == ["Courant", "Tension", "Température"]
    assert len(layout.panels[0].keys) == 2
    assert default_layout(session, []).panels == [Panel()]


def test_resize_keep_only_and_rename(session):
    i1, u = key_of(session, "I1"), key_of(session, "U")
    layout = MultiLayout([Panel("A", [i1, u])])
    layout.resize(3)
    assert len(layout.panels) == 3 and layout.panels[2].keys == []
    layout.resize(99)
    assert len(layout.panels) == MAX_PANELS
    layout.resize(1)
    assert [p.title for p in layout.panels] == ["A"]
    layout.rename_key(i1, ("essai.csv", "I1 (mA)"))
    assert layout.panels[0].keys[0] == ("essai.csv", "I1 (mA)")
    layout.keep_only([u])
    assert layout.panels[0].keys == [u]


def fits_in_page(fig):
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    width, height = fig.bbox.width, fig.bbox.height
    for ax in fig.axes:
        box = ax.get_tightbbox(renderer)
        if not (box.x0 >= -1 and box.y0 >= -1 and box.x1 <= width + 1 and box.y1 <= height + 1):
            return False
    return True


@pytest.mark.parametrize("orientation", ["landscape", "portrait"])
@pytest.mark.parametrize("count", [1, 2, 3, 4, 6, 8])
def test_whole_page_fits_a4(session, orientation, count):
    keys = all_keys(session)
    layout = MultiLayout([Panel("Graphe {}".format(i + 1), keys[: 1 + i % len(keys)]) for i in range(count)],
                         orientation=orientation, title="Essai thermique - Banc 1")
    fig = layout_figure(session, layout)
    assert tuple(fig.get_size_inches()) == pytest.approx(A4_SIZES[orientation])
    assert fits_in_page(fig)  # titres, axes et légendes : rien ne déborde de la page


def test_one_y_axis_per_unit_and_titles(session):
    from matplotlib.figure import Figure
    from analyser_data.multiplot import MultiPlot

    layout = MultiLayout([Panel("Suivi Électrique & Thermique",
                                [key_of(session, "T"), key_of(session, "U"), key_of(session, "I1"),
                                 key_of(session, "I2")]),
                          Panel("Vide", [])])
    plot = MultiPlot(Figure(figsize=A4_SIZES["landscape"]))
    plot.draw(session, layout)
    axes = plot.axes_by_panel[0]
    assert len(axes) == 3  # °C, V, A (les deux courants partagent leur axe)
    assert [a.get_ylabel() for a in axes] == ["Température (°C)", "Tension (V)", "Courant (A)"]
    assert plot.panel_axes[0].get_title(loc="left") == "Figure 1 — Suivi Électrique & Thermique"
    assert len(plot.panel_axes[0].get_legend().get_texts()) == 4
    assert len(plot.axes_by_panel[1]) == 1  # graphe sans voie : un message, pas d'erreur


def test_zoomed_period_and_shared_time_axis(session):
    from matplotlib.figure import Figure
    from analyser_data.multiplot import MultiPlot

    layout = MultiLayout([Panel("A", [key_of(session, "U")]), Panel("B", [key_of(session, "T")])])
    plot = MultiPlot(Figure(figsize=A4_SIZES["portrait"]))
    plot.draw(session, layout, view=(2.0, 4.0))
    assert plot.current_view() == pytest.approx((2.0, 4.0))
    assert plot.panel_axes[1].get_xlim() == pytest.approx((2.0, 4.0))  # même axe du temps
    t_axis = plot.axes_by_panel[1][0]
    low, high = t_axis.get_ylim()
    assert low > 25 + 100 / 100 and high < 25 + 260 / 100  # échelle Y d'après la période choisie


def test_save_layout_and_report_page(session, tmp_path):
    layout = default_layout(session, all_keys(session))
    (pdf,) = save_layout(session, layout, None, tmp_path / "page.pdf")
    assert pdf.stat().st_size > 5000
    assert any("Annexe multi-graphes A4" in text for _t, text in session.journal)
    (png,) = save_layout(session, layout, (1, 5), tmp_path / "page.png", dpi=60)
    assert png.read_bytes()[:4] == b"\x89PNG"

    without = build_report(session, all_keys(session), None, tmp_path / "r1.pdf")
    with_page = build_report(session, all_keys(session), None, tmp_path / "r2.pdf", layout=layout)

    def pages(path):
        return path.read_bytes().count(b"/Type /Page\n") + path.read_bytes().count(b"/Type /Page ")

    assert pages(with_page) == pages(without) + 1
    empty = MultiLayout([Panel("Rien", [])])
    assert pages(build_report(session, all_keys(session), None, tmp_path / "r3.pdf", layout=empty)) == pages(without)


def test_same_unit_same_scale_in_every_graph(session):
    """Retour client #21 : une même unité garde la même échelle Y d'un graphe à l'autre."""
    from matplotlib.figure import Figure
    from analyser_data.multiplot import MultiPlot

    i1, i2, u, t = key_of(session, "I1"), key_of(session, "I2"), key_of(session, "U"), key_of(session, "T")
    layout = MultiLayout([Panel("A", [i1, u]), Panel("B", [i2]), Panel("C", [t, i2])], centered=False)
    plot = MultiPlot(Figure(figsize=A4_SIZES["landscape"]))
    plot.draw(session, layout)
    current = [a for axes in plot.axes_by_panel for a in axes if a.get_ylabel() == "Courant (A)"]
    assert len(current) == 3
    limits = {tuple(round(v, 9) for v in a.get_ylim()) for a in current}
    assert len(limits) == 1  # I1 (≈ 2,5 A) et I2 (1,2 A) : même échelle partout
    low, high = limits.pop()
    assert low < 1.2 and high > 2.59
    ticks = {tuple(round(v, 9) for v in a.yaxis.get_major_locator().tick_values(low, high)) for a in current}
    assert len(ticks) == 1  # mêmes graduations
    assert ("courant", "A") in plot.shared_scales

    layout.same_scales = False  # case décochée : chaque graphe à sa propre échelle
    plot.draw(session, layout)
    current = [a for axes in plot.axes_by_panel for a in axes if a.get_ylabel() == "Courant (A)"]
    assert len({tuple(round(v, 9) for v in a.get_ylim()) for a in current}) > 1


def test_fixed_temperature_limits_are_kept(session):
    from matplotlib.figure import Figure
    from analyser_data.multiplot import MultiPlot
    from analyser_data.plotting import PlotSettings
    from analyser_data.channels import TEMPERATURE

    settings = PlotSettings()
    settings.y_axis(TEMPERATURE).min = 0
    settings.y_axis(TEMPERATURE).max = 50
    layout = MultiLayout([Panel("A", [key_of(session, "T")]), Panel("B", [key_of(session, "U"), key_of(session, "T")])])
    plot = MultiPlot(Figure(figsize=A4_SIZES["portrait"]))
    plot.draw(session, layout, settings=settings)
    temps = [a for axes in plot.axes_by_panel for a in axes if a.get_ylabel() == "Température (°C)"]
    assert [a.get_ylim() for a in temps] == [(0, 50), (0, 50)]


def test_png_image_for_a_report(session, tmp_path):
    from PIL import Image

    layout = default_layout(session, all_keys(session))
    (png,) = save_layout(session, layout, None, tmp_path / "page.png")
    with Image.open(png) as image:  # A4 paysage à 200 dpi : net une fois inséré dans un rapport
        assert image.size == (2338, 1654)


# ---------------------------------------------------------------- issue #22 : annexe PDF multipage

def pdf_pages(path):
    data = path.read_bytes()
    return data.count(b"/Type /Page\n") + data.count(b"/Type /Page ")


@pytest.mark.parametrize("orientation, per_page, count, expected", [
    ("landscape", 0, 7, 3),  # auto : 3 graphes par page en paysage
    ("portrait", 0, 9, 3),  # auto : 4 par page en portrait
    ("portrait", 2, 5, 3),
    ("landscape", 8, 8, 1),
])
def test_annex_spreads_graphs_over_pages(session, tmp_path, orientation, per_page, count, expected):
    keys = all_keys(session)
    layout = MultiLayout([Panel("G{}".format(i + 1), [keys[i % len(keys)]]) for i in range(count)],
                         orientation=orientation, per_page=per_page, title="Annexe B")
    pages = layout.pages()
    assert len(pages) == expected
    assert sorted(i for page in pages for i in page) == list(range(count))  # aucun graphe perdu
    (pdf,) = save_layout(session, layout, None, tmp_path / "annexe.pdf")
    assert pdf_pages(pdf) == expected
    from analyser_data.multiplot import layout_figures

    for fig in layout_figures(session, layout):
        assert fits_in_page(fig)
    titles = [ax.get_title(loc="left") for fig in layout_figures(session, layout) for ax in fig.axes if
              ax.get_title(loc="left")]
    # titres saisis, dans l'ordre, numérotés comme les figures d'un rapport d'essai
    assert titles == ["Figure {} — G{}".format(i + 1, i + 1) for i in range(count)]


def test_annex_images_one_per_page(session, tmp_path):
    keys = all_keys(session)
    layout = MultiLayout([Panel("G{}".format(i), [keys[0]]) for i in range(5)], orientation="landscape")
    written = save_layout(session, layout, None, tmp_path / "annexe.png", dpi=40)
    assert [p.name for p in written] == ["annexe.png", "annexe_page2.png"]


def test_test_types_filter_quantities(session):
    from matplotlib.figure import Figure
    from analyser_data.multiplot import MultiPlot

    keys = all_keys(session)
    simple = default_layout(session, keys, "simple")
    assert [p.title for p in simple.panels] == ["Tension", "Courant"]  # pas de température
    combined = default_layout(session, keys, "combined")
    assert [p.title for p in combined.panels] == ["Température", "Tension", "Courant"]
    # Une voie °C laissée dans un graphe d'essai simple n'est pas tracée
    layout = MultiLayout([Panel("A", [key_of(session, "T"), key_of(session, "U")])], test_type="simple")
    plot = MultiPlot(Figure(figsize=A4_SIZES["landscape"]))
    plot.draw(session, layout)
    assert [a.get_ylabel() for a in plot.axes_by_panel[0]] == ["Tension (V)"]


def test_same_scale_on_every_page(session):
    from matplotlib.figure import Figure
    from analyser_data.multiplot import MultiPlot

    i1, i2 = key_of(session, "I1"), key_of(session, "I2")
    layout = MultiLayout([Panel("A", [i1]), Panel("B", [i2])], per_page=1, centered=False)
    limits = []
    for page in range(2):
        plot = MultiPlot(Figure(figsize=A4_SIZES["landscape"]))
        plot.draw(session, layout, page=page)
        limits.append(plot.axes_by_panel[0][0].get_ylim())
    assert limits[0] == pytest.approx(limits[1])


def test_same_nature_same_unit(session):
    """Retour client #21 : des données de même nature sont exprimées dans la même unité."""
    from matplotlib.figure import Figure
    from analyser_data.multiplot import MultiPlot

    i1, i2 = key_of(session, "I1"), key_of(session, "I2")
    session.convert_unit(i2, "mA")  # I2 en mA, I1 en A
    i2 = key_of(session, "I2")
    layout = MultiLayout([Panel("A", [i1, i2]), Panel("B", [i1])])
    plot = MultiPlot(Figure(figsize=A4_SIZES["landscape"]))
    plot.draw(session, layout)
    assert [a.get_ylabel() for a in plot.axes_by_panel[0]] == ["Courant (A)"]  # un seul axe
    texts = [t.get_text() for t in plot.panel_axes[0].get_legend().get_texts()]
    assert texts[1].endswith("(A)") and "mA" not in texts[1]
    line = plot.axes_by_panel[0][0].get_lines()[1]
    assert line.get_ydata()[0] == pytest.approx(1.2)  # 1200 mA affichés 1,2 A
    assert plot.unit_notes and "mA -> A" in plot.unit_notes[0]
    assert session.measurements[i2[0]].data[i2[1]].iloc[0] == pytest.approx(1200)  # données intactes

    layout.same_units = False
    plot.draw(session, layout)
    assert len(plot.axes_by_panel[0]) == 2  # A et mA : deux axes


def test_curves_centered_with_identical_axes(session):
    """Retour #22 : axes toujours les mêmes (même amplitude, même pas) et courbes centrées."""
    from matplotlib.figure import Figure
    from analyser_data.multiplot import MultiPlot

    i1, i2, u = key_of(session, "I1"), key_of(session, "I2"), key_of(session, "U")
    layout = MultiLayout([Panel("A", [i1]), Panel("B", [i2]), Panel("C", [u]), Panel("D", [i1])], per_page=2)
    axes = []
    for page in range(2):
        plot = MultiPlot(Figure(figsize=A4_SIZES["landscape"]))
        plot.draw(session, layout, page=page)
        axes += [(plot.axes_by_panel[k][0].get_ylim(), plot.axes_by_panel[k][0].yaxis.get_major_locator())
                 for k in range(len(plot.axes_by_panel))]
    current = [axes[0], axes[1], axes[3]]  # A, B, D : courant ; C : tension
    spans = {round(hi - lo, 9) for (lo, hi), _l in current}
    assert len(spans) == 1  # même amplitude d'axe, sur toutes les pages
    steps = {round(loc._edge.step, 9) for _r, loc in current}
    assert len(steps) == 1  # mêmes graduations
    (lo, hi), _l = axes[1]  # I2 constant à 1,2 A : au milieu de son graphe
    assert (lo + hi) / 2 == pytest.approx(1.2)
    (lo, hi), _l = axes[0]  # I1 de 2,50 à 2,59 A : centré
    assert (lo + hi) / 2 == pytest.approx(2.545)
