<div align="center">

<img src="../assets/icon.png" alt="HandwritePy" width="72" />

# HandwritePy

Desktop application that turns typed text and LaTeX math into natural-looking handwritten pages using your own handwriting captured from printable A4 guide sheets.

[![Version](https://img.shields.io/badge/version-v1.5.3-2563EB?style=flat-square)](https://mkdv.itch.io/handwritepy)
[![License](https://img.shields.io/badge/license-Source--Available-6F42C1?style=flat-square)](../LICENSE)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![UI](https://img.shields.io/badge/UI-pywebview-0F766E?style=flat-square)
![Stack](https://img.shields.io/badge/Stack-OpenCV%20%C2%B7%20Pillow%20%C2%B7%20ReportLab%20%C2%B7%20pypdf%20%C2%B7%20pypdfium2-4B5563?style=flat-square)

[🇧🇷 Português](../README.md) · 🇺🇸 **English** · [🇪🇸 Español](README.es.md) · [🇫🇷 Français](README.fr.md) · [🇷🇺 Русский](README.ru.md)

[Overview](#overview) · [Features and Modules](#features-and-modules) · [Installation and Quick Start](#installation-and-quick-start) · [Guide Sheets](#quick-workflow-and-guide-sheet-filling) · [Executable and Privacy](#windows-executable-and-privacy) · [Technical Reference](#technical-reference) · [Credits and License](#credits-and-license)

</div>

## Overview

**HandwritePy** converts UTF-8 text and LaTeX math expressions into realistic handwritten A4 pages rendered from multiple variations of your own handwriting extracted from printed and scanned guide sheets.

Key highlights:

- **Five complete languages:** guide sheets and UI in Portuguese (PT-BR), English (EN), Spanish (ES), Russian (RU), and French (FR); the `Demo` profile has **100% FR** coverage.
- **Real handwriting synthesis:** extract multiple variations per character from scanned A4 guide sheets to avoid mechanical repetition. You can also capture glyphs directly with the native **Digital Pad**, using mouse, touch, or a pen.
- **Automatic guide sheet detection (OMR):** new guide sheets carry an OMR marker at the top that automatically identifies the sheet type/language and page order (even when scanned out of order), removing the need for manual `layout*.json` selection (manual selection remains available as a fallback for older sheets or low-quality scans). Backward compatibility preserves code `6` for legacy `all_v1` sheets (v1.0.x, without FR); v1.1.0 `all` sheets include FR and use code `8`.
- **LaTeX Level 3 support:** render matrices, systems, `align`/`align*` environments, and `\boxed`, alongside fractions (`\frac`), roots (`\sqrt`), integrals, sums, products, vectors, and math/Greek symbols.
- **Inline formatting and embedded figures:** use inline highlights `[hl]...[/hl]`, underlining `[u]...[/u]`, strike-through `[s]...[/s]`, and standalone figures such as `[img:name|largura=70%|legenda=...]`.
- **PDF Fill mode (PDF Regions), Artbooks, and Comic Studio:** load one or multiple PDFs/images into a single unified document (up to `200` pages), manage pages via the draggable thumbnail rail (reorder, append, and delete), draw regions with horizontal/vertical alignment, and use comic studio tools: `Rectangle`, `Rounded`, and `Ellipse/Balloon` shapes (with ellipse-aware line wrapping), padding (`0–25%`), free rotation (`-180°` to `+180°`), outline/halo (`0–12 px` + hex color), scale auto-fit, `4` built-in presets (*Speech (Oval balloon)*, *Whisper (Small)*, *SFX / Speech over art*, *Caption / Narration*), and up to `32` custom presets saved in `.hwpy`.
- **Page sizing, per-page adjustments, and booklet imposition:** choose physical presets (`Original`, `A4`, `A5`, `B5` Manga/Artbook `176 × 250 mm`, `US Comic` `170 × 260 mm`, `Square 21` `210 × 210 mm`, `A3`, `Letter`, `Legal`, and `Custom` from `50` to `600 mm`), `Portrait`/`Landscape` orientation, and `Contain`/`Cover`/`Stretch` fitting; apply non-destructive per-page adjustments (rotation `0°`/`90°`/`180°`/`270°`, fit override, edge crop `0–45%`, and scan cleanup with white/black points, grayscale, and despeckle); and export as a vector **2-up booklet** in Western (`LTR`) or manga (`RTL`) reading order with configurable sheet size (`Auto`, `A4 Landscape`, `A3 Landscape`, `Letter Landscape`), blank-page placement, and subtle fold guides.
- **Lossless export and multiple formats:** choose between `Original / Lossless` (preserves vector PDFs via pypdf and pypdfium2 with single-pass rasterization), `Print / Manga (600 DPI)`, `Standard (300 DPI)`, and `Web / Discord (200 DPI)`; control scan-effect scope (`Ink only` to preserve original artwork or `Full page`); and export as **PDF**, numbered **PNG** sequence, or **CBZ** (Comic Book ZIP).
- **Procedural micro-variation:** `--micro-variacao` controls small glyph variations to reduce repetitive appearance.
- **Millimeter ruling and custom sheet detection:** choose built-in ruled presets (`6 mm`, `7 mm`, `8 mm`, `10 mm`, or blank) or import your own custom PDF/image sheet (`Custom Sheet (PDF/Img)`) with automatic horizontal line and margin detection.
- **Human rhythm and scanned sheet mode:** add organic baseline and spacing variation, switch ink colors (`Black`, `Blue`, `Red`, or custom hex), clean AI-formatted text (`Clean AI text`), and apply realistic scanned-page finishing (off-white paper, texture, and subtle micro-rotation).
- **Visual glyph inspector:** inspect character coverage (`PT-BR`, `EN`, `ES`, `RU`, `FR`, and `Mathematics`) in **My Handwriting**, fine-tune baseline offsets per character, remove unwanted variations, and manage multiple handwriting profiles.
- **Desktop usability:**
  - **Drag-and-drop:** drop `.hwpy` project files on any tab, scanned PDFs/images/`layout*.json` on **Guide Sheet & Scan**, and custom background sheets (PDF/image) on **Write**.
  - **Draggable splitter:** resize the editor and preview panels between `28%` and `72%` (double-click to reset to `50%`; width preference is saved automatically).
  - **Update checker:** store builds check for a new version and redirect to the official itch.io page; updates can also be handled by the itch app.
  - **Windows Desktop shortcut and safe persistence:** one-click button in **Settings** to create `HandwritePy.lnk` on the Desktop, plus safe data persistence in `%LOCALAPPDATA%\HandwritePy` in standalone executable mode.
- **Projects and localization:** save and reopen `.hwpy` project files, switch the UI language between `PT-BR`, `EN`, `ES`, `RU`, and `FR`, and choose `System`, `Light`, or `Dark` themes.

> [!IMPORTANT]
> **HandwritePy** renders text from individual glyphs, delivering the most realistic results with **print (block) or semi-cursive handwriting** rather than fully connected cursive script. When filling and scanning guide sheets, keep the **4 corner fiducial markers** and the **top OMR marker** intact so alignment and automatic sheet/page detection work accurately.

## Features and Modules

### Core modules and scripts

| File / Module | Role | Interface / Entrypoint |
| --- | --- | --- |
| [main.py](../main.py) | Main desktop application (`v1.5.3`) via `pywebview` with 4 tabs: **Write**, **My Handwriting**, **Guide Sheet & Scan**, and **Settings** | Desktop GUI (`python main.py`) |
| [src/handwrite/bridge.py](../src/handwrite/bridge.py) | `HandwriteBridge` (`pywebview` `js_api`): previews, continuous or region-based PDF/booklet/PNG/CBZ export, per-page adjustments, digital glyph capture, drag-and-drop, splitter persistence, Windows shortcut, and update checker | Internal API |
| [src/handwrite/updater.py](../src/handwrite/updater.py) | Store builds check for new versions and direct users to the official itch.io page or the itch app | Internal API |
| [src/handwrite/sheets.py](../src/handwrite/sheets.py) · [gerar_folha.py](../gerar_folha.py) | Generates A4 PDF guide sheets with corner fiducials, top OMR bar, and fallback `layout*.json` | CLI and API |
| [src/handwrite/extractor.py](../src/handwrite/extractor.py) · [extrair_glifos.py](../extrair_glifos.py) | Lighting normalization, fiducial and OMR detection, projective rectification, and RGBA glyph extraction + `metadados.json` | CLI and API |
| [src/handwrite/renderer.py](../src/handwrite/renderer.py) · [renderizar_texto.py](../renderizar_texto.py) | Handwritten page composition, procedural micro-variation, inline highlights/underlining/strike-through, embedded figures, physical page sizes, and lossless PDF/PNG export via pypdf and pypdfium2 | CLI and API |
| [src/handwrite/artbook.py](../src/handwrite/artbook.py) | 2-up booklet imposition (`LTR`/`RTL`) and non-destructive per-page adjustments (rotation, crop, and scan cleanup) | Internal API |
| [src/handwrite/comics.py](../src/handwrite/comics.py) | Comic studio tools: elliptical/rounded balloons, outline/halo, free rotation, region presets, and PNG/CBZ export | Internal API |
| [src/handwrite/markup.py](../src/handwrite/markup.py) | Parser for inline formatting (`[hl]`, `[u]`, `[s]`) and standalone figure blocks (`[img:...]`) | Internal API |
| [src/handwrite/latex.py](../src/handwrite/latex.py) | LaTeX Level 3 parser and tokenizer, including matrices, systems, `align`/`align*`, and `\boxed` | Internal API |
| [src/handwrite/paper.py](../src/handwrite/paper.py) | A4 ruling, physical page presets, DPI/mm conversion, multi-page PDF/image assembly and editing, quality profiles, and custom sheet detection | Internal API |
| [src/handwrite/scanner.py](../src/handwrite/scanner.py) | Scanned-page finishing (full page or ink only, with absorption, texture, and micro-rotation) | Internal API |
| [src/handwrite/profiles.py](../src/handwrite/profiles.py) | Profile management (create, clone, delete variations, baseline offset updates, atomic writes, and writable dir resolution) | Internal API |
| [src/handwrite/projects.py](../src/handwrite/projects.py) | `.hwpy` project read/write (schema `1.0`) and text sanitization (`limpar_texto_ia`) | Internal API |
| [scripts/gerar_demo_profile.py](../scripts/gerar_demo_profile.py) | Generator for the read-only synthetic `Demo` profile in `assets/demo_profile/` | Utility script |
| [ui/js/digital_pad.js](../ui/js/digital_pad.js) | Native Digital Pad glyph capture | UI module / frontend |
| [ui/js/pdf_regions.js](../ui/js/pdf_regions.js) | PDF-region editing and fill mode, thumbnail rail, per-page adjustments, booklet, and comic studio tools | UI module / frontend |

### Supported formats, ruling, and options

| Category | Supported values | Notes |
| --- | --- | --- |
| **Guide sheet sets** | `pt` / `texto` (PT-BR), `en`, `es`, `ru`, `fr`, `matematica` / `math`, `all` | CLI default: `texto` (PT-BR); default variations: `3` per character |
| **Built-in ruling** | `6 mm` (*Compact*), `7 mm` (*College*, default), `8 mm` (*Wide*), `10 mm` (*Extra wide*), `Blank` | Plus `Custom Sheet (PDF/Img)` with automatic detection |
| **Scan / background files** | `.pdf`, `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tif`, `.tiff` | Up to `50 MiB` per file and `64` files per drop in drag-and-drop |
| **Projects and layouts** | `.hwpy` (projects), `layout*.json` (manual guide sheet fallback) | `.hwpy` can be dropped on any tab |
| **Quick ink colors** | `Black` (`#141414`), `Blue`, `Red` | Also accepts hex `#RGB` or `#RRGGBB` (`--cor` on CLI) |
| **UI languages** | `PT-BR`, `EN`, `ES`, `RU`, `FR` | Themes: `System`, `Light`, and `Dark` |
| **Physical page sizes** | `original`, `a4` (`210 × 297 mm`), `a5` (`148 × 210 mm`), `b5` (`176 × 250 mm`), `comic_us` (`170 × 260 mm`), `square_21` (`210 × 210 mm`), `a3` (`297 × 420 mm`), `letter` (`215.9 × 279.4 mm`), `legal` (`215.9 × 355.6 mm`), `custom` (`50–600 mm`) | `portrait`/`landscape` orientation and `contain`/`cover`/`stretch` fitting |
| **Export quality & formats** | `PDF` (standard or 2-up `LTR`/`RTL` booklet), `PNG` (numbered sequence), `CBZ` (Comic Book ZIP) | Profiles: `lossless` (default), `print_600` (`600 DPI`), `standard_300` (`300 DPI`), and `web` (`200 DPI`); scan effect `ink_only` or `full_page` |

## Installation and Quick Start

### Prerequisites

- **Python 3.10+**
- On Windows, **Microsoft Edge WebView2 Runtime** (required by `pywebview`; typically pre-installed on Windows 10/11).
- Runtime dependencies are listed in [requirements.txt](../requirements.txt): `opencv-python-headless`, `pillow`, `reportlab`, `pypdf`, `pypdfium2`, `numpy`, and `pywebview`; development and test tools are in [requirements-dev.txt](../requirements-dev.txt).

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
> To try the app immediately without scanning anything, keep the built-in read-only **Demo** profile selected ([assets/demo_profile/metadados.json](../assets/demo_profile/metadados.json) — **267 characters**, **534 variations**, with **100%** coverage in PT-BR (104/104), EN (78/78), ES (96/96), RU (92/92), FR (114/114), and Math (69/69)). Type text or LaTeX formulas in **Write**, click **Update preview**, and save via **Export PDF**.

### Quick CLI examples

Root wrapper scripts expose the pipeline directly in your terminal (replace `.venv\Scripts\python.exe` with `python` on Linux/macOS):

```cmd
REM 1. Generate an A4 guide sheet (PT-BR) with 3 variations per character + fallback layout JSON
.venv\Scripts\python.exe gerar_folha.py --tipo pt --variacoes 3 --pdf saida/folha_guia_pt.pdf --layout saida/layout_pt.json

REM Generate a complete French guide sheet
.venv\Scripts\python.exe gerar_folha.py --tipo fr --variacoes 3 --pdf saida/folha_guia_fr.pdf --layout saida/layout_fr.json

REM 2. Extract RGBA glyphs from scanned pages into an output folder
.venv\Scripts\python.exe extrair_glifos.py --imagens fotos/pagina1.png fotos/pagina2.png --layout saida/layout_pt.json --saida glifos

REM 3. Render a UTF-8 .txt file with 7 mm ruling, LaTeX, human rhythm, and scanned finishing
.venv\Scripts\python.exe renderizar_texto.py --texto entrada.txt --glifos assets/demo_profile --pasta-imagens figuras --pauta --pauta-mm 7 --cor "#141414" --latex --ritmo-humano --micro-variacao 0.5 --escaneado --saida saida/documento.pdf
```

## Quick Workflow and Guide Sheet Filling

### The 4-step workflow

1. **Generate guide sheet:** open **Guide Sheet & Scan**, choose a sheet type (*Portuguese (PT-BR)*, *English (EN)*, *Spanish (ES)*, *Russian (RU)*, *French (FR)*, or *Math & Physics*), set the number of variations per character, and generate the A4 PDF (with the top OMR marker; a fallback `layout*.json` file is saved alongside it).
2. **Fill & scan:** print the guide sheet, write inside each box with a dark pen, and scan or photograph the pages.
3. **Import & extract:** select or drag-and-drop the scanned PDF or images (even out of order) — the top **OMR marker** automatically identifies the sheet type/language and page order without manually selecting `layout*.json`. Choose a destination profile and click **Extract Glyphs** (manual `layout*.json` selection remains available as a fallback for older sheets or low-quality scans).
4. **Write & export PDF:** switch to **Write**, pick your profile and ruling (or drag-and-drop a custom background sheet), adjust the editor/preview divider if desired, preview the rendered pages, and click **Export PDF**.

### Practical filling and scanning rules

- **Ink & paper:** use a dark ballpoint or fineliner pen (**black** or **dark blue**) on plain white paper for high contrast. Avoid pencils, light highlighters, or textured/colored paper.
- **Box boundaries & dashed baseline:** write each character **inside its cell without touching the inner borders**, aligning letters and symbols to the **dashed baseline** (descenders such as `g`, `j`, `p`, `q`, `y`, and `,` extend slightly below the dashed line).
- **Keep fiducial & OMR markers intact:** never scribble over, crease, fold, crop, or cover the **4 black square corner markers (fiducials)** or the **top OMR marker** — automatic alignment and sheet/page detection depend on them.
- **Scanning & manual fallback:** scan at **300 DPI** (or take a well-lit, straight, overhead photo without shadows or glare). With new OMR guide sheets, pages can be scanned in any order (avoid mixing different sheet types in the same batch). For older sheets (without OMR) or low-quality scans, select the exact matching `layout*.json` manually.

### Commonly confused characters

| Category | Characters to watch | Tips to avoid confusion |
| --- | --- | --- |
| **Lookalike letters & digits** | `0` vs `O` vs `o`<br>`1` vs `I` vs `l` | Keep `0` narrower (or slashed) than round `O`, and size `o` smaller on the baseline. Give `1` a clear top serif/base, keep `I` with horizontal bars, and make `l` taller than lowercase letters. |
| **Same-shape upper/lowercase** | `S`/`s`, `C`/`c`, `V`/`v`, `W`/`w`, `X`/`x`, `Z`/`z`, `P`/`p`, `K`/`k` | Differentiate them primarily by **height relative to the dashed baseline** (uppercase tall, lowercase at x-height; for `p`, extend the stem below the dashed baseline). |
| **Ordinals & degree sign** | `ª` (`1ª`), `º` (`1º`) vs `°` (`90°`) | `ª` and `º` sit high as small superscript letters (optionally underlined), while `°` (degree) is a clean small open circle near the top. |
| **Punctuation & dashes** | `-` vs `–`<br>`,` vs `'`<br>`:` vs `;`<br>`¿` and `¡` | Draw `-` (hyphen) noticeably shorter than `–` (en dash). Place `,` **on/below the dashed baseline** and `'` **near the top**. Clearly distinguish the bottom dot in `:` from the curved tail in `;`. For Spanish, `¿` and `¡` are inverted opening marks used at the start of sentences. |
| **Special & math symbols** | `*`, `#`, `&`, `@`<br>`×` vs `x`, `−` vs `-`<br>`α`, `β`, `γ`, `π`, `θ`, `Δ`, `Σ` | Keep `*`, `#`, `&`, and `@` crisp and centered inside the cell. In **Math & Physics** sheets, draw `×` centered and symmetric (distinct from `x`) and `−` slightly wider and vertically centered compared to hyphen `-`. Keep Greek letters (`α`, `β`, `γ`, `π`, `θ`, `Δ`, `Σ`) distinct from Latin lookalikes (`a`, `B`, `y`, `n`, `0`, `A`, `E`). |

> [!NOTE]
> **Russian (RU) vs. Latin alphabet:** HandwritePy identifies every glyph by its distinct Unicode code point (`U+XXXX`). Visually similar letters across Latin and Cyrillic — such as `A`/`А`, `B`/`В`, `C`/`С`, `E`/`Е`, `H`/`Н`, `K`/`К`, `M`/`М`, `O`/`О`, `P`/`Р`, `T`/`Т`, `X`/`Х`, `a`/`а`, `e`/`е`, `o`/`о`, `p`/`р`, `c`/`с`, `y`/`у`, and `x`/`х` — are **not** shared and occupy their own dedicated cells when you generate a Russian guide sheet. Fill every cell on the Russian sheet even if it looks identical to a Latin letter you already filled elsewhere.

## Windows Executable and Privacy

The official ready-to-run Windows binary is available exclusively on [itch.io](https://mkdv.itch.io/handwritepy). In standalone executable mode:

- Profiles and settings are safely persisted in `%LOCALAPPDATA%\HandwritePy` (or in the executable folder in portable mode when `portable.flag`, `.portable`, `perfis/`, `preferencias.json`, or `glifos/metadados.json` is present).
- You can create the `HandwritePy.lnk` Desktop shortcut directly from **Settings**.
- Store builds check for a new version and redirect to the official itch.io page; you can also update through the itch app.

You can also clone the source code and run or compile it locally for personal, non-commercial use under the [Source-Available license](../LICENSE). The ready-to-run binary may trigger Windows SmartScreen on first launch; see the notice below.

> [!WARNING]
> **Windows SmartScreen notice:** the portable `HandwritePy.exe` is not signed with a paid code-signing certificate. On first launch, Windows SmartScreen may display *"Windows protected your PC"*. Click **More info → Run anyway** to launch the application.

### Building the executable locally

With `pyinstaller` and `pywebview` installed in your `.venv`, run [build_exe.bat](../build_exe.bat):

```bat
build_exe.bat
```

The script uses the local `HandwritePy.spec` file to build `dist\HandwritePy.exe` with `ui/`, `assets/demo_profile/`, and `assets/icon.ico` bundled (`assets/icon.png` is omitted to reduce the executable size), generates the `dist\SHA256SUMS.txt` manifest, and also creates the `HandwritePy.lnk` shortcut on your Desktop.

### Privacy

Never commit personal handwriting glyphs, scans, generated PDFs, or project files to a public repository. [.gitignore](../.gitignore) already excludes `glifos/`, `perfis/`, `dropped_papers/`, `fotos/`, `scans/`, `saida/`, `entrada.txt`, `*.pdf`, `*.hwpy`, and loose root images while keeping `assets/demo_profile/` tracked.

## Technical Reference

<details>
<summary>Architecture and Repository Structure</summary>

```text
handwrite-py/
├── README.md                        # Primary documentation (PT-BR)
├── docs/
│   ├── README.en.md                 # English translation
│   ├── README.es.md                 # Spanish translation
│   ├── README.fr.md                 # French translation
│   └── README.ru.md                 # Russian translation
├── main.py                          # Main desktop entrypoint (pywebview)
├── gerar_folha.py                   # CLI wrapper -> handwrite.sheets
├── extrair_glifos.py                # CLI wrapper -> handwrite.extractor
├── renderizar_texto.py              # CLI wrapper -> handwrite.renderer / latex / paper / scanner
├── build_exe.bat                    # PyInstaller packaging script (Windows)
├── LICENSE                          # Source-Available EULA
├── LICENSE-MIT-1.5.0.txt            # Historical MIT license through v1.5.0
├── pyproject.toml                   # ruff and pytest configuration
├── requirements.txt                 # Python dependencies
├── requirements-dev.txt             # Development and test dependencies
├── HandwritePy.spec                 # PyInstaller packaging configuration
├── .gitignore                       # Privacy and ignore rules
├── assets/
│   ├── icon.ico                     # Windows icon
│   ├── icon.png                     # Cross-platform icon
│   └── demo_profile/                # Demo profile (267 chars / 534 variations; PT-BR 104/104, EN 78/78, ES 96/96, RU 92/92, FR 114/114, Math 69/69)
├── scripts/
│   ├── gerar_demo_profile.py        # Synthetic Demo profile generator
│   └── bump_version.py              # Version anchor checking and updates
├── src/handwrite/
│   ├── __init__.py                  # Version (1.5.3) and public exports
│   ├── artbook.py                   # 2-up booklet (LTR/RTL) and non-destructive per-page adjustments
│   ├── bridge.py                    # HandwriteBridge (js_api, DnD, split, updater)
│   ├── bridge_drops.py              # Bridge drag-and-drop
│   ├── bridge_figures.py            # Bridge figure resolution
│   ├── bridge_pdf_regions.py        # PDF-region export and fill
│   ├── bridge_updates.py            # Update-checker integration
│   ├── bridge_utils.py              # Shared bridge utilities
│   ├── comics.py                    # Comic studio (balloons, halo, rotation, presets, PNG/CBZ)
│   ├── updater.py                   # SHA-256 verification and atomic Windows replacement
│   ├── sheets.py                    # A4 guide sheets, fiducials, and OMR encoding
│   ├── extractor.py                 # Projective rectification, OMR, and RGBA extraction
│   ├── renderer.py                  # A4 rendering (PNG/PDF), rhythm, and alignment
│   ├── renderer_compose.py          # Rendering composition and pagination
│   ├── renderer_items.py            # Rendering item preparation and selection
│   ├── renderer_layout.py           # Rendering layout and positioning
│   ├── renderer_patches.py          # Rendering compatibility patches
│   ├── renderer_pdf_regions.py      # Rendering into PDF regions
│   ├── markup.py                    # Highlights, underlining, strike-through, and figure blocks
│   ├── latex.py                     # LaTeX Level 3 parser/tokenizer
│   ├── latex_commands.py            # LaTeX commands and handlers
│   ├── logging_setup.py             # UTF-8 rotating log configuration
│   ├── paper.py                     # A4 ruling and custom sheet detection
│   ├── scanner.py                   # Scanned-page finishing (multiply/texture)
│   ├── profiles.py                  # Profiles, atomic writes, and writable dir resolution
│   └── projects.py                  # .hwpy projects (schema 1.0) and limpar_texto_ia
├── ui/
│   ├── index.html                   # 4-tab layout (Write, My Handwriting, Guide Sheet & Scan, Settings)
│   ├── js/                          # app.js, digital_pad.js, dnd.js, editor.js, i18n.js, inspector.js, modals.js, pdf_regions.js, preview.js, project_io.js, settings.js, sheets.js
│   │   └── locales/                 # pt-BR.js, en.js, es.js, ru.js, fr.js
│   └── styles/                      # tokens.css and app.css
└── tests/
    ├── _i18n_helper.py              # Helper for extracting i18n dictionaries
    ├── test_pipeline.py             # End-to-end synthetic pipeline test
    ├── test_backend.py              # Profiles, projects, Demo, and HandwriteBridge
    ├── test_omr_autodetect.py       # OMR autodetect, reordering, and manual fallback
    ├── test_digital_pad.py          # Direct Digital Pad glyph capture
    ├── test_french_support.py       # French support, Demo coverage, and OMR compatibility
    ├── test_latex_level3.py         # Matrices, systems, align/align*, and \boxed
    ├── test_highlights_and_figures.py # Inline markup and figure blocks
    ├── test_pdf_regions.py          # PDF region fill mode
    ├── test_procedural_variation.py # Procedural micro-variation and CLI flag
    ├── test_ui_dnd_split.py         # Draggable splitter, drag-and-drop, and i18n parity
    ├── test_updates.py              # Update checker and i18n parity
    ├── test_audit_lote1.py          # Regression and concurrency (audit batch 1)
    ├── test_audit_lote2.py          # Regression and integration (audit batch 2)
    ├── test_bump_version.py         # Version-anchor consistency and atomic updates
    ├── test_latex_tokenizer.py      # LaTeX tokenizer handlers and safe degradation
    ├── test_logging_setup.py        # UTF-8 rotating logs and exception hooks
    ├── test_renderer_compose.py     # Pagination, box mode, and layer order
    ├── test_renderer_items.py       # Glyph selection and token preparation
    ├── test_safe_port.py            # WHATWG/Chromium restricted ports and native drop
    ├── test_updater.py              # Updater staging, SHA-256 verification, and bridge
    ├── test_page_sizing_and_artbook.py # Physical presets, DPI/mm, and multi-page editing
    ├── test_export_quality_lossless.py # Lossless pypdf/pypdfium2 export and ink-only scan effect
    ├── test_artbook_lote_b.py       # 2-up booklet, per-page adjustments, and thumbnails
    └── test_comics_lote_c.py        # Balloons, halo, rotation, presets, and PNG/CBZ
```

Desktop flow: the static frontend in `ui/` (`PT-BR`, `EN`, `ES`, `RU`, `FR`) talks through `pywebview` (`js_api`) to `HandwriteBridge` in [src/handwrite/bridge.py](../src/handwrite/bridge.py), which orchestrates the modules under [src/handwrite/](../src/handwrite/__init__.py) via an embedded local HTTP server (`http_server=True`).

</details>

<details>
<summary>Technical Details, CLI Parameters, and Internal Flow</summary>

### A4 guide sheet, fiducials, and OMR specification

- **Dimensions:** A4 (`210 × 297 mm`), canonical resolution `2480 × 3508 px` (`300 DPI`), `9 × 12` cell grid.
- **Fiducials:** 4 black squares of `10 × 10 mm` at the corners (`[15, 15]`, `[195, 15]`, `[195, 282]`, `[15, 282]` mm).
- **Top OMR bar (`14` cells):** `1` black calibration cell + `4` sheet-type bits (`1=pt-BR`, `2=en`, `3=es`, `4=ru`, `5=matematica`, `6=legacy all_v1` without FR, `7=fr`, `8=all` in v1.1.0 with FR) + `4` page-index bits + `4` checksum bits (`XOR 0xA`) + `1` white calibration cell.

### Internal extraction and rendering pipeline

1. **Extraction ([src/handwrite/extractor.py](../src/handwrite/extractor.py)):** lighting normalization by dividing by estimated local background → 4-fiducial detection and projective center via diagonal intersection → homographic warp to `2480 × 3508 px` → optional OMR bar decoding → per-cell alpha extraction with noise filtering and `baseline_offset` calculation → atomic `metadados.json` write guarded by a reentrant per-profile lock.
2. **Rendering and export ([src/handwrite/renderer.py](../src/handwrite/renderer.py), [src/handwrite/latex.py](../src/handwrite/latex.py), [src/handwrite/paper.py](../src/handwrite/paper.py), [src/handwrite/scanner.py](../src/handwrite/scanner.py), [src/handwrite/artbook.py](../src/handwrite/artbook.py), [src/handwrite/comics.py](../src/handwrite/comics.py)):** LaTeX Level 3 (matrices, systems, `align`/`align*`, `\boxed`), inline markup (`[hl]`, `[u]`, `[s]`), and `[img:...]` figures → line wrapping with human rhythm and procedural micro-variation (or ellipse-aware wrapping for balloons in `PDF Regions`) → composition on A4 ruling, configured physical page size, or custom sheet with non-destructive per-page adjustments → optional scanned-page effect (`ink_only` to preserve artwork or `full_page`) → lossless PDF export via pypdf and pypdfium2 (with optional 2-up `LTR`/`RTL` booklet imposition), numbered PNGs, or CBZ.

### Real CLI parameters

| Script | Flag | Description / Default |
| --- | --- | --- |
| `gerar_folha.py` | `--tipo` | `texto`, `pt` (default), `en`, `es`, `ru`, `fr`, `matematica`, `math`, `all` |
| `gerar_folha.py` | `--pdf` | Output PDF path (default: `saida/folha_guia.pdf` or `saida/folha_guia_<tipo>.pdf`) |
| `gerar_folha.py` | `--layout` | Output layout JSON path (default: `saida/layout.json` or `saida/layout_<tipo>.json`) |
| `gerar_folha.py` | `--variacoes` | Number of variations per character (default: `3`) |
| `extrair_glifos.py` | `--imagens` | Required — ordered list of page images (JPG/PNG) |
| `extrair_glifos.py` | `--layout` | Path to `layout.json` (default: `saida/layout.json`) |
| `extrair_glifos.py` | `--saida` | Output directory for glyphs and `metadados.json` (default: `glifos`) |
| `extrair_glifos.py` | `--acumular` | Appends new variations while preserving existing glyphs |
| `renderizar_texto.py` | `--texto` | Required — input UTF-8 `.txt` file |
| `renderizar_texto.py` | `--glifos` | Profile directory containing `metadados.json` (default: `glifos`) |
| `renderizar_texto.py` | `--pasta-imagens` | Allowed directory for resolving standalone `[img:...]` figure tags |
| `renderizar_texto.py` | `--pauta` / `--pauta-mm` | Enables A4 ruling and sets spacing in mm (e.g. `6`, `7`, `8`, `10`) |
| `renderizar_texto.py` | `--fundo` | Custom ruled sheet PDF or image (PNG/JPG) |
| `renderizar_texto.py` | `--cor` | Ink color in hexadecimal (default: `#1A1A1A`) |
| `renderizar_texto.py` | `--escala` / `--espacamento` | Scale factor (default: `0.5`) and letter-spacing multiplier (default: `1.0`) |
| `renderizar_texto.py` | `--saida` | Output PDF and/or PNG path (default: `saida/documento.pdf`) |
| `renderizar_texto.py` | `--seed` | Optional seed for reproducibility |
| `renderizar_texto.py` | `--latex` / `--sem-latex` | Enables (default) or disables Level 3 LaTeX parsing |
| `renderizar_texto.py` | `--ritmo-humano` / `--sem-ritmo` | Enables (default) or disables organic margin, baseline, and pressure jitter |
| `renderizar_texto.py` | `--micro-variacao` | Procedural glyph micro-variation intensity (`0.0`–`1.0`; default `0.5`) |
| `renderizar_texto.py` | `--escaneado` | Applies scanned-page visual finishing |
| `renderizar_texto.py` | `--centralizar-equacoes` / `--sem-centralizar-equacoes` | Centers (default) or left-aligns block equations |
| `renderizar_texto.py` | `--pular-primeira-linha` | Skips the first usable line on every rendered page |
| `renderizar_texto.py` | `--pagina` | Physical page size preset: `original` (default), `a4`, `a5`, `b5`, `comic_us`, `square_21`, `a3`, `letter`, `legal`, `custom` |
| `renderizar_texto.py` | `--largura-mm` / `--altura-mm` | Custom page width and height in mm (`50`–`600 mm`, used with `--pagina custom`) |
| `renderizar_texto.py` | `--orientacao` | Page orientation: `portrait` (default) or `landscape` |
| `renderizar_texto.py` | `--ajuste-fundo` | Background sheet fit mode: `contain` (default), `cover`, or `stretch` |
| `renderizar_texto.py` | `--qualidade` | Exported PDF quality profile: `lossless` (default), `print_600`, `standard_300`, or `web` |

### UI limits and data persistence

- **Drag-and-drop:** up to `50 MiB` per file and up to `64` files per drop, with automatic temp-file cleanup on window close.
- **Editor splitter:** range `0.28` to `0.72` (default `0.50`).
- **Quick preview:** capped at `10` pages in continuous mode (max width `1100 px` in continuous mode and `1600 px` in `PDF Regions`, JPEG quality `92` — `src/handwrite/bridge.py`); PDF export always renders the full document.
- **PDF/image documents (PDF Regions):** up to `200` pages per document, `50 MiB` per file, max raster dimension `12000 px`, and `100,000,000` pixel limit (`src/handwrite/paper.py`).
- **Custom page size & comic studio:** physical dimensions between `50` and `600 mm`, up to `32` custom region presets per project, padding `0–25%`, rotation `-180°` to `+180°`, halo `0–12 px`, and per-page edge crop `0–45%` (`src/handwrite/paper.py`, `src/handwrite/artbook.py`, `src/handwrite/comics.py`).
- **Executable persistence:** defaults to `%LOCALAPPDATA%\HandwritePy`; enables portable mode if `portable.flag`, `.portable`, `perfis/`, `preferencias.json`, or `glifos/metadados.json` exists next to the `.exe`.
- **`.hwpy` projects:** up to `250` regions, `15 MiB` for embedded PDFs, `64 MiB` total for figures, and `128 MiB` for the complete project (`src/handwrite/projects.py`).
- **Logs:** `src/handwrite/logging_setup.py` writes UTF-8 `logs/app.log`, rotating at `1 MiB` (`1_048_576` bytes) and retaining `3` backups.

</details>

<details>
<summary>Development and Tests</summary>

Run the full test suite with `pytest`:

```cmd
.venv\Scripts\python.exe -m pytest tests -q
```

When your `.venv` is activated:

```bash
pytest tests -q
```

CI runs `ruff check`, `python scripts/bump_version.py --check`, `pytest tests -q`, and JavaScript syntax checks with `node --check` on `ui/js/**/*.js`.

### Test files

| File | Main coverage |
| --- | --- |
| [tests/test_pipeline.py](../tests/test_pipeline.py) | End-to-end synthetic test: guide sheet → extraction → rendering |
| [tests/test_backend.py](../tests/test_backend.py) | Profile management, `.hwpy` projects, `Demo` profile, and `HandwriteBridge` |
| [tests/test_omr_autodetect.py](../tests/test_omr_autodetect.py) | Automatic OMR detection, page reordering, and manual fallback |
| [tests/test_digital_pad.py](../tests/test_digital_pad.py) | Direct Digital Pad glyph capture |
| [tests/test_french_support.py](../tests/test_french_support.py) | French support, 100% `Demo` profile coverage, and OMR compatibility |
| [tests/test_latex_level3.py](../tests/test_latex_level3.py) | Matrices, systems, `align`/`align*`, and `\boxed` |
| [tests/test_highlights_and_figures.py](../tests/test_highlights_and_figures.py) | Inline markup and figure blocks |
| [tests/test_pdf_regions.py](../tests/test_pdf_regions.py) | PDF region fill mode |
| [tests/test_procedural_variation.py](../tests/test_procedural_variation.py) | Procedural micro-variation and CLI flag |
| [tests/test_ui_dnd_split.py](../tests/test_ui_dnd_split.py) | Draggable splitter, drag-and-drop, and i18n key parity |
| [tests/test_updates.py](../tests/test_updates.py) | Store build update checks and localization parity |
| [tests/test_audit_lote1.py](../tests/test_audit_lote1.py) | Regression and concurrency (audit batch 1) |
| [tests/test_audit_lote2.py](../tests/test_audit_lote2.py) | Regression and integration (audit batch 2) |
| [tests/test_bump_version.py](../tests/test_bump_version.py) | Version-anchor consistency and atomic updates |
| [tests/test_latex_tokenizer.py](../tests/test_latex_tokenizer.py) | LaTeX tokenizer handlers, BRL currency, styles, and safe degradation |
| [tests/test_logging_setup.py](../tests/test_logging_setup.py) | UTF-8 rotating logs, idempotency, and exception hooks |
| [tests/test_renderer_compose.py](../tests/test_renderer_compose.py) | Pagination, `max_paginas`, `box mode`, layer order, and figure blocks |
| [tests/test_renderer_items.py](../tests/test_renderer_items.py) | Context, no-immediate-repeat choice, unique warnings, and token preparation |
| [tests/test_safe_port.py](../tests/test_safe_port.py) | WHATWG/Chromium restricted-port filter, free localhost port, and native drop |
| [tests/test_updater.py](../tests/test_updater.py) | Updater capabilities, staging, SHA-256 verification, and bridge |
| [tests/test_page_sizing_and_artbook.py](../tests/test_page_sizing_and_artbook.py) | Physical page presets, DPI/mm conversion, background fit, and multi-page assembly/editing |
| [tests/test_export_quality_lossless.py](../tests/test_export_quality_lossless.py) | Lossless/vector PDF export via pypdf/pypdfium2, single-pass raster, and ink-only scan effect |
| [tests/test_artbook_lote_b.py](../tests/test_artbook_lote_b.py) | Booklet imposition (`LTR`/`RTL`), non-destructive per-page adjustments, scan cleanup, and thumbnails |
| [tests/test_comics_lote_c.py](../tests/test_comics_lote_c.py) | Comic studio: elliptical/rounded balloons, outline/halo, free rotation, auto-fit, presets, and PNG/CBZ export |

> **Note:** to regenerate the built-in synthetic profile in `assets/demo_profile/`, run `python scripts/gerar_demo_profile.py` (uses system TTF fonts).

</details>

## Credits and License

Developed and maintained by [MKDV13](https://github.com/MKDV13) — official repository [MKDV13/handwrite-py](https://github.com/MKDV13/handwrite-py) (`v1.5.3`).

Distributed under the [Source-Available EULA](../LICENSE). Versions through `v1.5.0` remain under MIT, as recorded in [LICENSE-MIT-1.5.0.txt](../LICENSE-MIT-1.5.0.txt).
