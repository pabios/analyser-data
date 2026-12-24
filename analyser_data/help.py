"""Aide intégrée (boutons « Aide » et « ? »), en français et en anglais."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from . import APP_NAME
from .i18n import _, get_language
from .theme import C

# Clé de section (utilisée par les boutons « ? ») -> (titre FR, texte FR, titre EN, texte EN)
SECTIONS = [
    ("Démarrer", "Démarrer", """\
1. « Ouvrir des fichiers… » : choisissez un ou plusieurs exports (Graphtec, nanodac…) en
   texte (CSV, TXT, DAT, TSV), en classeur Excel (XLSX, XLS), en JSON, en Parquet, ou le
   fichier natif Graphtec .GBD (lecture à vérifier une fois avec l'export CSV). Dans un .GBD,
   la mise à l'échelle réglée sur l'appareil (ex. shunt 100 mV -> 100 A) est appliquée comme
   à l'écran du GL : unité et valeurs ; elle est indiquée voie par voie dans la fenêtre Import.
   Séparateurs reconnus : « ; », « , », tabulation, « | » et espaces. La fenêtre « Import » montre
   comment chaque fichier est lu (colonne temps, voies, premières lignes) : choisissez la
   feuille d'un classeur, ou imposez le séparateur si la détection s'est trompée, puis
   « Importer ». Préférez le fichier d'origine de l'appareil (Excel coupe au-delà de
   1 048 576 lignes). Classeur avec la date et l'heure dans deux colonnes (« Date »,
   « Heure ») : elles sont réunies.
   Temps écrit en nombres sans unité (0, 100, 200… d'un export SEFRAM) : l'appli suppose
   des secondes. Vérifiez la « Durée » affichée ; si elle est fausse, choisissez l'« Unité du
   temps » (millisecondes, secondes, minutes) dans la fenêtre « Import ». Le choix est noté
   dans le journal ; les mesures ne changent pas.
   Fichiers pour essayer : dossier exemples (exemples/enceinte : essai en pression °C et
   mbar nanodac_T_P.txt ; enceinte climatique °C et
   %HR en texte et en Excel ; exemples/autres_formats/GL860_test.GBD et son export CSV).
2. Cochez les voies à afficher. Cliquer sur un nom de fichier coche / décoche toutes
   ses voies. Chaque voie s'affiche sous le nom de la centrale : « Channel 4 ».
3. Nettoyez, corrigez, puis « Exporter » : seules les voies cochées sont exportées,
   avec les nettoyages et corrections.
4. Langue : liste « FR / EN » en haut à droite (choix mémorisé).""",
     "Getting started", """\
1. “Open files…”: choose one or more exports (Graphtec, nanodac…) as text (CSV, TXT,
   DAT, TSV), Excel workbooks (XLSX, XLS), JSON, Parquet, or the native Graphtec .GBD file
   (check it once against the CSV export). In a .GBD, the scaling set on the device (e.g.
   100 mV shunt -> 100 A) is applied as on the GL screen: unit and values; it is listed
   channel by channel in the Import window. Separators recognised: “;”,
   “,”, tab, “|” and spaces. The “Import” window shows how each file is read
   (time column, channels, first rows): choose a workbook's sheet, or force the
   separator if detection went wrong, then “Import”. Prefer the device's original file
   (Excel truncates beyond 1,048,576 rows). Workbook with the date and the time in two
   columns (“Date”, “Heure”/“Time”): they are joined.
   Time written as numbers without a unit (0, 100, 200… from a SEFRAM export): seconds are
   assumed. Check the “Duration” shown; if it is wrong, choose the “Time unit”
   (milliseconds, seconds, minutes) in the “Import” window. The choice is written in the
   log; the measurements do not change.
   Files to try: the exemples folder (exemples/enceinte: pressure test °C and mbar
   nanodac_T_P.txt; climatic chamber °C and %RH as
   text and Excel; exemples/autres_formats/GL860_test.GBD and its CSV export).
2. Tick the channels to display. Clicking a file name ticks / unticks all its
   channels. Each channel is shown with the data logger name: “Channel 4”.
3. Clean, correct, then “Export”: only ticked channels are exported, with their
   cleaning and corrections.
4. Language: “FR / EN” list at the top right (remembered)."""),

    ("Nettoyage", "Nettoyage", """\
Le nettoyage s'applique aux voies COCHÉES, quand vous cliquez sur « Nettoyer… ». La
fenêtre montre, voie par voie, ce qui sera modifié AVANT d'appliquer (« Aperçu »).
Tout est noté dans le journal et tout est réversible (« Annuler le nettoyage »).

Pics parasites (activé par défaut)
  Un groupe de points est un pic parasite s'il est étroit (5 points au plus, réglable ;
  à 100 ms, 5 points = 0,5 s) et s'il s'écarte nettement de la courbe des deux côtés
  (plus de 8 fois le bruit de mesure). Sa hauteur ne compte pas : un parasite de 1 A
  est retiré comme un de 10 A. Il est remplacé par le niveau de la courbe autour de lui.
  Les fronts de créneaux, paliers et décharges ne sont jamais touchés. Les trous courts
  (« +++++++ », « BURNOUT ») sont comblés par les points voisins.
  Option « Seulement la saturation » : ne retire que les pics au-delà de 98 % du max.

Réduire le bruit (activé par défaut : LISSAGE)
  Le bruit est lissé morceau par morceau entre les fronts : un créneau reste vertical,
  un palier garde sa valeur moyenne mesurée, une décharge garde sa forme. Le lissage
  seul ne met rien à 0. « Lissage sur … points » règle sa force (plus de points = plus
  lisse).

Forcer les repos à 0 (option, cumulable avec le lissage)
  Pendant les phases d'arrêt, les valeurs sous le seuil de la voie sont mises
  exactement à 0 (après le lissage). Le seuil est calculé sur le bruit réel de chaque
  voie, même si le repos est un peu décalé (ex. −0,04 A) : colonne « Suggestion »,
  modifiable dans la colonne « Seuil ». Une voie qui ne revient jamais à 0 (tension
  d'alimentation, petit courant permanent) n'est pas touchée. En rouge : plus de 90 %
  de la voie serait mise à 0 — c'est sans doute un vrai signal.

Décalage de zéro (option, désactivé par défaut)
  Si le repos d'une voie n'est pas exactement à 0 (ex. −0,04 A), ce niveau peut être
  soustrait à toute la voie. À n'utiliser que si vous êtes sûr qu'il s'agit d'une dérive
  du capteur et non d'un vrai courant.

Vérifier le résultat
  « Montrer les données brutes (en gris) » affiche, sous chaque voie nettoyée ou
  corrigée, ses données d'origine : on voit exactement ce qui a été modifié.""",
     "Cleaning", """\
Cleaning applies to the TICKED channels when you click “Clean…”. The window shows,
channel by channel, what will change BEFORE applying (“Preview”). Everything is
recorded in the log and can be undone (“Undo cleaning”).

Spurious spikes (on by default)
  A group of points is a spurious spike if it is narrow (5 points at most, adjustable;
  at 100 ms, 5 points = 0.5 s) and clearly departs from the curve on both sides (more
  than 8 times the measurement noise). Its height does not matter: a 1 A spike is
  removed like a 10 A one. It is replaced by the surrounding curve level. Square-wave
  edges, plateaus and discharges are never touched. Short gaps (“+++++++”,
  “BURNOUT”) are filled from neighbouring points.
  Option “Saturation only”: removes only spikes above 98 % of the maximum.

Reduce noise (on by default: SMOOTHING)
  Noise is smoothed piece by piece between edges: a square wave stays vertical, a
  plateau keeps its measured mean value, a discharge keeps its shape. Smoothing alone
  sets nothing to 0. “Smoothing over … points” sets its strength (more points =
  smoother).

Force rest phases to 0 (optional, can be combined with smoothing)
  During rest phases, values below the channel threshold are set exactly to 0 (after
  smoothing). The threshold is computed from each channel's real noise, even when the
  rest level is slightly offset (e.g. −0.04 A): “Suggestion” column, editable in the
  “Threshold” column. A channel that never returns to 0 (supply voltage, small
  permanent current) is left untouched. In red: more than 90 % of the channel would be
  set to 0 — it is probably a real signal.

Zero offset (optional, off by default)
  If a channel's rest level is not exactly 0 (e.g. −0.04 A), this level can be
  subtracted from the whole channel. Use it only if you are sure it is a sensor drift
  and not a real current.

Checking the result
  “Show raw data (in grey)” displays, under each cleaned or corrected channel, its
  original data: you see exactly what was changed."""),

    ("Correction au clic", "Correction au clic", """\
Clic gauche sur un point abîmé : il est remplacé par l'interpolation de ses deux
voisins. Désactivez d'abord la loupe / le déplacement de la barre d'outils (bouton
enfoncé = le clic sert à zoomer). Zoomez pour viser un point précis.""",
     "Click correction", """\
Left-click a damaged point: it is replaced by the interpolation of its two
neighbours. First disable the zoom / pan tool of the toolbar (pressed button = the
click zooms). Zoom in to target a precise point."""),

    ("Moyenne de voies", "Moyenne de voies", """\
Bouton « Moyenne… » de la carte « Voies de mesure » : cochez au moins deux voies de
même unité (ex. Channel 4 et Channel 5 en A, ou deux sondes °C) puis « Afficher la
moyenne ». Une voie « Moyenne Channel 4 / Channel 5 (A) » s'ajoute sous le fichier :
elle se coche, s'affiche, s'exporte et entre dans le rapport comme les autres.
C'est une voie calculée, point par point : les mesures d'origine ne changent pas. Elle
reprend les valeurs affichées de ses voies (nettoyage et corrections compris) et se
recalcule quand elles changent ; elle ne se nettoie pas et ne se corrige pas au clic
elle-même. Si une voie manque à un instant, il n'y a pas de moyenne à cet instant.
Voies de deux fichiers : celles du second sont interpolées sur les instants du premier,
jamais à travers une interruption d'enregistrement. « Retirer » (même fenêtre) la
supprime ; le journal garde la trace.
Décalage « Enceinte climatique » : la moyenne suit ses voies. Si elles suivent toutes le
curseur, la moyenne aussi ; sinon elle est recalculée avec les courbes telles qu'elles
sont affichées (décalées ou non).
Pour essayer : dossier exemples/enceinte (2 sondes °C et 2 sondes %HR).""",
     "Channel average", """\
“Average…” button of the “Channels” card: tick at least two channels with the same unit
(e.g. Channel 4 and Channel 5 in A, or two °C probes) then “Show the average”. A channel
“Average Channel 4 / Channel 5 (A)” is added under the file: it can be ticked, shown,
exported and reported like the others.
It is a calculated channel, point by point: the original measurements do not change. It
uses the displayed values of its channels (cleaning and corrections included) and is
recalculated when they change; it is not cleaned or click-corrected itself. If a channel
is missing at an instant, there is no average at that instant.
Channels from two files: those of the second are interpolated onto the timestamps of the
first, never across a recording interruption. “Remove” (same window) deletes it; the log
keeps a record.
“Climatic chamber” shift: the average follows its channels. If they all follow the
slider, so does the average; otherwise it is recalculated from the curves as they are
displayed (shifted or not).
To try it: folder exemples/enceinte (2 °C probes and 2 %RH probes)."""),

    ("Spectre FFT", "Spectre FFT", """\
Bouton « FFT… » de la carte « Voies de mesure » : spectre d'amplitude des voies cochées
(cochez-en d'autres dans la fenêtre). Calcul sur la zone affichée du graphique (zoom) ou
sur tout l'essai, avec les valeurs affichées (nettoyage et corrections compris).
Méthode : moyenne retirée (donnée à part dans le tableau), fenêtre de Hann ; une
sinusoïde d'amplitude A donne un pic de hauteur A, dans l'unité de la voie. Un graphique
par unité ; tableau : pic principal (fréquence et période), amplitude, moyenne, points
analysés. Les points manquants (trous, interruptions d'enregistrement) sont comblés par
interpolation pour le calcul et comptés : choisissez une zone sans interruption pour un
spectre exact. Échelles log possibles ; export du spectre en CSV et en image. Les
mesures ne sont pas modifiées.""",
     "FFT spectrum", """\
“FFT…” button of the “Channels” card: amplitude spectrum of the ticked channels (tick
others in the window). Calculated on the displayed area of the chart (zoom) or on the
whole test, with the displayed values (cleaning and corrections included).
Method: mean removed (given separately in the table), Hann window; a sine of amplitude A
gives a peak of height A, in the channel unit. One chart per unit; table: main peak
(frequency and period), amplitude, mean, analysed points. Missing points (holes,
recording interruptions) are filled by interpolation for the calculation and counted:
choose an area without interruption for an exact spectrum. Log scales available; export
of the spectrum as CSV and image. Measurements are not modified."""),

    ("Axes et courbes", "Axes et courbes", """\
Bouton « Modifier les axes et les courbes » de la barre d'outils (icône de courbe, à
gauche de la disquette) :
• Onglet Axes : titre du graphique ; début et fin du temps (H:MM:SS, ex. 1:30:00 ou
  48:00:00) ; pour chaque axe Y (signaux électriques, °C, %HR) : min, max, libellé et
  échelle linéaire ou logarithmique. Champ vide = automatique.
• « Graduations tous les » (chaque axe) : Automatique, ou un pas de la liste (axe du
  temps : 1 s, 5 s, 10 s, 30 s, 1 min, 2 min, 5 min, 10 min, 15 min, 30 min, 1 h, 2 h, 6 h,
  12 h, 1 jour ; autres axes : 0,5, 1, 5, 10…), ou un pas saisi (« 20 min », « 1:30:00 »,
  « 2 j », « 2,5 » ; 1 s au minimum pour le temps). Appliqué tout de suite et mémorisé
  pour les prochaines ouvertures. Si les étiquettes se chevaucheraient (pas fin sur une
  longue période), elles passent à un multiple rond du pas (ex. 10 s -> toutes les 2 min)
  et de petites graduations restent au pas choisi ; en zoomant, le pas choisi revient.
• Onglet Courbes : nom affiché dans la légende, couleur (cliquer sur la pastille),
  épaisseur, type de trait, marqueurs et « Valeur absolue |x| » de chaque voie. La
  valeur absolue ne change que l'affichage (graphique, image, rapport) : le CSV exporté
  garde les vraies valeurs signées ; elle est notée dans le journal.
Par défaut, la légende affiche « Channel 1 (V) » et la température « Température
ambiante » (numérotée s'il y en a plusieurs) ; les voies d'un fichier d'enceinte
climatique gardent leur vrai nom (« Channel 2 – M402-M210 (°C) ») ; le titre de l'axe Y regroupe les
grandeurs tracées (« Tension (V) / Courant (mA) »). Grandeurs reconnues : tension, courant,
température, humidité et pression (Pa, hPa, kPa, MPa, mbar, bar, psi, mmHg, Torr ; la pression
est sur l'axe de gauche). Un titre effacé revient au défaut.
Les réglages restent quand vous cochez d'autres voies ou nettoyez, et sont repris dans
l'image et le rapport PDF. La légende est toujours hors des courbes : à droite par
défaut (plusieurs colonnes s'il y a beaucoup de voies), en haut ou en bas (liste
« Légende » de l'onglet Axes) ; le bouton « Légende » de la barre d'outils la masque
ou la réaffiche. Le bouton « Maison » remet les limites automatiques (titres,
libellés et couleurs gardés) ; « Tout remettre par défaut » efface tout.""",
     "Axes and curves", """\
“Edit axes and curves” button of the toolbar (curve icon, left of the floppy disk):
• Axes tab: chart title; start and end time (H:MM:SS, e.g. 1:30:00 or 48:00:00); for
  each Y axis (electrical signals, °C, %RH): min, max, label and linear or logarithmic
  scale. Empty field = automatic.
• “Ticks every” (each axis): Automatic, or a step from the list (time axis: 1 s, 5 s,
  10 s, 30 s, 1 min, 2 min, 5 min, 10 min, 15 min, 30 min, 1 h, 2 h, 6 h, 12 h, 1 day;
  other axes: 0.5, 1, 5, 10…), or a typed step (“20 min”, “1:30:00”, “2 d”, “2.5”;
  1 s minimum for time). Applied at once and remembered for the next sessions. If the
  labels would overlap (fine step over a long period), they move to a round multiple of
  the step (e.g. 10 s -> every 2 min) and small ticks stay at the chosen step; zooming in
  brings the chosen step back.
• Curves tab: name shown in the legend, colour (click the swatch), width, line style,
  markers and “Absolute value |x|” of each channel. The absolute value only changes the
  display (chart, image, report): the exported CSV keeps the real signed values; it is
  recorded in the log.
By default, the legend shows “Channel 1 (V)” and the temperature “Ambient temperature”
(numbered if there are several); channels of a climatic chamber file keep their real name
(“Channel 2 – M402-M210 (°C)”); the Y axis title groups the plotted quantities
(“Voltage (V) / Current (mA)”). Quantities recognised: voltage, current, temperature,
humidity and pressure (Pa, hPa, kPa, MPa, mbar, bar, psi, mmHg, Torr; pressure is on the
left axis). A cleared title returns to the default.
Settings are kept when you tick other channels or clean, and are used in the image and
the PDF report. The legend is always outside the curves: on the right by default (several
columns when there are many channels), at the top or bottom (“Legend” list of the Axes
tab); the “Legend” toolbar button hides or shows it. The “Home” button restores automatic limits (titles, labels and colours
are kept); “Reset all to default” clears everything."""),

    ("Cycles", "Cycles — essai plus long", """\
Carte « Cycles » → « Cycles… » : rallonger ou raccourcir un essai en dupliquant ou en
retirant des cycles entiers.
• Voie de référence : la voie qui définit les cycles (le courant de cyclage en général).
  Les cycles sont détectés et numérotés (début, durée, min, max) ; les pics parasites
  ne créent pas de faux cycles.
• « Dupliquer le cycle N, k fois, insérés après le cycle M » (0 = au début) ou
  « Retirer les cycles N1 à N2 ».
• Toutes les voies du fichier sont coupées / complétées aux mêmes points, au début exact
  d'un cycle : la forme d'onde est conservée et le temps reste continu. Une dérive de
  niveau au raccord est compensée en douceur, sans toucher au front.
• Aperçu avant d'appliquer : signal avant / après (raccords en pointillés) et spectre
  FFT avant / après ; la fréquence fondamentale f0 doit rester la même (✓).
• Le signal et le temps restent continus ; le graphique ne marque pas les cycles ajoutés.
  Mais les cycles AJOUTÉS NE SONT PAS DES MESURES : ils sont notés dans le journal,
  marqués dans le CSV (colonne « Cycle ajouté (non mesuré) » = 1) et signalés dans le
  rapport PDF. « Annuler la modification » revient en arrière.""",
     "Cycles — longer test", """\
“Cycles” card → “Cycles…”: lengthen or shorten a test by duplicating or removing whole
cycles.
• Reference channel: the channel that defines the cycles (usually the cycling current).
  Cycles are detected and numbered (start, duration, min, max); spurious spikes do not
  create false cycles.
• “Duplicate cycle N, k times, inserted after cycle M” (0 = at the start) or “Remove
  cycles N1 to N2”.
• Every channel of the file is cut / extended at the same points, at the exact start of a
  cycle: the waveform is kept and time stays continuous. A level drift at the joint is
  smoothly compensated without touching the edge.
• Preview before applying: signal before / after (joints dotted) and FFT spectrum before
  / after; the fundamental frequency f0 must stay the same (✓).
• Signal and time stay continuous; the chart does not mark the added cycles. But ADDED
  cycles ARE NOT MEASUREMENTS: they are recorded in the log, flagged in the CSV (“Added
  cycle (not measured)” column = 1) and reported in the PDF report. “Undo the change”
  goes back."""),

    ("Base de temps", "Base de temps", """\
Pour superposer plusieurs fichiers :
• Heure réelle : chaque mesure à son heure (même essai, appareils à l'heure).
• Période commune : seulement la période où tous les fichiers mesurent ; ils
  commencent et finissent ensemble.
• Débuts à 0 : chaque fichier démarre à 0 (horloges pas à l'heure).
• Durée étirée : chaque fichier de 0 à 100 % de sa durée, pour comparer la forme de
  deux essais (le temps est déformé).
Grille d'export : celle du fichier de référence, ou une grille commune (100 ms, 1 s…)
pour avoir une valeur de chaque appareil sur chaque ligne (mesure la plus proche).

Décalage enceinte climatique : décale dans le temps les voies de température si
l'enceinte réagit avec retard. Par défaut, toutes les voies °C (quel que soit leur
fichier) suivent le curseur ; les autres restent à leur heure. « Voies décalées… » :
cochez vous-même les voies à décaler (« Toutes les °C », « Aucune »).

Corrections de température et d'humidité (carte « Enceinte climatique ») : valeur de
-5,0 à +5,0 (°C ou %HR), par pas de 0,1, ajoutée aux voies de la grandeur : valeur
affichée = valeur mesurée + correction. « Par sonde… » donne à une sonde sa propre
correction, prioritaire sur la valeur générale (champ vide : valeur générale). Les
corrections s'appliquent au graphique, à la légende (« Température ambiante (+0,5 °C) »),
au CSV, à l'image et au rapport PDF, et sont notées dans le journal. Les mesures d'origine
ne sont jamais modifiées : remettez 0 pour les retrouver. Les valeurs sont mémorisées
d'un lancement à l'autre (par sonde : d'après le nom du fichier et de la voie).""",
     "Time base", """\
To overlay several files:
• Real time: each measurement at its clock time (same test, devices on time).
• Common period: only the period where all files are recording; they start and
  end together.
• Starts at 0: each file starts at 0 (device clocks not set).
• Stretched duration: each file from 0 to 100 % of its duration, to compare the
  shape of two tests (time is distorted).
Export grid: the reference file's grid, or a common grid (100 ms, 1 s…) to get one
value from each device on every row (nearest measurement).

Climatic chamber shift: shifts the temperature channels in time if the chamber lags.
By default, every °C channel (whatever its file) follows the slider; the others keep
their time. “Shifted channels…”: tick the channels to shift yourself (“All °C”,
“None”).

Temperature and humidity corrections (“Climatic chamber” card): value from -5.0 to
+5.0 (°C or %RH), in 0.1 steps, added to the channels of that quantity: displayed value
= measured value + correction. “Per probe…” gives a probe its own correction, which
overrides the general value (empty field: general value). Corrections apply to the
chart, the legend (“Ambient temperature (+0.5 °C)”), the CSV, the image and the PDF
report, and are recorded in the log. The original measurements are never changed: set
0 to get them back. Values are remembered between launches (per probe: by file and
channel name)."""),

    ("Fusion", "Fusionner des fichiers", """\
« Fusionner ▾ » (en haut) : un essai enregistré en plusieurs fichiers (CSV ou Graphtec
.GBD) devient un seul fichier, trié par date-heure, puis ouvert comme un seul essai.
• « Des fichiers… » : choisissez-les dans n'importe quel ordre. « Tout un dossier… » :
  tous les CSV, TXT, DAT, TSV et .GBD du dossier (un ancien fichier « …_fusion » est
  laissé de côté). Puis choisissez le nom du fichier fusionné.
• Les fichiers doivent avoir les mêmes voies, le même séparateur, la même décimale et le
  même format de date (« 2026/9/21 » et « 2026/10/1 » : même format). Sinon rien n'est
  écrit et le message nomme le fichier en cause. Il faut une date-heure, pas seulement un
  temps écoulé.
• CSV seuls : lignes recopiées telles quelles, en-tête du fichier le plus ancien, une
  seule ligne de titres, encodage et fins de ligne d'origine.
• Avec des .GBD : ils sont décodés comme à l'ouverture (mise à l'échelle de l'appareil
  comprise) ; les CSV choisis avec eux sont lus comme à l'ouverture et réécrits au même
  format (« ; », point décimal), valeurs inchangées.
• Câblage changé (Graphtec) : une voie qui a changé de numéro est retrouvée par son unité
  quand il n'y a qu'une possibilité (ex. ancienne CH3 [A] -> CH1 [A]). Les voies prennent
  les noms du fichier le plus récent ; chaque correspondance est signalée. Si plusieurs
  voies de même unité ont changé, la fusion est refusée.
• Ligne identique dans deux fichiers : gardée une fois. Même date-heure avec des valeurs
  différentes : les deux gardées, avec un avertissement. Ligne corrompue isolée (date
  illisible) : retirée et signalée.
• Trous entre fichiers : l'appli demande s'il faut les conserver (date-heure réelle) ou
  les supprimer (fichiers Graphtec mis bout à bout : la date-heure des fichiers suivants
  est avancée, les mesures ne changent pas). Changement d'heure : signalé, pas corrigé.
Tout est noté dans le journal. Exemple : exemples/fusion (3 fichiers, un doublon de
5 min, un trou de 30 min).""",
     "Merge", """\
“Merge ▾” (at the top): a test recorded in several files (CSV or Graphtec .GBD) becomes
a single file, sorted by date and time, then opened as one test.
• “Files…”: choose them in any order. “A whole folder…”: every CSV, TXT, DAT, TSV and
  .GBD file of the folder (an earlier “…_fusion” file is left out). Then choose the name
  of the merged file.
• The files must have the same channels, separator, decimal mark and date format
  (“2026/9/21” and “2026/10/1”: same format). Otherwise nothing is written and the
  message names the file at fault. A date-time is needed, not only an elapsed time.
• CSV files only: rows copied as they are, header of the oldest file, a single title
  row, original encoding and line endings.
• With .GBD files: decoded as on opening (device scaling included); CSV files chosen
  with them are read as on opening and rewritten in the same format (“;”, decimal
  point), values unchanged.
• Rewired channels (Graphtec): a channel whose number changed is found by its unit when
  there is only one possibility (e.g. old CH3 [A] -> CH1 [A]). Channels take the names of
  the most recent file; each match is reported. If several channels with the same unit
  changed, the merge is refused.
• Row identical in two files: kept once. Same date-time with different values: both
  kept, with a warning. Isolated corrupted row (unreadable date): removed and reported.
• Gaps between files: the application asks whether to keep them (real date-time) or
  remove them (Graphtec files put end to end: the date-time of the following files is
  moved earlier, measurements unchanged). Daylight saving change: reported, not
  corrected.
Everything is recorded in the log. Example: exemples/fusion (3 files, a 5 min
duplicate, a 30 min gap)."""),

    ("Livrables pour le client", "Livrables pour le client", """\
Menu « Exporter » :
• Données nettoyées (CSV + journal) : le CSV « ; » des voies cochées, et à côté un fichier
  « …_journal.txt » qui liste tous les traitements appliqués (traçabilité).
• Image du graphique (PNG, PDF, SVG) : le graphique tel qu'affiché (même zoom), au
  format A4 paysage, pour l'insérer dans un rapport.
• Multi-graphes sur une page A4 (aussi : bouton « Multi-graphes A4 » sous le graphique) :
  plusieurs graphes titrés sur une même page (ex. Température, Tension, Courant). On choisit
  le nombre de graphes (1 à 8), l'orientation (portrait ou paysage), le titre de la page, et
  pour chaque graphe son titre et ses voies. Chaque graphe a sa légende et un axe Y par unité
  (V, A, °C… : échelles lisibles même très différentes). La grille est recalculée : 2 graphes
  = deux moitiés égales ; au-delà de 3 (paysage) ou 4 (portrait), deux colonnes. L'aperçu est
  la page A4 réduite : ce qui est exporté en image (PNG par défaut, pour l'insérer dans un
  rapport ; aussi SVG ou PDF) ou imprimé est identique. Une même unité garde la même échelle
  Y (limites et graduations) dans tous les graphes (case cochée par défaut). Polices
  réduites quand les graphes sont nombreux, jamais sous 7 points. Zoom commun à tous les
  graphes ; « Proposer d'après les voies cochées » fait un graphe par grandeur. Case « Ajouter
  l'annexe au rapport PDF » : ses pages sont reprises dans le rapport, après le graphique.
• Annexe PDF (même fenêtre) : autant de graphes que voulu (jusqu'à 60), répartis
  automatiquement sur plusieurs pages A4 (« Graphes par page » : Auto = 3 en paysage, 4 en
  portrait, ou 1 à 8) ; aucun graphe n'est supprimé ni coupé. Type d'essai : combiné (°C, V, A)
  ou simple (V, A : les voies °C ne sont pas proposées). Le titre de l'annexe est repris en
  tête de chaque page avec « page 2 / 3 ». « Générer l'annexe PDF » : un seul document ;
  en image : une image par page. Données de même nature (mA et A) exprimées dans la même
  unité sur toute l'annexe (données intactes, conversion indiquée en bas de page). Case
  « Courbes centrées, même amplitude d'axe » (cochée) : chaque courbe au milieu de son graphe,
  avec la même hauteur d'axe et les mêmes graduations dans tous les graphes.
• Mise en forme rapport d'essai (cochée par défaut) : cadre de page, cartouche en tête (titre de
  l'annexe, puis « Date : … », « Axe : … », « Spécimen : … »), courbes numérotées (« Courbe n°1 : Température », centré sous le graphe), légende
  « Température ambiante » sans numéro, graphes
  encadrés sur toute la largeur avec graduations et grille fine, légende au-dessus de chaque
  graphe, axe du temps sous chaque graphe. Ni numéro de page ni nom du logiciel sur les pages.
• Annexe automatique depuis un dossier : rangez les fichiers dans un dossier, un sous-dossier
  par axe (« Axe X », « Axe Y », « Axe Z »). Une page par fichier (spécimen), titrée « date —
  axe — spécimen », avec un graphe par grandeur : Température, Tension, Courant (essai combiné)
  ou Tension, Courant (essai simple). Date lue dans le nom des dossiers (24-12-2026,
  2026-12-24, 20261224…), sinon des fichiers, sinon dans la mesure. Noms des spécimens : un par
  ligne, dans l'ordre des fichiers de chaque axe. L'annexe s'ouvre ensuite dans la fenêtre
  Multi-graphes A4 / Annexe PDF pour vérifier et générer le PDF.
• Rapport PDF pour le client : synthèse (fichiers sources, appareils, périodes, base de
  temps), statistiques par voie sur la période affichée (min, max, moyenne,
  écart-type, points modifiés), graphique et journal des traitements.
Astuce : zoomez sur la période utile avant d'exporter l'image ou le rapport.""",
     "Customer deliverables", """\
“Export” menu:
• Cleaned data (CSV + log): the “;” CSV of the ticked channels, plus a
  “…_journal.txt” file listing every treatment applied (traceability).
• Chart image (PNG, PDF, SVG): the chart as displayed (same zoom), A4 landscape, to
  insert in a report.
• Multiple graphs on an A4 page (also: “A4 multi-graphs” button under the chart): several
  titled graphs on one page (e.g. Temperature, Voltage, Current). Choose the number of graphs
  (1 to 8), the orientation (portrait or landscape), the page title, and for each graph its
  title and channels. Each graph has its legend and one Y axis per unit (V, A, °C…: readable
  even with very different scales). The grid is recomputed: 2 graphs = two equal halves; above
  3 (landscape) or 4 (portrait), two columns. The preview is the reduced A4 page: what is
  exported as an image (PNG by default, to insert in a report; also SVG or PDF) or printed is
  identical. The same unit keeps the same Y scale (limits and ticks) in every graph (box ticked
  by default). Fonts get smaller with many graphs, never
  below 7 points. Zoom is shared by all graphs; “Suggest from checked channels” makes one
  graph per quantity. “Add the appendix to the PDF report” box: its pages are included in
  the report, after the chart.
• PDF appendix (same window): as many graphs as needed (up to 60), spread automatically over
  several A4 pages (“Graphs per page”: Auto = 3 landscape, 4 portrait, or 1 to 8); no graph is
  dropped or cut. Test type: combined (°C, V, A) or simple (V, A: °C channels are not offered).
  The appendix title is repeated at the top of each page with “page 2 / 3”. “Generate the PDF
  appendix”: a single document; as images: one image per page. Data of the same kind (mA and
  A) shown in the same unit across the appendix (data unchanged, conversion noted at the
  bottom of the page). “Centered curves, same axis span” box (ticked): each curve in the middle
  of its graph, with the same axis height and ticks in every graph.
• Test report layout (ticked by default): page frame, title block at the top (appendix title,
  then Date, Axis, Specimen), numbered curves (“Curve no. 1: Temperature”, centered under the graph), “Ambient
  temperature” legend without a number, full-width framed
  graphs with ticks and a fine grid, legend above each graph, time axis under every graph. No
  page number or software name on the pages.
• Automatic appendix from a folder: put the files in a folder, one subfolder per axis (“Axe X”,
  “Axe Y”, “Axe Z”). One page per file (specimen), titled “date — axis — specimen”, with one
  graph per quantity: Temperature, Voltage, Current (combined test) or Voltage, Current (simple
  test). Date read from the folder names (24-12-2026, 2026-12-24, 20261224…), otherwise the file
  names, otherwise the measurement. Specimen names: one per line, in the order of each axis's
  files. The appendix then opens in the A4 multi-graphs / PDF appendix window to check it and
  generate the PDF.
• PDF report for the customer: summary (source files, devices, periods, time base),
  per-channel statistics over the period shown (min, max, mean, standard deviation,
  modified points), chart and processing log.
Tip: zoom on the useful period before exporting the image or the report."""),

    ("En cas de problème", "En cas de problème", """\
Les longues opérations (ouverture, nettoyage, exports) affichent leur avancement ; la
fenêtre reste utilisable. En cas d'erreur, un message l'explique et les détails
techniques sont enregistrés dans le fichier « analyser_data_erreurs.log » de votre
dossier personnel (C:\\Users\\<vous>) : envoyez-le au développeur avec une capture.

Fichier refusé : le message indique ce qui a été lu. Répondez « Oui » pour enregistrer
un extrait (début et fin du fichier, quelques Ko) et envoyez-le au développeur.
Vérifiez aussi la version dans le titre de la fenêtre.""",
     "Troubleshooting", """\
Long operations (opening, cleaning, exports) show their progress; the window stays
usable. If an error occurs, a message explains it and the technical details are saved
to the “analyser_data_erreurs.log” file in your home folder (C:\\Users\\<you>): send it to
the developer with a screenshot.

Rejected file: the message shows what was read. Answer “Yes” to save an excerpt
(beginning and end of the file, a few KB) and send it to the developer. Also check
the version in the window title."""),
]


class HelpWindow(tk.Toplevel):
    """Fenêtre d'aide ; ``show(section)`` fait défiler jusqu'à une section."""

    _instance = None

    @classmethod
    def open(cls, master, section: str = "Démarrer") -> "HelpWindow":
        if cls._instance is None or not cls._instance.winfo_exists():
            cls._instance = cls(master)
        cls._instance.show(section)
        return cls._instance

    def __init__(self, master):
        super().__init__(master)
        english = get_language() == "en"
        self.title(_("Aide") + " — " + APP_NAME)
        self.geometry("760x660")
        self.configure(background=C["background"])
        outer = tk.Frame(self, background=C["card"], highlightbackground=C["border"], highlightthickness=1)
        outer.pack(fill=tk.BOTH, expand=True, padx=16, pady=(16, 8))
        frame = ttk.Frame(outer, style="Card.TFrame", padding=4)
        frame.pack(fill=tk.BOTH, expand=True)
        self.text = tk.Text(frame, wrap=tk.WORD, padx=18, pady=12, font=("TkDefaultFont", 10), relief=tk.FLAT,
                            background=C["card"], foreground=C["fg_soft"], highlightthickness=0, bd=0,
                            spacing1=1, spacing3=1)
        scroll = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        self.text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.text.tag_configure("title", font=("TkDefaultFont", 13, "bold"), foreground=C["fg"],
                                spacing1=14, spacing3=6)
        for key, title_fr, body_fr, title_en, body_en in SECTIONS:
            self.text.mark_set("section-" + key, self.text.index("end-1c"))
            self.text.mark_gravity("section-" + key, tk.LEFT)
            self.text.insert(tk.END, (title_en if english else title_fr) + "\n", "title")
            self.text.insert(tk.END, (body_en if english else body_fr) + "\n\n")
        self.text.configure(state=tk.DISABLED)
        ttk.Button(self, text=_("Fermer"), style="Primary.TButton", command=self.destroy).pack(
            anchor=tk.E, padx=16, pady=(0, 16))

    def show(self, section: str) -> None:
        self.deiconify()
        self.lift()
        mark = "section-" + section
        if mark in self.text.mark_names():
            self.update_idletasks()
            self.text.yview(mark)
