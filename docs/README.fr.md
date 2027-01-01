<div align="center">

<img src="../assets/icon.png" alt="HandwritePy" width="72" />

# HandwritePy

Application de bureau qui transforme du texte saisi et des expressions LaTeX en pages manuscrites réalistes à partir de votre propre écriture capturée sur des feuilles-guides A4 imprimables.

[![Version](https://img.shields.io/badge/version-v1.5.3-2563EB?style=flat-square)](https://mkdv.itch.io/handwritepy)
[![Licence](https://img.shields.io/badge/licence-Source--Available-6F42C1?style=flat-square)](../LICENSE)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![UI](https://img.shields.io/badge/UI-pywebview-0F766E?style=flat-square)
![Stack](https://img.shields.io/badge/Stack-OpenCV%20%C2%B7%20Pillow%20%C2%B7%20ReportLab%20%C2%B7%20pypdf%20%C2%B7%20pypdfium2-4B5563?style=flat-square)

[🇧🇷 Português](../README.md) · [🇺🇸 English](README.en.md) · [🇪🇸 Español](README.es.md) · 🇫🇷 **Français** · [🇷🇺 Русский](README.ru.md)

[Présentation](#présentation) · [Fonctionnalités et Modules](#fonctionnalités-et-modules) · [Installation et Démarrage Rapide](#installation-et-démarrage-rapide) · [Feuilles-Guides](#flux-rapide-et-remplissage-des-feuilles-guides) · [Exécutable et Confidentialité](#exécutable-windows-et-confidentialité) · [Référence Technique](#référence-technique) · [Crédits et Licence](#crédits-et-licence)

</div>

## Présentation

**HandwritePy** convertit du texte UTF-8 et des formules mathématiques LaTeX en pages A4 d'aspect manuscrit naturel, rendues à partir de plusieurs variations de votre propre écriture extraites de feuilles-guides imprimées et numérisées.

Points clés :

- **Cinq langues complètes :** feuilles-guides et interface en portugais (PT-BR), anglais (EN), espagnol (ES), russe (RU) et français (FR) ; le profil `Demo` couvre **100 %** des caractères FR.
- **Synthèse d'écriture réelle :** extrayez plusieurs variations par caractère depuis des feuilles-guides A4 numérisées afin d'éviter les répétitions mécaniques. Vous pouvez aussi capturer les glyphes directement avec le **Digital Pad** natif, à la souris, au toucher ou au stylet.
- **Détection automatique de feuille-guide (OMR) :** les nouvelles feuilles-guides comportent un marqueur OMR en haut qui identifie automatiquement le type/la langue et l'ordre des pages (même numérisées dans le désordre), évitant la sélection manuelle de `layout*.json` (la sélection manuelle reste disponible en secours pour les anciennes feuilles ou les scans de faible qualité). La compatibilité rétroactive conserve le code `6` pour les anciennes feuilles `all_v1` (v1.0.x, sans FR) ; les feuilles `all` de v1.1.0 avec FR utilisent le code `8`.
- **Support LaTeX Niveau 3 :** rendez des matrices, systèmes, environnements `align`/`align*` et `\boxed`, ainsi que fractions (`\frac`), racines (`\sqrt`), intégrales, sommes, produits, vecteurs et symboles mathématiques/grecs.
- **Mise en forme inline et figures intégrées :** utilisez le surlignage `[hl]...[/hl]`, le soulignement `[u]...[/u]`, le barré `[s]...[/s]` et des figures dédiées comme `[img:nom|largura=70%|legenda=...]`.
- **Mode de remplissage PDF (PDF Regions), Artbooks et Studio BD :** chargez un ou plusieurs PDF/images dans un document unifié (jusqu'à `200` pages), gérez les pages depuis la barre de miniatures glissable (réorganiser, ajouter et supprimer), tracez des zones avec alignement horizontal/vertical et utilisez les outils BD : bulles `Rectangle`, `Arrondi` et `Ovale/Ellipse` (avec retour à la ligne elliptique), marge interne (`0–25%`), rotation libre (`-180°` à `+180°`), contour/halo (`0–12 px` + couleur hex), ajustement automatique de l'échelle, `4` préréglages intégrés (*Bulle de dialogue*, *Chuchotement (Petit)*, *SFX / Texte sur dessin*, *Légende / Narration*) et jusqu'à `32` préréglages personnalisés enregistrés dans `.hwpy`.
- **Formats de page, réglages par page et imposition en livret :** choisissez des formats physiques (`Original`, `A4`, `A5`, `B5` Manga/Artbook `176 × 250 mm`, `Comic US` `170 × 260 mm`, `Carré 21` `210 × 210 mm`, `A3`, `Lettre`, `Légal` et `Personnalisé` de `50` à `600 mm`), orientation `Portrait`/`Paysage` et ajustement `Contenir`/`Couvrir`/`Étirer` ; appliquez des réglages non destructifs par page (rotation `0°`/`90°`/`180°`/`270°`, ajustement spécifique, rognage des bords `0–45%` et nettoyage de scan avec points blanc/noir, niveaux de gris et suppression de bruit) ; et exportez en **livret 2-up** vectoriel en lecture occidentale (`LTR`) ou manga (`RTL`) avec feuille configurable (`Auto`, `A4 Paysage`, `A3 Paysage`, `Lettre Paysage`), placement des pages blanches et discrets repères de pli.
- **Export sans perte et formats multiples :** choisissez entre `Original / Sans perte` (préserve les PDF vectoriels via pypdf et pypdfium2 avec rastérisation en 1 passe), `Impression / Manga (600 DPI)`, `Standard (300 DPI)` et `Web / Discord (200 DPI)` ; contrôlez la portée de l'effet scanné (`Encre uniquement` pour préserver le dessin original ou `Page entière`) ; et exportez en **PDF**, séquence numérotée de **PNG** ou **CBZ** (Comic Book ZIP).
- **Micro-variation procédurale :** `--micro-variacao` règle de petites variations des glyphes pour réduire leur aspect répétitif.
- **Réglures en mm et feuille personnalisée :** choisissez une réglure intégrée (`6 mm`, `7 mm`, `8 mm`, `10 mm` ou sans réglure) ou importez votre propre PDF/image avec détection automatique des lignes et des marges utiles.
- **Rythme humain et mode feuille scannée :** ajoutez des variations organiques de ligne de base et d'espacement, changez la couleur d'encre (`Noire`, `Bleue`, `Rouge` ou hexadécimal personnalisé), nettoyez le formatage du texte généré par IA (`Limpar texto de IA` / *Clean AI text*) et appliquez une finition réaliste de scan (papier blanc cassé, texture et légère micro-rotation).
- **Inspecteur visuel de glyphes :** vérifiez la couverture de caractères (`PT-BR`, `EN`, `ES`, `RU`, `FR` et `Mathématiques`) dans **Ma Calligraphie**, ajustez le décalage de ligne de base, supprimez les variations indésirables et gérez plusieurs profils.
- **Ergonomie desktop :**
  - **Glisser-déposer (drag-and-drop) :** déposez des projets `.hwpy` sur n'importe quel onglet, des PDF/images/`layout*.json` sur **Feuille-Guide & Scan** (*Guide Sheet & Scan*), et une feuille de fond personnalisée (PDF/image) sur **Écrire** (*Write*).
  - **Séparateur redimensionnable :** ajustez la largeur entre l'éditeur et l'aperçu de `28%` à `72%` (double-clic pour réinitialiser à `50%` ; préférence sauvegardée automatiquement).
  - **Vérificateur de mises à jour :** les builds de la boutique recherchent les nouvelles versions et redirigent vers la page officielle itch.io ; les mises à jour peuvent aussi être effectuées avec l'application itch.
  - **Raccourci Windows et persistance sécurisée :** bouton dans **Paramètres** (*Settings*) pour créer `HandwritePy.lnk` sur le Bureau, et persistance sécurisée dans `%LOCALAPPDATA%\HandwritePy` en mode exécutable.
- **Projets et localisation :** enregistrez et rouvrez des projets `.hwpy`, choisissez la langue de l'interface parmi `PT-BR`, `EN`, `ES`, `RU` et `FR`, ainsi que le thème (`Système`, `Clair` ou `Sombre`).

> [!IMPORTANT]
> **HandwritePy** assemble des glyphes individuels : les résultats les plus réalistes sont obtenus avec une **écriture scripte (en lettres détachées) ou semi-cursive**, plutôt qu'une cursive entièrement liée. Lors du remplissage et de la numérisation, gardez intacts les **4 marqueurs fiduciaires aux coins** et le **marqueur OMR en haut** afin d'assurer l'alignement et la détection automatique.

## Fonctionnalités et Modules

### Modules et scripts principaux

| Fichier / Module | Rôle dans le projet | Interface / Point d'entrée |
| --- | --- | --- |
| [main.py](../main.py) | Application de bureau principale (`v1.5.3`) via `pywebview` avec 4 onglets : **Écrire**, **Ma Calligraphie**, **Feuille-Guide & Scan** et **Paramètres** | GUI desktop (`python main.py`) |
| [src/handwrite/bridge.py](../src/handwrite/bridge.py) | Passerelle `HandwriteBridge` (`js_api` de `pywebview`) : aperçus, export PDF/livret/PNG/CBZ continu ou par régions, réglages par page, capture numérique des glyphes, drag-and-drop, séparateur, raccourci Windows et vérificateur de mises à jour | API interne |
| [src/handwrite/updater.py](../src/handwrite/updater.py) | Les builds de la boutique recherchent les nouvelles versions et redirigent vers la page officielle itch.io ou l'application itch | API interne |
| [src/handwrite/sheets.py](../src/handwrite/sheets.py) · [gerar_folha.py](../gerar_folha.py) | Génération des feuilles-guides A4 en PDF avec marqueurs fiduciaires, barre OMR en haut et `layout*.json` de secours | CLI et API |
| [src/handwrite/extractor.py](../src/handwrite/extractor.py) · [extrair_glifos.py](../extrair_glifos.py) | Normalisation d'éclairage, détection des fiduciaires et de l'OMR, redressement projectif et extraction de glyphes RGBA + `metadados.json` | CLI et API |
| [src/handwrite/renderer.py](../src/handwrite/renderer.py) · [renderizar_texto.py](../renderizar_texto.py) | Composition manuscrite, micro-variation procédurale, surlignage/soulignement/barré inline, figures intégrées, formats physiques de page et export PDF/PNG sans perte via pypdf et pypdfium2 | CLI et API |
| [src/handwrite/artbook.py](../src/handwrite/artbook.py) | Imposition en livret 2-up (`LTR`/`RTL`) et réglages non destructifs par page (rotation, rognage et nettoyage de scan) | API interne |
| [src/handwrite/comics.py](../src/handwrite/comics.py) | Outils de studio BD : bulles elliptiques/arrondies, contour/halo, rotation libre, préréglages de zone et export PNG/CBZ | API interne |
| [src/handwrite/markup.py](../src/handwrite/markup.py) | Parseur du formatage inline (`[hl]`, `[u]`, `[s]`) et des blocs de figures `[img:...]` | API interne |
| [src/handwrite/latex.py](../src/handwrite/latex.py) | Parseur et tokeniseur LaTeX Niveau 3 : matrices, systèmes, `align`/`align*` et `\boxed` | API interne |
| [src/handwrite/paper.py](../src/handwrite/paper.py) | Réglures A4, formats physiques de page, conversion DPI/mm, assemblage/édition multipage de PDF/images, profils de qualité et détection de feuille personnalisée | API interne |
| [src/handwrite/scanner.py](../src/handwrite/scanner.py) | Finition visuelle de feuille scannée (page entière ou encre uniquement, avec absorption, texture et micro-rotation) | API interne |
| [src/handwrite/profiles.py](../src/handwrite/profiles.py) | Gestion des profils (création, clonage, suppression de variations, ligne de base, écriture atomique et répertoire accessible en écriture) | API interne |
| [src/handwrite/projects.py](../src/handwrite/projects.py) | Lecture/écriture de projets `.hwpy` (schéma `1.0`) et nettoyage de texte (`limpar_texto_ia`) | API interne |
| [scripts/gerar_demo_profile.py](../scripts/gerar_demo_profile.py) | Générateur du profil synthétique en lecture seule `Demo` dans `assets/demo_profile/` | Script utilitaire |
| [ui/js/digital_pad.js](../ui/js/digital_pad.js) | Capture native de glyphes avec le Digital Pad | Module UI / frontend |
| [ui/js/pdf_regions.js](../ui/js/pdf_regions.js) | Édition et remplissage de régions PDF, barre de miniatures, réglages par page, livret et outils BD | Module UI / frontend |

### Formats, réglures et options pris en charge

| Catégorie | Valeurs prises en charge | Remarques |
| --- | --- | --- |
| **Jeux de feuilles-guides** | `pt` / `texto` (PT-BR), `en`, `es`, `ru`, `fr`, `matematica` / `math`, `all` | Défaut CLI : `texto` (PT-BR) ; variations par défaut : `3` par caractère |
| **Réglures intégrées** | `6 mm`, `7 mm` (défaut), `8 mm`, `10 mm`, vierge | Plus le mode feuille personnalisée (PDF/Img) avec détection automatique |
| **Fichiers de scan / fond** | `.pdf`, `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tif`, `.tiff` | Jusqu'à `50 MiB` par fichier et `64` fichiers par dépôt en drag-and-drop |
| **Projets et layouts** | `.hwpy` (projets), `layout*.json` (secours manuel de feuille-guide) | `.hwpy` peut être déposé sur n'importe quel onglet |
| **Couleurs d'encre rapides** | `Noire` (`#141414`), `Bleue`, `Rouge` | Accepte aussi le format hexadécimal `#RGB` ou `#RRGGBB` (`--cor` en CLI) |
| **Langues de l'interface** | `PT-BR`, `EN`, `ES`, `RU`, `FR` | Thèmes : `Système`, `Clair` et `Sombre` |
| **Formats physiques de page** | `original`, `a4` (`210 × 297 mm`), `a5` (`148 × 210 mm`), `b5` (`176 × 250 mm`), `comic_us` (`170 × 260 mm`), `square_21` (`210 × 210 mm`), `a3` (`297 × 420 mm`), `letter` (`215,9 × 279,4 mm`), `legal` (`215,9 × 355,6 mm`), `custom` (`50–600 mm`) | Orientation `portrait`/`landscape` et ajustement `contain`/`cover`/`stretch` |
| **Qualité et formats d'export** | `PDF` (standard ou livret 2-up `LTR`/`RTL`), `PNG` (séquence numérotée), `CBZ` (Comic Book ZIP) | Profils `lossless` (défaut), `print_600` (`600 DPI`), `standard_300` (`300 DPI`) et `web` (`200 DPI`) ; effet scanné `ink_only` ou `full_page` |

## Installation et Démarrage Rapide

### Prérequis

- **Python 3.10+**
- Sous Windows, **Microsoft Edge WebView2 Runtime** (requis par `pywebview` ; généralement préinstallé sur Windows 10/11).
- Les dépendances d'exécution figurent dans [requirements.txt](../requirements.txt) : `opencv-python-headless`, `pillow`, `reportlab`, `pypdf`, `pypdfium2`, `numpy` et `pywebview` ; les outils de développement et de test sont dans [requirements-dev.txt](../requirements-dev.txt).

### Windows (CMD)

```cmd
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe main.py
```

### Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

> [!TIP]
> Pour tester immédiatement sans rien numériser, conservez le profil intégré en lecture seule **Demo** ([assets/demo_profile/metadados.json](../assets/demo_profile/metadados.json) — **267 caractères**, **534 variations**, couverture **100 %** en PT-BR (104/104), EN (78/78), ES (96/96), RU (92/92), FR (114/114) et Mathématiques (69/69)). Saisissez du texte ou des équations LaTeX dans **Écrire**, mettez à jour l'aperçu et exportez en PDF.

### Exemples rapides en CLI

Les wrappers à la racine exposent le pipeline directement dans le terminal (remplacez `.venv\Scripts\python.exe` par `python` sous Linux/macOS) :

```cmd
REM 1. Générer une feuille-guide A4 (PT-BR) avec 3 variations par caractère + layout JSON de secours
.venv\Scripts\python.exe gerar_folha.py --tipo pt --variacoes 3 --pdf saida/folha_guia_pt.pdf --layout saida/layout_pt.json

REM Générer une feuille-guide complète en français
.venv\Scripts\python.exe gerar_folha.py --tipo fr --variacoes 3 --pdf saida/folha_guia_fr.pdf --layout saida/layout_fr.json

REM 2. Extraire les glyphes RGBA depuis des pages numérisées vers un dossier de sortie
.venv\Scripts\python.exe extrair_glifos.py --imagens fotos/pagina1.png fotos/pagina2.png --layout saida/layout_pt.json --saida glifos

REM 3. Rendre un fichier .txt UTF-8 avec réglure 7 mm, LaTeX, rythme humain et rendu scanné
.venv\Scripts\python.exe renderizar_texto.py --texto entrada.txt --glifos assets/demo_profile --pasta-imagens figuras --pauta --pauta-mm 7 --cor "#141414" --latex --ritmo-humano --micro-variacao 0.5 --escaneado --saida saida/documento.pdf
```

## Flux Rapide et Remplissage des Feuilles-Guides

### Les 4 étapes

1. **Générer la feuille-guide :** ouvrez **Feuille-Guide & Scan**, choisissez le type de feuille (*Portugais (PT-BR)*, *Anglais (EN)*, *Espagnol (ES)*, *Russe (RU)*, *Français (FR)* ou *Mathématiques & Physique*), définissez le nombre de variations par caractère et générez le PDF A4 (avec le marqueur OMR en haut ; un fichier `layout*.json` de secours est aussi enregistré).
2. **Remplir et numériser :** imprimez la feuille-guide, écrivez dans chaque case avec un stylo foncé et numérisez ou photographiez les pages.
3. **Importer et extraire :** sélectionnez ou déposez le PDF ou les images numérisées (même dans le désordre) — le **marqueur OMR** en haut identifie automatiquement le type/la langue et l'ordre des pages sans sélectionner `layout*.json` manuellement. Choisissez le profil cible et lancez l'extraction (la sélection manuelle de `layout*.json` reste possible en secours pour les anciennes feuilles ou les scans de faible qualité).
4. **Écrire et exporter en PDF :** passez sur **Écrire**, sélectionnez votre profil et votre réglure (ou déposez une feuille de fond personnalisée), ajustez le séparateur si nécessaire, vérifiez l'aperçu et exportez le PDF.

### Règles pratiques de remplissage et de numérisation

- **Stylo et papier :** utilisez un stylo à bille ou feutre fin foncé (**noir** ou **bleu foncé**) sur papier blanc lisse pour un contraste élevé. Évitez crayons, stylos clairs ou papiers texturés/colorés.
- **Limites des cases et ligne de base pointillée :** écrivez chaque caractère **à l'intérieur de sa case sans toucher les bords internes**, aligné sur la **ligne de base pointillée** (les jambages descendants comme `g`, `j`, `p`, `q`, `y` et `,` dépassent légèrement sous cette ligne).
- **Préservez les marqueurs fiduciaires et OMR :** ne rayez, ne pliez, ne découpez et ne masquez jamais les **4 marqueurs carrés noirs aux coins (fiduciaires)** ni le **marqueur OMR supérieur** — l'alignement automatique et l'identification des pages en dépendent.
- **Numérisation et secours manuel :** numérisez en **300 DPI** (ou prenez une photo bien éclairée, droite, à la verticale et sans ombres). Avec les nouvelles feuilles-guides OMR, les pages peuvent être numérisées dans n'importe quel ordre (évitez simplement de mélanger différents types de feuilles dans un même lot). Pour les anciennes feuilles (sans OMR) ou les scans de faible qualité, sélectionnez manuellement le `layout*.json` correspondant.

### Caractères souvent confondus

| Catégorie | Caractères à surveiller | Comment les distinguer |
| --- | --- | --- |
| **Lettres et chiffres proches** | `0` vs `O` vs `o`<br>`1` vs `I` vs `l` | Tracez `0` plus étroit (ou barré) que `O` majuscule et `o` minuscule plus petit sur la ligne de base. Donnez une base/barre nette à `1`, des barres horizontales à `I` et faites `l` plus grand que les minuscules courantes. |
| **Majuscules/minuscules de même forme** | `S`/`s`, `C`/`c`, `V`/`v`, `W`/`w`, `X`/`x`, `Z`/`z`, `P`/`p`, `K`/`k` | Distinguez-les surtout par leur **hauteur par rapport à la ligne de base pointillée** (majuscules hautes, minuscules à hauteur d'x ; pour `p`, prolongez la hampe sous la ligne). |
| **Ordinaux et degré** | `ª` (`1ª`), `º` (`1º`) vs `°` (`90°`) | `ª` et `º` sont placés en haut comme de petites lettres en exposant (éventuellement soulignées), tandis que `°` (degré) est un petit cercle ouvert en haut. |
| **Ponctuation et tirets** | `-` vs `–`<br>`,` vs `'`<br>`:` vs `;`<br>`¿` et `¡` | Tracez `-` (trait d'union) nettement plus court que `–` (tiret demi-cadratin). Placez `,` **sur/sous la ligne de base** et `'` **en haut**. Distinguez le point inférieur de `:` de la queue courbe de `;`. En espagnol, `¿` et `¡` sont des signes inversés d'ouverture. |
| **Symboles spéciaux et mathématiques** | `*`, `#`, `&`, `@`<br>`×` vs `x`, `−` vs `-`<br>`α`, `β`, `γ`, `π`, `θ`, `Δ`, `Σ` | Gardez `*`, `#`, `&` et `@` nets et centrés. En mode **Mathématiques & Physique**, tracez `×` centré et symétrique (distinct de `x`) et `−` un peu plus large et centré verticalement par rapport au trait d'union `-`. Distinguez les lettres grecques (`α`, `β`, `γ`, `π`, `θ`, `Δ`, `Σ`) de leurs sosies latins (`a`, `B`, `y`, `n`, `0`, `A`, `E`). |

> [!NOTE]
> **Russe (RU) vs alphabet latin :** HandwritePy identifie chaque glyphe par son point de code Unicode distinct (`U+XXXX`). Les lettres visuellement proches entre l'alphabet latin et cyrillique — comme `A`/`А`, `B`/`В`, `C`/`С`, `E`/`Е`, `H`/`Н`, `K`/`К`, `M`/`М`, `O`/`О`, `P`/`Р`, `T`/`Т`, `X`/`Х`, `a`/`а`, `e`/`е`, `o`/`о`, `p`/`р`, `c`/`с`, `y`/`у` et `x`/`х` — ne sont **pas** partagées et occupent chacune une case dédiée sur la feuille-guide russe. Remplissez chaque case de la feuille russe même si elle ressemble à une lettre latine.

## Exécutable Windows et Confidentialité

Le binaire officiel prêt à l'emploi pour Windows est disponible exclusivement sur [itch.io](https://mkdv.itch.io/handwritepy). En mode exécutable autonome :

- Les profils et paramètres sont sauvegardés de manière sûre dans `%LOCALAPPDATA%\HandwritePy` (ou dans le dossier de l'exécutable en mode portable si `portable.flag`, `.portable`, `perfis/`, `preferencias.json` ou `glifos/metadados.json` est présent).
- Vous pouvez créer le raccourci `HandwritePy.lnk` sur le Bureau directement depuis **Paramètres**.
- Les builds de la boutique vérifient les nouvelles versions et redirigent vers la page officielle itch.io ; les mises à jour peuvent aussi être effectuées avec l'application itch.

Vous pouvez également cloner le code source et l'exécuter ou le compiler localement pour un usage personnel et non commercial, conformément à la [licence Source-Available](../LICENSE). Le binaire prêt à l'emploi peut déclencher Windows SmartScreen au premier lancement ; consultez l'avertissement ci-dessous.

> [!WARNING]
> **Avertissement Windows SmartScreen :** l'exécutable portable `HandwritePy.exe` n'est pas signé par un certificat payant de signature de code. Au premier lancement, Windows SmartScreen peut afficher *« Windows a protégé votre ordinateur »*. Cliquez sur **Informations complémentaires → Exécuter quand même** pour ouvrir l'application.

### Compiler l'exécutable localement

Avec `pyinstaller` et `pywebview` installés dans votre `.venv`, lancez [build_exe.bat](../build_exe.bat) :

```bat
build_exe.bat
```

Le script s'appuie sur le fichier local `HandwritePy.spec` pour produire `dist\HandwritePy.exe` incluant `ui/`, `assets/demo_profile/` et `assets/icon.ico` (`assets/icon.png` est omis pour réduire la taille de l'exécutable), génère le manifeste `dist\SHA256SUMS.txt` et crée également le raccourci `HandwritePy.lnk` sur le Bureau.

### Confidentialité

Ne publiez jamais vos dossiers de glyphes personnels, scans, PDF générés ou fichiers de projet dans un dépôt public. [.gitignore](../.gitignore) exclut déjà `glifos/`, `perfis/`, `dropped_papers/`, `fotos/`, `scans/`, `saida/`, `entrada.txt`, `*.pdf`, `*.hwpy` et les images isolées à la racine, tout en conservant `assets/demo_profile/` suivi.

## Référence Technique

<details>
<summary>Architecture et Structure du Dépôt</summary>

```text
handwrite-py/
├── README.md                        # Documentation principale (PT-BR)
├── docs/
│   ├── README.en.md                 # Traduction en anglais
│   ├── README.es.md                 # Traduction en espagnol
│   ├── README.fr.md                 # Traduction en français
│   └── README.ru.md                 # Traduction en russe
├── main.py                          # Point d'entrée principal (pywebview)
├── gerar_folha.py                   # Wrapper CLI -> handwrite.sheets
├── extrair_glifos.py                # Wrapper CLI -> handwrite.extractor
├── renderizar_texto.py              # Wrapper CLI -> handwrite.renderer / latex / paper / scanner
├── build_exe.bat                    # Script de packaging PyInstaller (Windows)
├── LICENSE                          # EULA Source-Available
├── LICENSE-MIT-1.5.0.txt            # Licence MIT historique jusqu'à v1.5.0
├── pyproject.toml                   # Configuration de ruff et pytest
├── requirements.txt                 # Dépendances Python
├── requirements-dev.txt             # Dépendances de développement et de test
├── HandwritePy.spec                 # Configuration de packaging PyInstaller
├── .gitignore                       # Règles de confidentialité et d'exclusion
├── assets/
│   ├── icon.ico                     # Icône Windows
│   ├── icon.png                     # Icône multiplateforme
│   └── demo_profile/                # Profil Demo (267 caractères / 534 variations ; PT-BR 104/104, EN 78/78, ES 96/96, RU 92/92, FR 114/114, Mathématiques 69/69)
├── scripts/
│   ├── gerar_demo_profile.py        # Générateur du profil synthétique Demo
│   └── bump_version.py              # Vérification et mise à jour des ancres de version
├── src/handwrite/
│   ├── __init__.py                  # Version (1.5.3) et exports publics
│   ├── artbook.py                   # Livret 2-up (LTR/RTL) et réglages non destructifs par page
│   ├── bridge.py                    # HandwriteBridge (js_api, DnD, split, updater)
│   ├── bridge_drops.py              # Drag-and-drop de la passerelle
│   ├── bridge_figures.py            # Résolution des figures de la passerelle
│   ├── bridge_pdf_regions.py        # Export PDF et remplissage par régions
│   ├── bridge_updates.py            # Intégration du vérificateur de mises à jour
│   ├── bridge_utils.py              # Utilitaires partagés de la passerelle
│   ├── comics.py                    # Studio BD (bulles, halo, rotation, préréglages, PNG/CBZ)
│   ├── updater.py                   # Vérification SHA-256 et remplacement atomique sous Windows
│   ├── sheets.py                    # Feuilles-guides A4, fiduciaires et encodage OMR
│   ├── extractor.py                 # Redressement projectif, OMR et extraction RGBA
│   ├── renderer.py                  # Rendu A4 (PNG/PDF), rythme et alignement
│   ├── renderer_compose.py          # Composition et pagination du rendu
│   ├── renderer_items.py            # Préparation et sélection des éléments à rendre
│   ├── renderer_layout.py           # Mise en page et positionnement du rendu
│   ├── renderer_patches.py          # Correctifs de compatibilité du rendu
│   ├── renderer_pdf_regions.py      # Rendu dans les régions PDF
│   ├── markup.py                    # Surlignage, soulignement, barré et figures
│   ├── latex.py                     # Parseur/tokeniseur LaTeX Niveau 3
│   ├── latex_commands.py            # Commandes et handlers LaTeX
│   ├── logging_setup.py             # Configuration de journalisation rotative UTF-8
│   ├── paper.py                     # Réglures A4 et détection de feuille personnalisée
│   ├── scanner.py                   # Finition de page scannée (multiply/texture)
│   ├── profiles.py                  # Profils, écriture atomique et répertoire gravable
│   └── projects.py                  # Projets .hwpy (schéma 1.0) et limpar_texto_ia
├── ui/
│   ├── index.html                   # Interface à 4 onglets (Write, My Handwriting, Guide Sheet & Scan, Settings)
│   ├── js/                          # app.js, digital_pad.js, dnd.js, editor.js, i18n.js, inspector.js, modals.js, pdf_regions.js, preview.js, project_io.js, settings.js, sheets.js
│   │   └── locales/                 # pt-BR.js, en.js, es.js, ru.js, fr.js
│   └── styles/                      # tokens.css et app.css
└── tests/
    ├── _i18n_helper.py              # Helper d'extraction des dictionnaires i18n
    ├── test_pipeline.py             # Test synthétique de bout en bout
    ├── test_backend.py              # Profils, projets, Demo et HandwriteBridge
    ├── test_omr_autodetect.py       # Détection OMR, réordonnancement et secours manuel
    ├── test_digital_pad.py          # Capture directe de glyphes avec le Digital Pad
    ├── test_french_support.py       # Support FR, couverture Demo et compatibilité OMR
    ├── test_latex_level3.py         # Matrices, systèmes, align/align* et \boxed
    ├── test_highlights_and_figures.py # Balisage inline et blocs de figures
    ├── test_pdf_regions.py          # Mode de remplissage PDF par régions
    ├── test_procedural_variation.py # Micro-variation procédurale et option CLI
    ├── test_ui_dnd_split.py         # Séparateur, drag-and-drop et parité i18n
    ├── test_updates.py              # Vérificateur de mises à jour et parité i18n
    ├── test_audit_lote1.py          # Régression et concurrence (audit lot 1)
    ├── test_audit_lote2.py          # Régression et intégration (audit lot 2)
    ├── test_bump_version.py         # Cohérence et mise à jour des ancres de version
    ├── test_latex_tokenizer.py      # Handlers du tokenizer LaTeX et dégradation sûre
    ├── test_logging_setup.py        # Journaux rotatifs UTF-8 et hooks d'exception
    ├── test_renderer_compose.py     # Pagination, box mode et ordre des calques
    ├── test_renderer_items.py       # Sélection des glyphes et préparation des tokens
    ├── test_safe_port.py            # Ports restreints WHATWG/Chromium et drop natif
    ├── test_updater.py              # Staging, vérification SHA-256 et passerelle
    ├── test_page_sizing_and_artbook.py # Formats physiques, DPI/mm et édition multipage
    ├── test_export_quality_lossless.py # Export lossless pypdf/pypdfium2 et encre scannée
    ├── test_artbook_lote_b.py       # Livret 2-up, réglages par page et miniatures
    └── test_comics_lote_c.py        # Bulles, halo, rotation, préréglages et PNG/CBZ
```

Flux desktop : le frontend statique dans `ui/` (`PT-BR`, `EN`, `ES`, `RU`, `FR`) communique via `pywebview` (`js_api`) avec `HandwriteBridge` dans [src/handwrite/bridge.py](../src/handwrite/bridge.py), qui orchestre les modules de [src/handwrite/](../src/handwrite/__init__.py) à l'aide d'un serveur HTTP local embarqué (`http_server=True`).

</details>

<details>
<summary>Détails Techniques, Paramètres CLI et Flux Interne</summary>

### Feuille-guide A4, fiduciaires et spécification OMR

- **Dimensions :** A4 (`210 × 297 mm`), résolution canonique `2480 × 3508 px` (`300 DPI`), grille `9 × 12` cases.
- **Fiduciaires :** 4 carrés noirs de `10 × 10 mm` aux coins (`[15, 15]`, `[195, 15]`, `[195, 282]`, `[15, 282]` mm).
- **Barre OMR supérieure (`14` cellules) :** `1` cellule de calibration noire + `4` bits de type de feuille (`1=pt-BR`, `2=en`, `3=es`, `4=ru`, `5=matematica`, `6=all_v1` hérité sans FR, `7=fr`, `8=all` v1.1.0 avec FR) + `4` bits d'index de page + `4` bits de somme de contrôle (`XOR 0xA`) + `1` cellule de calibration blanche.

### Pipeline interne d'extraction et de rendu

1. **Extraction ([src/handwrite/extractor.py](../src/handwrite/extractor.py)) :** normalisation d'éclairage par division par le fond local estimé → détection des 4 fiduciaires et centre projectif par intersection des diagonales → redressement homographique en `2480 × 3508 px` → lecture optionnelle de la barre OMR → extraction du canal alpha par case avec filtrage du bruit et calcul de `baseline_offset` → écriture atomique de `metadados.json` protégée par un verrou réentrant par profil.
2. **Rendu et export ([src/handwrite/renderer.py](../src/handwrite/renderer.py), [src/handwrite/latex.py](../src/handwrite/latex.py), [src/handwrite/paper.py](../src/handwrite/paper.py), [src/handwrite/scanner.py](../src/handwrite/scanner.py), [src/handwrite/artbook.py](../src/handwrite/artbook.py), [src/handwrite/comics.py](../src/handwrite/comics.py)) :** LaTeX Niveau 3 (matrices, systèmes, `align`/`align*`, `\boxed`), balisage inline (`[hl]`, `[u]`, `[s]`) et figures `[img:...]` → retour à la ligne avec rythme humain et micro-variation procédurale (ou retour elliptique pour les bulles dans `PDF Regions`) → composition sur réglure A4, format physique configuré ou feuille personnalisée avec réglages non destructifs par page → effet scanné optionnel (`ink_only` pour préserver le dessin ou `full_page`) → export PDF sans perte via pypdf et pypdfium2 (avec imposition en livret 2-up `LTR`/`RTL` optionnelle), PNG numérotés ou CBZ.

### Paramètres CLI réels

| Script | Flag | Description / Défaut |
| --- | --- | --- |
| `gerar_folha.py` | `--tipo` | `texto`, `pt` (défaut), `en`, `es`, `ru`, `fr`, `matematica`, `math`, `all` |
| `gerar_folha.py` | `--pdf` | Chemin du PDF de sortie (défaut : `saida/folha_guia.pdf` ou `saida/folha_guia_<tipo>.pdf`) |
| `gerar_folha.py` | `--layout` | Chemin du JSON de layout (défaut : `saida/layout.json` ou `saida/layout_<tipo>.json`) |
| `gerar_folha.py` | `--variacoes` | Nombre de variations par caractère (défaut : `3`) |
| `extrair_glifos.py` | `--imagens` | Obligatoire — liste ordonnée des images (JPG/PNG) des pages |
| `extrair_glifos.py` | `--layout` | Chemin de `layout.json` (défaut : `saida/layout.json`) |
| `extrair_glifos.py` | `--saida` | Dossier de sortie pour les glyphes et `metadados.json` (défaut : `glifos`) |
| `extrair_glifos.py` | `--acumular` | Ajoute de nouvelles variations en conservant les glyphes existants |
| `renderizar_texto.py` | `--texto` | Obligatoire — fichier `.txt` UTF-8 d'entrée |
| `renderizar_texto.py` | `--glifos` | Dossier du profil contenant `metadados.json` (défaut : `glifos`) |
| `renderizar_texto.py` | `--pasta-imagens` | Dossier autorisé pour résoudre les tags de figures autonomes `[img:...]` |
| `renderizar_texto.py` | `--pauta` / `--pauta-mm` | Active la réglure A4 et définit l'espacement en mm (ex. `6`, `7`, `8`, `10`) |
| `renderizar_texto.py` | `--fundo` | PDF ou image (PNG/JPG) de feuille réglée personnalisée |
| `renderizar_texto.py` | `--cor` | Couleur d'encre en hexadécimal (défaut : `#1A1A1A`) |
| `renderizar_texto.py` | `--escala` / `--espacamento` | Facteur d'échelle (défaut : `0.5`) et multiplicateur d'espacement (défaut : `1.0`) |
| `renderizar_texto.py` | `--saida` | Sortie PDF et/ou PNG (défaut : `saida/documento.pdf`) |
| `renderizar_texto.py` | `--seed` | Graine optionnelle pour la reproductibilité |
| `renderizar_texto.py` | `--latex` / `--sem-latex` | Active (défaut) ou désactive l'analyse LaTeX Niveau 3 |
| `renderizar_texto.py` | `--ritmo-humano` / `--sem-ritmo` | Active (défaut) ou désactive la variation organique de marge, ligne de base et pression |
| `renderizar_texto.py` | `--micro-variacao` | Intensité de la micro-variation procédurale des glyphes (`0.0`–`1.0` ; défaut `0.5`) |
| `renderizar_texto.py` | `--escaneado` | Applique la finition visuelle de feuille scannée |
| `renderizar_texto.py` | `--centralizar-equacoes` / `--sem-centralizar-equacoes` | Centre (défaut) ou aligne à gauche les équations en bloc |
| `renderizar_texto.py` | `--pular-primeira-linha` | Saute la première ligne utile sur toutes les pages rendues |
| `renderizar_texto.py` | `--pagina` | Format physique de page : `original` (défaut), `a4`, `a5`, `b5`, `comic_us`, `square_21`, `a3`, `letter`, `legal`, `custom` |
| `renderizar_texto.py` | `--largura-mm` / `--altura-mm` | Largeur et hauteur personnalisées en mm (`50`–`600 mm`, utilisées avec `--pagina custom`) |
| `renderizar_texto.py` | `--orientacao` | Orientation de la page : `portrait` (défaut) ou `landscape` |
| `renderizar_texto.py` | `--ajuste-fundo` | Mode d'ajustement de la feuille de fond : `contain` (défaut), `cover` ou `stretch` |
| `renderizar_texto.py` | `--qualidade` | Profil de qualité du PDF exporté : `lossless` (défaut), `print_600`, `standard_300` ou `web` |

### Limites d'interface et persistance

- **Drag-and-drop :** jusqu'à `50 MiB` par fichier et `64` fichiers par dépôt, avec nettoyage automatique des fichiers temporaires à la fermeture.
- **Séparateur de l'éditeur :** plage de `0.28` à `0.72` (défaut `0.50`).
- **Aperçu rapide :** limité à `10` pages en mode continu (largeur max. `1100 px` en mode continu et `1600 px` dans `PDF Regions`, qualité JPEG `92` — `src/handwrite/bridge.py`) ; l'export PDF inclut tout le document.
- **Documents PDF/images (PDF Regions) :** jusqu'à `200` pages par document, `50 MiB` par fichier, dimension raster max. `12000 px` et limite de `100 000 000` pixels (`src/handwrite/paper.py`).
- **Format personnalisé et studio BD :** dimensions physiques entre `50` et `600 mm`, jusqu'à `32` préréglages personnalisés de zone par projet, marge interne `0–25%`, rotation `-180°` à `+180°`, halo `0–12 px` et rognage des bords par page `0–45%` (`src/handwrite/paper.py`, `src/handwrite/artbook.py`, `src/handwrite/comics.py`).
- **Persistance de l'exécutable :** `%LOCALAPPDATA%\HandwritePy` par défaut ; active le mode portable si `portable.flag`, `.portable`, `perfis/`, `preferencias.json` ou `glifos/metadados.json` est présent à côté du `.exe`.
- **Projets `.hwpy` :** jusqu'à `250` régions, `15 MiB` pour le PDF intégré, `64 MiB` au total pour les figures et `128 MiB` pour le projet complet (`src/handwrite/projects.py`).
- **Journaux :** `src/handwrite/logging_setup.py` écrit `logs/app.log` en UTF-8, avec rotation à `1 MiB` (`1_048_576` octets) et conservation de `3` sauvegardes.

</details>

<details>
<summary>Développement et Tests</summary>

Exécutez l'ensemble de la suite automatisée avec `pytest` :

```cmd
.venv\Scripts\python.exe -m pytest tests -q
```

Lorsque votre `.venv` est activé :

```bash
pytest tests -q
```

La CI exécute `ruff check`, `python scripts/bump_version.py --check`, `pytest tests -q` et la vérification de syntaxe JavaScript avec `node --check` sur `ui/js/**/*.js`.

### Fichiers de test

| Fichier | Couverture principale |
| --- | --- |
| [tests/test_pipeline.py](../tests/test_pipeline.py) | Test synthétique de bout en bout : feuille → extraction → rendu |
| [tests/test_backend.py](../tests/test_backend.py) | Gestion des profils, projets `.hwpy`, profil `Demo` et `HandwriteBridge` |
| [tests/test_omr_autodetect.py](../tests/test_omr_autodetect.py) | Détection automatique OMR, réordonnancement et secours manuel |
| [tests/test_digital_pad.py](../tests/test_digital_pad.py) | Capture directe de glyphes avec le Digital Pad |
| [tests/test_french_support.py](../tests/test_french_support.py) | Support français, couverture Demo à 100 % et compatibilité OMR |
| [tests/test_latex_level3.py](../tests/test_latex_level3.py) | Matrices, systèmes, `align`/`align*` et `\boxed` |
| [tests/test_highlights_and_figures.py](../tests/test_highlights_and_figures.py) | Balisage inline et blocs de figures |
| [tests/test_pdf_regions.py](../tests/test_pdf_regions.py) | Mode de remplissage PDF par régions |
| [tests/test_procedural_variation.py](../tests/test_procedural_variation.py) | Micro-variation procédurale et option CLI |
| [tests/test_ui_dnd_split.py](../tests/test_ui_dnd_split.py) | Séparateur, drag-and-drop et parité des clés i18n |
| [tests/test_updates.py](../tests/test_updates.py) | Vérification des mises à jour de la boutique et parité i18n |
| [tests/test_audit_lote1.py](../tests/test_audit_lote1.py) | Régression et concurrence (audit lot 1) |
| [tests/test_audit_lote2.py](../tests/test_audit_lote2.py) | Régression et intégration (audit lot 2) |
| [tests/test_bump_version.py](../tests/test_bump_version.py) | Cohérence et mise à jour atomique des ancres de version |
| [tests/test_latex_tokenizer.py](../tests/test_latex_tokenizer.py) | Handlers du tokenizer LaTeX, devise BRL, styles et dégradation sûre |
| [tests/test_logging_setup.py](../tests/test_logging_setup.py) | Journaux rotatifs UTF-8, idempotence et hooks d'exception |
| [tests/test_renderer_compose.py](../tests/test_renderer_compose.py) | Pagination, `max_paginas`, `box mode`, ordre des calques et blocs de figures |
| [tests/test_renderer_items.py](../tests/test_renderer_items.py) | Contexte, choix sans répétition immédiate, warnings uniques et préparation des tokens |
| [tests/test_safe_port.py](../tests/test_safe_port.py) | Filtre de ports interdits WHATWG/Chromium, port localhost libre et drop natif |
| [tests/test_updater.py](../tests/test_updater.py) | Capacités de l'updater, staging, vérification SHA-256 et passerelle |
| [tests/test_page_sizing_and_artbook.py](../tests/test_page_sizing_and_artbook.py) | Formats physiques de page, conversion DPI/mm, ajustement du fond et assemblage/édition multipage |
| [tests/test_export_quality_lossless.py](../tests/test_export_quality_lossless.py) | Export PDF lossless/vectoriel via pypdf/pypdfium2, rastérisation en 1 passe et effet scanné sur l'encre seule |
| [tests/test_artbook_lote_b.py](../tests/test_artbook_lote_b.py) | Imposition en livret (`LTR`/`RTL`), réglages non destructifs par page, nettoyage de scan et miniatures |
| [tests/test_comics_lote_c.py](../tests/test_comics_lote_c.py) | Studio BD : bulles elliptiques/arrondies, contour/halo, rotation libre, auto-ajustement, préréglages et export PNG/CBZ |

> **Note :** pour régénérer le profil synthétique intégré dans `assets/demo_profile/`, exécutez `python scripts/gerar_demo_profile.py` (utilise les polices TTF du système).

</details>

## Crédits et Licence

Développé et maintenu par [MKDV13](https://github.com/MKDV13) — dépôt officiel [MKDV13/handwrite-py](https://github.com/MKDV13/handwrite-py) (`v1.5.3`).

Distribué sous la [EULA Source-Available](../LICENSE). Les versions jusqu'à `v1.5.0` restent sous MIT, conformément à [LICENSE-MIT-1.5.0.txt](../LICENSE-MIT-1.5.0.txt).
