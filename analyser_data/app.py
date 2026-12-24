"""Interface graphique Tkinter d'Analyser DATA (thème : ``theme.py``, inspiré de shadcn/ui).

Disposition :
    ┌ en-tête : Analyser DATA · version ················ Aide · Réinitialiser · Exporter · Ouvrir ┐
    │ panneau latéral (cartes)          │ carte « Graphique » : courbes + barre de zoom         │
    │  - Voies de mesure                │                                                       │
    │  - Nettoyage                      │                                                       │
    │  - Base de temps                  │                                                       │
    │  - Enceinte climatique            │                                                       │
    │  - Correction au clic             │                                                       │
    └ barre d'état ─────────────────────────────────────────────────────────────────────────────┘
"""
from __future__ import annotations

import gc
import queue
import threading
import traceback
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Dict, List

import pandas as pd
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

from . import APP_NAME, __version__
from .cleaning import CleaningOptions
from .axes_dialog import AxesDialog
from .dialogs import CleaningDialog
from .editing import ClickCorrector
from .export import Key
from .help import HelpWindow
from .import_dialog import ImportDialog, needs_dialog, preview_enabled
from .averages_dialog import AveragesDialog
from .fft_dialog import FftDialog
from .corrections_dialog import ProbeCorrectionsDialog, ShiftedChannelsDialog
from .cycles_dialog import CyclesDialog
from .loader import write_anonymized_extract, write_extract
from .merge import MergeError, folder_files, merge_files, merge_headline, merge_summary
from .message_window import long_choice, long_info
from .units_dialog import UnitsDialog
from .multiplot import default_layout
from .multiplot_dialog import MultiPlotDialog
from .annex_folder import build_layout, specimen_names
from .annex_folder_dialog import ask_folder_annex
from .report import build_report, save_figure_image
from .session import format_hms_safe, is_clim_file, journal_path, legend_label
from .plotting import PlotManager, PlotSettings, format_hms
from .session import (EXPORT_STEPS, TEMPERATURE_OFFSET_RANGE, TEMPERATURE_OFFSET_STEP, TIME_MODES, Session,
                      format_offset, parse_temperature_offset)
from .theme import C, CheckImages, ScrollFrame, apply_theme, bordered, card, separator
from .i18n import _, get_language, get_setting, load_language, set_language, set_setting

APP_TITLE = "Analyser DATA — MultiPlotter pour bancs d'essai"
FILE_TYPES = [
    ("Fichiers de mesure", "*.csv *.txt *.dat *.tsv *.xlsx *.xlsm *.xls *.json *.parquet *.gbd *.GBD "
                           "*.CSV *.TXT *.DAT *.TSV *.XLSX *.XLS *.JSON"),
    ("Texte (CSV, TXT, DAT)", "*.csv *.txt *.dat *.CSV *.TXT *.DAT"),
    ("Classeurs Excel", "*.xlsx *.xlsm *.xls *.XLSX *.XLS"),
    ("Tous les fichiers", "*.*"),
]
EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "exemples"
EXAMPLE_FILES = ["GL980_Mes-_260601-170139.CSV", "nanodac_Rd_Z.txt"]


class AnalyserDataApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.session = Session()
        self._checked: Dict[Key, bool] = {}
        self._item_key: Dict[str, Key] = {}  # id Treeview -> voie
        self._file_item: Dict[str, str] = {}  # nom de fichier -> id Treeview
        self._gid_key: Dict[str, Key] = {}  # gid de courbe -> voie
        self._key_color: Dict[Key, str] = {}  # voie -> couleur de sa courbe
        self.plot_settings = initial_plot_settings()  # axes et courbes réglés par l'utilisateur (gardés au redessin)
        self.multi_layout = None  # page A4 multi-graphes (issue #21), gardée tant que les fichiers restent
        self.multiplot_dialog = None
        try:  # corrections de température / d'humidité mémorisées (issue #11)
            self.session.set_temperature_offset(get_setting("temperature_offset", 0.0))
            self.session.set_humidity_offset(get_setting("humidity_offset", 0.0))
            for key, value in (get_setting("channel_offsets", {}) or {}).items():
                name, _sep, label = key.partition("::")
                self.session.channel_offsets[(name, label)] = parse_temperature_offset(value)
        except (ValueError, AttributeError):
            pass
        self._last_dir = str(EXAMPLES_DIR if EXAMPLES_DIR.is_dir() else Path.home())
        self.busy = False  # un traitement long tourne en arrière-plan
        self._offset_redraw = None  # retracé différé des moyennes pendant le glissement du curseur
        self._action_buttons: List[ttk.Button] = []

        root.title("{}  (v{})".format(APP_TITLE, __version__))
        # Taille adaptée à l'écran (portable 1366×768 compris), sans jamais le dépasser
        width = min(1440, root.winfo_screenwidth() - 40)
        height = min(900, root.winfo_screenheight() - 90)
        root.geometry("{}x{}+{}+{}".format(width, height, max(0, (root.winfo_screenwidth() - width) // 2), 20))
        root.minsize(min(1000, width), min(600, height))
        root.report_callback_exception = self._on_unexpected_error
        self.fonts = apply_theme(root)
        self.check_images = CheckImages(root)
        self._build_ui()
        self._set_status(_("Prêt. Ouvrez un ou plusieurs fichiers de mesure.") + (
            " " + _("Corrections °C / %HR actives (carte Enceinte climatique).")
            if self.session.temperature_offset or self.session.humidity_offset or self.session.channel_offsets
            else ""))

    def _build_ui(self) -> None:
        self.root.title("{}  (v{})".format(_(APP_TITLE), __version__))
        self._action_buttons = []
        self._build_header()
        self._build_statusbar()
        body = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=16)
        body.add(self._build_sidebar(body), weight=0)
        body.add(self._build_plot(body), weight=1)
        self._update_empty_state()

    def set_language(self, language: str) -> None:
        """Change la langue : l'interface est reconstruite, fichiers et traitements sont gardés."""
        if self.busy or language == get_language():
            return
        state = {name: getattr(self, name).get() for name in
                 ("chk_noise", "chk_peaks", "chk_offset", "chk_show_raw", "chk_click_edit", "chk_zero")}
        offset = self.session.time_offset_min
        view = self.plot.current_view()
        set_language(language)
        for widget in self.root.winfo_children():
            widget.destroy()
        HelpWindow._instance = JournalWindow._instance = None
        self._build_ui()
        for name, value in state.items():
            getattr(self, name).set(value)
        self.time_mode_var.set(_(TIME_MODES[self.session.time_mode]))
        self.export_step_var.set(_(EXPORT_STEPS[self.session.export_step_s]))
        self._update_offset_range()
        self._set_offset(offset)
        self._rebuild_tree()
        self._set_status(_("Langue : français."))
        # Redessin une fois la fenêtre reconstruite et à sa taille réelle (sous Windows, l'échelle
        # d'affichage 125 % / 150 % n'est connue qu'à ce moment) : même vue qu'avant le changement.
        self.root.update_idletasks()
        self.root.after(50, lambda: self._redraw_with_view(view))

    def _redraw_with_view(self, view) -> None:
        self.redraw()
        if view is not None and self.plot.current_view() is not None:
            self.plot.axes["main"].set_xlim(*view)
            self.canvas.draw_idle()

    # ================================================================ construction

    def _build_header(self) -> None:
        bar = tk.Frame(self.root, background=C["card"])
        bar.pack(fill=tk.X)
        inner = ttk.Frame(bar, style="Card.TFrame", padding=(16, 10))
        inner.pack(fill=tk.X)
        separator(self.root)

        brand = ttk.Frame(inner, style="Card.TFrame")
        brand.pack(side=tk.LEFT)
        logo = tk.Canvas(brand, width=28, height=28, background=C["card"], highlightthickness=0)
        logo.create_rectangle(1, 1, 27, 27, fill=C["primary"], outline=C["primary"])
        logo.create_line(6, 18, 11, 18, 14, 9, 17, 20, 20, 13, 23, 13, fill=C["primary_fg"], width=2)
        logo.pack(side=tk.LEFT, padx=(0, 10))
        ttk.Label(brand, text=APP_NAME, style="Brand.TLabel").pack(side=tk.LEFT)
        ttk.Label(brand, text=_("v") + __version__, style="Badge.TLabel").pack(side=tk.LEFT, padx=(8, 0))
        ttk.Label(brand, text=_("Mesures de bancs d'essai"), style="Muted.Card.TLabel").pack(side=tk.LEFT, padx=(12, 0))

        actions = ttk.Frame(inner, style="Card.TFrame")
        actions.pack(side=tk.RIGHT)
        self.language_var = tk.StringVar(value=get_language().upper())
        language = ttk.Combobox(actions, textvariable=self.language_var, values=["FR", "EN"], state="readonly",
                                width=4)
        language.pack(side=tk.LEFT, padx=(0, 10))
        language.bind("<<ComboboxSelected>>", lambda _e: self.set_language(self.language_var.get().lower()))
        ttk.Button(actions, text=_("Aide"), style="Ghost.TButton",
                   command=lambda: HelpWindow.open(self.root)).pack(side=tk.LEFT, padx=(0, 2))
        ttk.Button(actions, text=_("Journal"), style="Ghost.TButton",
                   command=self.show_journal).pack(side=tk.LEFT, padx=(0, 6))
        button = ttk.Button(actions, text=_("Réinitialiser"), command=self.reset_all)
        button.pack(side=tk.LEFT, padx=(0, 6))
        self._action_buttons.append(button)
        button = ttk.Menubutton(actions, text=_("Fusionner  ▾"), style="TMenubutton")
        menu = tk.Menu(button, tearoff=False, background=C["card"], foreground=C["fg"],
                       activebackground=C["muted"], activeforeground=C["fg"], bd=1, relief=tk.SOLID,
                       font=self.fonts.base)
        menu.add_command(label=_("Des fichiers…"), command=self.merge_files)
        menu.add_command(label=_("Tout un dossier…"), command=self.merge_folder)
        button.configure(menu=menu)
        button.pack(side=tk.LEFT, padx=(0, 6))
        self._action_buttons.append(button)
        self.export_button = ttk.Menubutton(actions, text=_("Exporter  ▾"), style="TMenubutton")
        menu = tk.Menu(self.export_button, tearoff=False, background=C["card"], foreground=C["fg"],
                       activebackground=C["muted"], activeforeground=C["fg"], bd=1, relief=tk.SOLID,
                       font=self.fonts.base)
        menu.add_command(label=_("Données nettoyées (CSV + journal)…"), command=self.export_csv)
        menu.add_command(label=_("Image du graphique (PNG, PDF, SVG)…"), command=self.export_image)
        menu.add_command(label=_("Multi-graphes A4 / Annexe PDF…"), command=self.open_multiplot)
        menu.add_command(label=_("Annexe automatique depuis un dossier…"), command=self.open_folder_annex)
        menu.add_separator()
        menu.add_command(label=_("Rapport PDF pour le client…"), command=self.export_report)
        self.export_button.configure(menu=menu)
        self.export_button.pack(side=tk.LEFT, padx=(0, 6))
        self._action_buttons.append(self.export_button)
        button = ttk.Button(actions, text=_("Ouvrir des fichiers…"), command=self.open_files, style="Primary.TButton")
        button.pack(side=tk.LEFT, padx=(0, 6))
        self._action_buttons.append(button)

    def _build_sidebar(self, parent) -> ttk.Frame:
        scroll = self.sidebar = ScrollFrame(parent, width=410)
        side = scroll.inner

        # --- US-02 : voies de mesure
        outer, box = card(side, _("Voies de mesure"), _("Cochez les voies à afficher, nettoyer et exporter."))
        outer.pack(fill=tk.X, padx=(0, 12), pady=(0, 12))
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(row, text=_("Tout cocher"), style="Small.TButton",
                   command=lambda: self.select_all(True)).pack(side=tk.LEFT)
        ttk.Button(row, text=_("Tout décocher"), style="Small.TButton",
                   command=lambda: self.select_all(False)).pack(side=tk.LEFT, padx=(6, 0))
        # Issue #16 : moyenne de deux voies (ou plus), affichée comme une voie de plus
        ttk.Button(row, text=_("FFT…"), style="Small.TButton",
                   command=self.open_fft).pack(side=tk.RIGHT)
        ttk.Button(row, text=_("Moyenne…"), style="Small.TButton",
                   command=self.open_averages).pack(side=tk.RIGHT, padx=(0, 6))
        # Issue #20 : conversion d'unités (A <-> mA…)
        ttk.Button(row, text=_("Unités…"), style="Small.TButton",
                   command=self.open_units).pack(side=tk.RIGHT, padx=(0, 6))
        tree_frame = ttk.Frame(box, style="Card.TFrame")
        tree_frame.pack(fill=tk.BOTH, expand=True)
        self.tree = ttk.Treeview(tree_frame, selectmode="none", height=11, show="tree")
        self.tree.column("#0", width=350, stretch=True)
        self.tree.tag_configure("file", font=self.fonts.strong)
        self.tree.tag_configure("off", foreground=C["muted_fg"])
        tree_scroll = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tree_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.bind("<Button-1>", self._on_tree_click)
        self.lbl_reference = ttk.Label(box, text="", style="Muted.Card.TLabel", wraplength=350, justify=tk.LEFT)
        self.lbl_reference.pack(anchor=tk.W, pady=(8, 0))

        # --- US-03 : nettoyage automatique
        def help_action(section):
            return lambda header: ttk.Button(header, text="?", style="Icon.TButton", width=2,
                                             command=lambda: HelpWindow.open(self.root, section)).pack(side=tk.RIGHT)

        outer, clean = card(side, _("Nettoyage"), _("Pics parasites et bruit des voies cochées."),
                            actions=help_action(_("Nettoyage")))
        outer.pack(fill=tk.X, padx=(0, 12), pady=(0, 12))
        self.chk_noise = tk.BooleanVar(value=True)
        self.chk_peaks = tk.BooleanVar(value=True)
        self.chk_offset = tk.BooleanVar(value=False)  # option : ne jamais décaler de vraies mesures par défaut
        self.chk_show_raw = tk.BooleanVar(value=True)
        self.chk_zero = tk.BooleanVar(value=False)  # option : repos forcés à 0 (cumulable avec le lissage)
        ttk.Checkbutton(clean, text=_("Supprimer les pics parasites"), variable=self.chk_peaks,
                        style="Card.TCheckbutton").pack(anchor=tk.W)
        ttk.Checkbutton(clean, text=_("Réduire le bruit (lissage, garde le niveau)"), variable=self.chk_noise,
                        style="Card.TCheckbutton").pack(anchor=tk.W)
        ttk.Checkbutton(clean, text=_("Forcer les repos à 0 (option)"), variable=self.chk_zero,
                        style="Card.TCheckbutton").pack(anchor=tk.W)
        ttk.Checkbutton(clean, text=_("Corriger le décalage de zéro (option)"), variable=self.chk_offset,
                        style="Card.TCheckbutton").pack(anchor=tk.W)
        ttk.Checkbutton(clean, text=_("Montrer les données brutes (en gris)"),
                        variable=self.chk_show_raw, style="Card.TCheckbutton",
                        command=self.redraw).pack(anchor=tk.W, pady=(6, 0))
        row = ttk.Frame(clean, style="Card.TFrame")
        row.pack(fill=tk.X, pady=(10, 0))
        for text, command, style in (
            (_("Nettoyer…"), self.clean_selected, "Primary.TButton"),
            (_("Annuler le nettoyage"), self.restore_selected, "TButton"),
        ):
            button = ttk.Button(row, text=text, command=command, style=style)
            button.pack(side=tk.LEFT, padx=(0, 6))
            self._action_buttons.append(button)
        # Retour client (#19) : partie d'un essai en négatif -> valeur absolue des données
        button = ttk.Button(clean, text=_("Valeur absolue |x| (zone affichée)…"), command=self.make_absolute)
        button.pack(anchor=tk.W, pady=(6, 0))
        self._action_buttons.append(button)

        # --- Issue #12 : essai plus long (cycles dupliqués / retirés)
        outer, cyc = card(side, _("Cycles"), _("Essai plus long : dupliquer ou retirer des cycles entiers."),
                          actions=lambda header: ttk.Button(header, text="?", style="Icon.TButton", width=2,
                                                            command=lambda: HelpWindow.open(self.root, "Cycles")
                                                            ).pack())
        outer.pack(fill=tk.X, padx=(0, 12), pady=(0, 12))
        row = ttk.Frame(cyc, style="Card.TFrame")
        row.pack(fill=tk.X)
        button = ttk.Button(row, text=_("Cycles…"), style="Primary.TButton", command=self.open_cycles)
        button.pack(side=tk.LEFT)
        self._action_buttons.append(button)
        self.btn_undo_cycles = ttk.Button(row, text=_("Annuler la modification"), command=self.undo_cycles)
        self.btn_undo_cycles.pack(side=tk.LEFT, padx=(6, 0))
        self.lbl_cycles = ttk.Label(cyc, style="Muted.Card.TLabel", wraplength=330, justify=tk.LEFT)
        self.lbl_cycles.pack(anchor=tk.W, pady=(6, 0))

        # --- Superposition de fichiers : base de temps et grille d'export
        outer, base = card(side, _("Base de temps"), _("Comment superposer plusieurs fichiers."),
                           actions=help_action(_("Base de temps")))
        outer.pack(fill=tk.X, padx=(0, 12), pady=(0, 12))
        self.time_mode_var = tk.StringVar(value=_(TIME_MODES[self.session.time_mode]))
        mode_box = ttk.Combobox(base, textvariable=self.time_mode_var, values=[_(v) for v in TIME_MODES.values()],
                                state="readonly")
        mode_box.pack(fill=tk.X)
        mode_box.bind("<<ComboboxSelected>>", self._on_time_mode)
        self.lbl_window = ttk.Label(base, text="", style="Muted.Card.TLabel", wraplength=350, justify=tk.LEFT)
        self.lbl_window.pack(anchor=tk.W, pady=(6, 0))
        ttk.Label(base, text=_("Grille d'export"), style="Strong.Card.TLabel").pack(anchor=tk.W, pady=(10, 4))
        self.export_step_var = tk.StringVar(value=_(EXPORT_STEPS[self.session.export_step_s]))
        step_box = ttk.Combobox(base, textvariable=self.export_step_var, values=[_(v) for v in EXPORT_STEPS.values()],
                                state="readonly")
        step_box.pack(fill=tk.X)
        step_box.bind("<<ComboboxSelected>>", self._on_export_step)

        # --- US-04 : décalage temporel des courbes climatiques
        outer, shift = card(side, _("Enceinte climatique"),
                            _("Retard de l'enceinte (décalage dans le temps des voies choisies, °C par "
                              "défaut) et correction des températures et humidités mesurées."))
        outer.pack(fill=tk.X, padx=(0, 12), pady=(0, 12))
        row = ttk.Frame(shift, style="Card.TFrame")
        row.pack(fill=tk.X)
        self.offset_var = tk.DoubleVar(value=0.0)
        self.offset_scale = ttk.Scale(row, from_=-30, to=30, orient=tk.HORIZONTAL,
                                      variable=self.offset_var, command=self._on_offset)
        self.offset_scale.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.lbl_offset = ttk.Label(row, text=_("0,0 min"), style="Card.TLabel", width=9, anchor=tk.E)
        self.lbl_offset.pack(side=tk.LEFT, padx=(8, 6))
        ttk.Button(row, text="0", style="Icon.TButton", width=2,
                   command=lambda: self._set_offset(0.0)).pack(side=tk.LEFT)
        # Voies qui suivent le curseur (issue #13) : les °C par défaut, ou choisies à la main
        row = ttk.Frame(shift, style="Card.TFrame")
        row.pack(fill=tk.X, pady=(6, 0))
        self.lbl_shifted = ttk.Label(row, style="Muted.Card.TLabel", wraplength=190, justify=tk.LEFT)
        self.lbl_shifted.pack(side=tk.LEFT, anchor=tk.W)
        ttk.Button(row, text=_("Voies décalées…"), command=self.edit_shifted_channels).pack(side=tk.RIGHT, anchor=tk.N)

        # --- Issue #11 : corrections de température / d'humidité (affichée = mesurée + correction)
        self.temp_offset_var = self._correction_row(shift, _("Correction de température"), "°C",
                                                    self.session.temperature_offset, "temperature_offset")
        self.hum_offset_var = self._correction_row(shift, _("Correction d'humidité"), "%HR",
                                                   self.session.humidity_offset, "humidity_offset")
        row = ttk.Frame(shift, style="Card.TFrame")
        row.pack(fill=tk.X, pady=(6, 0))
        self.lbl_temp_offset = ttk.Label(row, style="Muted.Card.TLabel", wraplength=240, justify=tk.LEFT)
        self.lbl_temp_offset.pack(side=tk.LEFT, anchor=tk.W)
        ttk.Button(row, text=_("Par sonde…"), command=self.edit_probe_corrections).pack(side=tk.RIGHT, anchor=tk.N)
        self._show_temperature_offset()

        # --- US-05 : correction au clic
        outer, edit = card(side, _("Correction au clic"),
                           _("Clic gauche sur un point abîmé : il est interpolé avec ses voisins."))
        outer.pack(fill=tk.X, padx=(0, 12), pady=(0, 4))
        self.chk_click_edit = tk.BooleanVar(value=True)
        ttk.Checkbutton(edit, text=_("Activée (sauf pendant zoom / déplacement)"), variable=self.chk_click_edit,
                        style="Card.TCheckbutton").pack(anchor=tk.W)
        return scroll

    def _build_plot(self, parent) -> tk.Frame:
        outer = bordered(parent)
        frame = ttk.Frame(outer, style="Card.TFrame", padding=(8, 8, 8, 4))
        frame.pack(fill=tk.BOTH, expand=True)
        self.figure = Figure(figsize=(8, 5), dpi=100, facecolor=C["card"])
        # Conteneur à taille imposée par la fenêtre : sous Windows à 125 % / 150 %, Matplotlib
        # agrandit la zone de dessin demandée ; elle ne doit jamais déborder (effet « zoomé »).
        holder = ttk.Frame(frame, style="Card.TFrame")
        holder.pack_propagate(False)
        self.canvas = FigureCanvasTkAgg(self.figure, master=holder)
        toolbar = _Toolbar(self.canvas, frame, on_home=self._on_home, on_edit=self.edit_axes,
                           on_legend=self.toggle_legend, on_multi=self.open_multiplot)
        toolbar.update()
        _flatten_toolbar(toolbar)
        toolbar.pack(side=tk.BOTTOM, fill=tk.X)
        line = tk.Frame(frame, height=1, background=C["border"])
        line.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 2))
        holder.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        widget = self.canvas.get_tk_widget()
        widget.configure(background=C["card"], highlightthickness=0)
        widget.pack(fill=tk.BOTH, expand=True)
        self.plot = PlotManager(self.figure)
        self.corrector = ClickCorrector(
            self.figure, self._on_point_clicked,
            is_enabled=lambda: self.chk_click_edit.get() and not self.busy,
        )

        # État vide : invitation à ouvrir des fichiers
        self.empty_panel, empty = card(frame, padding=28)
        icon = tk.Canvas(empty, width=56, height=56, background=C["card"], highlightthickness=0)
        icon.create_oval(2, 2, 54, 54, fill=C["muted"], outline=C["muted"])
        icon.create_line(15, 34, 22, 34, 27, 20, 32, 38, 37, 27, 42, 27, fill=C["fg_soft"], width=2.5,
                         capstyle=tk.ROUND, joinstyle=tk.ROUND)
        icon.pack(pady=(0, 12))
        ttk.Label(empty, text=_("Aucun fichier ouvert"), style="Title.Card.TLabel").pack()
        ttk.Label(empty, text=_("Ouvrez un export Graphtec, nanodac… (CSV, TXT, DAT).\n"
                              "Le format est détecté automatiquement."),
                  style="Muted.Card.TLabel", justify=tk.CENTER).pack(pady=(4, 16))
        buttons = ttk.Frame(empty, style="Card.TFrame")
        buttons.pack()
        ttk.Button(buttons, text=_("Ouvrir des fichiers…"), style="Primary.TButton",
                   command=self.open_files).pack(side=tk.LEFT, padx=(0, 6))
        if all((EXAMPLES_DIR / f).is_file() for f in EXAMPLE_FILES):
            ttk.Button(buttons, text=_("Essayer avec les exemples"),
                       command=lambda: self.open_files([str(EXAMPLES_DIR / f) for f in EXAMPLE_FILES])
                       ).pack(side=tk.LEFT)

        # Indicateur de chargement, affiché par-dessus le graphique
        self.busy_panel, busy = card(frame, padding=22)
        self.busy_text = tk.StringVar()
        ttk.Label(busy, text=_("Traitement en cours…"), style="Title.Card.TLabel").pack(anchor=tk.W)
        ttk.Label(busy, textvariable=self.busy_text, style="Muted.Card.TLabel", wraplength=380,
                  justify=tk.LEFT).pack(anchor=tk.W, pady=(4, 14))
        self.busy_bar = ttk.Progressbar(busy, mode="indeterminate", length=380)
        self.busy_bar.pack(fill=tk.X)
        return outer

    def _build_statusbar(self) -> None:
        self.status = tk.StringVar()
        bar = ttk.Frame(self.root, padding=(16, 5))
        bar.pack(fill=tk.X, side=tk.BOTTOM)
        separator(self.root).pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Label(bar, textvariable=self.status, style="Muted.TLabel").pack(side=tk.LEFT)
        ttk.Label(bar, text="{} v{}".format(APP_NAME, __version__), style="Muted.TLabel").pack(side=tk.RIGHT)

    # ==================================================================== actions

    def open_files(self, paths: List[str] = None, preview: bool = None) -> None:
        """US-01 : import (boîte de dialogue, ou liste de chemins pour les scripts).

        ``preview`` : fenêtre d'aperçu avant import (issue #10). Par défaut : selon la préférence
        pour les fichiers choisis à la main, et toujours pour un classeur à plusieurs feuilles.
        """
        if self.busy:
            return
        interactive = paths is None
        if paths is None:
            paths = filedialog.askopenfilenames(
                parent=self.root, title=_("Ouvrir des fichiers de mesure"),
                initialdir=self._last_dir, filetypes=[(_(d), pattern) for d, pattern in FILE_TYPES],
            )
        if not paths:
            return
        self._last_dir = str(Path(paths[0]).parent)
        if preview is None:
            preview = needs_dialog(paths) or (interactive and preview_enabled())
        if preview:
            ImportDialog(self, list(paths))
            return
        self.run_in_background(
            _("Chargement de {} fichier(s)…").format(len(paths)),
            lambda progress: self.session.read_files(paths, progress),
            self._on_files_read,
        )

    def _on_files_read(self, result) -> None:
        loaded, errors = result
        self.session.add_measurements(loaded)
        for m in loaded:
            for ch in m.channels:
                self._checked[(m.name, ch.label)] = True
        self._rebuild_tree()
        self._update_offset_range()
        self.redraw()
        if loaded:
            self._set_status(_("{} fichier(s) importé(s) : {} voie(s) tracée(s).").format(
                len(loaded), sum(len(m.channels) for m in loaded)))
            notes = ["• {} : {}".format(m.name, " ".join(m.warnings)) for m in loaded if m.warnings]
            notes += ["• " + m.align_note for m in self.session.measurements.values() if m.align_note]
            if notes:
                messagebox.showwarning(_("Import"), _("Fichiers chargés avec remarques :\n\n") + "\n".join(notes),
                                       parent=self.root)
        for path, message in errors:
            self._report_unreadable(path, message)

    def merge_folder(self, folder: str = None, target: str = None) -> None:
        """Retour client (#19) : tous les CSV / .GBD d'un dossier fusionnés d'un coup."""
        if self.busy:
            return
        if folder is None:
            folder = filedialog.askdirectory(parent=self.root, title=_("Dossier à fusionner"),
                                             initialdir=self._last_dir, mustexist=True)
        if not folder:
            return
        try:
            paths = [str(p) for p in folder_files(folder)]
        except MergeError as exc:
            messagebox.showinfo(_("Fusion"), str(exc), parent=self.root)
            return
        self._last_dir = str(folder)
        self.merge_files(paths, target, default_name="{}_fusion.csv".format(Path(folder).name))

    def merge_files(self, paths: List[str] = None, target: str = None, default_name: str = None,
                    close_gaps: bool = False) -> None:
        """Issue #19 : plusieurs CSV (ou .GBD Graphtec) fusionnés en un seul fichier trié par date-heure, puis ouvert
        comme un seul essai. ``paths`` / ``target`` : pour les scripts (sans boîte de dialogue)."""
        if self.busy:
            return
        if paths is None:
            paths = filedialog.askopenfilenames(
                parent=self.root, title=_("Fichiers à fusionner (dans n'importe quel ordre)"),
                initialdir=self._last_dir, filetypes=[(_(d), p) for d, p in FILE_TYPES if "Excel" not in d])
        if not paths:
            return
        if len(paths) < 2:
            messagebox.showinfo(_("Fusion"), _("Choisissez au moins deux fichiers à fusionner."), parent=self.root)
            return
        first = Path(paths[0])
        self._last_dir = str(first.parent)
        if target is None:
            suffix = ".csv" if first.suffix.lower() in ("", ".gbd") else first.suffix  # .GBD -> CSV
            target = filedialog.asksaveasfilename(
                parent=self.root, title=_("Enregistrer le fichier fusionné"), initialdir=str(first.parent),
                initialfile=default_name or _("{}_fusion{}").format(first.stem, suffix), defaultextension=suffix,
                filetypes=[(_("Texte (CSV, TXT, DAT)"), "*.csv *.txt *.dat *.CSV *.TXT *.DAT")])
        if not target:
            return

        self._merge_args = (list(paths), target)

        def work(progress):
            try:
                return merge_files(paths, target, progress, close_gaps=close_gaps)
            except MergeError as exc:  # fichier incompatible : message clair, pas de rapport d'erreur
                return exc

        self.run_in_background(_("Fusion de {} fichiers…").format(len(paths)), work, self._on_merged,
                               error_title=_("Fusion"))

    def _on_merged(self, result) -> None:
        if isinstance(result, MergeError):
            messagebox.showerror(_("Fusion impossible"), str(result) + _("\n\nAucun fichier n'a été écrit."),
                                 parent=self.root)
            return
        if result.gaps and not result.gaps_closed and result.can_close_gaps:
            choice = long_choice(
                self.root, _("Trous entre les fichiers"),
                _("{} trou(s) entre les fichiers (enregistreur arrêté), {} au total. Conserver les trous ?\n\n"
                  "• Conserver : date-heure réelle, les trous restent visibles.\n"
                  "• Supprimer : fichiers mis bout à bout, sans trou ; la date-heure des fichiers suivants est "
                  "avancée (mesures inchangées, noté dans le journal).").format(
                      result.gaps, format_hms_safe(result.gap_total_s / 60.0)),
                result.gap_notes,
                [(_("Conserver les trous"), "keep", True), (_("Supprimer les trous"), "close", False)],
                cancel="keep")
            if choice == "close":
                paths, target = self._merge_args
                self.merge_files(paths, target, close_gaps=True)
                return
        self.session.log(merge_summary(result))
        for note in result.notes:
            self.session.log(_("Fusion : {}").format(note))
        details = [_("Fichiers, dans l'ordre chronologique : {}.").format(", ".join(p.name for p in result.files))]
        long_info(self.root, _("Fusion terminée"),
                  merge_headline(result) + _("\n\nLe fichier fusionné va être ouvert."), details + result.notes)
        self.open_files([str(result.path)], preview=False)

    def _report_unreadable(self, path: Path, message: str) -> None:
        """Fichier refusé : explication + extrait à envoyer pour adapter le logiciel."""
        if messagebox.askyesno(_("Fichier non conforme"),
            message + _("\n\nEnregistrer un extrait ANONYMISÉ de ce fichier pour l'envoyer au développeur ? "
                        "En-têtes, dates et heures sont conservés ; les valeurs de mesure sont remplacées par "
                        "des nombres au hasard."),
            icon=messagebox.ERROR, parent=self.root,
        ):
            self.save_anonymized_extract(path, self.root)

    def save_anonymized_extract(self, path, parent) -> None:
        """Extrait sans les mesures (structure du fichier seulement), à joindre à un ticket."""
        path = Path(path)
        target = filedialog.asksaveasfilename(
            parent=parent, title=_("Enregistrer l'extrait anonymisé"),
            initialfile=_("{}_extrait_anonymise.txt").format(path.stem), defaultextension=".txt",
            filetypes=[("Texte", "*.txt")],
        )
        if not target:
            return
        try:
            write_anonymized_extract(path, target)
        except Exception as exc:  # fichier illisible : extrait brut à défaut
            log_error(traceback.format_exc())
            write_extract(path, target)
            messagebox.showwarning(_("Extrait"), _("Extrait brut enregistré (anonymisation impossible : {}) :\n{}")
                                   .format(exc, target), parent=parent)
            return
        messagebox.showinfo(_("Extrait anonymisé"), _("Extrait enregistré :\n{}\n\nIl ne contient pas vos "
                                                     "mesures : vous pouvez le joindre au ticket.").format(target),
                            parent=parent)

    def select_all(self, state: bool) -> None:
        if self.busy:
            return
        for key in self._checked:
            self._checked[key] = state
        self._refresh_checkmarks()
        self.redraw()

    def reset_all(self) -> None:
        if self.busy or not self.session.measurements:
            return
        if not messagebox.askyesno(_("Réinitialiser"), _("Décharger tous les fichiers ?\n"
                                   "Les nettoyages et corrections non exportés seront perdus."),
                                   parent=self.root):
            return
        self.session.clear()
        self._checked.clear()
        self.plot_settings = initial_plot_settings()
        if self.multiplot_dialog is not None:
            self.multiplot_dialog.close()
        self.multi_layout = None
        self._set_offset(0.0)
        self._rebuild_tree()
        self.redraw()
        self._set_status(_("Tous les fichiers ont été déchargés."))

    def edit_axes(self) -> None:
        """Fenêtre « Modifier les axes et les courbes » (bouton de la barre d'outils)."""
        if self.busy or self.plot.current_view() is None:
            messagebox.showinfo(_("Axes et courbes"), _("Cochez au moins une voie."), parent=self.root)
            return
        AxesDialog(self, self.selected_keys())

    def apply_plot_settings(self, settings: PlotSettings) -> None:
        # Valeur absolue : affichage seulement, mais noté dans le journal (traçabilité des figures)
        for key in set(settings.curves) | set(self.plot_settings.curves):
            old, new = self.plot_settings.curves.get(key), settings.curves.get(key)
            before, after = bool(old and old.absolute), bool(new and new.absolute)
            if before != after:
                self.session.log((_("Affichage en valeur absolue |x| : {} [{}] (données inchangées)") if after else
                                  _("Affichage en valeur absolue désactivé : {} [{}]")).format(key[1], key[0]))
        self.plot_settings = settings
        if settings.tick_steps() != (get_setting("tick_steps") or {}):
            set_setting("tick_steps", settings.tick_steps())  # issue #17 : pas de graduation mémorisés
        # Le zoom en cours est gardé si aucune limite de temps n'a été saisie
        keep = settings.x.min is None and settings.x.max is None
        self._redraw_with_view(self.plot.current_view() if keep else None)
        self._set_status(_("Axes et courbes mis à jour (gardés jusqu'au bouton « Maison »)."))

    def toggle_legend(self) -> None:
        """Bouton « Légende » : masque la légende, ou la réaffiche à sa dernière position."""
        settings = self.plot_settings
        if settings.legend == "hidden":
            settings.legend = getattr(self, "_legend_position", "right")
        else:
            self._legend_position = settings.legend
            settings.legend = "hidden"
        self._redraw_with_view(self.plot.current_view())

    def _on_home(self) -> None:
        """Bouton « Maison » : limites automatiques (titres, libellés et styles gardés)."""
        self.plot_settings.clear_limits()
        self.redraw()

    def open_averages(self) -> None:
        if self.busy:
            return
        if not self.session.measurements:
            messagebox.showinfo(_("Moyenne de voies"), _("Ouvrez d'abord des fichiers de mesure."), parent=self.root)
            return
        AveragesDialog(self, [k for k in self.selected_keys() if not self.session.is_average(k)])

    def open_units(self):
        """Issue #20 : fenêtre « Unités des voies » (A <-> mA, V <-> mV, mbar <-> bar…)."""
        if self.busy:
            return None
        if not self.session.measurements:
            messagebox.showinfo(_("Unités des voies"), _("Ouvrez d'abord des fichiers de mesure."), parent=self.root)
            return None
        return UnitsDialog(self)

    def convert_units(self, changes) -> None:
        """Convertit chaque voie de ``changes`` {(fichier, voie): unité}. ValueError si impossible
        (rien n'est converti)."""
        for key, unit in changes.items():  # vérifier tout avant de convertir quoi que ce soit
            ch = self.session.measurements[key[0]].channel(key[1])
            self.session.convert_unit(key, ch.unit)  # même unité : aucun effet, mais lève si interdit
        if self.multiplot_dialog is not None:  # fermée d'abord : sa liste des voies (noms, unités) change
            self.multiplot_dialog.close()
        for key, unit in changes.items():
            new_key = self.session.convert_unit(key, unit)
            if new_key != key:  # voie renommée (« I (A) » -> « I (mA) ») : coche et style suivent
                if key in self._checked:
                    self._checked[new_key] = self._checked.pop(key)
                if key in self.plot_settings.curves:
                    self.plot_settings.curves[new_key] = self.plot_settings.curves.pop(key)
                if self.multi_layout is not None:
                    self.multi_layout.rename_key(key, new_key)
        self._rebuild_tree()
        self._redraw_with_view(None)  # nouvelles valeurs : limites des axes recalculées
        self._set_status(_("Unité convertie pour {} voie(s) (noté dans le journal).").format(len(changes)))

    def open_multiplot(self):
        """Issue #21 : plusieurs graphes titrés (ex. Température, Tension, Courant) sur une page A4."""
        if self.busy:
            return None
        if not self.session.measurements:
            messagebox.showinfo(_("Multi-graphes A4"), _("Ouvrez d'abord des fichiers de mesure."), parent=self.root)
            return None
        if self.multiplot_dialog is not None:
            self.multiplot_dialog.close()  # recréée : voies à jour (fichiers ajoutés ou retirés)
        if self.multi_layout is None:
            self.multi_layout = default_layout(self.session, self.selected_keys())
        else:
            self.multi_layout.keep_only([(m.name, ch.label) for m in self.session.measurements.values()
                                         for ch in m.channels])
        self.multiplot_dialog = MultiPlotDialog(self)
        return self.multiplot_dialog

    def open_folder_annex(self):
        """Retour client #22 : annexe automatique depuis un dossier (un sous-dossier par axe)."""
        if self.busy:
            return None
        return ask_folder_annex(self)

    def create_folder_annex(self, groups, specimens_text: str, title: str, test_type: str,
                            orientation: str) -> None:
        """Charge les fichiers des axes (sauf ceux déjà ouverts), puis construit l'annexe et l'ouvre."""
        already = {Path(m.path).resolve(): m for m in self.session.measurements.values()}
        paths = [p for g in groups for p in g.files if Path(p).resolve() not in already]
        self._last_dir = str(Path(groups[0].files[0]).parent.parent)

        def done(result):
            loaded, errors = result
            self.session.add_measurements(loaded)
            for m in loaded:
                for ch in m.channels:
                    self._checked[(m.name, ch.label)] = False  # tracées dans l'annexe, pas dans le graphique
            # Chaque essai démarre à 0 : les graphes de l'annexe ont le même axe du temps
            self.session.set_time_mode("zero")
            self.time_mode_var.set(_(TIME_MODES["zero"]))
            self._rebuild_tree()
            self._update_window_label()
            self.redraw()
            by_path = {Path(m.path).resolve(): m for m in self.session.measurements.values()}
            measurements = {p: by_path[Path(p).resolve()] for g in groups for p in g.files
                            if Path(p).resolve() in by_path}
            for path, message in errors:
                self._report_unreadable(path, message)
            try:
                layout = build_layout(groups, measurements, specimen_names(specimens_text), title, test_type,
                                      orientation)
            except ValueError as exc:
                messagebox.showinfo(_("Annexe automatique"), str(exc), parent=self.root)
                return
            self.session.log(_("Annexe automatique : {} graphe(s), axes {}").format(
                len(layout.panels), ", ".join(g.name or "—" for g in groups)))
            if self.multiplot_dialog is not None:
                self.multiplot_dialog.close()
            self.multi_layout = layout
            self.open_multiplot()
            self._set_status(_("Annexe automatique créée : {} graphe(s) sur {} page(s).").format(
                len(layout.panels), len(layout.pages())))

        self.run_in_background(_("Lecture des fichiers de l'annexe…"),
                               lambda progress: self.session.read_files(paths, progress), done,
                               error_title=_("Annexe impossible"))

    def _report_layout(self):
        """Page multi-graphes à ajouter au rapport PDF (cochée dans sa fenêtre), sinon None."""
        layout = self.multi_layout
        if layout is None or not layout.in_report:
            return None
        if self.multiplot_dialog is not None:
            self.multiplot_dialog._read_panels()
        layout.keep_only([(m.name, ch.label) for m in self.session.measurements.values() for ch in m.channels])
        return None if layout.is_empty() else layout

    def open_fft(self):
        """Spectre FFT des voies cochées, sur la zone affichée (issue #16)."""
        if self.busy:
            return None
        if not self.session.measurements:
            messagebox.showinfo(_("Spectre FFT"), _("Ouvrez d'abord des fichiers de mesure."), parent=self.root)
            return None
        return FftDialog(self, self.selected_keys(), self.plot.current_view())

    def add_average(self, keys) -> None:
        """Ajoute la voie « Moyenne … » des voies choisies et l'affiche. ValueError si impossible."""
        key = self.session.add_average(keys)
        self._checked[key] = True
        self._rebuild_tree()
        self._redraw_with_view(self.plot.current_view())
        self._set_status(_("Moyenne affichée : {} (voie calculée, mesures inchangées).").format(key[1]))

    def remove_average(self, key) -> None:
        self.session.remove_average(key)
        self._checked.pop(key, None)
        self._rebuild_tree()
        self._redraw_with_view(self.plot.current_view())
        self._set_status(_("Moyenne retirée : {}.").format(key[1]))

    def clean_selected(self) -> None:
        keys = [k for k in self.selected_keys() if not self.session.is_average(k)]
        if not keys:
            messagebox.showinfo(_("Nettoyage"), _("Cochez au moins une voie."), parent=self.root)
            return
        if self.busy:
            return
        return CleaningDialog(self, keys)

    def apply_cleaning(self, keys, options: CleaningOptions, thresholds=None, offsets=None) -> None:
        """Applique le nettoyage réglé dans la fenêtre « Nettoyer… » (en arrière-plan)."""

        def done(report):
            self.redraw()
            parts = [_("{} voie(s) nettoyée(s)").format(len(keys))]
            if options.remove_peaks:
                parts.append(_("{} point(s) de pics corrigés").format(_thousands(report.peak_points)))
            if options.remove_noise:
                parts.append(_("bruit lissé (niveaux conservés)"))
            if options.zero_rest:
                parts.append(_("{} point(s) de bruit mis à 0").format(_thousands(report.noise_points)))
            if self.chk_show_raw.get():
                parts.append(_("données brutes en gris pour comparer"))
            self._set_status(" · ".join(parts) + ".")

        self.run_in_background(
            _("Nettoyage de {} voie(s)…").format(len(keys)),
            lambda progress: self.session.apply_cleaning(keys, options, thresholds, offsets, progress), done,
        )

    def open_cycles(self) -> None:
        keys = self.selected_keys()
        if not keys:
            messagebox.showinfo(_("Cycles"), _("Cochez au moins une voie."), parent=self.root)
            return
        if not self.busy:
            CyclesDialog(self, keys)

    def apply_cycle_edit(self, key, edit) -> None:
        """Duplique / retire des cycles sur toutes les voies du fichier (en arrière-plan)."""

        def done(delta):
            self._rebuild_tree()
            self.redraw()
            self._update_cycles_label()
            self._set_status((_("{} points ajoutés (NON MESURÉS) dans {}.") if delta > 0
                              else _("{} points retirés de {}.")).format(abs(delta), key[0]))

        self.run_in_background(_("Modification des cycles de {}…").format(key[0]),
                               lambda progress: self.session.apply_cycle_edit(key, edit), done)

    def undo_cycles(self) -> None:
        name = self.session.undo_last_cycle_edit()
        if name:
            self._rebuild_tree()
            self.redraw()
            self._set_status(_("Modification de cycles annulée : {}").format(name))
        self._update_cycles_label()

    def _update_cycles_label(self) -> None:
        lines = self.session.synthetic_summary()
        self.lbl_cycles.configure(text="\n".join(lines) or _("Aucun cycle ajouté."),
                                  foreground=C["fg"] if lines else C["muted_fg"])
        self.btn_undo_cycles.state(["!disabled"] if self.session.can_undo_cycles() else ["disabled"])

    def make_absolute(self, confirm: bool = True) -> None:
        """Points négatifs des voies cochées rendus positifs, sur la zone affichée (zoom)."""
        keys = [k for k in self.selected_keys() if not self.session.is_average(k)]
        if self.busy:
            return
        if not keys:
            messagebox.showinfo(_("Valeur absolue"), _("Cochez au moins une voie."), parent=self.root)
            return
        view = self.plot.current_view()
        zone = (_("de {} à {}").format(format_hms_safe(min(view)), format_hms_safe(max(view)))
                if view is not None and not self.session.percent_axis else _("zone affichée"))
        if confirm and not messagebox.askyesno(
                _("Valeur absolue"),
                _("Rendre positifs les points négatifs de {} voie(s) cochée(s), sur la zone affichée ({}) ?\n\n"
                  "Les données sont modifiées (graphique, exports, rapport) et c'est noté dans le journal. "
                  "Zoomez d'abord sur la partie à corriger. Pour revenir en arrière : « Annuler le nettoyage ».")
                .format(len(keys), zone), parent=self.root):
            return
        changed = self.session.make_absolute(keys, view)
        self.redraw_keep_view()
        self._set_status(_("Valeur absolue appliquée : {} point(s) négatif(s) rendu(s) positif(s) sur {} voie(s).")
                         .format(sum(changed.values()), len(changed)))

    def redraw_keep_view(self) -> None:
        self._redraw_with_view(self.plot.current_view())

    def restore_selected(self) -> None:
        keys = self.selected_keys()
        if keys and not self.busy:
            self.session.restore_raw(keys)
            self.redraw()
            self._set_status(_("Données brutes restaurées pour {} voie(s).").format(len(keys)))

    def export_csv(self) -> None:
        """US-06 : export des voies cochées."""
        keys = self.selected_keys()
        if not keys:
            messagebox.showinfo(_("Export"), _("Cochez au moins une voie à exporter."), parent=self.root)
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title=_("Exporter les données nettoyées"),
            defaultextension=".csv", initialfile="analyser_data_export.csv",
            filetypes=[(_("CSV (séparateur ;)"), "*.csv")],
        )
        if not path:
            return

        def done(df):
            messagebox.showinfo(_("Export terminé"),
                _("{} lignes × {} voies exportées dans :\n{}\n\nJournal des traitements joint :\n{}").format(
                    _thousands(len(df)), len(keys), path, journal_path(path)),
                parent=self.root,
            )
            self._set_status(_("Export : {}").format(path))

        self.run_in_background(
            _("Export de {} voie(s) vers {}…").format(len(keys), Path(path).name),
            lambda progress: self.session.export_csv(path, keys, progress), done,
            error_title=_("Export impossible"),
        )

    def export_image(self) -> None:
        """Image du graphique tel qu'affiché (pour un rapport), A4 paysage."""
        keys = self.selected_keys()
        if not keys:
            messagebox.showinfo(_("Image"), _("Cochez au moins une voie."), parent=self.root)
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title=_("Enregistrer l'image du graphique"), defaultextension=".png",
            initialfile="analyser_data_graphique.png",
            filetypes=[(_("Image PNG"), "*.png"), ("Document PDF", "*.pdf"), (_("Image vectorielle SVG"), "*.svg")],
        )
        if not path:
            return
        view = self.plot.current_view()
        self.run_in_background(
            _("Création de l'image {}…").format(Path(path).name),
            lambda progress: save_figure_image(self.session, keys, view, path, settings=self.plot_settings),
            lambda result: self._set_status(_("Image enregistrée : {}").format(path)),
            error_title=_("Image impossible"),
        )

    def export_report(self) -> None:
        """Rapport PDF : synthèse, statistiques, graphique et journal des traitements."""
        keys = self.selected_keys()
        if not keys:
            messagebox.showinfo(_("Rapport"), _("Cochez au moins une voie."), parent=self.root)
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title=_("Enregistrer le rapport PDF"), defaultextension=".pdf",
            initialfile="analyser_data_rapport.pdf", filetypes=[("Document PDF", "*.pdf")],
        )
        if not path:
            return
        view = self.plot.current_view()
        layout = self._report_layout()

        def done(result):
            self._set_status(_("Rapport enregistré : {}").format(path))
            messagebox.showinfo(_("Rapport enregistré"), _("Rapport PDF enregistré :\n{}").format(path), parent=self.root)

        self.run_in_background(
            _("Création du rapport {}…").format(Path(path).name),
            lambda progress: build_report(self.session, keys, view, path, progress=progress,
                                          settings=self.plot_settings, layout=layout), done,
            error_title=_("Rapport impossible"),
        )

    def show_journal(self) -> None:
        """Journal des traitements (traçabilité) dans une fenêtre."""
        JournalWindow.open(self.root, self.session.journal_text())

    # ======================================================= traitements longs

    def run_in_background(self, message: str, work, on_done, error_title: str = "Erreur") -> None:
        """Exécute ``work(progress)`` dans un thread, avec l'indicateur de chargement.

        Tkinter n'est pas thread-safe : le thread ne touche jamais à l'interface, il
        envoie ses messages dans une file que la boucle Tkinter relève toutes les 100 ms.
        """
        if self.busy:
            return
        self._set_busy(True, message)
        messages: "queue.Queue" = queue.Queue()

        def target():
            try:
                result = work(lambda text, fraction=None: messages.put(("progress", text, fraction)))
                messages.put(("done", result))
            except Exception as exc:  # remonté à l'utilisateur dans la boucle Tkinter
                messages.put(("error", exc, traceback.format_exc()))

        # Objets Tkinter des fenêtres fermées libérés ICI (fil principal) : sinon le ramasse-miettes
        # peut le faire dans le fil de calcul et Tkinter écrit des erreurs dans la console.
        gc.collect()
        threading.Thread(target=target, daemon=True).start()
        self.root.after(100, self._poll_background, messages, on_done, error_title)

    def _poll_background(self, messages, on_done, error_title) -> None:
        try:
            while True:
                item = messages.get_nowait()
                if item[0] == "progress":
                    self.busy_text.set(item[1])
                    self._set_status(item[1])
                    self._set_fraction(item[2])
                    continue
                self._set_busy(False)
                if item[0] == "done":
                    on_done(item[1])
                else:
                    self._report_error(error_title, item[1], item[2])
                return
        except queue.Empty:
            self.root.after(100, self._poll_background, messages, on_done, error_title)

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self.busy = busy
        state = tk.DISABLED if busy else tk.NORMAL
        for button in self._action_buttons:
            button.config(state=state)
        if busy:
            self.busy_text.set(message)
            self._set_status(message)
            self.empty_panel.place_forget()
            self.busy_panel.place(relx=0.5, rely=0.45, anchor=tk.CENTER)
            self.busy_panel.lift()
            self._set_fraction(None)
            self.root.config(cursor="watch")
        else:
            self.busy_bar.stop()
            self.busy_panel.place_forget()
            self.root.config(cursor="")
            self._update_empty_state()

    def _set_fraction(self, fraction) -> None:
        """Barre de progression : chiffrée si l'avancement est connu, animée sinon."""
        if fraction is None:
            if str(self.busy_bar.cget("mode")) != "indeterminate":
                self.busy_bar.configure(mode="indeterminate", value=0)
            self.busy_bar.start(12)
        else:
            self.busy_bar.stop()
            self.busy_bar.configure(mode="determinate", maximum=100, value=max(2, 100 * float(fraction)))

    def _working(self, message: str):
        """Affiche l'indicateur pendant une opération courte faite dans la fenêtre (tracé)."""
        app = self

        class _Ctx:
            def __enter__(self):
                app.busy_text.set(message)
                app._set_status(message)
                app.empty_panel.place_forget()
                app.busy_panel.place(relx=0.5, rely=0.45, anchor=tk.CENTER)
                app.busy_panel.lift()
                app._set_fraction(None)
                app.root.config(cursor="watch")
                app.root.update_idletasks()

            def __exit__(self, *exc):
                app.busy_bar.stop()
                app.busy_panel.place_forget()
                app.root.config(cursor="")
                return False

        return _Ctx()

    def _report_error(self, title: str, exc, details: str) -> None:
        """Message clair + détails techniques enregistrés dans un fichier à envoyer."""
        log = log_error(details)
        messagebox.showerror(
            title, _("{}\n\nLes détails techniques ont été enregistrés dans :\n{}\n"
                   "Envoyez ce fichier au développeur.").format(exc, log), parent=self.root)

    def _update_empty_state(self) -> None:
        if self.session.measurements or self.busy:
            self.empty_panel.place_forget()
        else:
            self.empty_panel.place(relx=0.5, rely=0.45, anchor=tk.CENTER)
            self.empty_panel.lift()

    # ================================================================== affichage

    def selected_keys(self) -> List[Key]:
        return [key for key in self.session.all_keys() if self._checked.get(key)]

    def redraw(self) -> None:
        keys = self.selected_keys()
        big = sum(len(self.session.measurements[k[0]].data) for k in keys) > 300_000
        if big and not self.busy:
            with self._working(_("Affichage de {} voie(s)…").format(len(keys))):
                self._redraw(keys)
        else:
            self._redraw(keys)

    def _redraw(self, keys) -> None:
        series = self.session.series(keys, with_raw=self.chk_show_raw.get())
        self._gid_key = {s.gid: key for s, key in zip([s for s in series if not s.raw], keys)}
        self.plot.time_offset_min = self.session.time_offset_min
        self.plot.percent_axis = self.session.percent_axis
        self.plot.draw(series, settings=self.plot_settings)
        self._key_color = {self._gid_key[gid]: color for gid, color in self.plot.colors.items()}
        self._refresh_checkmarks()
        self._update_empty_state()

    def _rebuild_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self._item_key.clear()
        self._file_item.clear()
        ref = self.session.reference
        for m in self.session.measurements.values():
            file_id = self.tree.insert("", tk.END, text=" " + m.name, open=True, tags=("file",))
            self._file_item[m.name] = file_id
            clim = is_clim_file(m)  # issue #16 : vrai nom des voies des fichiers d'enceinte
            for ch in m.channels:
                item = self.tree.insert(file_id, tk.END, text=" " + (legend_label(ch, real_name=True) if clim
                                                                     else ch.label))
                self._item_key[item] = (m.name, ch.label)
        self._refresh_checkmarks()
        lines = ["{}{} · {} · {}".format("★ " if m is ref and len(self.session.measurements) > 1 else "",
                                          m.name, _(m.source), m.period_label)
                 for m in self.session.measurements.values()]
        if len(lines) > 1:
            lines.append(_("★ référence de temps"))
        self.lbl_reference.config(text="\n".join(lines))
        self._update_window_label()
        self._show_temperature_offset()  # « N sonde(s) à part » selon les fichiers ouverts
        self._update_shifted_choices()
        self._update_cycles_label()
        if abs(self.offset_var.get() - self.session.time_offset_min) > 1e-9:  # curseur = session
            self._set_offset(self.session.time_offset_min)

    def _update_window_label(self) -> None:
        s = self.session
        text = ""
        if s.time_mode == "common" and len(s.measurements) > 1:
            if s.window is None:
                text = (_("Aucune période commune entre ces fichiers : affichage complet. "
                        "Essayez « Débuts à 0 » ou « Durée étirée »."))
            else:
                duration = s.window[1] - s.window[0]
                start = s.window_start
                text = _("Période commune : {} → {} ({})").format(
                    start.strftime("%d/%m %H:%M:%S") if start is not None else format_hms(s.window[0]),
                    (start + pd.Timedelta(minutes=duration)).strftime("%d/%m %H:%M:%S")
                    if start is not None else format_hms(s.window[1]),
                    format_hms(duration))
        elif s.time_mode == "stretch":
            text = _("Chaque fichier va de 0 à 100 % de sa propre durée (le temps est déformé).")
        elif s.time_mode == "zero":
            text = _("Chaque fichier démarre à 0 (heures réelles ignorées).")
        self.lbl_window.config(text=text)

    def _on_time_mode(self, _event=None) -> None:
        if self.busy:
            return
        label = self.time_mode_var.get()
        mode = next(k for k, v in TIME_MODES.items() if _(v) == label)
        self.session.set_time_mode(mode)
        # Le décalage de l'enceinte (en minutes) n'a pas de sens sur un axe en %
        self.offset_scale.state(["disabled"] if self.session.percent_axis else ["!disabled"])
        self._update_window_label()
        self.redraw()
        self._set_status(_("Base de temps : {}.").format(label))

    def _on_export_step(self, _event=None) -> None:
        label = self.export_step_var.get()
        self.session.export_step_s = next(k for k, v in EXPORT_STEPS.items() if _(v) == label)
        self._set_status(_("Grille d'export : {}.").format(label))

    def _refresh_checkmarks(self) -> None:
        """Case cochée / décochée + pastille de la couleur de la courbe (= légende)."""
        for item, key in self._item_key.items():
            on = bool(self._checked.get(key))
            image = self.check_images.get("on" if on else "off", self._key_color.get(key) if on else None)
            self.tree.item(item, image=image, tags=() if on else ("off",))
        for name, file_id in self._file_item.items():
            states = [self._checked.get(self._item_key[c]) for c in self.tree.get_children(file_id)]
            state = "on" if all(states) else "off" if not any(states) else "partial"
            self.tree.item(file_id, image=self.check_images.get(state), tags=("file",))

    def _on_tree_click(self, event):
        if self.busy:
            return "break"
        item = self.tree.identify_row(event.y)
        if not item or "indicator" in self.tree.identify_element(event.x, event.y):
            return None  # clic sur la flèche d'ouverture : comportement normal
        if item in self._item_key:
            key = self._item_key[item]
            self._checked[key] = not self._checked.get(key)
        else:  # fichier : coche / décoche toutes ses voies
            children = [self._item_key[c] for c in self.tree.get_children(item)]
            new_state = not all(self._checked.get(k) for k in children)
            for k in children:
                self._checked[k] = new_state
        self._refresh_checkmarks()
        self.redraw()
        return "break"

    def _on_offset(self, _value=None) -> None:
        value = round(float(self.offset_var.get()) * 2) / 2  # pas de 0,5 min
        self.offset_var.set(value)
        self.lbl_offset.config(text=_("{:+.1f} min").format(value).replace(".", ",") if value else "0,0 min")
        averages_changed = self.session.set_time_offset(value)
        self.plot.set_time_offset(value)
        if averages_changed:  # moyenne d'une voie décalée et d'une voie qui ne l'est pas : à retracer
            if self._offset_redraw is not None:
                self.root.after_cancel(self._offset_redraw)
            self._offset_redraw = self.root.after(200, self._redraw_after_offset)

    def _redraw_after_offset(self) -> None:
        self._offset_redraw = None
        self._redraw_with_view(self.plot.current_view())

    def _update_shifted_choices(self) -> None:
        """Rappel des voies qui suivent le curseur de décalage dans le temps."""
        shifted = self.session.shifted_channels()
        if shifted:
            text = _("Suivent le curseur : {}").format(", ".join(label for _name, label in shifted[:6])
                                                       + (" …" if len(shifted) > 6 else ""))
        elif self.session.measurements:
            text = _("Aucune voie ne suit le curseur : cliquez sur « Voies décalées… ».")
        else:
            text = _("Par défaut : les voies °C.")
        if self.session.shifted_keys is None and shifted:
            text += _(" (toutes les °C)")
        self.lbl_shifted.configure(text=text)

    def edit_shifted_channels(self) -> None:
        if self.session.measurements:
            ShiftedChannelsDialog(self)
        else:
            messagebox.showinfo(_("Voies décalées"), _("Ouvrez d'abord des fichiers de mesure."), parent=self.root)

    def apply_shifted_channels(self, keys) -> None:
        """Voies choisies (None : toutes les °C) -> elles seules suivent le curseur."""
        self.session.set_shifted_keys(keys)
        self._update_shifted_choices()
        self._redraw_with_view(self.plot.current_view())
        self._set_status(_("Décalage dans le temps : {}").format(self.lbl_shifted.cget("text")))

    def _correction_row(self, parent, label: str, unit: str, value: float, setting: str) -> tk.StringVar:
        """Champ de correction générale (-5,0 à +5,0, pas de 0,1), validé à Entrée / en quittant."""
        row = ttk.Frame(parent, style="Card.TFrame")
        row.pack(fill=tk.X, pady=(10 if setting == "temperature_offset" else 4, 0))
        ttk.Label(row, text=label, style="Card.TLabel").pack(side=tk.LEFT)
        ttk.Label(row, text=unit, style="Card.TLabel", width=4).pack(side=tk.RIGHT, padx=(4, 0))
        var = tk.StringVar(value=format_offset(value))
        low, high = TEMPERATURE_OFFSET_RANGE
        box = ttk.Spinbox(row, from_=low, to=high, increment=TEMPERATURE_OFFSET_STEP, width=6, textvariable=var,
                          justify=tk.RIGHT, command=lambda: self._on_correction(setting))
        box.pack(side=tk.RIGHT)
        for event in ("<Return>", "<FocusOut>", "<KP_Enter>"):
            box.bind(event, lambda _e: self._on_correction(setting))
        return var

    def _on_temperature_offset(self) -> None:
        self._on_correction("temperature_offset")

    def _on_correction(self, setting: str) -> None:
        """Correction générale saisie : vérifiée, mémorisée, appliquée à l'affichage."""
        temperature = setting == "temperature_offset"
        var, unit = (self.temp_offset_var, "°C") if temperature else (self.hum_offset_var, "%HR")
        current = self.session.temperature_offset if temperature else self.session.humidity_offset
        try:
            value = parse_temperature_offset(var.get(), unit)
        except ValueError as exc:
            messagebox.showerror(_("Correction de température") if temperature else _("Correction d'humidité"),
                                 str(exc), parent=self.root)
            var.set(format_offset(current))
            return
        (self.session.set_temperature_offset if temperature else self.session.set_humidity_offset)(value)
        set_setting(setting, value)
        var.set(format_offset(value))
        if value != current:
            self._corrections_changed(_("Correction générale : {} {} appliquée aux voies {} (affichage et exports).")
                                      .format(format_offset(value), unit, unit))

    def edit_probe_corrections(self) -> None:
        if self.session.measurements:
            ProbeCorrectionsDialog(self)
        else:
            messagebox.showinfo(_("Corrections par sonde"), _("Ouvrez d'abord des fichiers de mesure."),
                                parent=self.root)

    def apply_probe_corrections(self, values) -> None:
        """Corrections propres à chaque sonde (fenêtre « Par sonde… »), mémorisées."""
        for key, value in values.items():
            self.session.set_channel_offset(key, value)
        set_setting("channel_offsets", {"{}::{}".format(*k): v for k, v in self.session.channel_offsets.items()})
        own = sum(1 for k in values if k in self.session.channel_offsets)
        self._corrections_changed(_("Corrections par sonde appliquées ({} sonde(s) réglée(s) à part).").format(own))

    def _corrections_changed(self, message: str) -> None:
        self._show_temperature_offset()
        self._redraw_with_view(self.plot.current_view())
        self._set_status(message)

    def _show_temperature_offset(self) -> None:
        s = self.session
        parts = []
        if s.temperature_offset:
            parts.append("{} °C".format(format_offset(s.temperature_offset)))
        if s.humidity_offset:
            parts.append("{} %HR".format(format_offset(s.humidity_offset)))
        own = [k for k in s.channel_offsets if k[0] in s.measurements]
        if own:
            parts.append(_("{} sonde(s) à part").format(len(own)))
        self.lbl_temp_offset.configure(
            text=_("Active : valeur affichée = mesurée + correction ({})").format(" · ".join(parts)) if parts
            else _("Aucune correction (0,0)"),
            foreground=C["fg"] if parts else C["muted_fg"])

    def _set_offset(self, value: float) -> None:
        self.offset_var.set(value)
        self._on_offset()

    def _update_offset_range(self) -> None:
        span = max(10.0, round(self.session.total_duration_min * 0.25))
        self.offset_scale.config(from_=-span, to=span)

    def _on_point_clicked(self, gid: str, plotted_index: int) -> None:
        """US-05 : interpolation du point cliqué, sur les données complètes."""
        key = self._gid_key.get(gid)
        if key is None:
            return
        if self.session.is_average(key):
            self._set_status(_("« {} » est calculée : corrigez plutôt les voies dont elle fait la moyenne.")
                             .format(key[1]))
            return
        index = self.plot.original_index(gid, plotted_index)
        value = self.session.correct_point(key, index)
        if any(key in sources for sources in self.session.averages.values()):
            self._redraw_with_view(self.plot.current_view())  # la moyenne suit la correction
        else:
            self.plot.update_data(gid, self.session.displayed_values(key))
        self._set_status(_("Point corrigé : {} [{}], indice {} → {:.6g}").format(
            key[1], key[0], index, value + self.session.value_offset(key)))

    def _set_status(self, text: str) -> None:
        self.status.set(text)

    def _on_unexpected_error(self, exc_type, exc, tb) -> None:
        if self.busy:
            self._set_busy(False)
        self._report_error("Erreur inattendue", exc, "".join(traceback.format_exception(exc_type, exc, tb)))


LOG_FILE = Path.home() / "analyser_data_erreurs.log"


def initial_plot_settings() -> PlotSettings:
    """Réglages du graphique au démarrage : par défaut, avec les pas de graduation mémorisés."""
    settings = PlotSettings()
    settings.set_tick_steps(get_setting("tick_steps") or {})
    return settings


def log_error(details: str) -> Path:
    """Ajoute une erreur (avec sa trace technique) au fichier journal des erreurs."""
    import datetime

    try:
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write("=== {} — {} v{}\n{}\n".format(
                datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S"), APP_NAME, __version__, details))
    except OSError:
        pass
    print(details)
    return LOG_FILE


class JournalWindow(tk.Toplevel):
    """Fenêtre du journal des traitements."""

    _instance = None

    @classmethod
    def open(cls, master, text: str):
        if cls._instance is not None and cls._instance.winfo_exists():
            cls._instance.destroy()
        cls._instance = cls(master, text)
        return cls._instance

    def __init__(self, master, text: str):
        super().__init__(master)
        self.title(_("Journal des traitements — {}").format(APP_NAME))
        self.geometry("900x520")
        self.configure(background=C["background"])
        outer = bordered(self)
        outer.pack(fill=tk.BOTH, expand=True, padx=16, pady=(16, 8))
        box = tk.Text(outer, wrap=tk.WORD, font=("Consolas", 9), relief=tk.FLAT, bd=0, padx=14, pady=10,
                      background=C["card"], foreground=C["fg_soft"], highlightthickness=0)
        box.insert("1.0", text)
        box.configure(state=tk.DISABLED)
        box.pack(fill=tk.BOTH, expand=True)
        row = ttk.Frame(self)
        row.pack(fill=tk.X, padx=16, pady=(0, 16))
        ttk.Label(row, text=_("Ce journal est joint à chaque export CSV et au rapport PDF."),
                  style="Muted.TLabel").pack(side=tk.LEFT)
        ttk.Button(row, text=_("Fermer"), style="Primary.TButton", command=self.destroy).pack(side=tk.RIGHT)


def _thousands(n: int) -> str:
    return "{:,}".format(n).replace(",", " ")


class _Toolbar(NavigationToolbar2Tk):
    """Barre Matplotlib + bouton « Modifier les axes et les courbes » (comme la version Qt)."""

    def __init__(self, canvas, master, on_home, on_edit, on_legend, on_multi=None):
        self._on_home, self._on_edit = on_home, on_edit
        # « Marges » retiré : la mise en page est automatique. Bouton d'édition avant « Enregistrer ».
        items = [item for item in NavigationToolbar2Tk.toolitems if item[0] != "Subplots"]
        items.insert(len(items) - 1, ("Customize", _("Modifier les axes et les courbes"),
                                      "qt4_editor_options", "edit_parameters"))
        self.toolitems = [(t, _(TOOLTIPS[t]) if t in TOOLTIPS else tip, img, cb) for t, tip, img, cb in items]
        super().__init__(canvas, master, pack_toolbar=False)
        # Bouton rapide : afficher / masquer la légende (issue #6)
        self.legend_button = self._Button(_("Légende"), None, toggle=False, command=on_legend)
        self.legend_button.configure(padx=8)
        if on_multi is not None:  # issue #21 : plusieurs graphes titrés sur une page A4
            self.multi_button = self._Button(_("Multi-graphes A4"), None, toggle=False, command=on_multi)
            self.multi_button.configure(padx=8)

    def home(self, *args):
        self._on_home()
        self.update()  # nouvel historique de zoom

    def edit_parameters(self, *args):
        self._on_edit()


TOOLTIPS = {
    "Home": "Vue complète (limites automatiques)",
    "Back": "Vue précédente",
    "Forward": "Vue suivante",
    "Pan": "Déplacer (clic gauche) / zoomer un axe (clic droit)",
    "Zoom": "Loupe : tracer un rectangle",
    "Save": "Enregistrer la vue",
}


def _flatten_toolbar(toolbar) -> None:
    """Barre de zoom Matplotlib aux couleurs du thème (fond blanc, sans relief)."""
    for widget in [toolbar] + list(toolbar.winfo_children()):
        for option, value in (("background", C["card"]), ("highlightthickness", 0),
                              ("activebackground", C["muted"]), ("relief", tk.FLAT), ("bd", 0),
                              ("foreground", C["muted_fg"])):
            try:
                widget.configure(**{option: value})
            except tk.TclError:
                pass


def _enable_windows_dpi_awareness() -> None:
    """Évite un affichage flou sur les écrans haute résolution sous Windows."""
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def run() -> None:
    """Point d'entrée : crée la fenêtre et lance la boucle Tkinter."""
    _enable_windows_dpi_awareness()
    load_language()
    root = tk.Tk()
    AnalyserDataApp(root)
    root.mainloop()
