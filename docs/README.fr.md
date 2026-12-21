<div align="center">

<img src="../assets/icon.png" alt="HandwritePy" width="72" />

# HandwritePy

Application de bureau qui transforme du texte saisi et des expressions LaTeX en pages manuscrites réalistes à partir de votre propre écriture capturée sur des feuilles-guides A4 imprimables.

[![Version](https://img.shields.io/badge/version-v1.3.4-2563EB?style=flat-square)](https://github.com/MKDV13/handwrite-py/releases/latest)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![UI](https://img.shields.io/badge/UI-pywebview-0F766E?style=flat-square)
![Stack](https://img.shields.io/badge/Stack-OpenCV%20%C2%B7%20Pillow%20%C2%B7%20ReportLab%20%C2%B7%20PyMuPDF-4B5563?style=flat-square)

[🇧🇷 Português](../README.md) · [🇺🇸 English](README.en.md) · [🇪🇸 Español](README.es.md) · 🇫🇷 **Français** · [🇷🇺 Русский](README.ru.md)

[Présentation](#présentation) · [Fonctionnalités et Modules](#fonctionnalités-et-modules) · [Installation et Démarrage Rapide](#installation-et-démarrage-rapide) · [Feuilles-Guides](#flux-rapide-et-remplissage-des-feuilles-guides) · [Exécutable et Confidentialité](#exécutable-windows-et-confidentialité) · [Référence Technique](#référence-technique) · [Crédits](#crédits)

</div>

## Présentation

**HandwritePy** convertit du texte UTF-8 et des formules mathématiques LaTeX en pages A4 d'aspect manuscrit naturel, rendues à partir de plusieurs variations de votre propre écriture extraites de feuilles-guides imprimées et numérisées.

Points clés :

- **Cinq langues complètes :** feuilles-guides et interface en portugais (PT-BR), anglais (EN), espagnol (ES), russe (RU) et français (FR) ; le profil `Demo` couvre **100 %** des caractères FR.
- **Synthèse d'écriture réelle :** extrayez plusieurs variations par caractère depuis des feuilles-guides A4 numérisées afin d'éviter les répétitions mécaniques. Vous pouvez aussi capturer les glyphes directement avec le **Digital Pad** natif, à la souris, au toucher ou au stylet.
- **Détection automatique de feuille-guide (OMR) :** les nouvelles feuilles-guides comportent un marqueur OMR en haut qui identifie automatiquement le type/la langue et l'ordre des pages (même numérisées dans le désordre), évitant la sélection manuelle de `layout*.json` (la sélection manuelle reste disponible en secours pour les anciennes feuilles ou les scans de faible qualité). La compatibilité rétroactive conserve le code `6` pour les anciennes feuilles `all_v1` (v1.0.x, sans FR) ; les feuilles `all` de v1.1.0 avec FR utilisent le code `8`.
- **Support LaTeX Niveau 3 :** rendez des matrices, systèmes, environnements `align`/`align*` et `\boxed`, ainsi que fractions (`\frac`), racines (`\sqrt`), intégrales, sommes, produits, vecteurs et symboles mathématiques/grecs.
- **Mise en forme inline et figures intégrées :** utilisez le surlignage `[hl]...[/hl]`, le soulignement `[u]...[/u]`, le barré `[s]...[/s]` et des figures dédiées comme `[img:nom|largura=70%|legenda=...]`.
- **Mode de remplissage PDF (PDF Regions) :** chargez un PDF ou une image, tracez des zones de réponse et remplissez-les avec du contenu manuscrit.
- **Micro-variation procédurale :** `--micro-variacao` règle de petites variations des glyphes pour réduire leur aspect répétitif.
- **Réglures en mm et feuille personnalisée :** choisissez une réglure intégrée (`6 mm`, `7 mm`, `8 mm`, `10 mm` ou sans réglure) ou importez votre propre PDF/image avec détection automatique des lignes et des marges utiles.
- **Rythme humain et mode feuille scannée :** ajoutez des variations organiques de ligne de base et d'espacement, changez la couleur d'encre (`Noire`, `Bleue`, `Rouge` ou hexadécimal personnalisé), nettoyez le formatage du texte généré par IA (`Limpar texto de IA` / *Clean AI text*) et appliquez une finition réaliste de scan (papier blanc cassé, texture et légère micro-rotation).
- **Inspecteur visuel de glyphes :** vérifiez la couverture de caractères (`PT-BR`, `EN`, `ES`, `RU`, `FR` et `Mathématiques`) dans **Ma Calligraphie**, ajustez le décalage de ligne de base, supprimez les variations indésirables et gérez plusieurs profils.
- **Ergonomie desktop :**
  - **Glisser-déposer (drag-and-drop) :** déposez des projets `.hwpy` sur n'importe quel onglet, des PDF/images/`layout*.json` sur **Feuille-Guide & Scan** (*Guide Sheet & Scan*), et une feuille de fond personnalisée (PDF/image) sur **Écrire** (*Write*).
  - **Séparateur redimensionnable :** ajustez la largeur entre l'éditeur et l'aperçu de `28%` à `72%` (double-clic pour réinitialiser à `50%` ; préférence sauvegardée automatiquement).
  - **Vérificateur de mises à jour :** vérification automatique et manuelle via GitHub Releases (`MKDV13/handwrite-py`) ; les téléchargements sont vérifiés par `SHA256SUMS.txt` avant le remplacement atomique de l'exécutable sous Windows.
  - **Raccourci Windows et persistance sécurisée :** bouton dans **Paramètres** (*Settings*) pour créer `HandwritePy.lnk` sur le Bureau, et persistance sécurisée dans `%LOCALAPPDATA%\HandwritePy` en mode exécutable.
- **Projets et localisation :** enregistrez et rouvrez des projets `.hwpy`, choisissez la langue de l'interface parmi `PT-BR`, `EN`, `ES`, `RU` et `FR`, ainsi que le thème (`Système`, `Clair` ou `Sombre`).

> [!IMPORTANT]
> **HandwritePy** assemble des glyphes individuels : les résultats les plus réalistes sont obtenus avec une **écriture scripte (en lettres détachées) ou semi-cursive**, plutôt qu'une cursive entièrement liée. Lors du remplissage et de la numérisation, gardez intacts les **4 marqueurs fiduciaires aux coins** et le **marqueur OMR en haut** afin d'assurer l'alignement et la détection automatique.

## Fonctionnalités et Modules

### Modules et scripts principaux

| Fichier / Module | Rôle dans le projet | Interface / Point d'entrée |
| --- | --- | --- |
| [main.py](../main.py) | Application de bureau principale (`v1.3.4`) via `pywebview` avec 4 onglets : **Écrire**, **Ma Calligraphie**, **Feuille-Guide & Scan** et **Paramètres** | GUI desktop (`python main.py`) |
| [src/handwrite/bridge.py](../src/handwrite/bridge.py) | Passerelle `HandwriteBridge` (`js_api` de `pywebview`) : aperçus, export PDF continu ou par régions, capture numérique des glyphes, drag-and-drop, séparateur, raccourci Windows et vérificateur de mises à jour | API interne |
| [src/handwrite/updater.py](../src/handwrite/updater.py) | Vérification SHA-256, téléchargement en staging et remplacement atomique de l'exécutable sous Windows | API interne |
| [src/handwrite/sheets.py](../src/handwrite/sheets.py) · [gerar_folha.py](../gerar_folha.py) | Génération des feuilles-guides A4 en PDF avec marqueurs fiduciaires, barre OMR en haut et `layout*.json` de secours | CLI et API |
| [src/handwrite/extractor.py](../src/handwrite/extractor.py) · [extrair_glifos.py](../extrair_glifos.py) | Normalisation d'éclairage, détection des fiduciaires et de l'OMR, redressement projectif et extraction de glyphes RGBA + `metadados.json` | CLI et API |
| [src/handwrite/renderer.py](../src/handwrite/renderer.py) · [renderizar_texto.py](../renderizar_texto.py) | Composition manuscrite, micro-variation procédurale, surlignage/soulignement/barré inline, figures intégrées et export PDF/PNG | CLI et API |
| [src/handwrite/markup.py](../src/handwrite/markup.py) | Parseur du formatage inline (`[hl]`, `[u]`, `[s]`) et des blocs de figures `[img:...]` | API interne |
| [src/handwrite/latex.py](../src/handwrite/latex.py) | Parseur et tokeniseur LaTeX Niveau 3 : matrices, systèmes, `align`/`align*` et `\boxed` | API interne |
| [src/handwrite/paper.py](../src/handwrite/paper.py) | Génération de page A4 réglée/vierge et détection automatique des lignes et marges sur feuille personnalisée (PDF/image) | API interne |
| [src/handwrite/scanner.py](../src/handwrite/scanner.py) | Finition visuelle de feuille scannée (papier blanc cassé, fusion multiply, texture et micro-rotation) | API interne |
| [src/handwrite/profiles.py](../src/handwrite/profiles.py) | Gestion des profils (création, clonage, suppression de variations, ligne de base, écriture atomique et répertoire accessible en écriture) | API interne |
| [src/handwrite/projects.py](../src/handwrite/projects.py) | Lecture/écriture de projets `.hwpy` (schéma `1.0`) et nettoyage de texte (`limpar_texto_ia`) | API interne |
| [scripts/gerar_demo_profile.py](../scripts/gerar_demo_profile.py) | Générateur du profil synthétique en lecture seule `Demo` dans `assets/demo_profile/` | Script utilitaire |
| [ui/js/digital_pad.js](../ui/js/digital_pad.js) | Capture native de glyphes avec le Digital Pad | Module UI / frontend |
| [ui/js/pdf_regions.js](../ui/js/pdf_regions.js) | Édition et remplissage de régions PDF | Module UI / frontend |

### Formats, réglures et options pris en charge

| Catégorie | Valeurs prises en charge | Remarques |
| --- | --- | --- |
| **Jeux de feuilles-guides** | `pt` / `texto` (PT-BR), `en`, `es`, `ru`, `fr`, `matematica` / `math`, `all` | Défaut CLI : `texto` (PT-BR) ; variations par défaut : `3` par caractère |
| **Réglures intégrées** | `6 mm`, `7 mm` (défaut), `8 mm`, `10 mm`, vierge | Plus le mode feuille personnalisée (PDF/Img) avec détection automatique |
| **Fichiers de scan / fond** | `.pdf`, `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tif`, `.tiff` | Jusqu'à `50 MiB` par fichier et `64` fichiers par dépôt en drag-and-drop |
| **Projets et layouts** | `.hwpy` (projets), `layout*.json` (secours manuel de feuille-guide) | `.hwpy` peut être déposé sur n'importe quel onglet |
| **Couleurs d'encre rapides** | `Noire` (`#141414`), `Bleue`, `Rouge` | Accepte aussi le format hexadécimal `#RGB` ou `#RRGGBB` (`--cor` en CLI) |
| **Langues de l'interface** | `PT-BR`, `EN`, `ES`, `RU`, `FR` | Thèmes : `Système`, `Clair` et `Sombre` |

## Installation et Démarrage Rapide

### Prérequis

- **Python 3.10+**
- Sous Windows, **Microsoft Edge WebView2 Runtime** (requis par `pywebview` ; généralement préinstallé sur Windows 10/11).
- Les dépendances d'exécution figurent dans [requirements.txt](../requirements.txt) : `opencv-python-headless`, `pillow`, `reportlab`, `numpy`, `pymupdf` et `pywebview` ; les outils de développement et de test sont dans [requirements-dev.txt](../requirements-dev.txt).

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

Téléchargez l'exécutable portable `HandwritePy.exe` sur [GitHub Releases](https://github.com/MKDV13/handwrite-py/releases/latest). En mode exécutable autonome :

- Les profils et paramètres sont sauvegardés de manière sûre dans `%LOCALAPPDATA%\HandwritePy` (ou dans le dossier de l'exécutable en mode portable si `portable.flag`, `.portable`, `perfis/`, `preferencias.json` ou `glifos/metadados.json` est présent).
- Vous pouvez créer le raccourci `HandwritePy.lnk` sur le Bureau directement depuis **Paramètres**.
- L'application vérifie automatiquement et manuellement les mises à jour via GitHub Releases (`MKDV13/handwrite-py`) avec validation stricte d'URL et de SemVer.

> [!WARNING]
> **Avertissement Windows SmartScreen :** l'exécutable portable `HandwritePy.exe` n'est pas signé par un certificat payant de signature de code. Au premier lancement, Windows SmartScreen peut afficher *« Windows a protégé votre ordinateur »*. Cliquez sur **Informations complémentaires → Exécuter quand même** pour ouvrir l'application.

### Compiler l'exécutable localement

Avec `pyinstaller` et `pywebview` installés dans votre `.venv`, lancez [build_exe.bat](../build_exe.bat) :

```bat
build_exe.bat
```

Le script s'appuie sur le fichier local `HandwritePy.spec` pour produire `dist\HandwritePy.exe` incluant `ui/`, `assets/demo_profile/` et `assets/icon.ico` (`assets/icon.png` est omis pour réduire la taille de l'exécutable), et crée également le raccourci `HandwritePy.lnk` sur le Bureau.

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
│   ├── __init__.py                  # Version (1.3.4) et exports publics
│   ├── bridge.py                    # HandwriteBridge (js_api, DnD, split, updater)
│   ├── bridge_drops.py              # Drag-and-drop de la passerelle
│   ├── bridge_figures.py            # Résolution des figures de la passerelle
│   ├── bridge_pdf_regions.py        # Export PDF et remplissage par régions
│   ├── bridge_updates.py            # Intégration du vérificateur de mises à jour
│   ├── bridge_utils.py              # Utilitaires partagés de la passerelle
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
    ├── test_pipeline.py             # Test synthétique de bout en bout
    ├── test_backend.py              # Profils, projets, Demo et HandwriteBridge
    ├── test_omr_autodetect.py       # Détection OMR, réordonnancement et secours manuel
    ├── test_ui_dnd_split.py         # Séparateur, drag-and-drop et parité i18n
    ├── test_updates.py              # Vérificateur de mises à jour et parité i18n
    ├── test_audit_lote1.py          # Régression et concurrence (audit lot 1)
    └── test_audit_lote2.py          # Régression et intégration (audit lot 2)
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
2. **Rendu ([src/handwrite/renderer.py](../src/handwrite/renderer.py), [src/handwrite/latex.py](../src/handwrite/latex.py), [src/handwrite/paper.py](../src/handwrite/paper.py), [src/handwrite/scanner.py](../src/handwrite/scanner.py)) :** LaTeX Niveau 3 (matrices, systèmes, `align`/`align*`, `\boxed`), balisage inline (`[hl]`, `[u]`, `[s]`) et figures `[img:...]` → retour à la ligne avec rythme humain et micro-variation procédurale → composition sur réglure A4 ou feuille personnalisée → finition scannée optionnelle.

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

### Limites d'interface et persistance

- **Drag-and-drop :** jusqu'à `50 MiB` par fichier et `64` fichiers par dépôt, avec nettoyage automatique des fichiers temporaires à la fermeture.
- **Séparateur de l'éditeur :** plage de `0.28` à `0.72` (défaut `0.50`).
- **Aperçu rapide :** limité à `10` pages (largeur max. `1100 px`, qualité JPEG `88`) ; l'export PDF inclut tout le document.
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

La CI exécute `ruff check`, `python scripts/bump_version.py --check`, `pytest tests -q` et la vérification de syntaxe JavaScript avec `node --check` sur `ui/js/*.js`.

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
| [tests/test_updates.py](../tests/test_updates.py) | Vérificateur de mises à jour GitHub Releases, SemVer et sécurité d'URL |
| [tests/test_audit_lote1.py](../tests/test_audit_lote1.py) | Régression et concurrence (audit lot 1) |
| [tests/test_audit_lote2.py](../tests/test_audit_lote2.py) | Régression et intégration (audit lot 2) |
| [tests/test_bump_version.py](../tests/test_bump_version.py) | Cohérence et mise à jour atomique des ancres de version |
| [tests/test_latex_tokenizer.py](../tests/test_latex_tokenizer.py) | Handlers du tokenizer LaTeX, devise BRL, styles et dégradation sûre |
| [tests/test_logging_setup.py](../tests/test_logging_setup.py) | Journaux rotatifs UTF-8, idempotence et hooks d'exception |
| [tests/test_renderer_compose.py](../tests/test_renderer_compose.py) | Pagination, `max_paginas`, `box mode`, ordre des calques et blocs de figures |
| [tests/test_renderer_items.py](../tests/test_renderer_items.py) | Contexte, choix sans répétition immédiate, warnings uniques et préparation des tokens |
| [tests/test_safe_port.py](../tests/test_safe_port.py) | Filtre de ports interdits WHATWG/Chromium, port localhost libre et drop natif |
| [tests/test_updater.py](../tests/test_updater.py) | Capacités de l'updater, staging, vérification SHA-256 et passerelle |

> **Note :** pour régénérer le profil synthétique intégré dans `assets/demo_profile/`, exécutez `python scripts/gerar_demo_profile.py` (utilise les polices TTF du système).

</details>

## Crédits

Développé et maintenu par [MKDV13](https://github.com/MKDV13) — dépôt officiel [MKDV13/handwrite-py](https://github.com/MKDV13/handwrite-py) (`v1.3.4`).
