<div align="center">

<img src="../assets/icon.png" alt="HandwritePy" width="72" />

# HandwritePy

Aplicación de escritorio que transforma texto escrito y expresiones LaTeX en páginas manuscritas realistas utilizando tu propia caligrafía capturada en hojas-guía A4 imprimibles.

[![Versión](https://img.shields.io/badge/versión-v1.5.3-2563EB?style=flat-square)](https://mkdv.itch.io/handwritepy)
[![Licencia](https://img.shields.io/badge/licencia-Source--Available-6F42C1?style=flat-square)](../LICENSE)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![UI](https://img.shields.io/badge/UI-pywebview-0F766E?style=flat-square)
![Stack](https://img.shields.io/badge/Stack-OpenCV%20%C2%B7%20Pillow%20%C2%B7%20ReportLab%20%C2%B7%20pypdf%20%C2%B7%20pypdfium2-4B5563?style=flat-square)

[🇧🇷 Português](../README.md) · [🇺🇸 English](README.en.md) · 🇪🇸 **Español** · [🇫🇷 Français](README.fr.md) · [🇷🇺 Русский](README.ru.md)

[Descripción General](#descripción-general) · [Recursos y Módulos](#recursos-y-módulos) · [Instalación e Inicio Rápido](#instalación-e-inicio-rápido) · [Hojas-Guía](#flujo-rápido-y-llenado-de-hojas-guía) · [Ejecutable y Privacidad](#ejecutable-de-windows-y-privacidad) · [Referencia Técnica](#referencia-técnica) · [Créditos y Licencia](#créditos-y-licencia)

</div>

## Descripción General

**HandwritePy** convierte texto UTF-8 y fórmulas matemáticas en LaTeX en páginas A4 con aspecto manuscrito natural, generadas a partir de múltiples variaciones de tu propia letra extraídas de hojas-guía impresas y escaneadas.

Aspectos destacados:

- **Cinco idiomas completos:** hojas-guía e interfaz en portugués (PT-BR), inglés (EN), español (ES), ruso (RU) y francés (FR); el perfil `Demo` tiene una cobertura FR del **100%**.
- **Síntesis de caligrafía real:** extrae múltiples variaciones por carácter desde hojas-guía A4 escaneadas para evitar la repetición mecánica. También puedes capturar glifos directamente con el **Digital Pad** nativo, usando ratón, tacto o lápiz digital.
- **Detección automática de hoja-guía (OMR):** las nuevas hojas-guía incluyen un marcador OMR en la parte superior que identifica automáticamente el tipo/idioma y el orden de las páginas (incluso si se escanean desordenadas), evitando la selección manual de `layout*.json` (la selección manual sigue disponible como respaldo para hojas antiguas o escaneos de baja calidad). La compatibilidad retroactiva reserva el código `6` para las hojas `all_v1` antiguas (v1.0.x, sin FR); las hojas `all` de v1.1.0 incluyen FR y usan el código `8`.
- **Soporte de LaTeX Nivel 3:** renderiza matrices, sistemas, entornos `align`/`align*` y `\boxed`, además de fracciones (`\frac`), raíces (`\sqrt`), integrales, sumatorios, productorios, vectores y símbolos matemáticos/griegos.
- **Formato inline y figuras integradas:** usa resaltado `[hl]...[/hl]`, subrayado `[u]...[/u]`, tachado `[s]...[/s]` y figuras independientes como `[img:nombre|largura=70%|legenda=...]`.
- **Modo para rellenar PDF (PDF Regions), Artbooks y Estudio de Cómics:** carga uno o múltiples PDFs/imágenes en un documento unificado (hasta `200` páginas), gestiona páginas con la barra de miniaturas arrastrable (reordenar, añadir y eliminar), dibuja regiones con alineación horizontal/vertical y usa herramientas de cómic: globos `Rectángulo`, `Redondeado` y `Óvalo/Elipse` (con ajuste de línea elíptico), relleno (`0–25%`), rotación libre (`-180°` a `+180°`), contorno/halo (`0–12 px` + color hex), autoajuste de escala, `4` presets integrados (*Diálogo (Globo oval)*, *Susurro (Pequeño)*, *SFX / Texto sobre arte*, *Leyenda / Narrativa*) y hasta `32` presets personalizados guardados en `.hwpy`.
- **Tamaños de página, ajustes por página e imposición en cuadernillo:** elige presets físicos (`Original`, `A4`, `A5`, `B5` Manga/Artbook `176 × 250 mm`, `Cómic US` `170 × 260 mm`, `Cuadrado 21` `210 × 210 mm`, `A3`, `Carta`, `Oficio` y `Personalizado` de `50` a `600 mm`), orientación `Vertical`/`Horizontal` y ajuste `Contener`/`Cubrir`/`Estirar`; aplica ajustes no destructivos por página (rotación `0°`/`90°`/`180°`/`270°`, anulación de ajuste, recorte de bordes `0–45%` y limpieza de escaneo con puntos blanco/negro, escala de grises y eliminación de ruido); y exporta como **cuadernillo 2-up** vectorial en lectura occidental (`LTR`) o manga (`RTL`) con tamaño de hoja configurable (`Auto`, `A4 Horizontal`, `A3 Horizontal`, `Carta Horizontal`), posición de páginas en blanco y marcas sutiles de doblez.
- **Exportación sin pérdida y múltiples formatos:** elige entre `Original / Sin pérdida` (conserva PDFs vectoriales vía pypdf y pypdfium2 con rasterización en 1 paso), `Imprenta / Manga (600 DPI)`, `Estándar (300 DPI)` y `Web / Discord (200 DPI)`; controla el alcance del efecto escaneado (`Solo en la tinta` para preservar el arte original o `Página completa`); y exporta en **PDF**, secuencia numerada de **PNGs** o **CBZ** (Comic Book ZIP).
- **Microvariación procedural:** `--micro-variacao` controla pequeñas variaciones en los glifos para reducir la apariencia repetitiva.
- **Rayados en mm y detección en hojas personalizadas:** elige rayados predefinidos (`6 mm`, `7 mm`, `8 mm`, `10 mm` o `Sin rayado`) o importa tu propia hoja en PDF/imagen (`Hoja personalizada (PDF/Img)`) con detección automática de líneas y márgenes útiles.
- **Ritmo humano y modo hoja escaneada:** añade variación orgánica de línea base y espaciado, alterna colores de tinta (`Negra`, `Azul`, `Roja` o hexadecimal personalizada), limpia formato de texto generado por IA (`Limpiar texto de IA`) y aplica un acabado realista de escaneo (papel blanco roto, textura y micro-rotación).
- **Inspector visual de glifos:** revisa en **Mi Caligrafía** la cobertura de caracteres (`PT-BR`, `EN`, `ES`, `RU`, `FR` y `Matemáticas`), ajusta la línea base por carácter, elimina variaciones no deseadas y gestiona múltiples perfiles.
- **Usabilidad de escritorio:**
  - **Arrastrar y soltar (drag-and-drop):** suelta archivos de proyecto `.hwpy` en cualquier pestaña, PDFs/imágenes/`layout*.json` en **Hoja-Guía & Escaneo** y hojas de fondo personalizadas (PDF/imagen) en **Escribir**.
  - **Divisor arrastrable:** redimensiona los paneles del editor y la vista previa entre `28%` y `72%` (doble clic para restablecer al `50%`; la preferencia se guarda automáticamente).
  - **Comprobador de actualizaciones:** las versiones de la tienda comprueban si hay una versión nueva y redirigen a la página oficial de itch.io; también se puede actualizar mediante la aplicación de itch.
  - **Acceso directo en Windows y persistencia segura:** botón en **Configuración** para crear `HandwritePy.lnk` en el Escritorio y persistencia segura en `%LOCALAPPDATA%\HandwritePy` en modo ejecutable.
- **Proyectos e idiomas:** guarda y vuelve a abrir proyectos `.hwpy`, cambia el idioma de la interfaz entre `PT-BR`, `EN`, `ES`, `RU` y `FR`, y elige entre los temas `Sistema`, `Claro` u `Oscuro`.

> [!IMPORTANT]
> **HandwritePy** trabaja con glifos individuales, ofreciendo resultados más realistas con **letra de imprenta (de molde) o semicursiva**, y no con cursiva totalmente conectada. Al rellenar y escanear las hojas-guía, conserva intactos los **4 marcadores fiduciales en las esquinas** y el **marcador OMR superior** para garantizar la alineación y la detección automática de las páginas.

## Recursos y Módulos

### Módulos y scripts principales

| Archivo / Módulo | Función en el proyecto | Interfaz / Punto de entrada |
| --- | --- | --- |
| [main.py](../main.py) | Aplicación de escritorio principal (`v1.5.3`) mediante `pywebview` con 4 pestañas: **Escribir**, **Mi Caligrafía**, **Hoja-Guía & Escaneo** y **Configuración** | GUI de escritorio (`python main.py`) |
| [src/handwrite/bridge.py](../src/handwrite/bridge.py) | Puente `HandwriteBridge` (`js_api` de `pywebview`): vistas previas, exportación PDF/cuadernillo/PNG/CBZ continua o por regiones, ajustes por página, captura digital de glifos, drag-and-drop, divisor, acceso directo de Windows y comprobador de actualizaciones | API interna |
| [src/handwrite/updater.py](../src/handwrite/updater.py) | Las versiones de la tienda comprueban si hay versiones nuevas y dirigen a la página oficial de itch.io o a la aplicación de itch | API interna |
| [src/handwrite/sheets.py](../src/handwrite/sheets.py) · [gerar_folha.py](../gerar_folha.py) | Generación de hojas-guía A4 en PDF con fiduciales, barra OMR superior y `layout*.json` de respaldo | CLI y API |
| [src/handwrite/extractor.py](../src/handwrite/extractor.py) · [extrair_glifos.py](../extrair_glifos.py) | Normalización de iluminación, detección de fiduciales y OMR, rectificación proyectiva y extracción de glifos RGBA + `metadados.json` | CLI y API |
| [src/handwrite/renderer.py](../src/handwrite/renderer.py) · [renderizar_texto.py](../renderizar_texto.py) | Composición manuscrita, microvariación procedural, resaltado/subrayado/tachado inline, figuras integradas, tamaños físicos de página y exportación PDF/PNG sin pérdida vía pypdf y pypdfium2 | CLI y API |
| [src/handwrite/artbook.py](../src/handwrite/artbook.py) | Imposición en cuadernillo 2-up (`LTR`/`RTL`) y ajustes no destructivos por página (rotación, recorte y limpieza de escaneo) | API interna |
| [src/handwrite/comics.py](../src/handwrite/comics.py) | Herramientas de estudio de cómics: globos elípticos/redondeados, contorno/halo, rotación libre, presets de región y exportación PNG/CBZ | API interna |
| [src/handwrite/markup.py](../src/handwrite/markup.py) | Parser de formato inline (`[hl]`, `[u]`, `[s]`) y bloques de figuras `[img:...]` | API interna |
| [src/handwrite/latex.py](../src/handwrite/latex.py) | Parser y tokenizador LaTeX Nivel 3, con matrices, sistemas, `align`/`align*` y `\boxed` | API interna |
| [src/handwrite/paper.py](../src/handwrite/paper.py) | Rayados A4, presets físicos de página, conversión DPI/mm, montaje/edición multipágina de PDFs/imágenes, perfiles de calidad y detección de hoja personalizada | API interna |
| [src/handwrite/scanner.py](../src/handwrite/scanner.py) | Acabado visual de hoja escaneada (página completa o solo en la tinta, con absorción, textura y micro-rotación) | API interna |
| [src/handwrite/profiles.py](../src/handwrite/profiles.py) | Gestión de perfiles (creación, clonación, eliminación de variaciones, ajuste de línea base, escritura atómica y resolución de carpeta escribible) | API interna |
| [src/handwrite/projects.py](../src/handwrite/projects.py) | Lectura/escritura de proyectos `.hwpy` (esquema `1.0`) y limpieza de texto (`limpar_texto_ia`) | API interna |
| [scripts/gerar_demo_profile.py](../scripts/gerar_demo_profile.py) | Generador del perfil sintético de solo lectura `Demo` en `assets/demo_profile/` | Script utilitario |
| [ui/js/digital_pad.js](../ui/js/digital_pad.js) | Captura nativa de glifos con Digital Pad | Módulo UI / frontend |
| [ui/js/pdf_regions.js](../ui/js/pdf_regions.js) | Edición y relleno de regiones PDF, barra de miniaturas, ajustes por página, cuadernillo y herramientas de cómic | Módulo UI / frontend |

### Formatos, rayados y opciones soportadas

| Categoría | Valores soportados | Notas |
| --- | --- | --- |
| **Conjuntos de hoja-guía** | `pt` / `texto` (PT-BR), `en`, `es`, `ru`, `fr`, `matematica` / `math`, `all` | Valor por defecto en CLI: `texto` (PT-BR); variaciones por defecto: `3` por carácter |
| **Rayados integrados** | `6 mm` (*Compacto*), `7 mm` (*Universitario*, por defecto), `8 mm` (*Amplio*), `10 mm` (*Extra amplio*), `Sin rayado` | Más modo `Hoja personalizada (PDF/Img)` con detección automática |
| **Archivos de escaneo / fondo** | `.pdf`, `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tif`, `.tiff` | Hasta `50 MiB` por archivo y hasta `64` archivos por soltura en drag-and-drop |
| **Proyectos y layouts** | `.hwpy` (proyectos), `layout*.json` (respaldo manual de hoja-guía) | `.hwpy` se puede soltar en cualquier pestaña |
| **Colores rápidos de tinta** | `Negra` (`#141414`), `Azul`, `Roja` | También acepta hexadecimal `#RGB` o `#RRGGBB` (`--cor` en CLI) |
| **Idiomas de la interfaz** | `PT-BR`, `EN`, `ES`, `RU`, `FR` | Temas: `Sistema`, `Claro` y `Oscuro` |
| **Tamaños físicos de página** | `original`, `a4` (`210 × 297 mm`), `a5` (`148 × 210 mm`), `b5` (`176 × 250 mm`), `comic_us` (`170 × 260 mm`), `square_21` (`210 × 210 mm`), `a3` (`297 × 420 mm`), `letter` (`215,9 × 279,4 mm`), `legal` (`215,9 × 355,6 mm`), `custom` (`50–600 mm`) | Orientación `portrait`/`landscape` y ajuste `contain`/`cover`/`stretch` |
| **Calidad y formatos de exportación** | `PDF` (estándar o cuadernillo 2-up `LTR`/`RTL`), `PNG` (secuencia numerada), `CBZ` (Comic Book ZIP) | Perfiles `lossless` (por defecto), `print_600` (`600 DPI`), `standard_300` (`300 DPI`) y `web` (`200 DPI`); efecto escaneado `ink_only` o `full_page` |

## Instalación e Inicio Rápido

### Requisitos previos

- **Python 3.10+**
- En Windows, **Microsoft Edge WebView2 Runtime** (necesario para `pywebview`; normalmente viene preinstalado en Windows 10/11).
- Las dependencias de ejecución están en [requirements.txt](../requirements.txt): `opencv-python-headless`, `pillow`, `reportlab`, `pypdf`, `pypdfium2`, `numpy` y `pywebview`; las herramientas de desarrollo y pruebas están en [requirements-dev.txt](../requirements-dev.txt).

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
> Para probarlo al instante sin escanear ninguna hoja, mantén seleccionado el perfil de solo lectura **Demo** integrado ([assets/demo_profile/metadados.json](../assets/demo_profile/metadados.json) — **267 caracteres**, **534 variaciones** y cobertura del **100%** en PT-BR (104/104), EN (78/78), ES (96/96), RU (92/92), FR (114/114) y Matemáticas (69/69)). Escribe texto o ecuaciones LaTeX en **Escribir**, haz clic en **Actualizar vista** y guarda con **Exportar PDF**.

### Ejemplos rápidos por CLI

Los wrappers de la raíz exponen el pipeline directamente en terminal (usa `python` en lugar de `.venv\Scripts\python.exe` en Linux/macOS):

```cmd
REM 1. Generar hoja-guía A4 (PT-BR) con 3 variaciones por carácter + layout JSON de respaldo
.venv\Scripts\python.exe gerar_folha.py --tipo pt --variacoes 3 --pdf saida/folha_guia_pt.pdf --layout saida/layout_pt.json

REM Generar una hoja-guía completa en francés
.venv\Scripts\python.exe gerar_folha.py --tipo fr --variacoes 3 --pdf saida/folha_guia_fr.pdf --layout saida/layout_fr.json

REM 2. Extraer glifos RGBA de páginas escaneadas a una carpeta de salida
.venv\Scripts\python.exe extrair_glifos.py --imagens fotos/pagina1.png fotos/pagina2.png --layout saida/layout_pt.json --saida glifos

REM 3. Renderizar un archivo .txt UTF-8 con rayado de 7 mm, LaTeX, ritmo humano y efecto escaneado
.venv\Scripts\python.exe renderizar_texto.py --texto entrada.txt --glifos assets/demo_profile --pasta-imagens figuras --pauta --pauta-mm 7 --cor "#141414" --latex --ritmo-humano --micro-variacao 0.5 --escaneado --saida saida/documento.pdf
```

## Flujo Rápido y Llenado de Hojas-Guía

### Los 4 pasos

1. **Generar hoja-guía:** abre **Hoja-Guía & Escaneo**, elige el tipo de hoja (*Portugués (PT-BR)*, *Inglés (EN)*, *Español (ES)*, *Ruso (RU)*, *Francés (FR)* o *Matemáticas y Física*), define el número de variaciones por carácter y genera el PDF A4 (con marcador OMR superior; también se guarda un archivo `layout*.json` de respaldo).
2. **Rellenar y escanear:** imprime la hoja-guía, escribe dentro de las casillas con un bolígrafo oscuro y escanea o fotografía las páginas.
3. **Importar y extraer:** selecciona o arrastra el PDF o las imágenes escaneadas (incluso desordenadas): el **marcador OMR** superior identifica automáticamente el tipo/idioma y el orden de las páginas sin elegir `layout*.json` manualmente. Elige el perfil de destino y haz clic en **Extraer Glifos** (la selección manual de `layout*.json` sigue disponible como respaldo para hojas antiguas o escaneos de baja calidad).
4. **Escribir y exportar PDF:** cambia a **Escribir**, selecciona tu perfil y rayado (o arrastra una hoja de fondo personalizada), ajusta el divisor entre editor y vista previa si lo deseas, revisa las páginas y haz clic en **Exportar PDF**.

### Reglas prácticas de llenado y escaneo

- **Tinta y papel:** usa bolígrafo o rotulador de punta fina oscuro (**negro** o **azul oscuro**) sobre papel blanco liso para lograr alto contraste. Evita lápices, rotuladores claros o papel texturizado/de color.
- **Límites de la celda y línea base discontinua:** escribe cada carácter **dentro de su casilla sin tocar los bordes internos**, alineando con la **línea base discontinua** (descendentes como `g`, `j`, `p`, `q`, `y` y `,` bajan ligeramente por debajo de ella).
- **Conserva intactos los marcadores fiduciales y OMR:** no taches, dobles, recortes ni cubras los **4 marcadores cuadrados negros de las esquinas (fiduciales)** ni el **marcador OMR superior**; la alineación automática y la detección de tipo/página dependen de ellos.
- **Escaneo y respaldo manual:** escanea a **300 DPI** (o toma una foto cenital recta, bien iluminada y sin sombras). Con las nuevas hojas-guía OMR puedes escanear las páginas en cualquier orden (evita mezclar tipos distintos en un mismo lote). Para hojas antiguas (sin OMR) o escaneos de baja calidad, elige manualmente el archivo `layout*.json` correspondiente.

### Caracteres que suelen confundirse

| Categoría | Caracteres a vigilar | Cómo diferenciarlos al rellenar |
| --- | --- | --- |
| **Letras y números parecidos** | `0` vs `O` vs `o`<br>`1` vs `I` vs `l` | Haz el `0` más estrecho (o barrado) que la `O` mayúscula y dibuja la `o` minúscula más pequeña sobre la línea base. Añade un trazo superior/base claro al `1`, mantén la `I` con barras horizontales y haz la `l` más alta que las minúsculas comunes. |
| **Mayúsculas y minúsculas de igual forma** | `S`/`s`, `C`/`c`, `V`/`v`, `W`/`w`, `X`/`x`, `Z`/`z`, `P`/`p`, `K`/`k` | Diferéncialas principalmente por la **altura respecto a la línea base discontinua** (mayúsculas altas, minúsculas a altura de `x`; en la `p`, prolonga el asta por debajo de la línea discontinua). |
| **Ordinales y signo de grado** | `ª` (`1ª`), `º` (`1º`) vs `°` (`90°`) | `ª` y `º` van elevados como pequeñas letras en superíndice (opcionalmente subrayadas), mientras que `°` (grado) es un pequeño círculo abierto limpio en la parte superior. |
| **Puntuación y guiones** | `-` vs `–`<br>`,` vs `'`<br>`:` vs `;`<br>`¿` y `¡` | Dibuja `-` (guion) visiblemente más corto que `–` (semirraya). Coloca `,` **sobre/debajo de la línea base** y `'` **arriba**. Distingue el punto inferior de `:` frente a la cola curva de `;`. En español, `¿` y `¡` son signos invertidos usados al inicio de la frase. |
| **Símbolos especiales y matemáticos** | `*`, `#`, `&`, `@`<br>`×` vs `x`, `−` vs `-`<br>`α`, `β`, `γ`, `π`, `θ`, `Δ`, `Σ` | Mantén `*`, `#`, `&` y `@` nítidos y centrados. En **Matemáticas y Física**, dibuja `×` centrado y simétrico (distinto de `x`) y `−` algo más ancho y centrado verticalmente frente al guion `-`. Diferencia las letras griegas (`α`, `β`, `γ`, `π`, `θ`, `Δ`, `Σ`) de las latinas parecidas (`a`, `B`, `y`, `n`, `0`, `A`, `E`). |

> [!NOTE]
> **Ruso (RU) frente al alfabeto latino:** HandwritePy identifica cada glifo por su código Unicode distinto (`U+XXXX`). Las letras visualmente similares entre el alfabeto latino y el cirílico —como `A`/`А`, `B`/`В`, `C`/`С`, `E`/`Е`, `H`/`Н`, `K`/`К`, `M`/`М`, `O`/`О`, `P`/`Р`, `T`/`Т`, `X`/`Х`, `a`/`а`, `e`/`е`, `o`/`о`, `p`/`р`, `c`/`с`, `y`/`у` y `x`/`х`— **no** se comparten y ocupan sus propias casillas en la hoja-guía en ruso. Rellena todas las casillas de la hoja en ruso aunque parezcan idénticas a letras latinas.

## Ejecutable de Windows y Privacidad

El binario oficial listo para Windows está disponible exclusivamente en [itch.io](https://mkdv.itch.io/handwritepy). En el modo ejecutable independiente:

- Los perfiles y la configuración se guardan de forma segura en `%LOCALAPPDATA%\HandwritePy` (o en la carpeta del ejecutable en modo portátil si existen `portable.flag`, `.portable`, `perfis/`, `preferencias.json` o `glifos/metadados.json`).
- Puedes crear el acceso directo `HandwritePy.lnk` en el Escritorio directamente desde **Configuración**.
- Las versiones de la tienda comprueban si hay una versión nueva y redirigen a la página oficial de itch.io; también puedes actualizar mediante la aplicación de itch.

También puedes clonar el código fuente y ejecutarlo o compilarlo localmente para uso personal y no comercial conforme a la [licencia Source-Available](../LICENSE). El binario listo para usar puede activar Windows SmartScreen en el primer inicio; consulta el aviso siguiente.

> [!WARNING]
> **Aviso de Windows SmartScreen:** el ejecutable portátil `HandwritePy.exe` no cuenta con un certificado pago de firma de código. En la primera ejecución, Windows SmartScreen puede mostrar *"Windows protegió su PC"*. Haz clic en **Más información → Ejecutar de todas formas** para abrir la aplicación.

### Compilar el ejecutable localmente

Con `pyinstaller` y `pywebview` instalados en tu `.venv`, ejecuta [build_exe.bat](../build_exe.bat):

```bat
build_exe.bat
```

El script utiliza el archivo local `HandwritePy.spec` para generar `dist\HandwritePy.exe` con `ui/`, `assets/demo_profile/` y `assets/icon.ico` empaquetados (`assets/icon.png` se omite para reducir el ejecutable), genera el manifiesto `dist\SHA256SUMS.txt` y crea el acceso directo `HandwritePy.lnk` en el Escritorio.

### Privacidad

Nunca subas a un repositorio público tus carpetas personales de glifos, escaneos, PDFs generados ni archivos de proyecto. [.gitignore](../.gitignore) ya excluye `glifos/`, `perfis/`, `dropped_papers/`, `fotos/`, `scans/`, `saida/`, `entrada.txt`, `*.pdf`, `*.hwpy` e imágenes sueltas en la raíz, manteniendo rastreado únicamente `assets/demo_profile/`.

## Referencia Técnica

<details>
<summary>Arquitectura y Estructura del Repositorio</summary>

```text
handwrite-py/
├── README.md                        # Documentación principal (PT-BR)
├── docs/
│   ├── README.en.md                 # Traducción al inglés
│   ├── README.es.md                 # Traducción al español
│   ├── README.fr.md                 # Traducción al francés
│   └── README.ru.md                 # Traducción al ruso
├── main.py                          # Punto de entrada principal (pywebview)
├── gerar_folha.py                   # Wrapper CLI -> handwrite.sheets
├── extrair_glifos.py                # Wrapper CLI -> handwrite.extractor
├── renderizar_texto.py              # Wrapper CLI -> handwrite.renderer / latex / paper / scanner
├── build_exe.bat                    # Script de empaquetado PyInstaller (Windows)
├── LICENSE                          # EULA Source-Available
├── LICENSE-MIT-1.5.0.txt            # Licencia MIT histórica hasta v1.5.0
├── pyproject.toml                   # Configuración de ruff y pytest
├── requirements.txt                 # Dependencias de Python
├── requirements-dev.txt             # Dependencias de desarrollo y pruebas
├── HandwritePy.spec                 # Configuración de empaquetado PyInstaller
├── .gitignore                       # Reglas de privacidad y exclusiones
├── assets/
│   ├── icon.ico                     # Icono de Windows
│   ├── icon.png                     # Icono multiplataforma
│   └── demo_profile/                # Perfil Demo (267 chars / 534 variaciones; PT-BR 104/104, EN 78/78, ES 96/96, RU 92/92, FR 114/114, Matemáticas 69/69)
├── scripts/
│   ├── gerar_demo_profile.py        # Generador del perfil sintético Demo
│   └── bump_version.py              # Comprobación y actualización de anclas de versión
├── src/handwrite/
│   ├── __init__.py                  # Versión (1.5.3) y exportaciones públicas
│   ├── artbook.py                   # Cuadernillo 2-up (LTR/RTL) y ajustes no destructivos por página
│   ├── bridge.py                    # HandwriteBridge (js_api, DnD, split, updater)
│   ├── bridge_drops.py              # Drag-and-drop del puente
│   ├── bridge_figures.py            # Resolución de figuras del puente
│   ├── bridge_pdf_regions.py        # Exportación y relleno PDF por regiones
│   ├── bridge_updates.py            # Integración del comprobador de actualizaciones
│   ├── bridge_utils.py              # Utilidades compartidas del puente
│   ├── comics.py                    # Estudio de cómics (globos, halo, rotación, presets, PNG/CBZ)
│   ├── updater.py                   # Verificación SHA-256 y reemplazo atómico en Windows
│   ├── sheets.py                    # Hojas-guía A4, fiduciales y codificación OMR
│   ├── extractor.py                 # Rectificación proyectiva, OMR y extracción RGBA
│   ├── renderer.py                  # Renderizado A4 (PNG/PDF), ritmo y alineación
│   ├── renderer_compose.py          # Composición y paginación del renderizado
│   ├── renderer_items.py            # Preparación y selección de elementos de renderizado
│   ├── renderer_layout.py           # Diseño y posicionamiento del renderizado
│   ├── renderer_patches.py          # Parches de compatibilidad del renderizado
│   ├── renderer_pdf_regions.py      # Renderizado en regiones PDF
│   ├── markup.py                    # Resaltado, subrayado, tachado y bloques de figuras
│   ├── latex.py                     # Parser/tokenizador LaTeX Nivel 3
│   ├── latex_commands.py            # Comandos y handlers LaTeX
│   ├── logging_setup.py             # Configuración de logging rotativo UTF-8
│   ├── paper.py                     # Rayados A4 y detección de hoja personalizada
│   ├── scanner.py                   # Acabado de hoja escaneada (multiply/textura)
│   ├── profiles.py                  # Perfiles, escritura atómica y ruta escribible
│   └── projects.py                  # Proyectos .hwpy (esquema 1.0) y limpar_texto_ia
├── ui/
│   ├── index.html                   # Interfaz de 4 pestañas (Escribir, Mi Caligrafía, Hoja-Guía & Escaneo, Configuración)
│   ├── js/                          # app.js, digital_pad.js, dnd.js, editor.js, i18n.js, inspector.js, modals.js, pdf_regions.js, preview.js, project_io.js, settings.js, sheets.js
│   │   └── locales/                 # pt-BR.js, en.js, es.js, ru.js, fr.js
│   └── styles/                      # tokens.css y app.css
└── tests/
    ├── _i18n_helper.py              # Helper para extracción de diccionarios i18n
    ├── test_pipeline.py             # Prueba sintética de extremo a extremo
    ├── test_backend.py              # Perfiles, proyectos, Demo y HandwriteBridge
    ├── test_omr_autodetect.py       # Detección OMR, reordenamiento y respaldo manual
    ├── test_digital_pad.py          # Captura directa de glifos en Digital Pad
    ├── test_french_support.py       # Soporte FR, cobertura Demo y compatibilidad OMR
    ├── test_latex_level3.py         # Matrices, sistemas, align/align* y \boxed
    ├── test_highlights_and_figures.py # Marcado inline y bloques de figuras
    ├── test_pdf_regions.py          # Modo de relleno PDF por regiones
    ├── test_procedural_variation.py # Microvariación procedural y flag CLI
    ├── test_ui_dnd_split.py         # Divisor arrastrable, drag-and-drop y paridad i18n
    ├── test_updates.py              # Comprobador de actualizaciones y paridad i18n
    ├── test_audit_lote1.py          # Regresión y concurrencia (auditoría Lote 1)
    ├── test_audit_lote2.py          # Regresión e integración (auditoría Lote 2)
    ├── test_bump_version.py         # Consistencia y actualización de anclas de versión
    ├── test_latex_tokenizer.py      # Handlers del tokenizador LaTeX y degradación segura
    ├── test_logging_setup.py        # Logging rotativo UTF-8 y hooks de excepciones
    ├── test_renderer_compose.py     # Paginación, box mode y orden de capas
    ├── test_renderer_items.py       # Selección de glifos y preparación de tokens
    ├── test_safe_port.py            # Puertos restringidos WHATWG/Chromium y drop nativo
    ├── test_updater.py              # Staging, verificación SHA-256 y puente del updater
    ├── test_page_sizing_and_artbook.py # Presets físicos, DPI/mm y edición multipágina
    ├── test_export_quality_lossless.py # Exportación lossless pypdf/pypdfium2 y tinta escaneada
    ├── test_artbook_lote_b.py       # Cuadernillo 2-up, ajustes por página y miniaturas
    └── test_comics_lote_c.py        # Globos, halo, rotación, presets y PNG/CBZ
```

Flujo de escritorio: el frontend estático en `ui/` (`PT-BR`, `EN`, `ES`, `RU`, `FR`) se comunica mediante `pywebview` (`js_api`) con `HandwriteBridge` en [src/handwrite/bridge.py](../src/handwrite/bridge.py), que coordina los módulos de [src/handwrite/](../src/handwrite/__init__.py) usando un servidor HTTP local integrado (`http_server=True`).

</details>

<details>
<summary>Detalles Técnicos, Parámetros CLI y Flujo Interno</summary>

### Hoja-guía A4, fiduciales y especificación OMR

- **Dimensiones:** A4 (`210 × 297 mm`), resolución canónica `2480 × 3508 px` (`300 DPI`), cuadrícula `9 × 12` celdas.
- **Fiduciales:** 4 cuadrados negros de `10 × 10 mm` en las esquinas (`[15, 15]`, `[195, 15]`, `[195, 282]`, `[15, 282]` mm).
- **Barra OMR superior (`14` celdas):** `1` celda de calibración negra + `4` bits de tipo de hoja (`1=pt-BR`, `2=en`, `3=es`, `4=ru`, `5=matematica`, `6=all_v1` heredado sin FR, `7=fr`, `8=all` de v1.1.0 con FR) + `4` bits de índice de página + `4` bits de checksum (`XOR 0xA`) + `1` celda de calibración blanca.

### Pipeline interno de extracción y renderizado

1. **Extracción ([src/handwrite/extractor.py](../src/handwrite/extractor.py)):** normalización de iluminación dividiendo por el fondo local estimado → detección de 4 fiduciales y centro proyectivo por intersección de diagonales → rectificación homográfica a `2480 × 3508 px` → lectura opcional de la barra OMR → extracción del canal alfa por celda con filtrado de ruido y cálculo de `baseline_offset` → escritura atómica de `metadados.json` protegida por lock reentrante por perfil.
2. **Renderizado y exportación ([src/handwrite/renderer.py](../src/handwrite/renderer.py), [src/handwrite/latex.py](../src/handwrite/latex.py), [src/handwrite/paper.py](../src/handwrite/paper.py), [src/handwrite/scanner.py](../src/handwrite/scanner.py), [src/handwrite/artbook.py](../src/handwrite/artbook.py), [src/handwrite/comics.py](../src/handwrite/comics.py)):** LaTeX Nivel 3 (matrices, sistemas, `align`/`align*`, `\boxed`), marcado inline (`[hl]`, `[u]`, `[s]`) y figuras `[img:...]` → ajuste de línea con ritmo humano y microvariación procedural (o ajuste elíptico para globos en `PDF Regions`) → composición sobre rayado A4, tamaño físico configurado u hoja personalizada con ajustes no destructivos por página → efecto escaneado opcional (`ink_only` para preservar el arte o `full_page`) → exportación PDF sin pérdida vía pypdf y pypdfium2 (con imposición de cuadernillo 2-up `LTR`/`RTL` opcional), PNGs numerados o CBZ.

### Parámetros CLI reales

| Script | Flag | Descripción / Valor por defecto |
| --- | --- | --- |
| `gerar_folha.py` | `--tipo` | `texto`, `pt` (por defecto), `en`, `es`, `ru`, `fr`, `matematica`, `math`, `all` |
| `gerar_folha.py` | `--pdf` | Ruta del PDF de salida (por defecto: `saida/folha_guia.pdf` o `saida/folha_guia_<tipo>.pdf`) |
| `gerar_folha.py` | `--layout` | Ruta del JSON de layout (por defecto: `saida/layout.json` o `saida/layout_<tipo>.json`) |
| `gerar_folha.py` | `--variacoes` | Número de variaciones por carácter (por defecto: `3`) |
| `extrair_glifos.py` | `--imagens` | Obligatorio — lista ordenada de imágenes (JPG/PNG) de las páginas |
| `extrair_glifos.py` | `--layout` | Ruta de `layout.json` (por defecto: `saida/layout.json`) |
| `extrair_glifos.py` | `--saida` | Carpeta de salida para glifos y `metadados.json` (por defecto: `glifos`) |
| `extrair_glifos.py` | `--acumular` | Acumula nuevas variaciones conservando glifos existentes |
| `renderizar_texto.py` | `--texto` | Obligatorio — archivo `.txt` UTF-8 de entrada |
| `renderizar_texto.py` | `--glifos` | Carpeta del perfil con `metadados.json` (por defecto: `glifos`) |
| `renderizar_texto.py` | `--pasta-imagens` | Carpeta permitida para resolver etiquetas de figuras `[img:...]` independientes |
| `renderizar_texto.py` | `--pauta` / `--pauta-mm` | Activa rayado A4 y define separación en mm (ej.: `6`, `7`, `8`, `10`) |
| `renderizar_texto.py` | `--fundo` | PDF o imagen (PNG/JPG) de hoja rayada personalizada |
| `renderizar_texto.py` | `--cor` | Color de tinta en hexadecimal (por defecto: `#1A1A1A`) |
| `renderizar_texto.py` | `--escala` / `--espacamento` | Factor de escala (por defecto: `0.5`) y multiplicador de espaciado (por defecto: `1.0`) |
| `renderizar_texto.py` | `--saida` | Salida PDF y/o PNGs (por defecto: `saida/documento.pdf`) |
| `renderizar_texto.py` | `--seed` | Semilla opcional para reproducibilidad |
| `renderizar_texto.py` | `--latex` / `--sem-latex` | Activa (por defecto) o desactiva el análisis LaTeX Nivel 3 |
| `renderizar_texto.py` | `--ritmo-humano` / `--sem-ritmo` | Activa (por defecto) o desactiva variación orgánica de margen, línea base y presión |
| `renderizar_texto.py` | `--micro-variacao` | Intensidad de microvariación procedural de glifos (`0.0`–`1.0`; por defecto `0.5`) |
| `renderizar_texto.py` | `--escaneado` | Aplica acabado visual de hoja escaneada |
| `renderizar_texto.py` | `--centralizar-equacoes` / `--sem-centralizar-equacoes` | Centra (por defecto) o alinea a la izquierda ecuaciones en bloque |
| `renderizar_texto.py` | `--pular-primeira-linha` | Salta la primera línea útil en todas las páginas renderizadas |
| `renderizar_texto.py` | `--pagina` | Preset físico de página: `original` (por defecto), `a4`, `a5`, `b5`, `comic_us`, `square_21`, `a3`, `letter`, `legal`, `custom` |
| `renderizar_texto.py` | `--largura-mm` / `--altura-mm` | Ancho y alto personalizados en mm (`50`–`600 mm`, usados con `--pagina custom`) |
| `renderizar_texto.py` | `--orientacao` | Orientación de la página: `portrait` (por defecto) o `landscape` |
| `renderizar_texto.py` | `--ajuste-fundo` | Modo de ajuste de la hoja de fondo: `contain` (por defecto), `cover` o `stretch` |
| `renderizar_texto.py` | `--qualidade` | Perfil de calidad del PDF exportado: `lossless` (por defecto), `print_600`, `standard_300` o `web` |

### Límites de interfaz y persistencia

- **Drag-and-drop:** hasta `50 MiB` por archivo y hasta `64` archivos por soltura, con limpieza automática de temporales al cerrar la ventana.
- **Divisor del editor:** rango de `0.28` a `0.72` (por defecto `0.50`).
- **Vista previa rápida:** limitada a `10` páginas en modo continuo (ancho máx. `1100 px` en modo continuo y `1600 px` en `PDF Regions`, calidad JPEG `92` — `src/handwrite/bridge.py`); la exportación PDF incluye todo el documento.
- **Documentos PDF/imágenes (PDF Regions):** hasta `200` páginas por documento, `50 MiB` por archivo, dimensión máx. de raster `12000 px` y límite de `100.000.000` píxeles (`src/handwrite/paper.py`).
- **Página personalizada y estudio de cómics:** dimensiones físicas entre `50` y `600 mm`, hasta `32` presets personalizados de región por proyecto, relleno `0–25%`, rotación `-180°` a `+180°`, halo `0–12 px` y recorte de bordes por página `0–45%` (`src/handwrite/paper.py`, `src/handwrite/artbook.py`, `src/handwrite/comics.py`).
- **Persistencia en el ejecutable:** usa `%LOCALAPPDATA%\HandwritePy` por defecto; activa modo portátil si encuentra `portable.flag`, `.portable`, `perfis/`, `preferencias.json` o `glifos/metadados.json` junto al `.exe`.
- **Proyectos `.hwpy`:** hasta `250` regiones, `15 MiB` para el PDF integrado, `64 MiB` en total para figuras y `128 MiB` para el proyecto completo (`src/handwrite/projects.py`).
- **Registros:** `src/handwrite/logging_setup.py` escribe `logs/app.log` en UTF-8, rota cada `1 MiB` (`1_048_576` bytes) y conserva `3` copias de respaldo.

</details>

<details>
<summary>Desarrollo y Pruebas</summary>

Ejecuta toda la suite automatizada con `pytest`:

```cmd
.venv\Scripts\python.exe -m pytest tests -q
```

Con el `.venv` activado:

```bash
pytest tests -q
```

CI ejecuta `ruff check`, `python scripts/bump_version.py --check`, `pytest tests -q` y la comprobación de sintaxis JavaScript con `node --check` en `ui/js/**/*.js`.

### Archivos de prueba

| Archivo | Cobertura principal |
| --- | --- |
| [tests/test_pipeline.py](../tests/test_pipeline.py) | Prueba sintética de extremo a extremo: hoja → extracción → renderizado |
| [tests/test_backend.py](../tests/test_backend.py) | Gestión de perfiles, proyectos `.hwpy`, perfil `Demo` y `HandwriteBridge` |
| [tests/test_omr_autodetect.py](../tests/test_omr_autodetect.py) | Detección automática OMR, reordenamiento y respaldo manual |
| [tests/test_digital_pad.py](../tests/test_digital_pad.py) | Captura directa de glifos en Digital Pad |
| [tests/test_french_support.py](../tests/test_french_support.py) | Soporte francés, cobertura Demo del 100% y compatibilidad OMR |
| [tests/test_latex_level3.py](../tests/test_latex_level3.py) | Matrices, sistemas, `align`/`align*` y `\boxed` |
| [tests/test_highlights_and_figures.py](../tests/test_highlights_and_figures.py) | Marcado inline y bloques de figuras |
| [tests/test_pdf_regions.py](../tests/test_pdf_regions.py) | Modo de relleno PDF por regiones |
| [tests/test_procedural_variation.py](../tests/test_procedural_variation.py) | Microvariación procedural y flag CLI |
| [tests/test_ui_dnd_split.py](../tests/test_ui_dnd_split.py) | Divisor arrastrable, drag-and-drop y paridad de claves i18n |
| [tests/test_updates.py](../tests/test_updates.py) | Comprobación de actualizaciones de la tienda y paridad i18n |
| [tests/test_audit_lote1.py](../tests/test_audit_lote1.py) | Regresión y concurrencia (auditoría Lote 1) |
| [tests/test_audit_lote2.py](../tests/test_audit_lote2.py) | Regresión e integración (auditoría Lote 2) |
| [tests/test_bump_version.py](../tests/test_bump_version.py) | Consistencia y actualización atómica de anclas de versión |
| [tests/test_latex_tokenizer.py](../tests/test_latex_tokenizer.py) | Handlers del tokenizador LaTeX, moneda BRL, estilos y degradación segura |
| [tests/test_logging_setup.py](../tests/test_logging_setup.py) | Logging rotativo UTF-8, idempotencia y hooks de excepciones |
| [tests/test_renderer_compose.py](../tests/test_renderer_compose.py) | Paginación, `max_paginas`, `box mode`, orden de capas y bloques de figuras |
| [tests/test_renderer_items.py](../tests/test_renderer_items.py) | Contexto, elección sin repetición inmediata, warnings únicos y preparación de tokens |
| [tests/test_safe_port.py](../tests/test_safe_port.py) | Filtro de puertos restringidos WHATWG/Chromium, puerto localhost libre y drop nativo |
| [tests/test_updater.py](../tests/test_updater.py) | Capacidades del updater, staging, verificación SHA-256 y puente |
| [tests/test_page_sizing_and_artbook.py](../tests/test_page_sizing_and_artbook.py) | Presets físicos de página, conversión DPI/mm, encaje de fondo y montaje/edición multipágina |
| [tests/test_export_quality_lossless.py](../tests/test_export_quality_lossless.py) | Exportación PDF lossless/vectorial vía pypdf/pypdfium2, raster en 1 paso y efecto escaneado solo en tinta |
| [tests/test_artbook_lote_b.py](../tests/test_artbook_lote_b.py) | Imposición de cuadernillo (`LTR`/`RTL`), ajustes no destructivos por página, limpieza de escaneo y miniaturas |
| [tests/test_comics_lote_c.py](../tests/test_comics_lote_c.py) | Estudio de cómics: globos elípticos/redondeados, contorno/halo, rotación libre, autoajuste, presets y exportación PNG/CBZ |

> **Nota:** para regenerar el perfil sintético integrado en `assets/demo_profile/`, ejecuta `python scripts/gerar_demo_profile.py` (utiliza fuentes TTF del sistema).

</details>

## Créditos y Licencia

Desarrollado y mantenido por [MKDV13](https://github.com/MKDV13) — repositorio oficial [MKDV13/handwrite-py](https://github.com/MKDV13/handwrite-py) (`v1.5.3`).

Distribuido bajo la [EULA Source-Available](../LICENSE). Las versiones hasta `v1.5.0` siguen bajo MIT, según [LICENSE-MIT-1.5.0.txt](../LICENSE-MIT-1.5.0.txt).
