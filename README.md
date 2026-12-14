# HandwritePy v1.0.0

**English** | [Português (PT-BR)](README.pt-BR.md) | [Español](README.es.md) | [Русский](README.ru.md)

**HandwritePy** is a desktop application that turns typed text and LaTeX math into natural-looking handwritten pages using your own handwriting captured from printable A4 guide sheets.

## Overview

- **Real handwriting synthesis:** Extract multiple variations per character from scanned A4 guide sheets (*Portuguese (PT-BR)*, *English (EN)*, *Spanish (ES)*, *Russian (RU)*, and *Math & Physics*) so repeated letters never look identical.
- **Automatic guide sheet detection (OMR):** New guide sheets carry an OMR marker at the top that automatically identifies the sheet type/language and page order (even when scanned out of order), eliminating manual `layout*.json` selection (manual selection remains available as a fallback for older sheets or low-quality scans).
- **LaTeX math support:** Render fractions (`\frac`), roots (`\sqrt`), integrals (`\int`, `\iint`, `\iiint`, `\oint`), vectors (`\vec`), Greek/math symbols, and centered `$$...$$` equation blocks.
- **Paper ruling & custom sheet detection:** Choose built-in ruled presets in millimeters (`6 mm`, `7 mm`, `8 mm`, `10 mm`, or blank) or import your own custom PDF/image sheet (`Custom Sheet (PDF/Img)`) with automatic line and grid detection.
- **Human rhythm & scanned sheet mode:** Add organic baseline/spacing jitter, switch ink colors (`Black`, `Blue`, `Red`), clean AI-formatted text (`Clean AI text`), and apply realistic scan finishing.
- **Visual glyph inspector:** Inspect character coverage (`PT-BR`, `EN`, `ES`, `RU`, and `Mathematics`) in **My Handwriting**, fine-tune baseline offsets, remove unwanted variations, and manage multiple handwriting profiles.
- **Desktop usability & interface:**
  - **Drag-and-drop:** Drop `.hwpy` project files on any tab, scanned PDFs/images/`layout*.json` on **Guide Sheet & Scan**, and custom background sheets (PDF/image) on **Write**.
  - **Draggable splitter:** Resize between the editor and preview panels (double-click to reset to 50%; width preference is saved automatically).
  - **Update checker:** Automatic and manual checks for new releases via GitHub Releases (`MKDV13/handwrite-py`).
  - **Windows Desktop shortcut & safe persistence:** One-click button in **Settings** to create `HandwritePy.lnk` on the Desktop, plus safe data persistence in `%LOCALAPPDATA%\HandwritePy` in standalone executable mode.
- **Projects & localization:** Save and reopen `.hwpy` project files, switch the UI language between `PT-BR`, `EN`, `ES`, and `RU`, and choose `System`, `Light`, or `Dark` themes.

## Try It Immediately with the Built-in `Demo` Profile

A read-only **Demo** profile (`assets/demo_profile/`) is included so you can preview and export handwritten PDFs right away without scanning anything first.

### Run from Source (Windows)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install pywebview
python main.py
```

1. Launch the app (`python main.py`).
2. Keep **Demo** selected in the profile selector.
3. Type text or insert LaTeX formulas in **Write**, click **Update preview**, and export to PDF via **Export PDF**.

## Quick Workflow

1. **Generate Guide Sheet:** Open **Guide Sheet & Scan**, choose a sheet type (*Portuguese (PT-BR)*, *English (EN)*, *Spanish (ES)*, *Russian (RU)*, or *Math & Physics*), set the number of variations per character, and generate the A4 PDF (with the top OMR marker; a `layout*.json` fallback file is also saved alongside it).
2. **Fill & Scan:** Print the guide sheet, write inside the boxes with a dark pen, and scan or photograph the pages.
3. **Import & Extract:** Select or drag-and-drop the scanned PDF/images (even if pages are out of order)—the top **OMR marker** automatically identifies the sheet type/language and page order without manually selecting `layout*.json`. Choose a destination profile and click **Extract Glyphs** (manual `layout*.json` selection remains available as a fallback for older sheets or low-quality scans).
4. **Write & Export PDF:** Switch to **Write**, pick your profile and paper ruling (or drag-and-drop a custom background sheet), adjust the editor/preview divider as needed, preview the rendered pages, and click **Export PDF**.

## Guide Sheet Filling Guide (Avoiding Mistakes)

Following a few simple rules when printing, filling, and scanning your guide sheets prevents extraction errors and keeps lookalike glyphs clearly separated.

### Practical Filling & Scanning Rules

- **Ink & paper:** Use a dark ballpoint or felt-tip/fineliner pen (**black** or **dark blue**) on plain white paper for high contrast. Avoid pencils, light highlighters, or textured/colored paper.
- **Box boundaries & dashed baseline:** Write each character inside its cell **without touching the inner borders**, aligning letters and symbols to the **dashed baseline** inside each box (descenders such as `g`, `j`, `p`, `q`, `y`, and `,` extend slightly below the dashed line).
- **Keep fiducial & OMR markers intact:** Never scribble over, crease, fold, crop, or cover the **4 black square corner markers (fiducials)** or the **top OMR marker**—automatic alignment and sheet/page detection rely on them to straighten the page, identify the sheet type, and locate every cell accurately.
- **Scanning & automatic detection (`layout*.json` fallback):** Scan at **300 DPI** (or take a well-lit, straight, overhead photo without shadows or glare). With new OMR guide sheets, manual `layout*.json` selection is not required and pages can be scanned in any order (just avoid mixing different sheet types in the same batch). For older sheets (without the OMR marker) or low-quality scans, select the exact matching `layout*.json` file manually as a fallback.

### Commonly Confused Characters

| Category | Characters to Watch | Tips to Avoid Confusion |
| --- | --- | --- |
| **Lookalike letters & digits** | `0` vs `O` vs `o`<br>`1` vs `I` vs `l` | Keep `0` narrower (or slashed) than round `O`, and size `o` smaller on the baseline. Give `1` a clear top serif/base or keep `I` with horizontal bars and `l` taller than lowercase letters. |
| **Same-shape upper/lowercase** | `S`/`s`, `C`/`c`, `V`/`v`, `W`/`w`, `X`/`x`, `Z`/`z`, `P`/`p`, `K`/`k` | Differentiate them primarily by **height relative to the dashed baseline** (uppercase tall, lowercase at x-height; for `p`, extend the stem below the dashed baseline). |
| **Ordinals & degree sign** | `ª` (`1ª`), `º` (`1º`) vs `°` (`90°`) | `ª` (feminine ordinal) and `º` (masculine ordinal) sit high as small superscript letters (optionally underlined), while `°` (degree) is a clean small open circle near the top. |
| **Punctuation & dashes** | `-` vs `–`<br>`,` vs `'`<br>`:` vs `;`<br>`¿` and `¡` | Draw `-` (hyphen) noticeably shorter than `–` (en dash). Place `,` (comma) **on/below the dashed baseline** and `'` (apostrophe) **near the top**. Clearly distinguish the bottom dot in `:` from the curved tail in `;`. For Spanish, `¿` and `¡` are inverted opening marks (dot/curve at the top, extending slightly lower). |
| **Special & math symbols** | `*`, `#`, `&`, `@`<br>`×` vs `x`, `−` vs `-`<br>`α`, `β`, `γ`, `π`, `θ`, `Δ`, `Σ` | Keep `*` (asterisk), `#` (hash), `&` (ampersand), and `@` (at sign) crisp and centered inside the cell. In **Math & Physics** sheets, draw `×` (multiplication) centered and symmetric—distinct from cursive/lowercase `x`—and `−` (math minus) slightly wider and vertically centered compared to hyphen `-`. Keep Greek letters (`α`, `β`, `γ`, `π`, `θ`, `Δ`, `Σ`) distinct from Latin lookalikes (`a`, `B`, `y`, `n`, `0`, `A`, `E`). |

> **Note on Russian (RU) vs. Latin alphabet:** HandwritePy identifies every glyph by its distinct Unicode code point (`U+XXXX`). Visually similar letters across Latin and Cyrillic—such as `A`/`А`, `B`/`В`, `C`/`С`, `E`/`Е`, `H`/`Н`, `K`/`К`, `M`/`М`, `O`/`О`, `P`/`Р`, `T`/`Т`, `X`/`Х`, `a`/`а`, `e`/`е`, `o`/`о`, `p`/`р`, `c`/`с`, `y`/`у`, and `x`/`х`—are **not** shared and occupy their own dedicated cells when you generate a Russian guide sheet. Fill every cell shown on the Russian sheet even if it looks identical to a Latin letter you already filled on another sheet.

## Limitations & Tips

HandwritePy renders text from individual glyphs, delivering the most realistic results with **print (block) or semi-cursive handwriting** rather than fully connected cursive script.

## Download & Windows Executable (`.exe`)

Download the portable `HandwritePy.exe` directly from [GitHub Releases](https://github.com/MKDV13/handwrite-py/releases/latest). In standalone executable mode, profiles and settings are safely persisted in `%LOCALAPPDATA%\HandwritePy`, you can create a Desktop shortcut (`HandwritePy.lnk`) directly from **Settings**, and the app checks for updates automatically or manually via GitHub Releases (`MKDV13/handwrite-py`).

> **Windows SmartScreen notice:** The portable `HandwritePy.exe` is not signed with a paid code-signing certificate, so on first launch Windows SmartScreen may display *"Windows protected your PC"*. Click **More info → Run anyway** to run the application.

### Building the Executable Locally

Make sure `pyinstaller` and `pywebview` are installed in your `.venv`, then run:

```bat
build_exe.bat
```

The standalone executable is generated at `dist\HandwritePy.exe` with `ui/` and `assets/demo_profile/` bundled.

## Running Tests

```powershell
pytest tests -q
```

## Privacy Notice

Never commit your personal handwriting glyphs, scans, generated PDFs, or project files to a public repository. `.gitignore` already excludes `glifos/`, `perfis/`, `fotos/`, `scans/`, `saida/`, `*.pdf`, `*.hwpy`, and loose root images while keeping `assets/demo_profile/` tracked.
