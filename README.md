# PTVC

Analyser et nettoyer les mesures d'essai **sans déformer le signal**.
Application Python (Tkinter + Matplotlib) qui se lance avec **F5 dans Spyder**.

*Anciennement « CleanTrace ».*

Importe les fichiers de plusieurs centrales (Graphtec, Nanodac, Graphset, enceinte
climatique…), les recale sur un même axe temps, supprime le bruit et les pics de
saturation, puis exporte un CSV propre.

![Signal brut](docs/captures/1-signal-brut.png)
*Avant : pics parasites à ±10 A.*

![Signal nettoyé](docs/captures/2-signal-nettoye.png)
*Après « Nettoyer » : pics retirés, bruit lissé, créneaux intacts ; l'original reste visible en gris.*

---

## Lancer l'application

### Avec Spyder (Anaconda)

1. Télécharger le projet : **Code → Download ZIP** sur
   [github.com/pabios/analyser-data](https://github.com/pabios/analyser-data), puis dézipper.
2. Dans Spyder : **Fichier → Ouvrir… → `main.py`**.
3. Appuyer sur **F5**.

Rien à installer : Anaconda contient déjà tout.

### Sans Anaconda

```bash
pip install -r requirements.txt
python main.py
```

---

## Utilisation

1. **Ouvrir des fichiers…** : CSV, TXT, DAT, TSV, classeur **Excel** (XLSX, XLS), JSON, Parquet ou
   fichier natif **Graphtec .GBD** (la **mise à l'échelle** réglée sur l'appareil, ex. shunt
   100 mV -> 100 A, est appliquée comme sur l'écran du GL et signalée voie par voie). La fenêtre
   **Import** montre comment chaque fichier est lu (temps, voies, premières lignes) ; on y
   choisit la feuille d'un classeur, on impose le séparateur, ou l'**unité du temps** quand la
   colonne temps est en nombres sans unité (ex. export CSV **SEFRAM DAS1400** en ms : par défaut
   l'appli suppose des secondes). Essayer le dossier `exemples/`.
2. Cocher les voies à afficher (elles portent le nom de la centrale : « Channel 4 » ; légende
   « Channel 4 (A) », température « Température ambiante » en rouge).
   Bouton **Moyenne…** : moyenne point par point de deux voies (ou plus) de même unité,
   ajoutée comme une voie de plus (« Moyenne Channel 4 / Channel 5 (A) ») ; voie calculée,
   les mesures d'origine ne changent pas. Elle suit le décalage « Enceinte climatique » de ses
   voies (moyenne des courbes telles qu'affichées).
   Bouton **Unités…** : exprimer une voie dans une autre unité de la même grandeur (**A ↔ mA**,
   V ↔ mV, mbar ↔ bar, kPa, psi…, W, Ω) : valeurs converties, axes, légende, exports et rapport
   suivent (« I (A) » devient « I (mA) ») ; noté dans le journal, reconvertir rend les valeurs d'origine.
   Bouton **FFT…** : spectre d'amplitude des voies cochées (zone affichée ou tout l'essai),
   pic principal, export CSV et image. Les voies d'un fichier d'enceinte climatique
   gardent leur vrai nom dans la légende (« Channel 2 – M402-M210 (°C) »).
3. **Nettoyer…** : supprime les pics parasites (quelle que soit leur hauteur) et **lisse le bruit
   sans changer le niveau mesuré** (les créneaux restent verticaux, rien n'est mis à 0). En option :
   forcer le repos à 0 sous un seuil calculé sur les données, corriger un décalage de zéro. La
   fenêtre montre l'aperçu **avant** d'appliquer ; « Montrer les données brutes » affiche ensuite
   l'original en gris. Bouton **?** / **Aide** : explications détaillées.
   **Valeur absolue |x| (zone affichée)…** : une partie de l'essai en négatif (ex. shunt branché à
   l'envers) ? Zoomer dessus, cocher les voies : les points négatifs de la zone deviennent positifs
   (données modifiées, exports compris, noté dans le journal, annulable avec « Annuler le nettoyage »).

   ![Fenêtre de nettoyage](docs/captures/4-fenetre-nettoyage.png)
4. **Clic gauche** sur un point abîmé pour le corriger (interpolation avec ses voisins).
5. Carte **Enceinte climatique** : curseur de décalage dans le temps (enceinte en retard) et
   **corrections de température et d'humidité** de -5,0 à +5,0 (générales ou **par sonde**,
   affichée = mesurée + correction, reprises dans les exports et le journal, mémorisées).
6. Icône **Modifier les axes et les courbes** (barre d'outils du graphique) : titre, début / fin
   du temps en H:MM:SS, min / max / titre / échelle log et **graduations** (pas de 1 s, 10 s, 1 min, 15 min, 30 min,
   1 h… 1 jour, ou saisi ; mémorisé) de chaque axe, nom, couleur, épaisseur,
   trait et **valeur absolue |x|** de chaque voie, position de la **légende** (toujours hors
   des courbes : droite, haut, bas ; bouton « Légende » pour la masquer). Gardé jusqu'au
   bouton « Maison ».

   ![Axes et courbes](docs/captures/5-axes-et-courbes.png)
7. Carte **Cycles** → **Cycles…** : **essai plus long** en dupliquant (ou raccourci en retirant)
   des cycles entiers, détectés et numérotés sur une voie de référence. Toutes les voies du
   fichier sont modifiées aux mêmes points, au début exact d'un cycle ; aperçu du signal et du
   spectre FFT avant / après (même f0). Signal et temps continus. Les cycles ajoutés **ne sont
   pas des mesures** : notés dans le journal, le CSV et le rapport. Annulable.

   ![Cycles](docs/captures/6-cycles.png)
8. **Exporter ▾** :
   - **Données nettoyées (CSV + journal)** : fichier `;` prêt pour Excel, avec un fichier
     `…_journal.txt` qui trace tous les traitements appliqués ;
   - **Image du graphique** (PNG, PDF, SVG) ;
   - **Multi-graphes sur une page A4** (aussi bouton **Multi-graphes A4** sous le graphique) :
     plusieurs graphes titrés sur une même page (ex. Température, Tension, Courant). Nombre de
     graphes (1 à 8), orientation portrait / paysage, titre de la page et, pour chaque graphe,
     titre et voies. Chaque graphe a sa légende et un axe Y par unité. La grille est recalculée
     (2 graphes = deux moitiés égales ; deux colonnes au-delà de 3 en paysage, 4 en portrait) et
     tout tient sur la page A4 ; l'aperçu est identique à l'export, en **image PNG** par défaut
     (à insérer dans un rapport ; aussi SVG ou PDF). Une même unité garde la **même échelle Y**
     dans tous les graphes (limites °C / %HR fixées dans les réglages des axes reprises). Polices
     jamais sous 7 pt.
     La page peut être ajoutée au rapport PDF ;
   - **Annexe PDF** (même fenêtre) : jusqu'à 60 graphes répartis automatiquement sur plusieurs
     pages A4 (graphes par page : auto ou 1 à 8), type d'essai **combiné** (°C, V, A) ou
     **simple** (V, A), titre de l'annexe en tête de chaque page, un seul PDF (ou une image par
     page). Les données de même nature sont mises dans la même unité (mA et A -> A), et les
     courbes sont centrées avec la même amplitude d'axe dans tous les graphes ;
   - **Mise en forme rapport d'essai** : cadre, cartouche (titre, date, axe, spécimen),
     courbes numérotées (« Courbe n°1 : Température » sous le graphe), graphes encadrés sur toute la largeur, légende au-dessus de chaque
     graphe, axe du temps sous chaque graphe, sans numéro de page ni nom du logiciel ;
   - **Annexe automatique depuis un dossier** : un sous-dossier par axe (Axe X, Y, Z), une
     page par spécimen titrée « date — axe — spécimen » (date lue dans le nom des dossiers,
     noms des spécimens saisis), avec un graphe Température, un graphe Tension et un graphe
     Courant (essai combiné) ou Tension et Courant (essai simple) ;
     exemple prêt à l'emploi : `exemples/annexe/Essai vibrations 24-12-2026` ;
   - **Rapport PDF pour le client** : fichiers sources, statistiques par voie, graphique,
     journal des traitements.

### Superposer plusieurs fichiers

Réglage **Base de temps** :

| Mode | Quand l'utiliser |
|---|---|
| Heure réelle | même essai, appareils à l'heure (par défaut) |
| Période commune | même essai : tous les fichiers commencent et finissent ensemble |
| Débuts à 0 | horloges des appareils pas à l'heure |
| Durée étirée (0-100 %) | comparer des essais de durées différentes (le temps est déformé) |

**Grille d'export** : celle du fichier de référence, ou une grille commune (100 ms, 1 s,
10 s, 1 min) pour avoir une valeur de chaque appareil sur chaque ligne du CSV.

![Multi-axes](docs/captures/3-multi-axes.png)
*Toutes les voies : V / A à gauche, °C et %HR à droite.*

---

**Langue** : français ou anglais, au choix dans la liste « FR / EN » en haut à droite (mémorisé).

### Fusionner plusieurs fichiers (CSV ou Graphtec .GBD)

**Fusionner ▾** (en haut) → **Des fichiers…** ou **Tout un dossier…** (tous les CSV, TXT, DAT,
TSV et .GBD du dossier ; un ancien « …_fusion » est laissé de côté) : un essai enregistré en
plusieurs fichiers devient **un seul CSV trié par date-heure**, quel que soit l'ordre ou le nom
des fichiers, puis il est ouvert comme un seul essai.

- Fichiers **compatibles** seulement : mêmes titres de colonnes, même séparateur, même décimale,
  même format de date (« 2026/9/21 » et « 2026/10/1 » sont bien le même format). Sinon la fusion
  est **bloquée** et le message nomme le fichier en cause.
- Lignes de mesure **recopiées telles quelles** ; en haut, l'en-tête du fichier le plus ancien et
  une seule ligne de titres ; encodage et fins de ligne d'origine.
- Ligne **identique** dans deux fichiers : gardée une fois. **Même date-heure, valeurs
  différentes** : les deux gardées, avec un avertissement.
- Ligne **corrompue** isolée (date-heure illisible, ex. « USBCS°Œ » écrit par l'appareil) :
  retirée et signalée (fichier, numéro de ligne, contenu). Trop de lignes illisibles : fusion bloquée.
- **Fichiers .GBD Graphtec** : décodés comme à l'import (mise à l'échelle de l'appareil comprise),
  la date-heure vient de l'heure de début enregistrée dans le fichier. Résultat : un CSV (« ; »,
  point décimal) qui se relit comme un export Graphtec. Utile quand l'export CSV ne donne que le
  temps écoulé. **.GBD et CSV mélangés** : les CSV sont lus comme à l'ouverture et réécrits au même
  format (mêmes voies et unités exigées, valeurs inchangées) ; un .GBD et son propre export CSV
  donnent des lignes identiques, gardées une seule fois.
- **Câblage changé** (Graphtec) : une voie qui a changé de numéro entre deux essais est retrouvée
  par son unité quand il n'y a qu'une possibilité (ex. ancienne CH3 [A] -> CH1 [A], CH2 et CH6
  inchangées). Les voies prennent les noms du fichier le plus récent et chaque correspondance est
  signalée. Plusieurs voies de même unité changées : fusion refusée (impossible à deviner).
- **Trous** entre fichiers : l'appli demande s'il faut les **conserver** (date-heure réelle) ou les
  **supprimer** (fichiers Graphtec mis bout à bout : date-heure des fichiers suivants avancée,
  mesures inchangées, noté dans le journal). **Changement d'heure** : signalé, pas corrigé.
- Exemple : `exemples/fusion/` (3 fichiers nanodac, un recouvrement de 5 min, un trou de 30 min).

## Formats reconnus

Prévu pour les enregistreurs **Graphtec GL980 / GL860** (export CSV avec bloc
« AMP settings », colonnes Date / Time / us, valeurs hors échelle `+++++++`) et
**Eurotherm nanodac** (date en texte ou en nombre Excel, unité dans le descriptif de voie).
Des maquettes calquées sur de vrais exports sont fournies dans `exemples/` :
- `exemples/enceinte/` : essai climatique de 24 h (2 sondes °C, 2 sondes %HR) au format nanodac
  (`.txt` et `.xlsx`), export d'enceinte sous Excel avec « Date » et « Heure » séparées, et essai
  en pression (`nanodac_T_P.txt` : °C et mbar) ;
- `exemples/autres_formats/GL860_test.GBD` et `GL860_test_export.CSV` : les mêmes mesures en
  fichier natif Graphtec et en CSV (elles doivent donner les mêmes courbes). Ce `.GBD` est écrit
  d'après la spécification Graphtec : seul un `.GBD` enregistré par l'appareil valide vraiment
  la lecture (comparer avec son export CSV).

Les gros fichiers (plusieurs millions de lignes) sont lus en quelques secondes, avec un
indicateur de chargement.

Les fichiers bruts de l'appareil s'ouvrent directement, sans passer par Excel : séparateur
`,` `;`, tabulation, `|` ou espaces et décimale `.` ou `,` dans toutes les combinaisons (y compris
`,` + `,`), avec ou sans guillemets, utf-8 / cp1252 / utf-16, fichiers réenregistrés par Excel.
Grandeurs reconnues : tension, courant, température, humidité et **pression** (Pa, hPa, kPa,
MPa, mbar, bar, psi, mmHg, Torr). Temps en date/heure, `H:MM:SS`, ms, s ou min. Tout est détecté automatiquement ; un temps en
nombres sans unité écrite est lu en secondes, sauf si une autre unité est choisie dans la fenêtre
**Import**.

Un fichier ne s'ouvre pas ? L'application propose d'en **enregistrer un extrait** (début et fin,
quelques Ko) : joignez-le à une issue.

## Signaler un bug, demander une fonctionnalité

Ouvrir une [issue](https://github.com/pabios/analyser-data/issues) : une user story avec ses
critères d'acceptation, ou une capture du message d'erreur. Vérifier la version affichée dans le
titre de la fenêtre.

---

## Développement

Tout se passe dans Docker : rien à installer sur la machine.

```bash
./dev.sh build   # une fois
./dev.sh test    # tests (pandas récent, texte python puis pyarrow)
./dev.sh test-ancien  # mêmes tests sous pandas 1.4 / matplotlib 3.6 (Anaconda ancien)
./dev.sh gui     # appli dans le navigateur : http://localhost:6080/vnc.html
./dev.sh smoke   # parcours complet de l'interface + captures dans .dev-out/
```

Le code est organisé par fonctionnalité dans `analyser_data/` : `loader` (import),
`cleaning` (nettoyage), `plotting` (graphique), `editing` (clic), `export`, `report` (PDF),
`axes_dialog` (axes et courbes), `app` (interface). Textes anglais : `i18n_en.py`.

## Licence

MIT
