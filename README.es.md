# HandwritePy v1.0

[English](README.md) | [Português (PT-BR)](README.pt-BR.md) | **Español** | [Русский](README.ru.md)

**HandwritePy** es una aplicación de escritorio que transforma texto escrito y expresiones en LaTeX en páginas manuscritas de aspecto natural utilizando tu propia caligrafía capturada en hojas-guía A4 imprimibles.

## Descripción general

- **Síntesis de caligrafía real:** Extrae múltiples variaciones por carácter desde hojas-guía A4 escaneadas (*Portugués (PT-BR)*, *Inglés (EN)*, *Español (ES)*, *Ruso (RU)* y *Matemáticas y Física*) para que las letras repetidas nunca parezcan idénticas.
- **Soporte de LaTeX:** Renderiza fracciones (`\frac`), raíces (`\sqrt`), integrales (`\int`, `\iint`, `\iiint`, `\oint`), vectores (`\vec`), símbolos griegos y matemáticos, y bloques de ecuación `$$...$$` centrados.
- **Rayados en mm y detección en hojas personalizadas:** Elige rayados predefinidos en milímetros (`6 mm`, `7 mm`, `8 mm`, `10 mm` o `Sin rayado`) o importa tu propia hoja en PDF/imagen (`Hoja personalizada (PDF/Img)`) con detección automática de líneas y cuadrícula.
- **Ritmo humano y modo hoja escaneada:** Añade variación natural de línea base y espaciado, alterna colores de tinta (`Negra`, `Azul`, `Roja`), limpia formato de texto generado por IA (`Limpiar texto de IA`) y aplica un acabado realista de escaneo.
- **Inspector visual de glifos:** Revisa en **Mi Caligrafía** la cobertura de caracteres (`PT-BR`, `EN`, `ES`, `RU` y `Matemáticas`), ajusta la línea base por carácter, elimina variaciones no deseadas y gestiona múltiples perfiles de escritura.
- **Proyectos e idiomas:** Guarda y vuelve a abrir proyectos `.hwpy`, cambia el idioma de la interfaz entre `PT-BR`, `EN`, `ES` y `RU`, y elige entre los temas `Sistema`, `Claro` u `Oscuro`.

## Pruébalo al instante con el perfil integrado `Demo`

El repositorio incluye un perfil de solo lectura llamado **Demo** (`assets/demo_profile/`), listo para previsualizar y exportar PDFs manuscritos de inmediato sin tener que escanear ninguna hoja antes.

### Ejecutar desde el código fuente (Windows)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install pywebview
python main.py
```

1. Inicia la aplicación (`python main.py`).
2. Mantén seleccionado el perfil **Demo** en la parte superior.
3. Escribe texto o inserta fórmulas LaTeX en **Escribir**, haz clic en **Actualizar vista** y exporta a PDF mediante **Exportar PDF**.

## Flujo rápido de uso

1. **Generar hoja-guía:** Abre **Hoja-Guía & Escaneo**, elige el tipo de hoja (*Portugués (PT-BR)*, *Inglés (EN)*, *Español (ES)*, *Ruso (RU)* o *Matemáticas y Física*), define el número de variaciones por carácter y genera el PDF A4 (junto con su archivo `layout.json`).
2. **Rellenar y escanear:** Imprime la hoja-guía, escribe dentro de las casillas con un bolígrafo oscuro y escanea o fotografía las páginas.
3. **Importar y extraer:** Selecciona el PDF o las imágenes escaneadas y el archivo `layout.json` correspondiente, elige el perfil de destino y haz clic en **Extraer Glifos**.
4. **Escribir y exportar PDF:** Cambia a **Escribir**, selecciona tu perfil y rayado, revisa la vista previa y haz clic en **Exportar PDF**.

## Guía para rellenar las hojas-guía (cómo evitar errores)

Seguir unas reglas sencillas al imprimir, rellenar y escanear tus hojas-guía evita errores de extracción y mantiene bien diferenciados los glifos parecidos.

### Reglas prácticas de llenado y escaneo

- **Tinta y papel:** Usa un bolígrafo o rotulador de punta fina oscuro (**negro** o **azul oscuro**) sobre papel blanco liso para lograr un alto contraste. Evita lápices, rotuladores claros o papel texturizado/de color.
- **Límites de la celda y línea base discontinua:** Escribe cada carácter dentro de su casilla **sin tocar los bordes internos**, alineando letras y símbolos con la **línea base discontinua** de cada celda (las letras con trazo descendente como `g`, `j`, `p`, `q`, `y` y la `,` bajan ligeramente por debajo de la línea discontinua).
- **Conserva intactos los marcadores de esquina (fiduciales):** Nunca taches, dobles, recortes ni cubras los **4 marcadores cuadrados negros de las esquinas (fiduciales)**; el paso de alineación automática depende de los cuatro para enderezar la página y ubicar cada casilla con precisión.
- **Escaneo y correspondencia con `layout*.json`:** Escanea a **300 DPI** (o toma una fotografía cenital recta, bien iluminada y sin sombras ni reflejos). Al importar, **empareja siempre cada PDF o conjunto de imágenes escaneadas con el archivo `layout*.json` exacto** generado junto con esa hoja; nunca mezcles páginas de diseños o generaciones distintas en la misma importación.

### Caracteres que suelen confundirse

| Categoría | Caracteres a vigilar | Consejos para evitar confusiones |
| --- | --- | --- |
| **Letras y números parecidos** | `0` vs `O` vs `o`<br>`1` vs `I` vs `l` | Haz el `0` (cero) más estrecho (o barrado) que la `O` mayúscula redonda y dibuja la `o` minúscula más pequeña sobre la línea base. Añade un trazo superior/base claro al `1`, mantén la `I` con barras horizontales y haz la `l` más alta que las minúsculas comunes. |
| **Mayúsculas y minúsculas de igual forma** | `S`/`s`, `C`/`c`, `V`/`v`, `W`/`w`, `X`/`x`, `Z`/`z`, `P`/`p`, `K`/`k` | Diferéncialas principalmente por la **altura respecto a la línea base discontinua** (mayúsculas altas, minúsculas a la altura de la `x`; en la `p` minúscula, prolonga el asta por debajo de la línea discontinua). |
| **Ordinales y signo de grado** | `ª` (`1ª`), `º` (`1º`) vs `°` (`90°`) | `ª` (ordinal femenino) y `º` (ordinal masculino) van elevados como pequeñas letras en superíndice (opcionalmente subrayadas), mientras que `°` (grado) es un pequeño círculo abierto limpio en la parte superior. |
| **Puntuación y guiones** | `-` vs `–`<br>`,` vs `'`<br>`:` vs `;`<br>`¿` y `¡` | Dibuja `-` (guion) visiblemente más corto que `–` (semirraya). Coloca `,` (coma) **sobre o ligeramente por debajo de la línea base discontinua** y `'` (apóstrofo) **arriba**. Distingue bien el punto inferior de `:` frente a la cola curva de `;`. En español, `¿` y `¡` son signos de apertura invertidos (el punto/curva va arriba y el trazo desciende ligeramente). |
| **Símbolos especiales y matemáticos** | `*`, `#`, `&`, `@`<br>`×` vs `x`, `−` vs `-`<br>`α`, `β`, `γ`, `π`, `θ`, `Δ`, `Σ` | Mantén `*` (asterisco), `#` (almohadilla), `&` (ampersand) y `@` (arroba) nítidos y centrados en la celda. En las hojas de **Matemáticas y Física**, dibuja `×` (multiplicación) centrado y simétrico —distinto de la `x` cursiva/minúscula— y `−` (menos matemático) algo más ancho y centrado verticalmente frente al guion `-`. Diferencia las letras griegas (`α`, `β`, `γ`, `π`, `θ`, `Δ`, `Σ`) de las latinas parecidas (`a`, `B`, `y`, `n`, `0`, `A`, `E`). |

> **Nota sobre ruso (RU) frente al alfabeto latino:** HandwritePy identifica cada glifo por su código Unicode distinto (`U+XXXX`). Las letras visualmente similares entre el alfabeto latino y el cirílico —como `A`/`А`, `B`/`В`, `C`/`С`, `E`/`Е`, `H`/`Н`, `K`/`К`, `M`/`М`, `O`/`О`, `P`/`Р`, `T`/`Т`, `X`/`Х`, `a`/`а`, `e`/`е`, `o`/`о`, `p`/`р`, `c`/`с`, `y`/`у` y `x`/`х`— **no** se comparten y ocupan sus propias casillas dedicadas cuando generas una hoja-guía en ruso. Rellena todas las casillas de la hoja en ruso aunque parezcan idénticas a letras latinas que ya completaste en otra hoja.

## Compilar el ejecutable de Windows (`.exe`)

Asegúrate de tener `pyinstaller` y `pywebview` instalados en tu `.venv` y ejecuta:

```bat
build_exe.bat
```

El ejecutable independiente se generará en `dist\HandwritePy.exe` con `ui/` y `assets/demo_profile/` empaquetados.

## Ejecutar las pruebas

```powershell
pytest tests -q
```

## Aviso de privacidad

Nunca subas tus carpetas personales de glifos, escaneos, PDFs generados ni archivos de proyecto a un repositorio público. `.gitignore` ya excluye `glifos/`, `perfis/`, `fotos/`, `scans/`, `saida/`, `*.pdf`, `*.hwpy` e imágenes sueltas en la raíz, manteniendo rastreado únicamente `assets/demo_profile/`.
