"""Fenêtre « Multi-graphes A4 » (issue #21) : réglage de la page (titre, orientation, nombre de
graphes, titre et voies de chaque graphe) à gauche, aperçu fidèle de la page A4 à droite (même
rendu que le PDF exporté), avec zoom commun à tous les graphes."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import List

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

from .export import Key
from .i18n import _
from .multiplot import A4_SIZES, MAX_PANELS, ORIENTATIONS, MultiPlot, default_layout, grid_shape, save_layout
from .theme import C, ScrollFrame, bordered, card

PERIODS = {"view": "Zone affichée dans le graphique principal", "all": "Tout l'essai"}


class MultiPlotDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.layout = app.multi_layout
        self.title(_("Multi-graphes A4"))
        self.transient(app.root)
        self.configure(background=C["background"])
        self._pending = None
        self._closing = False
        self.keys: List[Key] = [(m.name, ch.label) for m in app.session.measurements.values() for ch in m.channels]
        several_files = len(app.session.measurements) > 1
        self.key_texts = ["{} — {}".format(label, name) if several_files else label for name, label in self.keys]

        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        self.preview_height = int(max(380, min(screen_h - 300, 820)))
        self.max_preview_width = int(max(460, screen_w - 560))

        body = ttk.Frame(self, padding=12)
        body.pack(fill=tk.BOTH, expand=True)
        buttons = ttk.Frame(body)
        buttons.pack(side=tk.BOTTOM, fill=tk.X, pady=(10, 0))  # en premier : toujours visibles
        ttk.Button(buttons, text=_("Fermer"), command=self.close).pack(side=tk.RIGHT)
        ttk.Button(buttons, text=_("Exporter en image (PNG, SVG, PDF)…"), style="Primary.TButton",
                   command=self.export).pack(side=tk.RIGHT, padx=(0, 6))
        self.lbl_info = ttk.Label(buttons, text="", style="Muted.TLabel")
        self.lbl_info.pack(side=tk.LEFT)

        # --- réglages (à gauche, avec défilement)
        self.side = ScrollFrame(body, width=360)
        self.side.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 12))
        side = self.side.inner
        outer, page = card(side, _("Page A4"), _("Chaque graphe a son titre, ses voies, sa légende et un axe Y "
                                                  "par unité. La page entière tient sur une feuille A4."))
        outer.pack(fill=tk.X, padx=(0, 8), pady=(0, 10))
        ttk.Label(page, text=_("Titre de la page (facultatif)"), style="Card.TLabel").pack(anchor=tk.W)
        self.title_var = tk.StringVar(value=self.layout.title)
        ttk.Entry(page, textvariable=self.title_var).pack(fill=tk.X, pady=(2, 8))
        self.title_var.trace_add("write", lambda *_a: self._changed())
        row = ttk.Frame(page, style="Card.TFrame")
        row.pack(fill=tk.X)
        ttk.Label(row, text=_("Orientation"), style="Card.TLabel").grid(row=0, column=0, sticky=tk.W)
        ttk.Label(row, text=_("Nombre de graphes"), style="Card.TLabel").grid(row=0, column=1, sticky=tk.W,
                                                                             padx=(12, 0))
        self.orientation_var = tk.StringVar(value=_(ORIENTATIONS.get(self.layout.orientation, "Paysage")))
        box = ttk.Combobox(row, textvariable=self.orientation_var, state="readonly", width=12,
                           values=[_(v) for v in ORIENTATIONS.values()])
        box.grid(row=1, column=0, sticky=tk.W)
        box.bind("<<ComboboxSelected>>", lambda _e: self._on_orientation())
        self.count_var = tk.StringVar(value=str(len(self.layout.panels)))
        spin = ttk.Spinbox(row, from_=1, to=MAX_PANELS, textvariable=self.count_var, width=5, state="readonly",
                           command=self._on_count)
        spin.grid(row=1, column=1, sticky=tk.W, padx=(12, 0))
        ttk.Label(page, text=_("Période"), style="Card.TLabel").pack(anchor=tk.W, pady=(8, 0))
        self.period_var = tk.StringVar(value=_(PERIODS["view"]))
        box = ttk.Combobox(page, textvariable=self.period_var, state="readonly",
                           values=[_(v) for v in PERIODS.values()])
        box.pack(fill=tk.X, pady=(2, 0))
        box.bind("<<ComboboxSelected>>", lambda _e: self.redraw(reset_view=True))
        self.scales_var = tk.BooleanVar(value=self.layout.same_scales)
        ttk.Checkbutton(page, text=_("Même échelle pour une même unité dans tous les graphes"),
                        variable=self.scales_var, style="Card.TCheckbutton",
                        command=self._on_scales).pack(anchor=tk.W, pady=(8, 0))
        self.report_var = tk.BooleanVar(value=self.layout.in_report)
        ttk.Checkbutton(page, text=_("Ajouter cette page au rapport PDF"), variable=self.report_var,
                        style="Card.TCheckbutton", command=self._on_report).pack(anchor=tk.W, pady=(8, 0))
        ttk.Button(page, text=_("Proposer d'après les voies cochées"), style="Small.TButton",
                   command=self.propose).pack(anchor=tk.W, pady=(8, 0))
        self.panels_frame = ttk.Frame(side)
        self.panels_frame.pack(fill=tk.X, padx=(0, 8))
        self._build_panels()

        # --- aperçu de la page A4 (même rendu que l'export)
        right = bordered(body)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.preview_holder = tk.Frame(right, background=C["card"])
        self.preview_holder.pack(side=tk.TOP, padx=8, pady=(8, 0))
        self.preview_holder.pack_propagate(False)
        self.figure = Figure(facecolor="white")
        self.canvas = FigureCanvasTkAgg(self.figure, master=self.preview_holder)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self.canvas.get_tk_widget().bind("<Configure>", self._fit_page, add="+")
        self.canvas.get_tk_widget().bind("<Map>", lambda _e: self.after_idle(self._fit_page), add="+")
        toolbar = NavigationToolbar2Tk(self.canvas, right, pack_toolbar=False)
        toolbar.update()
        toolbar.pack(side=tk.BOTTOM, fill=tk.X)
        self.toolbar = toolbar
        self.plot = MultiPlot(self.figure)
        self._resize_preview()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.redraw(reset_view=True)
        self.update_idletasks()  # jamais plus grande que l'écran (portable 1366×768)
        self.geometry("{}x{}+{}+{}".format(min(self.winfo_reqwidth(), screen_w - 20),
                                           min(self.winfo_reqheight(), screen_h - 80), 10, 10))

    # ------------------------------------------------------------------ réglages

    def _build_panels(self) -> None:
        for child in self.panels_frame.winfo_children():
            child.destroy()
        self.panel_titles, self.panel_lists = [], []
        rows, cols = grid_shape(len(self.layout.panels), self.layout.orientation)
        for i, panel in enumerate(self.layout.panels):
            r, c = divmod(i, cols)
            where = _(" (ligne {}, colonne {})").format(r + 1, c + 1) if cols > 1 else ""
            outer, box = card(self.panels_frame, _("Graphe {}").format(i + 1) + where)
            outer.pack(fill=tk.X, pady=(0, 10))
            ttk.Label(box, text=_("Titre"), style="Card.TLabel").pack(anchor=tk.W)
            var = tk.StringVar(value=panel.title)
            ttk.Entry(box, textvariable=var).pack(fill=tk.X, pady=(2, 6))
            var.trace_add("write", lambda *_a: self._changed())
            ttk.Label(box, text=_("Voies (clic pour ajouter / retirer)"), style="Card.TLabel").pack(anchor=tk.W)
            frame = ttk.Frame(box, style="Card.TFrame")
            frame.pack(fill=tk.X, pady=(2, 0))
            listbox = tk.Listbox(frame, selectmode=tk.MULTIPLE, exportselection=False, height=min(7, len(self.keys))
                                 or 1, activestyle="none", background=C["card"], foreground=C["fg"],
                                 selectbackground=C["primary"], selectforeground=C["primary_fg"],
                                 highlightthickness=1, highlightbackground=C["border"], relief=tk.FLAT)
            for text in self.key_texts:
                listbox.insert(tk.END, text)
            for k in panel.keys:
                if k in self.keys:
                    listbox.selection_set(self.keys.index(k))
            scroll = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=listbox.yview)
            listbox.configure(yscrollcommand=scroll.set)
            listbox.pack(side=tk.LEFT, fill=tk.X, expand=True)
            if len(self.keys) > 7:
                scroll.pack(side=tk.RIGHT, fill=tk.Y)
            listbox.bind("<<ListboxSelect>>", lambda _e: self._changed())
            self.panel_titles.append(var)
            self.panel_lists.append(listbox)

    def _read_panels(self) -> None:
        for panel, var, listbox in zip(self.layout.panels, self.panel_titles, self.panel_lists):
            panel.title = var.get().strip()
            panel.keys = [self.keys[i] for i in listbox.curselection()]
        self.layout.title = self.title_var.get().strip()

    def _changed(self) -> None:
        if self._pending is not None:
            self.after_cancel(self._pending)
        self._pending = self.after(300, self.redraw)

    def _on_count(self) -> None:
        self._read_panels()
        self.layout.resize(int(self.count_var.get()))
        self._build_panels()
        self.redraw()

    def _on_orientation(self) -> None:
        names = {_(v): k for k, v in ORIENTATIONS.items()}
        self._read_panels()
        self.layout.orientation = names.get(self.orientation_var.get(), "landscape")
        self._build_panels()  # position (ligne, colonne) des graphes
        self._resize_preview()
        self.redraw()

    def _on_scales(self) -> None:
        self.layout.same_scales = bool(self.scales_var.get())
        self.redraw()

    def _on_report(self) -> None:
        self.layout.in_report = bool(self.report_var.get())

    def propose(self) -> None:
        """Un graphe par grandeur des voies cochées dans la fenêtre principale."""
        proposal = default_layout(self.app.session, self.app.selected_keys())
        self.layout.panels = proposal.panels
        self.count_var.set(str(len(self.layout.panels)))
        self._build_panels()
        self.redraw(reset_view=True)

    # ------------------------------------------------------------------ aperçu

    def _resize_preview(self) -> None:
        width_in, height_in = A4_SIZES[self.layout.orientation]
        height = self.preview_height
        width = int(height * width_in / height_in)
        if width > self.max_preview_width:
            width = self.max_preview_width
            height = int(width * height_in / width_in)
        self.preview_holder.configure(width=width, height=height)
        self._fit_page()

    def _fit_page(self, _event=None) -> None:
        """Aperçu = page A4 réduite : taille en pouces de la page, résolution d'après la place
        disponible (même à 125 % / 150 % sous Windows, où Matplotlib change la résolution)."""
        widget = self.canvas.get_tk_widget()
        width = widget.winfo_width() if widget.winfo_width() > 1 else int(self.preview_holder.cget("width"))
        width_in, height_in = A4_SIZES[self.layout.orientation]
        dpi = width / width_in
        if abs(self.figure.dpi - dpi) > 0.01 or abs(self.figure.get_figwidth() - width_in) > 0.01:
            # Résolution « d'origine » aussi : Matplotlib la multiplie par l'échelle d'affichage
            self.figure._original_dpi = dpi / (getattr(self.canvas, "device_pixel_ratio", 1) or 1)
            setter = getattr(self.figure, "_set_dpi", None)
            if setter is not None:
                setter(dpi, forward=False)
            else:  # pragma: no cover - Matplotlib ancien
                self.figure.dpi = dpi
            self.figure.set_size_inches(width_in, height_in, forward=False)
            self.canvas.draw_idle()

    def period(self):
        """Période des graphes : zoom actuel de l'aperçu, sinon celui choisi dans « Période »."""
        if self.period_var.get() == _(PERIODS["all"]):
            return None
        return self.app.plot.current_view()

    def redraw(self, reset_view: bool = False) -> None:
        self._pending = None
        if self._closing:
            return
        self._read_panels()
        self._fit_page()
        view = None if reset_view else self.plot.current_view()
        if view is None:
            view = self.period()
        self.plot.draw(self.app.session, self.layout, view, self.app.plot_settings)
        self.canvas.draw_idle()
        self.toolbar.update()  # nouvel historique de zoom
        rows, cols = grid_shape(len(self.layout.panels), self.layout.orientation)
        self.lbl_info.configure(text=_("{} graphe(s) : {} ligne(s) × {} colonne(s), A4 {}").format(
            len(self.layout.panels), rows, cols, _(ORIENTATIONS[self.layout.orientation]).lower()))

    def export(self) -> None:
        self._read_panels()
        if self.layout.is_empty():
            messagebox.showinfo(_("Multi-graphes A4"), _("Choisissez au moins une voie dans un graphe."), parent=self)
            return
        path = filedialog.asksaveasfilename(
            parent=self, title=_("Enregistrer la page multi-graphes A4"), defaultextension=".png",
            initialfile="analyser_data_multigraphes.png",
            filetypes=[(_("Image PNG"), "*.png"), (_("Image vectorielle SVG"), "*.svg"), ("Document PDF", "*.pdf")])
        if not path:
            return
        view = self.plot.current_view()
        self.app.run_in_background(
            _("Création de la page A4 {}…").format(Path(path).name),
            lambda progress: save_layout(self.app.session, self.layout, view, path, settings=self.app.plot_settings),
            lambda result: self.app._set_status(_("Page A4 enregistrée : {}").format(path)),
            error_title=_("Export impossible"),
        )

    def close(self) -> None:
        self._closing = True
        if self._pending is not None:
            self.after_cancel(self._pending)
        self._read_panels()
        self.app.multiplot_dialog = None
        self.destroy()
