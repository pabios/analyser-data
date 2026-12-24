"""Test de bout en bout de l'interface (exécuté dans Docker, sur l'écran virtuel Xvfb).

Ouvre les fichiers d'exemple, nettoie, corrige un point au clic, décale la température,
exporte, et enregistre des captures d'écran dans le dossier passé en argument.

Usage : ./dev.sh smoke   (captures dans .dev-out/)
        python tools/smoke_gui.py <dossier> <gros_fichier.csv>   (teste aussi un gros fichier)
"""
import sys
import time
import tkinter as tk
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import ImageGrab  # noqa: E402

from analyser_data import app as app_module  # noqa: E402
from analyser_data.import_dialog import ImportDialog  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ".dev-out")
OUT.mkdir(parents=True, exist_ok=True)
EXAMPLES = [str(ROOT / "exemples" / f) for f in ("GL980_Mes-_260601-170139.CSV", "nanodac_Rd_Z.txt")]

# Les boîtes de dialogue bloqueraient le test : on les remplace.
dialogs = []
app_module.messagebox.showinfo = lambda *a, **k: dialogs.append(("info",) + a)
app_module.messagebox.showwarning = lambda *a, **k: dialogs.append(("warning",) + a)
app_module.messagebox.showerror = lambda *a, **k: dialogs.append(("error",) + a)
app_module.filedialog.asksaveasfilename = lambda **k: str(OUT / "export.csv")
answers = []  # réponses aux questions oui / non, dans l'ordre (vide : « oui »)
app_module.messagebox.askyesno = lambda *a, **k: (dialogs.append(("question",) + a),
                                                  answers.pop(0) if answers else True)[1]
# Fenêtres à défilement (résumé de fusion, question sur les trous)
app_module.long_info = lambda master, title, intro, details=(): dialogs.append(
    ("info", title, intro + "\n" + "\n".join(details)))
app_module.long_choice = lambda master, title, intro, details, buttons, cancel=None: (
    dialogs.append(("question", title, intro + "\n" + "\n".join(details))),
    answers.pop(0) if answers else buttons[0][1])[1]


def pump(root, n=20):
    for _ in range(n):
        root.update()


def wait_idle(root, gui, timeout=300):
    """Attend la fin du traitement en arrière-plan."""
    end = time.time() + timeout
    while gui.busy and time.time() < end:
        root.update()
        time.sleep(0.05)
    assert not gui.busy, "traitement trop long"
    pump(root)


def wait_dialog(dialog, timeout=120):
    end = time.time() + timeout
    while dialog.winfo_exists() and dialog.busy and time.time() < end:
        dialog.update()
        time.sleep(0.05)
    pump(dialog)


def shot_window(win, name):
    pump(win)
    x, y = win.winfo_rootx(), win.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + win.winfo_width(), y + win.winfo_height()), xdisplay=":99").save(OUT / name)
    print("capture :", OUT / name)


def shot(root, name):
    pump(root)
    x, y = root.winfo_rootx(), root.winfo_rooty()
    w, h = root.winfo_width(), root.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h), xdisplay=":99").save(OUT / name)
    print("capture :", OUT / name)


def main():
    root = tk.Tk()
    root.geometry("1500x900+0+0")
    gui = app_module.AnalyserDataApp(root)
    shot(root, "0_accueil.png")

    gui.open_files(EXAMPLES)
    wait_idle(root, gui)
    assert len(gui.session.measurements) == 2, dialogs
    shot(root, "1_import.png")

    # Afficher uniquement le shunt Graphtec + la température enceinte
    gui.select_all(False)
    shunt = ("GL980_Mes-_260601-170139.CSV", "Channel 4")
    gui._checked[shunt] = True
    gui._refresh_checkmarks()
    gui.redraw()
    shot(root, "2_shunt_brut.png")

    dialog = gui.clean_selected()
    wait_dialog(dialog)
    shot_window(dialog, "3a_fenetre_nettoyage.png")
    # Lisser ET forcer les repos à 0 (option cumulable, retour client v0.8.1)
    gui.chk_zero.set(True)
    dialog._changed()
    wait_dialog(dialog)
    bruit = dialog.result_labels[shunt][1].cget("text")
    assert "lissé" in bruit and "mis à 0" in bruit and not bruit.startswith("0 "), bruit
    shot_window(dialog, "3a_fenetre_nettoyage_zero.png")
    dialog.apply()
    wait_idle(root, gui)
    print("état :", gui.status.get())
    y = gui.session.measurements[shunt[0]].data[shunt[1]].to_numpy()
    assert (y == 0).sum() > 1000, "repos non mis à 0"
    shot(root, "3_shunt_nettoye.png")
    gui.chk_zero.set(False)

    # Livrables : image du graphique et rapport PDF
    app_module.filedialog.asksaveasfilename = lambda **k: str(OUT / "graphique.png")
    gui.export_image()
    wait_idle(root, gui)
    app_module.filedialog.asksaveasfilename = lambda **k: str(OUT / "rapport.pdf")
    gui.export_report()
    wait_idle(root, gui)
    app_module.filedialog.asksaveasfilename = lambda **k: str(OUT / "export.csv")
    assert (OUT / "graphique.png").exists() and (OUT / "rapport.pdf").exists(), dialogs
    journal = app_module.JournalWindow.open(root, gui.session.journal_text())
    shot_window(journal, "3b_journal.png")
    journal.destroy()
    print("livrables : graphique.png, rapport.pdf, journal OK")

    # Correction au clic : on abîme un point, puis on clique dessus sur le canevas
    df = gui.session.measurements[shunt[0]].data
    idx = 2000
    gui.session.set_value(shunt, idx, 8.0)
    gui.redraw()
    pump(root)
    line = gui.figure.axes[0].get_lines()[0]
    ax = line.axes
    ax.set_xlim(df["Time_min"].iloc[idx] - 0.2, df["Time_min"].iloc[idx] + 0.2)
    gui.canvas.draw()
    px, py = ax.transData.transform((df["Time_min"].iloc[idx], 8.0))
    widget = gui.canvas.get_tk_widget()
    height = widget.winfo_height()
    widget.event_generate("<Motion>", x=int(px), y=int(height - py))
    widget.event_generate("<ButtonPress-1>", x=int(px), y=int(height - py))
    widget.event_generate("<ButtonRelease-1>", x=int(px), y=int(height - py))
    pump(root)
    corrected = df[shunt[1]].iloc[idx]
    print("point corrigé :", corrected, "|", gui.status.get())
    assert corrected != 8.0, "la correction au clic n'a pas eu lieu"
    shot(root, "4_correction_clic.png")

    # Toutes les voies + décalage de la température de -4 min
    gui.select_all(True)
    gui._set_offset(-4.0)
    shot(root, "5_toutes_voies_decalage.png")

    gui.export_csv()
    wait_idle(root, gui)
    assert (OUT / "export.csv").exists(), dialogs
    print("export :", dialogs[-1])
    errors = [d for d in dialogs if d[0] == "error"]
    assert not errors, errors

    # Deux essais sans rapport (GL860 du 10/09 + nanodac du 01/06) : chacun part de 0
    gui.session.clear()
    gui._checked.clear()
    gui.open_files([str(ROOT / "exemples" / "autres_formats" / "GL860_1s.CSV"),
                    str(ROOT / "exemples" / "nanodac_Rd_Z.txt")])
    wait_idle(root, gui)
    warnings = [d for d in dialogs if d[0] == "warning"]
    assert warnings and "même période" in warnings[-1][2], warnings
    print("deux essais :", warnings[-1][2].splitlines()[-1][:120])
    shot(root, "8_deux_essais.png")

    # Même essai GL980 + nanodac : période commune, puis durée étirée
    gui.session.clear()
    gui._checked.clear()
    gui.open_files(EXAMPLES)
    wait_idle(root, gui)
    for label in ("Période commune", "Durée étirée (0-100 %)"):
        gui.time_mode_var.set(label)
        gui._on_time_mode()
        print(label, ":", gui.lbl_window.cget("text"))
        shot(root, "9_{}.png".format("commune" if "commune" in label else "etiree"))
    gui.time_mode_var.set("Heure réelle")
    gui._on_time_mode()

    # GL860 : petits courants permanents -> pas de suggestion, seuil vidé = rien d'effacé
    gui.session.clear()
    gui._checked.clear()
    gui.open_files([str(ROOT / "exemples" / "autres_formats" / "GL860_1s.CSV")])
    wait_idle(root, gui)
    dialog = gui.clean_selected()
    wait_dialog(dialog)
    shot_window(dialog, "10_nettoyage_gl860_defaut.png")
    dialog.use_suggestions()
    wait_dialog(dialog)
    shot_window(dialog, "11_nettoyage_gl860_suggestions.png")
    dialog.apply()
    wait_idle(root, gui)
    small = gui.session.measurements["GL860_1s.CSV"].data["Channel 11"]
    assert (small != 0).all(), "les petits courants ne doivent pas être effacés avec les suggestions"
    print("GL860 :", gui.status.get())
    # Bouton « Modifier les axes et les courbes » (barre d'outils)
    from analyser_data.axes_dialog import AxesDialog
    from analyser_data.plotting import format_hms
    axes_dialog = AxesDialog(gui, gui.selected_keys())
    pump(root)
    shot_window(axes_dialog, "15_axes.png")
    axes_dialog.x_vars[0].set("0:02:00")
    axes_dialog.x_vars[1].set("0:06:00")
    axes_dialog.title_var.set("Essai GL860 — cycle 1")
    first = gui.selected_keys()[0]
    name, color, width, line, marker, *_rest = axes_dialog.curve_vars[first]
    name.set("Alimentation")
    color.set("#d62728")
    width.set("2,5")
    line.set("Tirets")
    tabs = axes_dialog.nametowidget(axes_dialog.winfo_children()[0].winfo_children()[2])
    tabs.select(1)
    pump(root)
    shot_window(axes_dialog, "16_courbes.png")
    axes_dialog.ok()
    pump(root)
    view = gui.plot.current_view()
    assert (format_hms(view[0]), format_hms(view[1])) == ("0:02:00", "0:06:00"), view
    first_line = [l for l in gui.figure.axes[0].get_lines() if l.get_label() == "Alimentation"]
    assert first_line and first_line[0].get_linewidth() == 2.5 and first_line[0].get_linestyle() == "--"
    gui.redraw()  # changement de voies / nettoyage : réglages gardés
    assert format_hms(gui.plot.current_view()[0]) == "0:02:00"
    shot(root, "17_axes_appliques.png")
    gui.canvas.toolbar.home()  # Maison : limites automatiques, styles gardés
    assert gui.plot.current_view()[0] < 1
    assert any(l.get_label() == "Alimentation" for l in gui.figure.axes[0].get_lines())
    gui.plot_settings = app_module.PlotSettings()
    gui.redraw()
    assert gui.plot.legend is not None  # légende hors des courbes, à droite (issue #6)
    gui.canvas.toolbar.legend_button.invoke()
    pump(root)
    assert gui.plot.legend is None and gui.plot_settings.legend == "hidden"
    gui.canvas.toolbar.legend_button.invoke()
    pump(root)
    assert gui.plot.legend is not None and gui.plot_settings.legend == "right"
    print("axes et courbes : OK")

    # Import (issue #10) : classeur Excel à 2 feuilles -> aperçu, choix de la feuille, import
    import datetime as dt

    import openpyxl
    book = openpyxl.Workbook()
    notes = book.active
    notes.title = "Notes"
    notes.append(["Essai du 10/07/2026", "opérateur : X"])
    sheet = book.create_sheet("Mesures")
    sheet.append(["Date&Time", "U_supply (V)", "I_EOM (mA)", "Température (°C)"])
    for k in range(600):
        sheet.append([dt.datetime(2026, 7, 10, 9, 44, 13) + dt.timedelta(seconds=k), 24 + (k % 120 < 60),
                      150.0 if k % 120 < 60 else 0.0, 21.5 + k / 600])
    workbook = OUT / "essai_excel.xlsx"
    book.save(workbook)
    gui.session.clear()
    gui._checked.clear()
    gui._rebuild_tree()
    gui.open_files([str(workbook), str(EXAMPLES[0])], preview=True)
    dialog = next(w for w in root.winfo_children() if isinstance(w, ImportDialog))

    def wait_reads():
        end = time.time() + 60
        while len(dialog.results) < len(dialog.paths) and time.time() < end:
            root.update()
            time.sleep(0.05)
        pump(root)

    wait_reads()
    assert isinstance(dialog.results[str(workbook)], str)  # 1re feuille « Notes » : pas de mesures
    dialog.files.selection_set(str(workbook))
    dialog.sheet_var.set("Mesures")
    dialog._option_changed("sheet", "Mesures")
    wait_reads()
    shot_window(dialog, "18_import_excel.png")
    dialog.files.selection_set(str(EXAMPLES[0]))
    pump(root)
    shot_window(dialog, "19_import_apercu.png")
    # Extrait anonymisé du fichier choisi (bouton de la fenêtre Import)
    saved = app_module.filedialog.asksaveasfilename
    app_module.filedialog.asksaveasfilename = lambda **k: str(OUT / "extrait_anonymise.txt")
    dialog._extract()
    app_module.filedialog.asksaveasfilename = saved
    assert (OUT / "extrait_anonymise.txt").read_text(encoding="utf-8").startswith("# Extrait anonymisé")
    dialog.accept()
    pump(root)
    assert len(gui.session.measurements) == 2, gui.session.measurements
    excel = next(m for m in gui.session.measurements.values() if m.sheet == "Mesures")
    assert [c.unit for c in excel.channels] == ["V", "mA", "°C"]
    print("import Excel : OK —", gui.status.get())
    shot(root, "20_excel_importe.png")

    # Correction de température (issue #11) : +0,5 °C, valeur hors plage refusée, mémorisée
    from analyser_data.i18n import get_setting
    gui.temp_offset_var.set("0,5")
    gui._on_temperature_offset()
    pump(root)
    temps = [l for a in gui.figure.axes for l in a.get_lines() if l.get_label().startswith("Température ambiante")]
    assert temps and temps[0].get_label() == "Température ambiante (+0,5 °C)", [l.get_label() for l in temps]
    assert get_setting("temperature_offset") == 0.5
    errors_before = len([d for d in dialogs if d[0] == "error"])
    gui.temp_offset_var.set("7")
    gui._on_temperature_offset()
    assert len([d for d in dialogs if d[0] == "error"]) == errors_before + 1
    assert gui.temp_offset_var.get() == "+0,5" and gui.session.temperature_offset == 0.5
    shot(root, "21_correction_temperature.png")
    gui.sidebar.canvas.yview_moveto(1.0)  # carte « Enceinte climatique », en bas de la colonne
    # Issue #13 : par défaut seules les voies °C suivent le curseur ; choix à la main d'une voie
    from analyser_data.corrections_dialog import ShiftedChannelsDialog
    gui._set_offset(-4.0)
    pump(root)
    shifted = [t for t in gui.plot._traces.values() if t.shiftable and not t.line.get_gid().startswith("raw")]
    assert all("Température" in t.line.get_label() for t in shifted) and shifted
    chooser = ShiftedChannelsDialog(gui)
    pump(root)
    excel_name = next(n for n, m in gui.session.measurements.items() if m.sheet)
    chooser.vars[(excel_name, "I_EOM (mA)")].set(True)
    shot_window(chooser, "24_voies_decalees.png")
    chooser.apply()
    pump(root)
    assert "I_EOM" in gui.lbl_shifted.cget("text")
    for t in gui.plot._traces.values():  # point tracé = temps enregistré - 4 min pour les voies choisies
        if t.shiftable:
            keep = t.index >= 0  # -1 : coupure d'enregistrement
            assert np.allclose(t.line.get_xdata()[keep] - t.x[t.index[keep]], -4.0)
    shot(root, "23_carte_enceinte.png")
    gui.apply_shifted_channels(None)
    gui._set_offset(0.0)
    # Par sonde : la sonde du classeur Excel réglée à part (-0,3 °C), prioritaire sur +0,5 °C
    from analyser_data.corrections_dialog import ProbeCorrectionsDialog
    probes = ProbeCorrectionsDialog(gui)
    pump(root)
    probe = next(iter(probes.vars))
    probes.vars[probe].set("-0,3")
    shot_window(probes, "22_corrections_par_sonde.png")
    probes.apply()
    pump(root)
    assert gui.session.value_offset(probe) == -0.3
    assert any("(-0,3 °C)" in l.get_label() for a in gui.figure.axes for l in a.get_lines())
    assert get_setting("channel_offsets") == {"{}::{}".format(*probe): -0.3}
    gui.apply_probe_corrections({probe: None})
    gui.temp_offset_var.set("0")
    gui._on_temperature_offset()
    assert gui.session.value_offset(probe) == 0.0
    print("correction de température : OK")

    # Cycles (issue #12) : dupliquer 2 fois le cycle 2 à la fin de l'essai, aperçu, appliquer, annuler
    from analyser_data.cycles_dialog import CyclesDialog
    gui.session.clear()
    gui._checked.clear()
    gui.open_files(EXAMPLES[:1])
    wait_idle(root, gui)
    gl = next(iter(gui.session.measurements))
    for k in gui._checked:
        gui._checked[k] = k[1] in ("Channel 7", "Channel 3")
    gui._refresh_checkmarks()
    gui.redraw()
    cycles = CyclesDialog(gui, gui.selected_keys())
    pump(root)
    assert cycles.key == (gl, "Channel 7") and len(cycles.cycles) == 3
    cycles.source.set("2")
    cycles.count.set("2")
    cycles.update_preview()
    pump(root)
    assert "✓" in cycles.check.get(), cycles.check.get()
    shot_window(cycles, "25_cycles.png")
    cycles.apply()
    wait_idle(root, gui)
    n = len(gui.session.measurements[gl].data)
    assert n > 24000 and gui.session.synthetic[gl].sum() == n - 24000
    assert "NON MESURÉS" in gui.lbl_cycles.cget("text")
    gui.plot.axes["main"].set_xlim(-2, 65)
    gui.canvas.draw()
    shot(root, "26_cycles_ajoutes.png")
    gui.undo_cycles()
    assert len(gui.session.measurements[gl].data) == 24000
    print("cycles : OK")

    # Issue #14 : température seule -> axe principal (pas d'axe gauche vide)
    gui.session.clear()
    gui._checked.clear()
    gui.open_files(EXAMPLES)
    wait_idle(root, gui)
    for k in gui._checked:
        gui._checked[k] = k[0].startswith("nanodac")
    gui._refresh_checkmarks()
    gui.redraw()
    pump(root)
    assert list(gui.plot.axes) == ["main"] and gui.figure.axes[0].get_ylabel() == "Température (°C)"
    shot(root, "27_temperature_seule.png")
    axes_dialog = AxesDialog(gui, gui.selected_keys())
    pump(root)
    shot_window(axes_dialog, "28_axes_temperature.png")
    axes_dialog.destroy()
    print("température seule : OK")

    # Issue #16 : moyenne de deux voies, affichée comme une voie de plus
    from analyser_data.averages_dialog import AveragesDialog
    gl = next(n for n in gui.session.measurements if n.startswith("GL980"))
    for k in gui._checked:
        gui._checked[k] = k in ((gl, "Channel 4"), (gl, "Channel 5"))
    gui._refresh_checkmarks()
    gui.redraw()
    pump(root)
    chooser = AveragesDialog(gui, gui.selected_keys())
    pump(root)
    shot_window(chooser, "29_moyenne_choix.png")
    chooser.apply()
    pump(root)
    key = (gl, "Moyenne Channel 4 / Channel 5 (A)")
    assert gui._checked.get(key) and key in gui.session.all_keys()
    assert any(t.get_text() == key[1] for t in gui.figure.legends[0].get_texts()), "moyenne absente de la légende"
    shot(root, "30_moyenne_affichee.png")
    chooser = AveragesDialog(gui)
    pump(root)
    shot_window(chooser, "31_moyenne_retirer.png")
    chooser.remove(key)
    pump(root)
    assert key not in gui.session.all_keys()
    print("moyenne de voies : OK")

    # Issue #16 : spectre FFT des voies cochées (zone affichée)
    for k in gui._checked:
        gui._checked[k] = k in ((gl, "Channel 4"), (gl, "Channel 3"))
    gui._refresh_checkmarks()
    gui.redraw()
    pump(root)
    fft = gui.open_fft()
    pump(root)
    assert len(fft.spectra) == 2 and all(sp.peak_hz for sp in fft.spectra.values())
    assert len(fft.figure.axes) == 2  # une unité par graphique (V, A)
    shot_window(fft, "32_fft.png")
    fft.log_y.set(True)
    fft.redraw()
    pump(root)
    shot_window(fft, "33_fft_log.png")
    fft.destroy()
    print("FFT : OK")

    # Issue #17 : graduations toutes les 5 min (X) et tous les 2 A (Y)
    axes_dialog = AxesDialog(gui, gui.selected_keys())
    pump(root)
    axes_dialog.x_step.set("5 min")
    axes_dialog.y_steps["main"].set("2")
    shot_window(axes_dialog, "34_graduations_reglage.png")
    assert axes_dialog.apply()
    axes_dialog.destroy()
    pump(root)
    import numpy as _np
    ticks = gui.plot.axes["main"].get_xticks()
    assert _np.allclose(_np.diff(ticks), 5.0), ticks
    assert _np.allclose(_np.diff(gui.plot.axes["main"].get_yticks()), 2.0)
    shot(root, "35_graduations.png")
    gui.apply_plot_settings(app_module.initial_plot_settings().__class__())  # retour aux graduations auto
    pump(root)
    print("graduations : OK")

    # Issue #16 : vrai nom des voies des fichiers d'enceinte (légende et liste)
    nano = next(n for n in gui.session.measurements if n.startswith("nanodac"))
    for k in gui._checked:
        gui._checked[k] = k[0] == nano
    gui._refresh_checkmarks()
    gui.redraw()
    pump(root)
    texts = [t.get_text() for t in gui.figure.legends[0].get_texts()]
    assert texts == ["Channel 2 – M402-M210 (°C)"], texts
    shot(root, "36_noms_clim.png")
    print("noms des voies clim : OK")

    # Issue #16 : classeur d'enceinte (Date et Heure séparées) + moyennes °C / %HR + décalage
    clim_xlsx = ROOT / "exemples" / "enceinte" / "enceinte_T_HR.xlsx"
    gui.open_files([str(clim_xlsx)], preview=True)
    dialog = next(w for w in root.winfo_children() if isinstance(w, ImportDialog))
    end = time.time() + 60
    while len(dialog.results) < 1 and time.time() < end:
        root.update()
        time.sleep(0.05)
    pump(root)
    clim = dialog.results[str(clim_xlsx)]
    assert not isinstance(clim, str) and len(clim.data) == 1440 and abs(clim.period_s - 60) < 1e-6, clim
    shot_window(dialog, "37_import_enceinte_excel.png")
    dialog.accept()
    pump(root)
    enc = clim.name
    kt = gui.session.add_average([(enc, "Consigne T (°C)"), (enc, "Température (°C)")])
    kh = gui.session.add_average([(enc, "Consigne HR (%HR)"), (enc, "Humidité (%HR)")])
    nano_t = (nano, "Channel 2")
    # moyenne d'une voie décalée (Température) et d'une voie qui ne l'est pas (nanodac) : suit le curseur
    gui.apply_shifted_channels([(enc, "Température (°C)")])
    km = gui.session.add_average([(enc, "Température (°C)"), nano_t])
    for k in gui._checked:
        gui._checked[k] = k[0] == enc
    for k in (kt, kh, km):
        gui._checked[k] = True
    gui._refresh_checkmarks()
    gui._rebuild_tree()
    gui.redraw()
    pump(root)
    before = gui.session.displayed_values(km).copy()
    gui._set_offset(-4.0)
    end = time.time() + 2
    while time.time() < end:  # retracé différé (200 ms)
        root.update()
        time.sleep(0.05)
    assert gui._offset_redraw is None
    assert not np.allclose(before, gui.session.displayed_values(km), equal_nan=True), "moyenne non recalculée"
    texts = [t.get_text() for t in gui.figure.legends[0].get_texts()]
    assert kt[1] in texts and kh[1] in texts and km[1] in texts, texts
    shot(root, "38_moyennes_enceinte.png")
    gui._set_offset(0.0)
    gui.apply_shifted_channels(None)
    pump(root)

    # Issue #18 : export CSV SEFRAM DAS1400, temps en ms sans unité -> « Unité du temps : ms »
    sefram = OUT / "shock_B____0001.csv"
    sefram.write_text("Temps;U_supply (V);U_card (V);I_SMD (A);I_ICD (A)\n" + "".join(
        "{};14,1;{};0,40;-0,005\n".format(i * 100, "13,3" if i % 60 < 30 else "0,05") for i in range(5618)),
        encoding="cp1252")
    gui.open_files([str(sefram)], preview=True)
    dialog = next(w for w in root.winfo_children() if isinstance(w, ImportDialog))

    def wait_sefram():
        end = time.time() + 60
        while str(sefram) not in dialog.results and time.time() < end:
            root.update()
            time.sleep(0.05)
        pump(root)

    wait_sefram()
    assert abs(dialog.results[str(sefram)].period_s - 100) < 1e-6  # automatique : secondes supposées
    dialog.files.selection_set(str(sefram))
    dialog.unit_var.set("Millisecondes (ms)")
    dialog._option_changed("time_unit", "ms")
    wait_sefram()
    m = dialog.results[str(sefram)]
    assert abs(m.period_s - 0.1) < 1e-9 and abs(m.duration_min * 60 - 561.7) < 1e-6, m.period_s
    assert dialog.unit_box.winfo_ismapped()
    shot_window(dialog, "39_import_unite_temps.png")
    dialog.accept()
    pump(root)
    assert any("Unité du temps imposée" in text for _t, text in gui.session.journal)
    # Graduations de l'axe X plus fines que 30 min (demande du 2026-11-13) : 10 s sur l'essai de 9 min
    for k in gui._checked:
        gui._checked[k] = k[0] == m.name
    gui._refresh_checkmarks()
    gui._rebuild_tree()
    gui.redraw()
    pump(root)
    axes_dialog = AxesDialog(gui, gui.selected_keys())
    pump(root)
    axes_dialog.x_step.set("10 s")
    assert axes_dialog.apply()
    axes_dialog.destroy()
    pump(root)
    ax = gui.plot.axes["main"]
    ticks = ax.get_xticks()
    # étiquettes à une durée ronde multiple de 10 s (lisibles), petites graduations toutes les 10 s
    assert round(np.diff(ticks)[0] * 60) in (10, 20, 30, 60, 120), ticks
    every = np.union1d(np.round(ticks, 9), np.round(ax.xaxis.get_minorticklocs(), 9))
    assert np.allclose(np.diff(every) * 60, 10.0), every
    boxes = [t.get_window_extent() for t in ax.get_xticklabels() if t.get_text()]
    assert all(a.x1 <= b.x0 for a, b in zip(boxes, boxes[1:])), "étiquettes du temps superposées"
    shot(root, "42_graduations_10s.png")
    gui.apply_plot_settings(app_module.initial_plot_settings().__class__())
    pump(root)
    print("unité du temps (SEFRAM ms) : OK")

    # Issue #18 : fichier nanodac pression + température -> voie mbar reconnue, axe titré
    press_file = ROOT / "exemples" / "enceinte" / "nanodac_T_P.txt"
    gui.open_files([str(press_file)], preview=True)
    dialog = next(w for w in root.winfo_children() if isinstance(w, ImportDialog))
    end = time.time() + 60
    while str(press_file) not in dialog.results and time.time() < end:
        root.update()
        time.sleep(0.05)
    pump(root)
    pm = dialog.results[str(press_file)]
    assert [ch.unit for ch in pm.channels] == ["°C", "mbar"], pm
    shot_window(dialog, "40_import_pression.png")
    dialog.accept()
    pump(root)
    for k in gui._checked:
        gui._checked[k] = k[0] == pm.name
    gui._refresh_checkmarks()
    gui._rebuild_tree()
    gui.redraw()
    pump(root)
    labels = [a.get_ylabel() for a in gui.figure.axes]
    assert "Pression (mbar)" in labels and "Température (°C)" in labels, labels
    texts = [t.get_text() for t in gui.figure.legends[0].get_texts()]
    assert "Channel 5 – M405-P130 (mbar)" in texts, texts
    shot(root, "41_pression_temperature.png")
    print("pression + température : OK")
    print("enceinte Excel + moyennes °C / %HR : OK")

    # Issue #19 : fusion chronologique de 3 fichiers choisis dans le désordre
    parts = ROOT / "exemples" / "fusion"
    gui.session.clear()
    gui._checked.clear()
    dialogs.clear()
    merged = OUT / "fusion_exemple.txt"
    gui.merge_files([str(parts / "enregistrement_3.txt"), str(parts / "enregistrement_1.txt"),
                     str(parts / "enregistrement_2.txt")], str(merged))
    wait_idle(root, gui)
    wait_idle(root, gui)  # ouverture du fichier fusionné
    infos = [d for d in dialogs if d[0] == "info" and d[1] == "Fusion terminée"]
    assert infos and "1 620 lignes" in infos[0][2] and "Trou de 0:30:10" in infos[0][2], dialogs
    assert list(gui.session.measurements) == ["fusion_exemple.txt"], list(gui.session.measurements)
    fm = gui.session.measurements["fusion_exemple.txt"]
    assert len(fm.data) == 1620 and fm.period_s == 10.0
    assert any("Fusion chronologique de 3 fichiers" in text for _t, text in gui.session.journal)
    shot(root, "43_fusion.png")
    dialogs.clear()
    bad = OUT / "fusion_impossible.txt"
    gui.merge_files([str(parts / "enregistrement_1.txt"), str(press_file)], str(bad))
    wait_idle(root, gui)
    errors = [d for d in dialogs if d[0] == "error"]
    assert errors and errors[0][1] == "Fusion impossible" and "nanodac_T_P.txt" in errors[0][2], dialogs
    assert not bad.exists()
    # Retour client : tout un dossier (.GBD + son export CSV : doublons gardés une fois)
    import shutil
    folder = OUT / "dossier_gbd"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    for name in ("GL860_test.GBD", "GL860_test_export.CSV"):
        shutil.copy(ROOT / "exemples" / "autres_formats" / name, folder / name)
    gui.session.clear()
    gui._checked.clear()
    dialogs.clear()
    gui.merge_folder(str(folder), str(folder / "dossier_gbd_fusion.csv"))
    wait_idle(root, gui)
    wait_idle(root, gui)
    infos = [d for d in dialogs if d[0] == "info" and d[1] == "Fusion terminée"]
    assert infos and "6 000 lignes" in infos[0][2] and "réécrits au format des .GBD" in infos[0][2], dialogs
    assert list(gui.session.measurements) == ["dossier_gbd_fusion.csv"], list(gui.session.measurements)
    shot(root, "44_fusion_dossier.png")

    # Retour client : trous entre fichiers supprimés au choix (« Non » à « Conserver les trous ? »)
    sys.path.insert(0, str(ROOT / "tests"))
    from test_gbd import make_gbd  # noqa: E402
    folder = OUT / "dossier_trous"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    make_gbd(folder / "a.GBD", n=600, start="2026-10-28, 17:00:00")
    make_gbd(folder / "b.GBD", n=600, start="2026-10-28, 18:00:00")
    make_gbd(folder / "c.GBD", n=30, sample="60s", start="2026-10-28, 18:30:00")  # autre période
    # « Conserver les trous » : le graphique doit les montrer (retour client)
    gui.session.clear()
    gui._checked.clear()
    dialogs.clear()
    answers[:] = ["keep"]
    gui.merge_folder(str(folder), str(folder / "dossier_trous_fusion.csv"))
    wait_idle(root, gui)
    wait_idle(root, gui)
    fm = gui.session.measurements["dossier_trous_fusion.csv"]
    assert len(fm.data) == 1230 and abs(fm.duration_min - 119.0) < 0.01, fm.duration_min  # 17:00 -> 18:59
    shot(root, "45a_fusion_trous_conserves.png")
    gui.session.clear()
    gui._checked.clear()
    dialogs.clear()
    answers[:] = ["close"]
    gui.merge_folder(str(folder), str(folder / "dossier_trous_fusion.csv"))
    wait_idle(root, gui)
    wait_idle(root, gui)  # nouvelle fusion, sans les trous
    wait_idle(root, gui)
    questions = [d for d in dialogs if d[0] == "question"]
    assert questions and "Conserver les trous" in questions[0][2] and "Trou de" in questions[0][2], dialogs
    infos = [d for d in dialogs if d[0] == "info" and d[1] == "Fusion terminée"]
    assert infos and "supprimé" in infos[-1][2], dialogs
    fm = gui.session.measurements["dossier_trous_fusion.csv"]
    assert len(fm.data) == 1230 and fm.duration_min < 32, fm.duration_min  # 2 min à 100 ms + 30 min à 1 min
    shot(root, "45_fusion_sans_trous.png")

    # Retour client : partie en négatif -> valeur absolue sur la zone affichée
    key = next(k for k in gui.session.all_keys() if k[1] == "Channel 2")
    for k in list(gui._checked):
        gui._checked[k] = k == key
    gui.redraw()
    pump(root)
    gui.plot._main_ax.set_xlim(0.0, 0.5)  # zoom sur les 30 premières secondes
    dialogs.clear()
    gui.make_absolute()
    pump(root)
    assert any(d[0] == "question" and "Rendre positifs" in d[2] for d in dialogs), dialogs
    y = fm.data["Channel 2"].to_numpy()
    assert (y[:300] >= 0).all() and (y[400:] < 0).any()
    assert any("Valeur absolue |x| appliquée" in text for _t, text in gui.session.journal)
    shot(root, "46_valeur_absolue.png")

    # Issue #20 : conversion d'unités (mV -> V sur Channel 2) par la fenêtre « Unités… »
    units = gui.open_units()
    pump(root)
    key = next(k for k in units.vars if k[1] == "Channel 2")
    before = fm.data["Channel 2"].to_numpy().copy()
    units.vars[key].set("V")
    pump(root)
    shot_window(units, "47_unites.png")
    units.apply()
    pump(root)
    assert fm.channel("Channel 2").unit == "V"
    assert np.allclose(fm.data["Channel 2"].to_numpy(), before / 1000, equal_nan=True)
    assert any("Unité convertie" in text and "mV -> V" in text for _t, text in gui.session.journal)
    shot(root, "48_unite_convertie.png")
    print("unités : OK")
    print("fusion chronologique : OK")

    # Issue #21 : plusieurs graphes titrés sur une page A4 (paysage puis portrait), export et rapport
    import analyser_data.multiplot_dialog as mp_module

    gui.session.clear()
    gui._checked.clear()
    gui.multi_layout = None
    gui.open_files(EXAMPLES)
    wait_idle(root, gui)
    multi = gui.open_multiplot()
    pump(root)
    layout = gui.multi_layout
    assert [p.title for p in layout.panels][:2] == ["Tension", "Courant"], [p.title for p in layout.panels]
    multi.count_var.set("2")
    multi._on_count()
    multi.title_var.set("Essai thermique - Banc 1")
    multi.panel_titles[0].set("Suivi Électrique & Thermique")
    lst = multi.panel_lists[0]
    lst.selection_clear(0, "end")
    for label in ("Channel 3", "Channel 4", "Channel 2"):  # V, A, °C : trois axes Y
        lst.selection_set(next(i for i, k in enumerate(multi.shown) if multi.key_texts[k].startswith(label + " ")))
    multi.redraw(reset_view=True)
    pump(root)
    assert len(multi.plot.axes_by_panel[0]) == 3, multi.plot.axes_by_panel
    assert tuple(round(v, 2) for v in multi.figure.get_size_inches()) == (11.69, 8.27), multi.figure.get_size_inches()
    multi.figure.canvas.draw()
    renderer = multi.figure.canvas.get_renderer()
    W, H = multi.figure.bbox.width, multi.figure.bbox.height
    for a in multi.figure.axes:  # tout tient dans la page : axes, titres, légendes
        box = a.get_tightbbox(renderer)
        assert box.x0 >= -2 and box.y0 >= -2 and box.x1 <= W + 2 and box.y1 <= H + 2, (box, W, H)
    shot_window(multi, "49_multigraphes_paysage.png")
    multi.orientation_var.set("Portrait")
    multi._on_orientation()
    pump(root)
    assert tuple(round(v, 2) for v in multi.figure.get_size_inches()) == (8.27, 11.69), multi.figure.get_size_inches()
    shot_window(multi, "50_multigraphes_portrait.png")
    # Retour client #21 : même échelle pour une même unité (A dans les deux graphes), export en image
    current = [a for axes in multi.plot.axes_by_panel for a in axes if a.get_ylabel() == "Courant (A)"]
    assert len(current) == 2 and len({a.get_ylim() for a in current}) == 1, [a.get_ylim() for a in current]
    mp_module.filedialog.asksaveasfilename = lambda **k: str(OUT / "multigraphes.png")
    multi.export(".png")
    wait_idle(root, gui)
    assert (OUT / "multigraphes.png").read_bytes()[:4] == b"\x89PNG"
    mp_module.filedialog.asksaveasfilename = lambda **k: str(OUT / "multigraphes.pdf")
    multi.export(".pdf")
    wait_idle(root, gui)
    assert (OUT / "multigraphes.pdf").stat().st_size > 10000
    assert any("Annexe multi-graphes A4" in text for _t, text in gui.session.journal)
    # Issue #22 : annexe de 7 graphes en portrait (4 par page) -> 2 pages, essai simple (V, A)
    multi.type_var.set("Essai simple (V, A)")
    multi._on_type()
    multi.count_var.set("7")
    multi._on_count()
    for i, lst in enumerate(multi.panel_lists):
        multi.panel_titles[i].set("Graphe annexe {}".format(i + 1))
        lst.selection_set(i % lst.size())
    multi.redraw(reset_view=True)
    pump(root)
    assert all(multi.quantity[k] in ("tension", "courant") for k in multi.shown), multi.shown
    assert multi.lbl_page.cget("text") == "Page 1 / 2", multi.lbl_page.cget("text")
    multi.go_page(1)
    pump(root)
    assert multi.plot.page == 1 and len(multi.plot.panel_axes) == 3
    shot_window(multi, "51_annexe_page2.png")
    mp_module.filedialog.asksaveasfilename = lambda **k: str(OUT / "annexe.pdf")
    multi.export(".pdf")
    wait_idle(root, gui)
    data = (OUT / "annexe.pdf").read_bytes()
    assert data.count(b"/Type /Page\n") + data.count(b"/Type /Page ") == 2
    app_module.filedialog.asksaveasfilename = lambda **k: str(OUT / "rapport_multi.pdf")
    gui.export_report()
    wait_idle(root, gui)
    pages = (OUT / "rapport_multi.pdf").read_bytes().count(b"/Type /Page\n") or \
        (OUT / "rapport_multi.pdf").read_bytes().count(b"/Type /Page ")
    multi.close()
    pump(root)
    assert gui.multiplot_dialog is None and gui.multi_layout.panels[0].title == "Graphe annexe 1"
    print("multi-graphes A4 : OK", pages)

    # Retour #22 : annexe automatique depuis un dossier (un sous-dossier par axe, date dans le nom)
    import shutil
    from analyser_data.annex_folder_dialog import AnnexFolderDialog

    root_dir = OUT / "Vibrations 2026-12-24"
    shutil.rmtree(root_dir, ignore_errors=True)
    for axis in ("Axe X", "Axe Y", "Axe Z"):
        (root_dir / axis).mkdir(parents=True)
        for i in range(2):
            shutil.copy(EXAMPLES[0], root_dir / axis / "essai_{}.CSV".format(i + 1))
    annex = AnnexFolderDialog(gui, root_dir)
    annex.specimens.delete("1.0", "end")
    annex.specimens.insert("1.0", "Spécimen A\nSpécimen B")
    pump(root)
    shot_window(annex, "52_annexe_dossier.png")
    annex.create()
    wait_idle(root, gui)
    multi = gui.multiplot_dialog
    assert multi is not None
    lay = gui.multi_layout
    heads = [lay.panels[page[0]].page_title for page in lay.pages()]
    assert heads[0] == "24/12/2026 — Axe X — Spécimen A" and heads[-1] == "24/12/2026 — Axe Z — Spécimen B", heads
    assert len(heads) == 6 and gui.session.time_mode == "zero"  # une page par spécimen
    assert {p.title for p in lay.panels} <= {"Température", "Tension", "Courant"}, [p.title for p in lay.panels]
    pump(root)
    shot_window(multi, "53_annexe_automatique.png")
    multi.close()
    print("annexe automatique : OK")

    help_window = app_module.HelpWindow.open(root, "Nettoyage")
    shot_window(help_window, "12_aide.png")
    help_window.destroy()

    # Langue : passage en anglais (fichiers et traitements conservés), puis retour en français
    gui.session.clear()
    gui._checked.clear()
    gui.open_files(EXAMPLES)
    wait_idle(root, gui)
    # Portable 1366×768 à 125 % (cas du client) : après le changement de langue, même vue,
    # et graduations / libellés entièrement visibles (pas d'effet « zoomé »).
    root.geometry("1366x728+0+0")
    pump(root)
    gui.plot.axes["main"].set_xlim(5, 25)
    gui.set_language("en")
    # Ce que fait Matplotlib sous Windows à 125 % quand le nouveau graphique s'affiche :
    # figure à 125 dpi et zone de dessin agrandie d'autant.
    root.tk.call("tk", "scaling", 1.25 * 96 / 72)
    gui.canvas._update_device_pixel_ratio()
    for _ in range(10):
        root.update()
        time.sleep(0.03)
    pump(root)
    widget = gui.canvas.get_tk_widget()
    right = widget.winfo_rootx() + widget.winfo_width()
    bottom = widget.winfo_rooty() + widget.winfo_height()
    assert right <= root.winfo_rootx() + root.winfo_width() and bottom <= root.winfo_rooty() + root.winfo_height(), \
        ("graphique plus grand que la fenêtre (effet zoom)", widget.winfo_width(), widget.winfo_height())
    assert root.title().startswith("PTVC — MultiPlotter") and "bench" not in root.title(), root.title()
    assert tuple(round(v, 6) for v in gui.plot.current_view()) == (5, 25), gui.plot.current_view()
    gui.canvas.draw()
    renderer = gui.figure.canvas.get_renderer()
    W, H = gui.figure.bbox.width, gui.figure.bbox.height
    for a in gui.figure.axes:
        box = a.get_tightbbox(renderer)
        assert box.x0 >= -2 and box.y0 >= -2 and box.x1 <= W + 2 and box.y1 <= H + 2, (box, W, H)
    print("langue : vue gardée, axes visibles à 125 %")
    root.tk.call("tk", "scaling", 96 / 72)
    gui.canvas._update_device_pixel_ratio()
    root.geometry("1500x900+0+0")
    pump(root)
    assert len(gui.session.measurements) == 2
    shot(root, "13_english.png")
    dialog = gui.clean_selected()
    wait_dialog(dialog)
    shot_window(dialog, "14_english_cleaning.png")
    dialog.destroy()
    gui.set_language("fr")
    pump(root)
    assert root.title().startswith("PTVC") and "banc" not in root.title().lower()
    print("langues : FR -> EN -> FR OK")

    if len(sys.argv) > 2:  # gros fichier : indicateur de chargement + temps total
        gui.session.clear()
        gui._checked.clear()
        t0 = time.time()
        gui.open_files([sys.argv[2]])
        for _ in range(15):
            root.update()
            time.sleep(0.05)
        shot(root, "6_chargement_gros_fichier.png")
        wait_idle(root, gui)
        print("gros fichier chargé et affiché en %.1f s" % (time.time() - t0), "|", gui.status.get())
        shot(root, "7_gros_fichier.png")
        errors = [d for d in dialogs if d[0] == "error"]
        assert not errors, errors
    root.destroy()
    print("SMOKE OK")


if __name__ == "__main__":
    main()
