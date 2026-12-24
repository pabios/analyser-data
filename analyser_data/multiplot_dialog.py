"""Fenêtre « Multi-graphes A4 / Annexe PDF » (issues #21 et #22) : réglage de l'annexe (titre, type
d'essai, orientation, nombre de graphes, graphes par page, titre et voies de chaque graphe) à
gauche, aperçu fidèle de chaque page A4 à droite (même rendu que l'export), avec zoom commun."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import List

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

from .export import Key
from .i18n import _
from .multiplot import (A4_SIZES, MAX_PANELS, MAX_PER_PAGE, ORIENTATIONS, TEST_TYPES, MultiPlot, default_layout,
                        save_layout)
from .theme import C, ScrollFrame, bordered, card

PERIODS = {"view": "Zone affichée dans le graphique principal", "all": "Tout l'essai"}


class MultiPlotDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.layout = app.multi_layout
        self.title(_("Multi-graphes A4 / Annexe PDF"))
        self.page = 0
        self.transient(app.root)
        self.configure(background=C["background"])
        self._pending = None
        self._closing = False
        self.keys: List[Key] = [(m.name, ch.label) for m in app.session.measurements.values() for ch in m.channels]
        several_files = len(app.session.measurements) > 1
        self.key_texts = {(name, label): "{} — {}".format(label, name) if several_files else label
                          for name, label in self.keys}
        self.quantity = {(m.name, ch.label): ch.quantity for m in app.session.measurements.values()
                         for ch in m.channels}
        self.shown: List[Key] = []

        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        self.preview_height = int(max(380, min(screen_h - 300, 820)))
        self.max_preview_width = int(max(460, screen_w - 560))

        body = ttk.Frame(self, padding=12)
        body.pack(fill=tk.BOTH, expand=True)
        buttons = ttk.Frame(body)
        buttons.pack(side=tk.BOTTOM, fill=tk.X, pady=(10, 0))  # en premier : toujours visibles
        ttk.Button(buttons, text=_("Fermer"), command=self.close).pack(side=tk.RIGHT)
        ttk.Button(buttons, text=_("Générer l'annexe PDF…"), style="Primary.TButton",
                   command=lambda: self.export(".pdf")).pack(side=tk.RIGHT, padx=(0, 6))
        ttk.Button(buttons, text=_("Exporter en image (PNG, SVG)…"),
                   command=lambda: self.export(".png")).pack(side=tk.RIGHT, padx=(0, 6))
        self.btn_prev = ttk.Button(buttons, text="◀", width=3, command=lambda: self.go_page(-1))
        self.btn_prev.pack(side=tk.LEFT)
        self.lbl_page = ttk.Label(buttons, text="", width=12, anchor=tk.CENTER)
        self.lbl_page.pack(side=tk.LEFT)
        self.btn_next = ttk.Button(buttons, text="▶", width=3, command=lambda: self.go_page(1))
        self.btn_next.pack(side=tk.LEFT, padx=(0, 10))
        self.lbl_info = ttk.Label(buttons, text="", style="Muted.TLabel")
        self.lbl_info.pack(side=tk.LEFT)

        # --- réglages (à gauche, avec défilement)
        self.side = ScrollFrame(body, width=360)
        self.side.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 12))
        side = self.side.inner
        outer, page = card(side, _("Annexe A4"), _("Chaque graphe a son titre, ses voies, sa légende et un axe Y "
                                                    "par unité. Les graphes sont répartis sur autant de pages A4 "
                                                    "que nécessaire, sans débordement."))
        outer.pack(fill=tk.X, padx=(0, 8), pady=(0, 10))
        ttk.Label(page, text=_("Titre de l'annexe (en tête de chaque page)"), style="Card.TLabel").pack(anchor=tk.W)
        self.title_var = tk.StringVar(value=self.layout.title)
        ttk.Entry(page, textvariable=self.title_var).pack(fill=tk.X, pady=(2, 8))
        self.title_var.trace_add("write", lambda *_a: self._changed())
        ttk.Label(page, text=_("Type d'essai"), style="Card.TLabel").pack(anchor=tk.W)
        self.type_var = tk.StringVar(value=_(TEST_TYPES.get(self.layout.test_type, TEST_TYPES["free"])))
        box = ttk.Combobox(page, textvariable=self.type_var, state="readonly",
                           values=[_(v) for v in TEST_TYPES.values()])
        box.pack(fill=tk.X, pady=(2, 8))
        box.bind("<<ComboboxSelected>>", lambda _e: self._on_type())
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
        ttk.Label(row, text=_("Graphes par page"), style="Card.TLabel").grid(row=2, column=0, sticky=tk.W, pady=(8, 0))
        self.per_page_values = [_("Auto")] + [str(n) for n in range(1, MAX_PER_PAGE + 1)]
        self.per_page_var = tk.StringVar(value=str(self.layout.per_page) if self.layout.per_page else _("Auto"))
        box = ttk.Combobox(row, textvariable=self.per_page_var, state="readonly", width=6,
                           values=self.per_page_values)
        box.grid(row=3, column=0, sticky=tk.W)
        box.bind("<<ComboboxSelected>>", lambda _e: self._on_per_page())
        ttk.Label(page, text=_("Période"), style="Card.TLabel").pack(anchor=tk.W, pady=(8, 0))
        self.period_var = tk.StringVar(value=_(PERIODS["view"]))
        box = ttk.Combobox(page, textvariable=self.period_var, state="readonly",
                           values=[_(v) for v in PERIODS.values()])
        box.pack(fill=tk.X, pady=(2, 0))
        box.bind("<<ComboboxSelected>>", lambda _e: self.redraw(reset_view=True))
        self.scales_var = tk.BooleanVar(value=self.layout.same_scales)
        ttk.Checkbutton(page, text=_("Même échelle Y par unité"),
                        variable=self.scales_var, style="Card.TCheckbutton",
                        command=self._on_scales).pack(anchor=tk.W, pady=(8, 0))
        self.report_var = tk.BooleanVar(value=self.layout.report_style)
        ttk.Checkbutton(page, text=_("Mise en forme rapport d'essai"), variable=self.report_var,
                        style="Card.TCheckbutton", command=self._on_report).pack(anchor=tk.W, pady=(4, 0))
        self.centered_var = tk.BooleanVar(value=self.layout.centered)
        ttk.Checkbutton(page, text=_("Courbes centrées, même amplitude d'axe"),
                        variable=self.centered_var, style="Card.TCheckbutton",
                        command=self._on_centered).pack(anchor=tk.W, pady=(4, 0))
        self.units_var = tk.BooleanVar(value=self.layout.same_units)
        ttk.Checkbutton(page, text=_("Même unité par nature (mA et A -> A)"),
                        variable=self.units_var, style="Card.TCheckbutton",
                        command=self._on_units).pack(anchor=tk.W, pady=(4, 0))
        self.report_var = tk.BooleanVar(value=self.layout.in_report)
        ttk.Checkbutton(page, text=_("Ajouter l'annexe au rapport PDF"), variable=self.report_var,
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
        self.panel_titles, self.panel_lists, self.page_titles = [], [], []
        # Voies proposées : celles admises par le type d'essai (simple : V et A seulement)
        self.shown = [k for k in self.keys if self.layout.allows(self.quantity.get(k, ""))]
        page_of = {i: p for p, indices in enumerate(self.layout.pages()) for i in indices}
        several = len(self.layout.pages()) > 1
        for i, panel in enumerate(self.layout.panels):
            where = _(" (page {})").format(page_of.get(i, 0) + 1) if several else ""
            outer, box = card(self.panels_frame, _("Graphe {}").format(i + 1) + where)
            outer.pack(fill=tk.X, pady=(0, 10))
            page_var = None
            if panel.page_title:  # annexe automatique : titre de la page (date — axe — spécimen)
                ttk.Label(box, text=_("Titre de la page"), style="Card.TLabel").pack(anchor=tk.W)
                page_var = tk.StringVar(value=panel.page_title)
                ttk.Entry(box, textvariable=page_var).pack(fill=tk.X, pady=(2, 6))
                page_var.trace_add("write", lambda *_a: self._changed())
            self.page_titles.append(page_var)
            ttk.Label(box, text=_("Titre"), style="Card.TLabel").pack(anchor=tk.W)
            var = tk.StringVar(value=panel.title)
            ttk.Entry(box, textvariable=var).pack(fill=tk.X, pady=(2, 6))
            var.trace_add("write", lambda *_a: self._changed())
            ttk.Label(box, text=_("Voies (clic pour ajouter / retirer)"), style="Card.TLabel").pack(anchor=tk.W)
            frame = ttk.Frame(box, style="Card.TFrame")
            frame.pack(fill=tk.X, pady=(2, 0))
            listbox = tk.Listbox(frame, selectmode=tk.MULTIPLE, exportselection=False, height=min(7, len(self.shown))
                                 or 1, activestyle="none", background=C["card"], foreground=C["fg"],
                                 selectbackground=C["primary"], selectforeground=C["primary_fg"],
                                 highlightthickness=1, highlightbackground=C["border"], relief=tk.FLAT)
            for k in self.shown:
                listbox.insert(tk.END, self.key_texts[k])
            for k in panel.keys:
                if k in self.shown:
                    listbox.selection_set(self.shown.index(k))
            scroll = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=listbox.yview)
            listbox.configure(yscrollcommand=scroll.set)
            listbox.pack(side=tk.LEFT, fill=tk.X, expand=True)
            if len(self.shown) > 7:
                scroll.pack(side=tk.RIGHT, fill=tk.Y)
            listbox.bind("<<ListboxSelect>>", lambda _e: self._changed())
            self.panel_titles.append(var)
            self.panel_lists.append(listbox)

    def _read_panels(self) -> None:
        for panel, page_var in zip(self.layout.panels, getattr(self, "page_titles", [])):
            if page_var is not None:
                panel.page_title = page_var.get().strip()
        for panel, var, listbox in zip(self.layout.panels, self.panel_titles, self.panel_lists):
            panel.title = var.get().strip()
            panel.keys = [self.shown[i] for i in listbox.curselection()]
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

    def _on_type(self) -> None:
        names = {_(v): k for k, v in TEST_TYPES.items()}
        self._read_panels()
        self.layout.test_type = names.get(self.type_var.get(), "free")
        for panel in self.layout.panels:  # voies d'une grandeur exclue retirées (essai simple : pas de °C)
            panel.keys = [k for k in panel.keys if self.layout.allows(self.quantity.get(k, ""))]
        self._build_panels()
        self.redraw()

    def _on_per_page(self) -> None:
        value = self.per_page_var.get()
        self._read_panels()
        self.layout.per_page = int(value) if value.isdigit() else 0
        self._build_panels()  # page de chaque graphe
        self.redraw()

    def _on_report(self) -> None:
        self.layout.report_style = bool(self.report_var.get())
        self.redraw()

    def _on_centered(self) -> None:
        self.layout.centered = bool(self.centered_var.get())
        self.redraw()

    def _on_units(self) -> None:
        self.layout.same_units = bool(self.units_var.get())
        self.redraw()

    def go_page(self, step: int) -> None:
        self.page = max(0, min(len(self.layout.pages()) - 1, self.page + step))
        self.redraw()

    def _on_scales(self) -> None:
        self.layout.same_scales = bool(self.scales_var.get())
        self.redraw()

    def _on_report(self) -> None:
        self.layout.in_report = bool(self.report_var.get())

    def propose(self) -> None:
        """Un graphe par grandeur des voies cochées dans la fenêtre principale."""
        proposal = default_layout(self.app.session, self.app.selected_keys(), self.layout.test_type)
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
        pages = self.layout.pages()
        self.page = max(0, min(self.page, len(pages) - 1))
        self.plot.draw(self.app.session, self.layout, view, self.app.plot_settings, page=self.page)
        self.canvas.draw_idle()
        self.toolbar.update()  # nouvel historique de zoom
        self.lbl_page.configure(text=_("Page {} / {}").format(self.page + 1, len(pages)))
        self.btn_prev.state(["!disabled"] if self.page > 0 else ["disabled"])
        self.btn_next.state(["!disabled"] if self.page < len(pages) - 1 else ["disabled"])
        self.lbl_info.configure(text=_("{} graphe(s) sur {} page(s) A4 {}, {} par page").format(
            len(self.layout.panels), len(pages), _(ORIENTATIONS[self.layout.orientation]).lower(),
            self.layout.page_size()))

    def export(self, extension: str = ".pdf") -> None:
        self._read_panels()
        if self.layout.is_empty():
            messagebox.showinfo(_("Multi-graphes A4"), _("Choisissez au moins une voie dans un graphe."), parent=self)
            return
        if extension == ".pdf":
            path = filedialog.asksaveasfilename(
                parent=self, title=_("Enregistrer l'annexe PDF"), defaultextension=".pdf",
                initialfile="analyser_data_annexe.pdf", filetypes=[("Document PDF", "*.pdf")])
        else:  # une image par page (« nom.png », « nom_page2.png »…)
            path = filedialog.asksaveasfilename(
                parent=self, title=_("Enregistrer la page multi-graphes A4"), defaultextension=".png",
                initialfile="analyser_data_multigraphes.png",
                filetypes=[(_("Image PNG"), "*.png"), (_("Image vectorielle SVG"), "*.svg")])
        if not path:
            return
        view = self.plot.current_view()
        self.app.run_in_background(
            _("Création de la page A4 {}…").format(Path(path).name),
            lambda progress: save_layout(self.app.session, self.layout, view, path, settings=self.app.plot_settings),
            lambda result: self.app._set_status(_("Enregistré : {}").format(", ".join(str(p) for p in result))),
            error_title=_("Export impossible"),
        )

    def close(self) -> None:
        self._closing = True
        if self._pending is not None:
            self.after_cancel(self._pending)
        self._read_panels()
        self.app.multiplot_dialog = None
        self.destroy()
