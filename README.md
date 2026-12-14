# HandwritePy v1.0

[Leia em Português (PT-BR)](README.pt-BR.md)

**HandwritePy** is a desktop application that turns typed text and LaTeX math into natural-looking handwritten pages using your own handwriting captured from printable A4 guide sheets.

## Overview

- **Real handwriting synthesis:** Extract multiple variations per character from scanned A4 guide sheets (`PT-BR Text` and `Math & Physics`) so repeated letters never look identical.
- **LaTeX math support:** Render fractions (`\frac`), roots (`\sqrt`), integrals (`\int`, `\iint`, `\iiint`, `\oint`), vectors (`\vec`), Greek/math symbols, and centered `$$...$$` equation blocks.
- **Paper ruling & custom sheet detection:** Choose built-in ruled presets in millimeters (`6 mm`, `7 mm`, `8 mm`, `10 mm`, or blank) or import your own custom PDF/image sheet with automatic line detection.
- **Human rhythm & scanned sheet mode:** Add organic baseline/spacing jitter, switch ink colors (`Black`, `Blue`, `Red`), clean AI-formatted text, and apply realistic scan finishing.
- **Visual glyph inspector:** Inspect character coverage (`PT-BR Text` and `Mathematics`), fine-tune baseline offsets, remove unwanted variations, and manage multiple handwriting profiles.
- **Projects & localization:** Save and reopen `.hwpy` project files, switch between `PT-BR` and `EN`, and choose `System`, `Light`, or `Dark` themes.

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

1. **Generate Guide Sheet:** Open **Guide Sheet & Scan**, choose *Standard PT-BR Text* or *Math & Physics*, set the number of variations per character, and generate the A4 PDF (`layout.json` is saved alongside it).
2. **Fill & Scan:** Print the guide sheet, write inside the boxes with a dark pen, and scan or photograph the pages.
3. **Import & Extract:** Select the scanned PDF/images and the matching `layout.json`, choose a destination profile, and click **Extract Glyphs**.
4. **Write & Export PDF:** Switch to **Write**, pick your profile and paper ruling, preview the rendered pages, and click **Export PDF**.

## Building the Windows Executable (`.exe`)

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
