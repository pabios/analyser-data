"""Fenêtre « Annexe automatique depuis un dossier » (retour client #22) : dossier choisi, axes et
fichiers trouvés, titre, type d'essai et noms des spécimens ; « Créer l'annexe » charge les
fichiers, construit l'annexe et l'ouvre dans la fenêtre Multi-graphes A4 / Annexe PDF."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from .annex_folder import build_layout, format_date, scan_folder
from .i18n import _
from .multiplot import ORIENTATIONS, TEST_TYPES, strip_date
from .theme import C, card


class AnnexFolderDialog(tk.Toplevel):
    def __init__(self, app, folder):
        super().__init__(app.root)
        self.app = app
        self.folder = Path(folder)
        self.groups = scan_folder(self.folder)  # ValueError : remontée à l'appelant
        self.title(_("Annexe automatique"))
        self.transient(app.root)
        self.configure(background=C["background"])

        body = ttk.Frame(self, padding=16)
        body.pack(fill=tk.BOTH, expand=True)
        buttons = ttk.Frame(body)
        buttons.pack(side=tk.BOTTOM, fill=tk.X, pady=(12, 0))
        ttk.Button(buttons, text=_("Annuler"), command=self.destroy).pack(side=tk.RIGHT)
        ttk.Button(buttons, text=_("Créer l'annexe"), style="Primary.TButton",
                   command=self.create).pack(side=tk.RIGHT, padx=(0, 6))

        ttk.Label(body, text=_("Annexe automatique"), font=app.fonts.brand).pack(anchor=tk.W)
        ttk.Label(body, text=_("Une page par fichier (spécimen), titrée « date — axe — spécimen », avec un graphe "
                               "par grandeur : Température, Tension, Courant (essai combiné) ou Tension, Courant "
                               "(essai simple). Date lue dans le nom des dossiers, sinon des fichiers."),
                  style="Muted.TLabel", wraplength=520, justify=tk.LEFT).pack(anchor=tk.W, pady=(0, 10))

        outer, box = card(body, _("Dossier : {}").format(self.folder.name))
        outer.pack(fill=tk.X)
        for group in self.groups:
            text = _("{} : {} fichier(s)").format(group.name or _("(dossier choisi)"), len(group.files))
            if group.date:
                text += _(", date {}").format(format_date(group.date))
            ttk.Label(box, text="• " + text, style="Card.TLabel").pack(anchor=tk.W)

        form = ttk.Frame(body)
        form.pack(fill=tk.X, pady=(10, 0))
        ttk.Label(form, text=_("Titre de l'annexe")).grid(row=0, column=0, sticky=tk.W)
        # Sans la date du dossier : elle est déjà dans la case DATE du cartouche (retour #22)
        self.title_var = tk.StringVar(value=_("Annexe — {}").format(strip_date(self.folder.name)))
        ttk.Entry(form, textvariable=self.title_var, width=48).grid(row=1, column=0, columnspan=2, sticky=tk.EW)
        ttk.Label(form, text=_("Type d'essai")).grid(row=2, column=0, sticky=tk.W, pady=(8, 0))
        ttk.Label(form, text=_("Orientation")).grid(row=2, column=1, sticky=tk.W, pady=(8, 0), padx=(12, 0))
        self.type_var = tk.StringVar(value=_(TEST_TYPES["combined"]))
        ttk.Combobox(form, textvariable=self.type_var, state="readonly", width=26,
                     values=[_(v) for v in TEST_TYPES.values()]).grid(row=3, column=0, sticky=tk.W)
        self.orientation_var = tk.StringVar(value=_(ORIENTATIONS["landscape"]))
        ttk.Combobox(form, textvariable=self.orientation_var, state="readonly", width=12,
                     values=[_(v) for v in ORIENTATIONS.values()]).grid(row=3, column=1, sticky=tk.W, padx=(12, 0))
        form.columnconfigure(0, weight=1)

        most = max(self.groups, key=lambda g: len(g.files))
        ttk.Label(body, text=_("Noms des spécimens : un par ligne, dans l'ordre des fichiers de chaque axe "
                               "(sinon le nom du fichier)")).pack(anchor=tk.W, pady=(10, 2))
        self.specimens = tk.Text(body, height=min(10, max(4, len(most.files))), width=50, relief=tk.FLAT,
                                 highlightthickness=1, highlightbackground=C["border"], background=C["card"],
                                 foreground=C["fg"], font=app.fonts.base)
        self.specimens.pack(fill=tk.BOTH, expand=True)
        self.specimens.insert("1.0", "\n".join(_("Spécimen {}").format(i + 1) for i in range(len(most.files))))
        ttk.Label(body, text=_("Fichiers de « {} » : {}").format(most.name or self.folder.name,
                                                                  ", ".join(p.name for p in most.files[:6]) +
                                                                  (" …" if len(most.files) > 6 else "")),
                  style="Muted.TLabel", wraplength=520, justify=tk.LEFT).pack(anchor=tk.W, pady=(4, 0))

    def options(self):
        types = {_(v): k for k, v in TEST_TYPES.items()}
        orientations = {_(v): k for k, v in ORIENTATIONS.items()}
        return (self.title_var.get().strip(), types.get(self.type_var.get(), "combined"),
                orientations.get(self.orientation_var.get(), "landscape"), self.specimens.get("1.0", tk.END))

    def create(self) -> None:
        title, test_type, orientation, specimens = self.options()
        groups = self.groups
        self.destroy()
        self.app.create_folder_annex(groups, specimens, title, test_type, orientation)


def ask_folder_annex(app):
    """Choix du dossier puis fenêtre de réglage (None si annulé ou dossier vide)."""
    from tkinter import filedialog

    folder = filedialog.askdirectory(parent=app.root, title=_("Dossier des essais (un sous-dossier par axe)"),
                                     initialdir=app._last_dir)
    if not folder:
        return None
    try:
        return AnnexFolderDialog(app, folder)
    except ValueError as exc:
        messagebox.showinfo(_("Annexe automatique"), str(exc), parent=app.root)
        return None
