"""État de travail de l'application : fichiers chargés, données brutes et nettoyées.

Cette classe ne dépend pas de Tkinter : toute la logique métier est testable sans IHM.
"""
from __future__ import annotations

import math
import re
from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal
from collections import OrderedDict
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np
import pandas as pd

from .cleaning import (
    CleaningOptions, CleaningReport, clean_signal, default_noise_threshold, estimate_rest_offset,
    has_rest_phase, suggest_noise_threshold,
)
from .editing import interpolate_at
from .export import Key, merge_selection, write_csv
from .loader import TIME_COL, TIME_UNIT_NAMES, LoadError, Measurement, align_time_axes, load_measurement
from .channels import HUMIDITY, OTHER, TEMPERATURE, Channel, compatible_units, conversion_factor, normalize_unit
from .cycles import Cycle, Edit, assemble, assemble_time, detect_cycles, fundamental, plan, spectral_f0, synthetic_mask
from .plotting import PlotSeries, format_hms
from .i18n import _, get_language


# Bases de temps pour superposer plusieurs fichiers
TIME_MODES = OrderedDict([
    ("real", "Heure réelle"),  # chaque mesure à son heure (même essai, appareils à l'heure)
    ("common", "Période commune"),  # uniquement la période où tous les fichiers mesurent
    ("zero", "Débuts à 0"),  # chaque fichier démarre à 0 (horloges pas à l'heure)
    ("stretch", "Durée étirée (0-100 %)"),  # chaque fichier de 0 à 100 % de sa durée
])

# Grilles d'export proposées (None : celle du fichier de référence)
EXPORT_STEPS = OrderedDict([
    (None, "Grille du fichier de référence"),
    (0.1, "100 ms"),
    (1.0, "1 s"),
    (10.0, "10 s"),
    (60.0, "1 min"),
])


# Correction de température (issue #11) : température affichée = mesurée + correction
TEMPERATURE_OFFSET_RANGE = (-5.0, 5.0)  # °C
TEMPERATURE_OFFSET_STEP = 0.1


def parse_temperature_offset(text, unit: str = "°C") -> float:
    """« +0,5 » / « -1.2 » -> valeur arrondie au pas de 0,1. ValueError (message lisible) si le
    texte n'est pas un nombre ou sort de la plage autorisée (-5,0 à +5,0 °C ou %HR)."""
    low, high = TEMPERATURE_OFFSET_RANGE
    message = _("Correction invalide : « {} ». Saisissez une valeur entre {} et {} {} (pas de 0,1).").format(
        text, format_offset(low), format_offset(high), unit)
    try:
        value = float(str(text).strip().replace(",", ".").replace(unit, "").replace("°C", "").replace("+", "") or 0)
    except ValueError:
        raise ValueError(message) from None
    if not (math.isfinite(value) and low - 1e-9 <= value <= high + 1e-9):
        raise ValueError(message)
    # Arrondi décimal au dixième, 0,05 -> 0,1 (0,1 + 0,2 = 0,30000000000000004 -> 0,3) ; -0,0 -> 0,0
    return float(Decimal(repr(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) + 0.0


def format_offset(value: float) -> str:
    """+0,5 °C (virgule en français)."""
    text = "{:+.1f}".format(value)
    return text.replace(".", ",") if get_language() == "fr" else text


class Session:
    def __init__(self) -> None:
        self.measurements: "OrderedDict[str, Measurement]" = OrderedDict()
        self._raw: Dict[str, pd.DataFrame] = {}  # copie des données brutes, pour restaurer
        self.reference: Optional[Measurement] = None
        self.time_offset_min = 0.0  # décalage des courbes climatiques (minutes)
        # Voies qui suivent le curseur de décalage dans le temps (issue #13) ; None : toutes les °C
        self.shifted_keys: Optional[Set[Key]] = None
        self.time_mode = "real"
        self.window: Optional[Tuple[float, float]] = None  # période commune (minutes)
        self.export_step_s: Optional[float] = None
        self.noise_thresholds: Dict[Key, Optional[float]] = {}  # seuils de bruit réglés par voie
        self.offsets: Dict[Key, Optional[float]] = {}  # décalages de zéro réglés par voie
        # Corrections ajoutées aux voies °C / %HR (affichage et exports, issue #11) : valeur
        # générale par grandeur, ou valeur propre à une sonde (prioritaire)
        self.temperature_offset = 0.0
        self.humidity_offset = 0.0
        self.channel_offsets: Dict[Key, float] = {}
        self.journal: List[Tuple[pd.Timestamp, str]] = []  # traçabilité des traitements
        # Cycles ajoutés / retirés (issue #12) : points non mesurés et états précédents (annulation)
        self.synthetic: Dict[str, np.ndarray] = {}
        self._cycle_undo: Dict[str, List[tuple]] = {}
        self._cycle_order: List[str] = []  # fichiers modifiés, du plus ancien au plus récent
        # Moyennes de voies (issue #16) : voie calculée (fichier hôte, libellé) -> voies moyennées
        self.averages: "OrderedDict[Key, List[Key]]" = OrderedDict()

    # ------------------------------------------------------------------ journal

    def log(self, text: str) -> None:
        """Ajoute une ligne au journal des traitements (joint aux exports et au rapport)."""
        self.journal.append((pd.Timestamp.now().floor("s"), text))

    def journal_text(self) -> str:
        from . import APP_NAME, __version__

        lines = [_("Journal des traitements — {} v{}").format(APP_NAME, __version__),
                 _("Édité le {}").format(pd.Timestamp.now().strftime("%d/%m/%Y %H:%M")), ""]
        lines += ["{}  {}".format(t.strftime("%d/%m/%Y %H:%M:%S"), text) for t, text in self.journal]
        return "\n".join(lines) + "\n"

    # ----------------------------------------------------------------- fichiers

    def load_files(
        self, paths: Iterable, progress: Optional[Callable[[str], None]] = None
    ) -> Tuple[List[Measurement], List[Tuple[Path, str]]]:
        """Charge plusieurs fichiers. Renvoie (fichiers chargés, [(chemin, message d'erreur)])."""
        loaded, errors = self.read_files(paths, progress)
        self.add_measurements(loaded)
        return loaded, errors

    def read_files(
        self, paths: Iterable, progress: Optional[Callable[[str], None]] = None,
        options: Optional[Dict[str, dict]] = None,
    ) -> Tuple[List[Measurement], List[Tuple[Path, str]]]:
        """Lit les fichiers sans modifier la session (peut tourner en arrière-plan).

        ``options[str(chemin)]`` : réglages d'import imposés (``sep``, ``sheet``, ``time_unit``).
        Renvoie (fichiers chargés, [(chemin, message d'erreur)]).
        """
        paths = list(paths)
        loaded, errors = [], []
        taken = set(self.measurements)
        for i, path in enumerate(paths, start=1):
            name = _unique_name(Path(path).name, taken)
            taken.add(name)
            prefix = _("Fichier {}/{} — ").format(i, len(paths)) if len(paths) > 1 else ""
            report = (lambda msg, p=prefix: progress(p + msg)) if progress else None
            try:
                loaded.append(load_measurement(path, name=name, progress=report,
                                               **(options or {}).get(str(path), {})))
            except LoadError as exc:
                errors.append((Path(path), str(exc)))
        return loaded, errors

    def add_measurements(self, measurements: Sequence[Measurement]) -> None:
        for m in measurements:
            self.measurements[m.name] = m
            self._raw[m.name] = m.data.copy()
            end = m.start + pd.Timedelta(minutes=m.duration_min) if m.start is not None else None
            self.log(_("Fichier ouvert : {} — {} · {} · {} points{} · voies : {}").format(
                m.name, m.source, m.period_label, len(m.data),
                _(" · du {} au {}").format(m.start.strftime("%d/%m/%Y %H:%M:%S"), end.strftime("%d/%m/%Y %H:%M:%S"))
                if end is not None else "",
                ", ".join(ch.label for ch in m.channels)))
            if m.time_unit:  # choix de l'utilisateur dans la fenêtre Import (issue #18) : tracé
                self.log(_("Unité du temps imposée à l'import pour {} : {}.").format(
                    m.name, _(TIME_UNIT_NAMES[m.time_unit])))
            for text in self.corrections_summary([(m.name, ch.label) for ch in m.channels]):
                self.log(text)
        self._realign()

    def remove_file(self, name: str) -> None:
        self.measurements.pop(name, None)
        self._raw.pop(name, None)
        self.synthetic.pop(name, None)
        self._cycle_undo.pop(name, None)
        self._realign()

    def clear(self) -> None:
        """Réinitialisation complète : décharge tous les fichiers."""
        self.measurements.clear()
        self._raw.clear()
        self.synthetic.clear()
        self._cycle_undo.clear()
        self._cycle_order.clear()
        self.reference = None
        self.time_offset_min = 0.0
        self.shifted_keys = None
        self.window = None
        self.noise_thresholds.clear()
        self.offsets.clear()
        self.averages.clear()
        self.journal.clear()

    def set_time_mode(self, mode: str) -> None:
        if mode not in TIME_MODES:
            raise ValueError(mode)
        self.time_mode = mode
        self._realign()
        self.log(_("Base de temps : {}").format(_(TIME_MODES[mode])))

    @property
    def percent_axis(self) -> bool:
        """Axe du temps en % de la durée (mode « étiré ») au lieu de minutes."""
        return self.time_mode == "stretch"

    @property
    def window_start(self) -> Optional[pd.Timestamp]:
        """Heure réelle du début de la période commune."""
        if self.window is None or self.reference is None or self.reference.start is None:
            return None
        return self.reference.start + pd.Timedelta(minutes=self.window[0])

    def all_keys(self) -> List[Key]:
        return [(m.name, ch.label) for m in self.measurements.values() for ch in m.channels]

    @property
    def total_duration_min(self) -> float:
        if not self.measurements:
            return 0.0
        return max(float(np.nanmax(m.data[TIME_COL])) for m in self.measurements.values()) - min(
            float(np.nanmin(m.data[TIME_COL])) for m in self.measurements.values()
        )

    # ---------------------------------------------------------------- traitements

    def noise_threshold(self, key: Key) -> Optional[float]:
        """Seuil de bruit de repos de la voie : réglé par l'utilisateur, sinon celui de l'unité.

        Par défaut, une voie qui ne revient jamais à 0 (petit courant permanent, tension
        d'alimentation...) n'est pas mise à 0 : le seuil de l'unité effacerait de vraies mesures.
        """
        if key in self.noise_thresholds:
            return self.noise_thresholds[key]
        if not self.has_rest_phase(key):
            return None
        # Seuil calculé sur les données (bruit réel des repos). Pas de seuil fixe de l'unité
        # par défaut : 10 mA effaceraient entièrement un petit courant réel de 0,02 mA.
        return self.suggest_noise_threshold(key)

    def has_rest_phase(self, key: Key) -> bool:
        return has_rest_phase(self.measurements[key[0]].data[key[1]].to_numpy(dtype=float))

    def suggest_noise_threshold(self, key: Key) -> Optional[float]:
        return suggest_noise_threshold(self.measurements[key[0]].data[key[1]].to_numpy(dtype=float))

    def zero_offset(self, key: Key) -> Optional[float]:
        """Décalage de zéro de la voie : réglé par l'utilisateur, sinon celui mesuré au repos."""
        if key in self.offsets:
            return self.offsets[key]
        return self.suggest_offset(key)

    def suggest_offset(self, key: Key) -> Optional[float]:
        return estimate_rest_offset(self.measurements[key[0]].data[key[1]].to_numpy(dtype=float))

    def preview_cleaning(
        self, keys: Sequence[Key], options: CleaningOptions,
        thresholds: Optional[Dict[Key, Optional[float]]] = None,
        offsets: Optional[Dict[Key, Optional[float]]] = None,
        progress: Optional[Callable] = None,
    ) -> Dict[Key, CleaningReport]:
        """Nombre de points que le nettoyage modifierait, voie par voie (sans rien modifier)."""
        out = {}
        for i, key in enumerate(keys):
            if progress:
                progress(_("Aperçu — voie {}/{} : {}").format(i + 1, len(keys), key[1]), i / len(keys))
            m = self.measurements[key[0]]
            threshold = (thresholds or {}).get(key, self.noise_threshold(key))
            offset = (offsets or {}).get(key, self.zero_offset(key))
            _cleaned, out[key] = clean_signal(m.data[key[1]].to_numpy(dtype=float), m.channel(key[1]).unit,
                                       options, noise_threshold=threshold, offset=offset)
        return out

    def apply_cleaning(
        self, keys: Sequence[Key], options: CleaningOptions,
        thresholds: Optional[Dict[Key, Optional[float]]] = None,
        offsets: Optional[Dict[Key, Optional[float]]] = None,
        progress: Optional[Callable] = None,
    ) -> CleaningReport:
        """US-03 : nettoie les voies. Seuils et décalages par voie mémorisés, opérations journalisées."""
        if thresholds:
            self.noise_thresholds.update(thresholds)
        if offsets:
            self.offsets.update(offsets)
        total = CleaningReport()
        keys = [k for k in keys if k not in self.averages]  # une moyenne se recalcule depuis ses voies
        for i, key in enumerate(keys):
            name, label = key
            if progress:
                progress(_("Nettoyage — voie {}/{} : {}").format(i + 1, len(keys), label), i / len(keys))
            m = self.measurements[name]
            ch = m.channel(label)
            threshold, offset = self.noise_threshold(key), self.zero_offset(key)
            cleaned, report = clean_signal(m.data[label].to_numpy(dtype=float), ch.unit, options,
                                           noise_threshold=threshold, offset=offset)
            m.data[label] = cleaned
            total.noise_points += report.noise_points
            total.peak_points += report.peak_points
            total.smoothed_points += report.smoothed_points
            done = []
            if report.offset:
                done.append(_("décalage de zéro {:+.4g} {} soustrait").format(report.offset, ch.unit))
            if options.remove_peaks:
                done.append(_("{} point(s) de pics parasites corrigés ({}, ≤ {} points)").format(
                    report.peak_points, _("saturation > {:.0%} du max").format(options.saturation_ratio)
                    if options.peak_mode == "saturation" else _("tous les pics étroits"), options.max_peak_width))
            if options.remove_noise:
                done.append(_("bruit lissé sans changer le niveau (fenêtre {} points, fronts conservés)").format(
                    options.smooth_window))
            if options.zero_rest:
                done.append(_("{} point(s) de bruit de repos mis à 0 (seuil {})").format(
                    report.noise_points, _("{:g} {}").format(threshold, ch.unit) if threshold else _("aucun")))
            self.log(_("Nettoyage {} [{}] : {}").format(label, name, " ; ".join(done) or _("rien")))
        self._refresh_averages()
        return total

    def restore_raw(self, keys: Sequence[Key]) -> None:
        """Annule nettoyages et corrections des voies données."""
        for name, label in keys:
            if (name, label) in self.averages:
                continue
            self.measurements[name].data[label] = self._raw[name][label].to_numpy(copy=True)
            self.log(_("Données brutes restaurées : {} [{}]").format(label, name))
        self._refresh_averages()

    def modified_points(self, key: Key) -> int:
        """Nombre de points qui diffèrent des données brutes (nettoyage + corrections)."""
        name, label = key
        now = self.measurements[name].data[label].to_numpy(dtype=float)
        raw = self._raw[name][label].to_numpy(dtype=float)
        return int(np.sum(~((now == raw) | (np.isnan(now) & np.isnan(raw)))))

    def raw_values(self, key: Key) -> np.ndarray:
        return self._raw[key[0]][key[1]].to_numpy(dtype=float)

    def correct_point(self, key: Key, index: int) -> float:
        """US-05 : remplace le point ``index`` par l'interpolation de ses voisins."""
        name, label = key
        if key in self.averages:
            raise ValueError(_("« {} » est calculée : corrigez plutôt les voies dont elle fait la moyenne.").format(label))
        df = self.measurements[name].data
        old = float(df[label].iloc[index])
        value = interpolate_at(df[TIME_COL].to_numpy(), df[label].to_numpy(), index)
        self.set_value(key, index, value)
        m = self.measurements[name]
        when = (m.start + pd.Timedelta(minutes=float(m.elapsed_min[index]))).strftime("%d/%m/%Y %H:%M:%S.%f")[:-5] \
            if m.start is not None else format_hms_safe(float(m.elapsed_min[index]))
        self.log(_("Correction au clic : {} [{}] point n°{} ({}) : {:.6g} -> {:.6g}").format(
            label, name, index + 1, when, old, value))
        return value

    def convert_unit(self, key: Key, unit: str) -> Key:
        """Issue #20 : exprime la voie dans une autre unité de la même grandeur (A -> mA, mbar -> bar…).
        Valeurs actuelles *et* brutes converties (« Annuler le nettoyage » reste cohérent), ainsi que
        les réglages en unité de la voie (seuil de bruit, décalage de zéro) et l'historique des cycles.
        Journalisé ; reconvertir dans l'autre sens revient aux valeurs d'origine.

        Une voie dont le nom porte son unité (« I (A) ») est renommée (« I (mA) ») : sinon la légende et
        l'export afficheraient l'ancienne unité. Renvoie la clé de la voie (nouvelle si renommée)."""
        name, label = key
        if key in self.averages:
            raise ValueError(_("« {} » est une moyenne : convertissez plutôt les voies dont elle fait la moyenne, "
                               "puis recréez-la.").format(label))
        used = [k[1] for k, parts in self.averages.items() if key in parts]
        if used:
            raise ValueError(_("« {} » fait partie de « {} » : retirez d'abord cette moyenne (ses voies doivent "
                               "garder la même unité).").format(label, used[0]))
        m = self.measurements[name]
        ch = m.channel(label)
        if unit == ch.unit:
            return key
        if unit not in compatible_units(ch.unit):
            raise ValueError(_("Impossible de convertir {} en {}.").format(ch.unit or _("sans unité"), unit))
        factor = conversion_factor(ch.unit, unit)
        m.data[label] = m.data[label].to_numpy(dtype=float) * factor
        self._raw[name][label] = self._raw[name][label].to_numpy(dtype=float) * factor
        for data, raw, _elapsed, _mask in self._cycle_undo.get(name, []):
            data[label] = data[label].to_numpy(dtype=float) * factor
            raw[label] = raw[label].to_numpy(dtype=float) * factor
        for settings in (self.noise_thresholds, self.offsets):
            if settings.get(key) is not None:
                settings[key] = settings[key] * factor
        new_label = _label_with_unit(label, ch.unit, unit)
        if new_label != label and new_label in m.data.columns:
            new_label = label  # nom déjà pris : on garde l'ancien plutôt que d'écraser une voie
        m.channels = [replace(c, unit=unit, label=new_label) if c.label == label else c for c in m.channels]
        new_key = (name, new_label)
        if new_label != label:
            m.data = m.data.rename(columns={label: new_label})
            self._raw[name] = self._raw[name].rename(columns={label: new_label})
            self._cycle_undo[name] = [(d.rename(columns={label: new_label}), r.rename(columns={label: new_label}),
                                       e, k) for d, r, e, k in self._cycle_undo.get(name, [])]
            for settings in (self.noise_thresholds, self.offsets, self.channel_offsets):
                if key in settings:
                    settings[new_key] = settings.pop(key)
            if self.shifted_keys is not None and key in self.shifted_keys:
                self.shifted_keys = (set(self.shifted_keys) - {key}) | {new_key}
        self.log(_("Unité convertie : {} [{}] : {} -> {} (valeurs × {:g}).").format(
            label if new_label == label else "{} -> {}".format(label, new_label), name, ch.unit, unit, factor))
        return new_key

    def make_absolute(self, keys: Sequence[Key], view: Optional[Tuple[float, float]] = None) -> Dict[Key, int]:
        """Retour client (#19) : points négatifs des voies rendus positifs (valeur absolue |x|), sur la
        période ``view`` de l'axe du graphique (minutes ou %) ou sur tout l'essai. Les données sont
        modifiées (exports compris), journalisé, annulable avec « Annuler le nettoyage ».
        Renvoie le nombre de points changés par voie."""
        changed = {}
        for key in keys:
            if key in self.averages:
                continue  # une moyenne se recalcule depuis ses voies
            name, label = key
            m = self.measurements[name]
            x = m.data[TIME_COL].to_numpy(dtype=float)
            if self.is_key_shifted(key) and not self.percent_axis:
                x = x + self.time_offset_min
            mask = np.ones(len(x), dtype=bool)
            if self.window is not None:
                mask &= (x >= self.window[0] - 1e-9) & (x <= self.window[1] + 1e-9)
            if view is not None:
                mask &= (x >= min(view) - 1e-9) & (x <= max(view) + 1e-9)
            y = m.data[label].to_numpy(dtype=float, copy=True)
            negative = mask & (y < 0)
            count = int(negative.sum())
            changed[key] = count
            if not mask.any():
                continue
            y[negative] = -y[negative]
            m.data[label] = y
            inside = np.flatnonzero(mask)
            self.log(_("Valeur absolue |x| appliquée aux données : {} [{}], du {} au {} : {} point(s) négatif(s) "
                       "rendu(s) positif(s).").format(label, name, self._moment(m, int(inside[0])),
                                                      self._moment(m, int(inside[-1])), count))
        self._refresh_averages()
        return changed

    @staticmethod
    def _moment(m: Measurement, index: int) -> str:
        if m.start is not None:
            return (m.start + pd.Timedelta(minutes=float(m.elapsed_min[index]))).strftime("%d/%m/%Y %H:%M:%S")
        return format_hms_safe(float(m.elapsed_min[index]))

    def set_value(self, key: Key, index: int, value: float) -> None:
        """Correction manuelle d'un point (US-05)."""
        name, label = key
        df = self.measurements[name].data
        df.iloc[index, df.columns.get_loc(label)] = value
        self._refresh_averages()

    # ---------------------------------------------------------------- affichage

    def series(self, keys: Sequence[Key], with_raw: bool = False) -> List[PlotSeries]:
        """Courbes à tracer. ``with_raw`` : ajoute, sous chaque voie modifiée, ses données brutes."""
        out = []
        temperatures = [k for k in keys if self.measurements[k[0]].channel(k[1]).quantity == TEMPERATURE
                        and k not in self.averages and not is_clim_file(self.measurements[k[0]])]
        # Rang fixe de chaque voie électrique parmi toutes les voies chargées : sa couleur ne
        # change pas quand on coche / décoche les autres (issue #4)
        rank = {(m.name, c.label): i for i, (m, c) in enumerate(
            (m, c) for m in self.measurements.values() for c in m.channels if not c.is_climatic)}
        for i, (name, label) in enumerate(keys):
            m = self.measurements[name]
            ch = m.channel(label)
            x = m.data[TIME_COL].to_numpy(dtype=float)
            y = self.displayed_values((name, label))
            first = 0
            if self.window is not None:  # période commune : on ne garde que la fenêtre
                first = int(np.searchsorted(x, self.window[0] - 1e-9))
                last = int(np.searchsorted(x, self.window[1] + 1e-9, side="right"))
                x, y = x[first:last], y[first:last]
            out.append(
                PlotSeries(
                    gid=str(i),
                    label=ch.label if (name, label) in self.averages else self._legend_with_correction(
                        ch, (name, label), temperatures.index((name, label)) + 1
                        if len(temperatures) > 1 and (name, label) in temperatures else 0),
                    x=x,
                    y=y,
                    unit=ch.unit,
                    quantity=ch.quantity,
                    shiftable=self.is_key_shifted((name, label)) and not self.percent_axis,
                    index_base=first,
                    key=(name, label),
                    color_index=rank.get((name, label), -1),
                    color_total=len(rank),
                )
            )
            if with_raw and self.modified_points((name, label)):
                raw = self.raw_values((name, label))[first:first + len(x)] + self.value_offset((name, label))
                out.append(PlotSeries(gid=_("raw:{}").format(i), label=_("_brut"), x=x, y=raw, unit=ch.unit,
                                      quantity=ch.quantity, shiftable=out[-1].shiftable, index_base=first, raw=True,
                                      key=(name, label)))
        return out

    # ------------------------------------------------------- cycles (issue #12)

    def detect_cycles(self, key: Key) -> List[Cycle]:
        """Cycles complets de la voie de référence (données actuelles, nettoyage compris)."""
        return detect_cycles(self.measurements[key[0]].data[key[1]].to_numpy(dtype=float))

    def preview_cycle_edit(self, key: Key, edit: Edit) -> dict:
        """Résultat d'une modification de cycles sur la voie de référence, sans rien changer :
        signal avant / après, jonctions, fréquence fondamentale avant / après."""
        m = self.measurements[key[0]]
        y = m.data[key[1]].to_numpy(dtype=float)
        cycles = self.detect_cycles(key)
        pieces = plan(cycles, edit, len(y))
        after = assemble(y, pieces)
        step_s = m.period_s
        junctions, total = [], 0
        for a, b in pieces[:-1]:
            total += b - a
            junctions.append(total)
        cycles_after = detect_cycles(after)
        return {
            "before": y, "after": after, "step_s": step_s, "junctions": junctions,
            "cycles_before": cycles, "cycles_after": cycles_after,
            "f0_before": spectral_f0(y, step_s) or fundamental(cycles, step_s),
            "f0_after": spectral_f0(after, step_s) or fundamental(cycles_after, step_s),
            "period_before": fundamental(cycles, step_s), "period_after": fundamental(cycles_after, step_s),
            "added_points": int(synthetic_mask(pieces, edit).sum()),
            "removed_points": max(0, len(y) - len(after)),
        }

    def apply_cycle_edit(self, key: Key, edit: Edit) -> int:
        """Retire ou duplique des cycles sur TOUTES les voies du fichier, aux mêmes points (coupes
        au début exact d'un cycle de la voie de référence), temps continu. Renvoie le nombre de
        points ajoutés (> 0) ou retirés (< 0). Annulable (``undo_cycle_edit``)."""
        name, label = key
        m = self.measurements[name]
        n = len(m.data)
        cycles = self.detect_cycles(key)
        pieces = plan(cycles, edit, n)
        self._cycle_undo.setdefault(name, []).append(
            (m.data.copy(), self._raw[name].copy(), m.elapsed_min.copy(), self.synthetic.get(name)))
        step = (m.period_s if np.isfinite(m.period_s) and m.period_s > 0 else 1.0) / 60.0
        data, raw = {}, {}
        for col in m.data.columns:
            if col == TIME_COL:
                continue
            data[col] = assemble(m.data[col].to_numpy(dtype=float), pieces)
            raw[col] = assemble(self._raw[name][col].to_numpy(dtype=float), pieces)
        elapsed = assemble_time(m.elapsed_min, pieces, step)
        # Points non mesurés : ceux déjà ajoutés auparavant, plus les cycles dupliqués maintenant
        previous = self.synthetic.get(name, np.zeros(n, dtype=bool))
        mask = np.concatenate([previous[a:b] for a, b in pieces]) | synthetic_mask(pieces, edit)
        m.data = pd.DataFrame({TIME_COL: elapsed, **data})
        self._raw[name] = pd.DataFrame({TIME_COL: elapsed, **raw})
        m.elapsed_min = elapsed
        self.synthetic[name] = mask
        delta = len(elapsed) - n
        if edit.kind == "remove":
            text = _("Cycles {} à {} retirés de {} (voie de référence {}) : {} points, temps continu").format(
                edit.first, edit.last, name, label, -delta)
        else:
            text = _("Cycle {} dupliqué {} fois dans {} après le cycle {} (voie de référence {}) : {} points "
                     "AJOUTÉS, NON MESURÉS").format(edit.source, edit.count, name, edit.after, label, delta)
        self.log(text)
        self._cycle_order.append(name)
        self._realign()
        return delta

    def undo_cycle_edit(self, name: str) -> bool:
        """Annule la dernière modification de cycles du fichier."""
        stack = self._cycle_undo.get(name)
        if not stack:
            return False
        m = self.measurements[name]
        m.data, self._raw[name], m.elapsed_min, mask = stack.pop()
        if name in self._cycle_order:
            del self._cycle_order[len(self._cycle_order) - 1 - self._cycle_order[::-1].index(name)]
        if mask is None:
            self.synthetic.pop(name, None)
        else:
            self.synthetic[name] = mask
        self.log(_("Modification de cycles annulée : {}").format(name))
        self._realign()
        return True

    def undo_last_cycle_edit(self) -> Optional[str]:
        """Annule la modification de cycles la plus récente (tous fichiers). Renvoie le fichier."""
        while self._cycle_order:
            name = self._cycle_order[-1]
            if self.undo_cycle_edit(name):
                return name
            self._cycle_order.pop()
        return None

    def can_undo_cycles(self) -> List[str]:
        return [name for name, stack in self._cycle_undo.items() if stack]

    def synthetic_spans(self, names: Optional[Iterable[str]] = None) -> List[Tuple[float, float]]:
        """Périodes non mesurées (cycles ajoutés), en minutes sur l'axe du graphique."""
        spans = []
        for name in (names if names is not None else self.synthetic):
            mask = self.synthetic.get(name)
            if mask is None or not mask.any() or name not in self.measurements:
                continue
            t = self.measurements[name].data[TIME_COL].to_numpy(dtype=float)
            edges = np.flatnonzero(np.diff(np.r_[0, mask.astype(np.int8), 0]))
            for a, b in zip(edges[::2], edges[1::2]):
                spans.append((float(t[a]), float(t[b - 1])))
        return spans

    def _flag_synthetic(self, df: pd.DataFrame, keys: Sequence[Key]) -> pd.DataFrame:
        """Colonne « Cycle ajouté (non mesuré) » (1 / 0) si des cycles dupliqués sont exportés."""
        names = {k[0] for k in keys if k[0] in self.synthetic and self.synthetic[k[0]].any()}
        if not names or TIME_COL not in df.columns:
            return df
        flag = np.zeros(len(df), dtype=bool)
        base = pd.DataFrame({TIME_COL: df[TIME_COL].to_numpy(dtype=float)})
        for name in names:
            m = self.measurements[name]
            part = pd.DataFrame({TIME_COL: m.data[TIME_COL].to_numpy(dtype=float), "f": self.synthetic[name]})
            merged = pd.merge_asof(base, part.sort_values(TIME_COL), on=TIME_COL, direction="nearest",
                                   tolerance=m.period_s / 60.0 if np.isfinite(m.period_s) else None)
            flag |= merged["f"].fillna(False).to_numpy(dtype=bool)
        df = df.copy()
        df[_("Cycle ajouté (non mesuré)")] = flag.astype(int)
        return df

    def synthetic_summary(self, names: Optional[Iterable[str]] = None) -> List[str]:
        lines = []
        for name in (names if names is not None else list(self.synthetic)):
            mask = self.synthetic.get(name)
            if mask is not None and mask.any():
                m = self.measurements[name]
                lines.append(_("{} : {} points ajoutés par duplication de cycles (NON MESURÉS, {} de données)").format(
                    name, int(mask.sum()), format_hms(mask.sum() * m.period_s / 60.0)))
        return lines

    # ------------------------------------------------------- décalage dans le temps

    def is_key_shifted(self, key: Key) -> bool:
        """La voie suit-elle le curseur de décalage dans le temps ? (issue #13) Par défaut :
        les voies °C, quel que soit leur fichier ; sinon les voies choisies par l'utilisateur.
        Une moyenne suit ses voies : décalée si elles le sont toutes."""
        key = tuple(key)
        if key in self.averages:
            return all(self.is_key_shifted(source) for source in self.averages[key])
        if self.shifted_keys is not None:
            return key in self.shifted_keys
        return self.measurements[key[0]].channel(key[1]).quantity == TEMPERATURE

    def shifted_channels(self) -> List[Key]:
        return [(m.name, c.label) for m in self.measurements.values() for c in m.channels
                if self.is_key_shifted((m.name, c.label))]

    def set_shifted_keys(self, keys: Optional[Iterable[Key]]) -> None:
        """Voies décalées choisies à la main (None : toutes les voies °C)."""
        keys = None if keys is None else set(keys)
        if keys == self.shifted_keys:
            return
        self.shifted_keys = keys
        self._refresh_averages()
        if self.measurements:
            self.log(_("Décalage dans le temps appliqué à : {}").format(
                ", ".join("{} [{}]".format(label, name) for name, label in self.shifted_channels())
                or _("aucune voie")))

    # ------------------------------------------------------- correction de température

    def set_temperature_offset(self, value: float) -> None:
        """Correction générale ajoutée aux voies °C à l'affichage et aux exports ; les données
        mesurées ne sont pas modifiées (la correction peut être changée ou retirée)."""
        value = parse_temperature_offset(value)
        if value != self.temperature_offset:
            self.temperature_offset = value
            self._log_correction(_("toutes les voies °C"), value, "°C")
            self._refresh_averages()

    def set_humidity_offset(self, value: float) -> None:
        """Correction générale ajoutée aux voies %HR."""
        value = parse_temperature_offset(value, "%HR")
        if value != self.humidity_offset:
            self.humidity_offset = value
            self._log_correction(_("toutes les voies %HR"), value, "%HR")
            self._refresh_averages()

    def set_channel_offset(self, key: Key, value: Optional[float]) -> None:
        """Correction propre à une sonde (prioritaire sur la valeur générale) ; None : la retire."""
        unit = self.measurements[key[0]].channel(key[1]).unit if key[0] in self.measurements else "°C"
        if value is None:
            if self.channel_offsets.pop(key, None) is not None and key[0] in self.measurements:
                self.log(_("Correction propre à {} [{}] retirée : valeur générale").format(key[1], key[0]))
                self._refresh_averages()
            return
        value = parse_temperature_offset(value, unit)
        if self.channel_offsets.get(key) != value:
            self.channel_offsets[key] = value
            if key[0] in self.measurements:
                self._log_correction("{} [{}]".format(key[1], key[0]), value, unit)
                self._refresh_averages()

    def _log_correction(self, target: str, value: float, unit: str) -> None:
        if self.measurements:
            self.log(_("Correction {} : {} {} (valeur affichée = mesurée + correction)").format(
                target, format_offset(value), unit))

    def value_offset(self, key: Key) -> float:
        """Correction à ajouter aux valeurs de la voie (température et humidité seulement)."""
        ch = self.measurements[key[0]].channel(key[1])
        if ch.quantity not in (TEMPERATURE, HUMIDITY) or key in self.averages:
            return 0.0  # une moyenne reprend déjà les valeurs corrigées de ses voies
        if key in self.channel_offsets:
            return self.channel_offsets[key]
        return self.temperature_offset if ch.quantity == TEMPERATURE else self.humidity_offset

    def _legend_with_correction(self, ch: Channel, key: Key, number: int) -> str:
        """« Température ambiante (+0,5 °C) », « Channel 4 (-1,2 %HR) » : correction visible."""
        label = legend_label(ch, number, real_name=is_clim_file(self.measurements[key[0]]))
        offset = self.value_offset(key)
        if not offset:
            return label
        suffix = " ({})".format(ch.unit)
        if label.endswith(suffix):
            label = label[: -len(suffix)]
        return "{} ({} {})".format(label, format_offset(offset), ch.unit)

    def corrections_summary(self, keys: Optional[Sequence[Key]] = None) -> List[str]:
        """Corrections actives sur ces voies (toutes par défaut), pour le journal et le rapport."""
        keys = keys if keys is not None else [(m.name, c.label) for m in self.measurements.values()
                                              for c in m.channels]
        lines = []
        for key in keys:
            offset = self.value_offset(key)
            if offset:
                ch = self.measurements[key[0]].channel(key[1])
                lines.append(_("Correction {} [{}] : {} {} (valeur affichée = mesurée + correction)").format(
                    key[1], key[0], format_offset(offset), ch.unit))
        return lines

    def displayed_values(self, key: Key) -> np.ndarray:
        """Valeurs telles qu'affichées et exportées (correction de température comprise)."""
        return self.measurements[key[0]].data[key[1]].to_numpy(dtype=float) + self.value_offset(key)

    # ------------------------------------------------- moyennes de voies (issue #16)

    def add_average(self, keys: Sequence[Key]) -> Key:
        """Ajoute la voie « Moyenne … » des voies données (au moins deux, de même unité).

        C'est une voie calculée, rangée dans le fichier de la première voie : point par point, la
        moyenne des valeurs affichées (nettoyage et corrections compris). Les mesures d'origine ne
        changent pas ; la moyenne est recalculée à chaque modification de ses voies. Voies d'un
        autre fichier : interpolées linéairement sur les instants du fichier hôte, sans combler les
        interruptions d'enregistrement. Un point manquant sur une voie -> pas de moyenne à cet
        instant (jamais une « moyenne » d'une seule voie)."""
        keys = list(dict.fromkeys(tuple(k) for k in keys))
        if len(keys) < 2:
            raise ValueError(_("Choisissez au moins deux voies pour faire une moyenne."))
        for key in keys:
            if key in self.averages:
                raise ValueError(_("« {} » est déjà une moyenne : choisissez des voies mesurées.").format(key[1]))
        channels = [self.measurements[name].channel(label) for name, label in keys]
        units = sorted({ch.unit for ch in channels})
        if len(units) > 1:
            raise ValueError(_("Moyenne impossible entre des unités différentes ({}) : choisissez des voies "
                               "de même unité.").format(", ".join(u or "?" for u in units)))
        unit = units[0]
        several_files = len({name for name, _label in keys}) > 1
        names = []
        for (name, _label), ch in zip(keys, channels):
            short = ch.label[: -len(" ({})".format(unit))] if unit and ch.label.endswith(" ({})".format(unit)) \
                else ch.label
            names.append("{} [{}]".format(short, name) if several_files else short)
        base = _("Moyenne {}").format(" / ".join(names)) + (" ({})".format(unit) if unit else "")
        host = self.measurements[keys[0][0]]
        taken = {ch.label for ch in host.channels} | set(host.data.columns)
        label = _unique_name(base, taken)
        quantities = {ch.quantity for ch in channels}
        quantity = channels[0].quantity if len(quantities) == 1 else OTHER
        host.channels.append(Channel(raw_name=label, label=label, unit=unit, quantity=quantity))
        key = (host.name, label)
        self.averages[key] = keys
        self._refresh_averages()
        self.log(_("Moyenne ajoutée : {} [{}] = moyenne point par point de {} (voie calculée, mesures "
                   "inchangées)").format(label, host.name, ", ".join("{} [{}]".format(l, n) for n, l in keys))
                 + (_(" ; voies d'autres fichiers interpolées sur les instants de {}").format(host.name)
                    if several_files else ""))
        return key

    def remove_average(self, key: Key) -> None:
        """Retire une voie « Moyenne … » (les voies moyennées ne changent pas)."""
        if self.averages.pop(key, None) is None:
            return
        name, label = key
        m = self.measurements.get(name)
        if m is not None:
            m.channels[:] = [ch for ch in m.channels if ch.label != label]
            m.data = m.data.drop(columns=[label], errors="ignore")
            self._raw[name] = self._raw[name].drop(columns=[label], errors="ignore")
            self.log(_("Moyenne retirée : {} [{}]").format(label, name))
        if self.shifted_keys is not None:
            self.shifted_keys.discard(key)

    def set_time_offset(self, minutes: float) -> bool:
        """Curseur « Enceinte climatique ». Renvoie True si une moyenne a été recalculée (moyenne
        d'une voie décalée et d'une voie qui ne l'est pas : à retracer)."""
        minutes = float(minutes)
        if minutes == self.time_offset_min:
            return False
        self.time_offset_min = minutes
        if not self.mixed_shift_averages():
            return False
        self._refresh_averages()
        return True

    def mixed_shift_averages(self) -> List[Key]:
        """Moyennes dont une partie seulement des voies suit le décalage dans le temps."""
        return [key for key, sources in self.averages.items()
                if len({self.is_key_shifted(s) for s in sources}) > 1]

    def _shift_min(self, key: Key) -> float:
        return self.time_offset_min if self.is_key_shifted(key) and not self.percent_axis else 0.0

    def is_average(self, key: Key) -> bool:
        return tuple(key) in self.averages

    def _refresh_averages(self) -> None:
        """Recalcule les voies « Moyenne … » (après nettoyage, correction, changement de base de temps…)."""
        for key, sources in list(self.averages.items()):
            name, label = key
            if name not in self.measurements or any(
                    s[0] not in self.measurements or s[1] not in self.measurements[s[0]].data.columns
                    for s in sources):
                self.remove_average(key)  # une des voies a été déchargée
                continue
            m = self.measurements[name]
            x = m.data[TIME_COL].to_numpy(dtype=float)
            # Valeurs prises aux instants où elles sont AFFICHÉES : une voie décalée par le curseur
            # « Enceinte climatique » est lue à x + décalage(moyenne) - décalage(voie)
            stack = np.vstack([self._values_on_grid(source, name, x, self._shift_min(key) - self._shift_min(source))
                               for source in sources])
            values = stack.mean(axis=0)  # NaN si une voie manque à cet instant
            m.data[label] = values
            self._raw[name][label] = values.copy()

    def _values_on_grid(self, key: Key, host: str, x: np.ndarray, delta_min: float = 0.0) -> np.ndarray:
        """Valeurs affichées de la voie, aux instants ``x + delta_min`` du fichier ``host``."""
        y = self.displayed_values(key)
        if key[0] == host and not delta_min:
            return y
        x = x + delta_min
        xs = self.measurements[key[0]].data[TIME_COL].to_numpy(dtype=float)
        ok = np.isfinite(xs)
        xs, y = xs[ok], y[ok]
        out = np.full(len(x), np.nan)
        if len(xs) < 2:
            return out
        out = np.interp(x, xs, y, left=np.nan, right=np.nan)
        # Pas d'interpolation à travers une interruption d'enregistrement de la voie
        steps = np.diff(xs)
        positive = steps[steps > 0]
        if len(positive):
            gap = 10.0 * float(np.median(positive))
            after = np.clip(np.searchsorted(xs, x, side="right"), 1, len(xs) - 1)
            out[(xs[after] - xs[after - 1]) > gap] = np.nan
        return out

    # --------------------------------------------------------- spectre FFT (issue #16)

    def spectrum(self, key: Key, view: Optional[Tuple[float, float]] = None):
        """Spectre d'amplitude (FFT) de la voie, telle qu'affichée (nettoyage et corrections
        compris), sur la période ``view`` de l'axe du graphique (minutes ou %) ou sur tout l'essai.
        Le temps réel écoulé sert au calcul, même sur un axe en %."""
        from .fft import amplitude_spectrum

        name, label = key
        m = self.measurements[name]
        x = m.data[TIME_COL].to_numpy(dtype=float)
        if self.is_key_shifted(key) and not self.percent_axis:
            x = x + self.time_offset_min
        mask = np.ones(len(x), dtype=bool)
        if self.window is not None:
            mask &= (x >= self.window[0] - 1e-9) & (x <= self.window[1] + 1e-9)
        if view is not None:
            mask &= (x >= min(view)) & (x <= max(view))
        return amplitude_spectrum(np.asarray(m.elapsed_min, dtype=float)[mask], self.displayed_values(key)[mask])

    # ------------------------------------------------------------------- export

    def export_csv(self, path, keys: Sequence[Key], progress: Optional[Callable] = None) -> pd.DataFrame:
        """US-06 : CSV des voies + journal des traitements à côté (« …_journal.txt »)."""
        if self.reference is None:
            raise ValueError(_("Aucun fichier chargé."))
        if progress:
            progress(_("Fusion de {} voie(s) sur une base de temps commune…").format(len(keys)), 0.1)
        df = merge_selection(
            list(self.measurements.values()), self.reference, keys, self.time_offset_min,
            window=self.window, step_s=self.export_step_s, percent=self.percent_axis,
            value_offsets={key: self.value_offset(key) for key in keys},
            shifted_keys=set(self.shifted_channels()),
        )
        df = self._flag_synthetic(df, keys)
        if progress:
            progress(_("Écriture de {} lignes dans {}…").format(len(df), Path(path).name), 0.5)
        write_csv(df, path)
        self.log(_("Export CSV : {} ({} lignes × {} voies, base de temps : {}, grille : {})").format(
            Path(path).name, len(df), len(keys), _(TIME_MODES[self.time_mode]), _(EXPORT_STEPS[self.export_step_s]))
            + (_(" ; corrections °C / %HR incluses") if any(self.value_offset(k) for k in keys) else ""))
        journal_path(path).write_text(self.journal_text(), encoding="utf-8")
        return df

    # --------------------------------------------------------------- interne

    def _realign(self) -> None:
        measurements = list(self.measurements.values())
        self.reference = align_time_axes(measurements)  # heure réelle
        self.window = None
        if self.time_mode == "zero":
            for m in measurements:
                m.data[TIME_COL] = m.elapsed_min
                m.align_note = ""
        elif self.time_mode == "stretch":
            for m in measurements:
                m.data[TIME_COL] = m.elapsed_min / max(m.duration_min, 1e-9) * 100.0
                m.align_note = ""
        elif self.time_mode == "common":
            self.window = self._common_window(measurements)
        for name, m in self.measurements.items():
            self._raw[name][TIME_COL] = m.data[TIME_COL].to_numpy(copy=True)
        self._refresh_averages()


    @staticmethod
    def _common_window(measurements) -> Optional[Tuple[float, float]]:
        """Période où tous les fichiers recalés sur l'heure réelle mesurent en même temps."""
        aligned = [m for m in measurements if not m.align_note and len(m.data)]
        if len(aligned) < 2:
            return None
        start = max(float(m.data[TIME_COL].iloc[0]) for m in aligned)
        end = min(float(m.data[TIME_COL].iloc[-1]) for m in aligned)
        return (start, end) if end > start else None


def is_clim_file(m: Measurement) -> bool:
    """Fichier d'enceinte climatique (nanodac, export d'enceinte…) : ses voies gardent leur nom."""
    return m.source == "Clim" or m.is_thermal


def legend_label(ch: Channel, temperature_number: int = 0, real_name: bool = False) -> str:
    """Nom d'une voie dans la légende (issues #1 et #3) : « Channel 1 (V) », jamais le nom du
    fichier ; la température est la « Température ambiante » (numérotée s'il y en a plusieurs).

    ``real_name`` (voies d'un fichier d'enceinte climatique, issue #16) : le vrai nom de la voie
    dans le fichier, avec le repère de la sonde s'il est connu (« Channel 2 – M402-M210 (°C) »)."""
    if real_name:
        suffix = " ({})".format(ch.unit) if ch.unit else ""
        base = ch.label[: -len(suffix)] if suffix and ch.label.endswith(suffix) else ch.label
        if ch.alias and ch.alias.lower() not in base.lower():
            base = "{} – {}".format(base, ch.alias)
        return base + suffix
    if ch.quantity == TEMPERATURE:
        if temperature_number:
            return _("Température ambiante {}").format(temperature_number)
        return _("Température ambiante")
    if ch.unit and ch.label.startswith("Channel "):
        return "{} ({})".format(ch.label, ch.unit)
    return ch.label


def _label_with_unit(label: str, old: str, new: str) -> str:
    """« I (A) » -> « I (mA) », « CH1 [V] » -> « CH1 [mV] » ; nom sans unité : inchangé."""
    match = re.search(r"([\(\[])\s*([^\)\]]*?)\s*([\)\]])\s*$", label)
    if match and normalize_unit(match.group(2)) == old:
        return label[:match.start()] + match.group(1) + new + match.group(3)
    return label


def journal_path(path) -> Path:
    """Fichier journal joint à un export : « essai.csv » -> « essai_journal.txt »."""
    path = Path(path)
    return path.with_name(path.stem + "_journal.txt")


def format_hms_safe(minutes: float) -> str:
    from .plotting import format_hms

    return format_hms(minutes)


def _unique_name(name: str, taken) -> str:
    if name not in taken:
        return name
    i = 2
    while "{} ({})".format(name, i) in taken:
        i += 1
    return "{} ({})".format(name, i)
