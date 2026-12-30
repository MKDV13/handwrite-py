<div align="center">

<img src="assets/icon.png" alt="HandwritePy" width="72" />

# HandwritePy

Aplicação desktop que transforma texto digitado e expressões LaTeX em páginas manuscritas realistas usando sua própria caligrafia capturada em folhas-guia A4.

[![Versão](https://img.shields.io/badge/versão-v1.5.1-2563EB?style=flat-square)](https://mkdv.itch.io/handwritepy)
[![Licença](https://img.shields.io/badge/licença-Source--Available-6F42C1?style=flat-square)](LICENSE)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![UI](https://img.shields.io/badge/UI-pywebview-0F766E?style=flat-square)
![Stack](https://img.shields.io/badge/Stack-OpenCV%20%C2%B7%20Pillow%20%C2%B7%20ReportLab%20%C2%B7%20pypdf%20%C2%B7%20pypdfium2-4B5563?style=flat-square)

🇧🇷 **Português** · [🇺🇸 English](docs/README.en.md) · [🇪🇸 Español](docs/README.es.md) · [🇫🇷 Français](docs/README.fr.md) · [🇷🇺 Русский](docs/README.ru.md)

[Visão Geral](#visão-geral) · [Recursos e Módulos](#recursos-e-módulos) · [Instalação e Início Rápido](#instalação-e-início-rápido) · [Folhas-Guia](#fluxo-rápido-e-preenchimento-das-folhas-guia) · [Executável e Privacidade](#executável-windows-e-privacidade) · [Referência Técnica](#referência-técnica) · [Créditos e Licença](#créditos-e-licença)

</div>

## Visão Geral

O **HandwritePy** converte texto UTF-8 e fórmulas matemáticas em LaTeX em páginas A4 com aparência manuscrita natural, geradas a partir de múltiplas variações da sua própria letra extraídas de folhas-guia impressas e escaneadas.

Principais diferenciais:

- **Cinco idiomas completos:** folhas-guia e interface em Português (PT-BR), Inglês (EN), Espanhol (ES), Russo (RU) e Francês (FR); o perfil `Demo` tem cobertura FR de **100%**.
- **Caligrafia real por folha-guia:** extraia múltiplas variações por caractere a partir de folhas-guia A4 escaneadas para evitar repetição mecânica. A captura também pode ser feita diretamente no **Digital Pad** usando mouse, toque ou caneta.
- **Detecção automática de folha-guia (OMR):** as novas folhas-guia trazem um marcador OMR no topo que identifica automaticamente o tipo/idioma e a ordem das páginas (mesmo escaneadas fora de ordem), dispensando a seleção manual de `layout*.json` (a seleção manual continua disponível como fallback para folhas antigas ou scans de baixa qualidade). A compatibilidade retroativa preserva o código `6` para folhas `all_v1` (v1.0.x, sem FR); folhas `all` da v1.1.0 usam o código `8` e incluem FR.
- **Suporte a LaTeX Nível 3:** além de frações (`\frac`), raízes (`\sqrt`), integrais, somatórios, produtórios, vetores e símbolos matemáticos/gregos, renderize matrizes, sistemas, ambientes `align`/`align*` e caixas `\boxed`.
- **Formatação e figuras incorporadas:** use destaques inline `[hl]...[/hl]`, sublinhado `[u]...[/u]`, rasura `[s]...[/s]` e figuras em linhas dedicadas, como `[img:nome|largura=70%|legenda=...]`.
- **Preenchimento de PDF (PDF Regions), Artbooks e Estúdio de Quadrinhos:** carregue um ou múltiplos PDFs/imagens em um documento unificado (até `200` páginas), gerencie páginas pela barra de miniaturas arrastável (reordenar, anexar e remover), desenhe regiões com alinhamento horizontal/vertical e use ferramentas de quadrinhos: balões `Retângulo`, `Arredondado` e `Oval/Elipse` (com quebra de linha adaptada à elipse), padding (`0–25%`), rotação livre (`-180°` a `+180°`), contorno/halo (`0–12 px` + cor hex), auto-ajuste de escala, `4` presets embutidos (`Fala (Balão oval)`, `Sussurro (Pequeno)`, `SFX / Fala sobre arte`, `Legenda / Narrativa`) e até `32` presets personalizados salvos no `.hwpy`.
- **Tamanhos de página, ajustes por página e imposição em livreto:** escolha presets físicos (`Original`, `A4`, `A5`, `B5` Mangá/Artbook `176 × 250 mm`, `Quadrinho US` `170 × 260 mm`, `Quadrado 21` `210 × 210 mm`, `A3`, `Carta`, `Ofício` e `Personalizado` de `50` a `600 mm`), orientação `Retrato`/`Paisagem` e ajuste `Conter`/`Preencher`/`Esticar`; aplique ajustes não-destrutivos por página (rotação `0°`/`90°`/`180°`/`270°`, override de ajuste, recorte de bordas `0–45%` e limpeza de scan com ponto branco/preto, escala de cinza e remoção de ruído); e exporte como **livreto 2-up** vetorial em leitura ocidental (`LTR`) ou mangá (`RTL`) com folha configurável (`Auto`, `A4 Paisagem`, `A3 Paisagem`, `Carta Paisagem`), posicionamento de páginas em branco e marcas sutis de dobra.
- **Exportação sem perda e múltiplos formatos:** escolha entre `Original / Sem perda` (preserva PDFs vetoriais via pypdf e pypdfium2 com rasterização em 1 passo), `Gráfica / Mangá (600 DPI)`, `Padrão (300 DPI)` e `Web / Discord (200 DPI)`; controle o escopo do efeito escaneado (`Apenas na tinta` para preservar a arte original ou `Folha inteira`); e exporte em **PDF**, sequência numerada de **PNGs** ou **CBZ** (Comic Book ZIP).
- **Microvariação procedural:** o parâmetro `--micro-variacao` controla pequenas variações de glifos para reduzir a aparência repetitiva.
- **Pautas em mm e folha personalizada:** escolha presets de pauta (`6 mm`, `7 mm`, `8 mm`, `10 mm` ou `Sem pauta`) ou importe uma folha própria em PDF/imagem (`Folha personalizada (PDF/Img)`) com detecção automática de linhas e margens úteis.
- **Ritmo humano e modo folha escaneada:** adicione variação orgânica de linha de base e espaçamento, alterne cores de caneta (`Preta`, `Azul`, `Vermelha` ou hexadecimal personalizada), limpe formatação de texto de IA (`Limpar texto de IA`) e aplique acabamento realista de folha escaneada (papel off-white, textura e micro-rotação).
- **Inspetor visual de glifos:** acompanhe em **Minha Caligrafia** a cobertura de caracteres (`PT-BR`, `EN`, `ES`, `RU`, `FR` e `Matemática`), ajuste o deslocamento da linha de base por caractere, exclua variações indesejadas e gerencie múltiplos perfis.
- **Usabilidade desktop:**
  - **Drag-and-drop:** arraste e solte arquivos `.hwpy` em qualquer aba, PDFs/imagens/`layout*.json` na aba **Folha-Guia & Scan** e folha de fundo personalizada (PDF/imagem) na aba **Escrever**.
  - **Divisória arrastável:** redimensione os painéis do editor e da prévia entre `28%` e `72%` (duplo clique restaura `50%`; a preferência é salva automaticamente).
  - **Verificador de atualizações:** builds da loja verificam se há uma nova versão e redirecionam para a página oficial no itch.io; também é possível atualizar pelo app itch.
  - **Atalho no Windows e persistência segura:** botão nas **Configurações** para criar `HandwritePy.lnk` na Área de Trabalho e persistência segura em `%LOCALAPPDATA%\HandwritePy` no modo executável.
- **Projetos e localização:** salve e reabra projetos `.hwpy`, alterne o idioma da interface entre `PT-BR`, `EN`, `ES`, `RU` e `FR`, e escolha o tema (`Sistema`, `Claro` ou `Escuro`).

> [!IMPORTANT]
> O **HandwritePy** trabalha com glifos individuais, entregando resultados mais realistas com **letra de forma (bastão) ou semi-cursiva**, e não com caligrafia cursiva totalmente conectada. Ao preencher e escanear folhas-guia, preserve intactos os **4 marcadores fiduciais nos cantos** e o **marcador OMR no topo** para garantir o alinhamento e a identificação automática das páginas.

## Recursos e Módulos

### Módulos e scripts principais

| Arquivo / Módulo | Papel no projeto | Interface / Ponto de entrada |
| --- | --- | --- |
| [main.py](main.py) | Aplicação desktop principal (`v1.5.1`) via `pywebview` com 4 abas: **Escrever**, **Minha Caligrafia**, **Folha-Guia & Scan** e **Configurações** | GUI desktop (`python main.py`) |
| [src/handwrite/bridge.py](src/handwrite/bridge.py) | Ponte `HandwriteBridge` (`js_api` do `pywebview`): renderização de prévias, exportação PDF/livreto/PNG/CBZ contínua ou por regiões, ajustes por página, captura de glifos digitais, drag-and-drop, divisória, atalho Windows e verificador de atualizações | API interna |
| [src/handwrite/updater.py](src/handwrite/updater.py) | Builds da loja verificam novas versões e direcionam para a página oficial no itch.io ou para atualização pelo app itch | API interna |
| [src/handwrite/sheets.py](src/handwrite/sheets.py) · [gerar_folha.py](gerar_folha.py) | Geração de folhas-guia A4 em PDF com marcadores fiduciais, barra OMR no topo e `layout*.json` de respaldo | CLI e API |
| [src/handwrite/extractor.py](src/handwrite/extractor.py) · [extrair_glifos.py](extrair_glifos.py) | Normalização de iluminação, detecção de fiduciais e OMR, retificação projetiva e extração de glifos RGBA + `metadados.json` | CLI e API |
| [src/handwrite/renderer.py](src/handwrite/renderer.py) · [renderizar_texto.py](renderizar_texto.py) | Composição manuscrita, microvariação procedural, destaques/sublinhado/rasura, figuras incorporadas, tamanhos físicos de página e exportação PDF/PNG sem perda via pypdf e pypdfium2 | CLI e API |
| [src/handwrite/artbook.py](src/handwrite/artbook.py) | Imposição em livreto 2-up (`LTR`/`RTL`) e ajustes não-destrutivos por página (rotação, recorte e limpeza de scan) | API interna |
| [src/handwrite/comics.py](src/handwrite/comics.py) | Ferramentas de estúdio de quadrinhos: balões elípticos/arredondados, contorno/halo, rotação livre, presets de região e exportação PNG/CBZ | API interna |
| [src/handwrite/markup.py](src/handwrite/markup.py) | Parser de formatação inline (`[hl]`, `[u]`, `[s]`) e blocos de figura `[img:...]` | API interna |
| [src/handwrite/latex.py](src/handwrite/latex.py) | Parser e tokenizador LaTeX Nível 3, incluindo matrizes, sistemas, `align`/`align*` e `\boxed` | API interna |
| [src/handwrite/paper.py](src/handwrite/paper.py) | Pautas A4, presets físicos de página, conversão DPI/mm, montagem/edição multi-página de PDFs/imagens, perfis de qualidade e detecção de folha personalizada | API interna |
| [src/handwrite/scanner.py](src/handwrite/scanner.py) | Acabamento visual de folha escaneada (folha inteira ou apenas na tinta, com absorção, textura e micro-rotação) | API interna |
| [src/handwrite/profiles.py](src/handwrite/profiles.py) | Gestão de perfis (criação, clonagem, exclusão de variações, ajuste de linha de base, escrita atômica e resolução de diretório gravável) | API interna |
| [src/handwrite/projects.py](src/handwrite/projects.py) | Leitura/gravação de projetos `.hwpy` (schema `1.0`) e higienização de texto (`limpar_texto_ia`) | API interna |
| [scripts/gerar_demo_profile.py](scripts/gerar_demo_profile.py) | Gerador do perfil sintético somente leitura `Demo` em `assets/demo_profile/` | Script utilitário |
| [ui/js/digital_pad.js](ui/js/digital_pad.js) | Captura nativa de glifos no Digital Pad | Módulo UI / frontend |
| [ui/js/pdf_regions.js](ui/js/pdf_regions.js) | Edição e preenchimento de regiões PDF, barra de miniaturas, ajustes por página, livreto e ferramentas de quadrinhos | Módulo UI / frontend |

### Formatos, pautas e opções suportadas

| Categoria | Valores suportados | Observações |
| --- | --- | --- |
| **Conjuntos de folha-guia** | `pt` / `texto` (PT-BR), `en`, `es`, `ru`, `fr`, `matematica` / `math`, `all` | Padrão no CLI: `texto` (PT-BR); variações padrão: `3` por caractere |
| **Pautas embutidas** | `6 mm` (*Compacta*), `7 mm` (*Universitária*, padrão), `8 mm` (*Almaço*), `10 mm` (*Larga*), `Sem pauta` | Mais modo `Folha personalizada (PDF/Img)` com detecção automática |
| **Arquivos de scan / fundo** | `.pdf`, `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tif`, `.tiff` | Até `50 MiB` por arquivo e até `64` arquivos por soltura no drag-and-drop |
| **Projetos e layouts** | `.hwpy` (projetos), `layout*.json` (fallback manual de folha-guia) | `.hwpy` pode ser solto em qualquer aba |
| **Cores rápidas de caneta** | `Preta` (`#141414`), `Azul`, `Vermelha` | Também aceita cor hexadecimal `#RGB` ou `#RRGGBB` (`--cor` no CLI) |
| **Idiomas da interface** | `PT-BR`, `EN`, `ES`, `RU`, `FR` | Temas: `Sistema`, `Claro` e `Escuro` |
| **Tamanhos físicos de página** | `original`, `a4` (`210 × 297 mm`), `a5` (`148 × 210 mm`), `b5` (`176 × 250 mm`), `comic_us` (`170 × 260 mm`), `square_21` (`210 × 210 mm`), `a3` (`297 × 420 mm`), `letter` (`215,9 × 279,4 mm`), `legal` (`215,9 × 355,6 mm`), `custom` (`50–600 mm`) | Orientação `portrait`/`landscape` e ajuste `contain`/`cover`/`stretch` |
| **Qualidade e formatos de exportação** | `PDF` (padrão ou livreto 2-up `LTR`/`RTL`), `PNG` (sequência numerada), `CBZ` (Comic Book ZIP) | Perfis `lossless` (padrão), `print_600` (`600 DPI`), `standard_300` (`300 DPI`) e `web` (`200 DPI`); efeito escaneado `ink_only` ou `full_page` |

## Instalação e Início Rápido

### Pré-requisitos

- **Python 3.10+**
- No Windows, **Microsoft Edge WebView2 Runtime** (necessário para o `pywebview`; normalmente já vem pré-instalado no Windows 10/11).
- As dependências de execução estão listadas em [requirements.txt](requirements.txt): `opencv-python-headless`, `pillow`, `reportlab`, `pypdf`, `pypdfium2`, `numpy` e `pywebview`; as ferramentas de desenvolvimento e teste estão em [requirements-dev.txt](requirements-dev.txt).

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
> Para testar imediatamente sem escanear nenhuma folha, mantenha selecionado o perfil somente leitura **Demo** embutido ([assets/demo_profile/metadados.json](assets/demo_profile/metadados.json) — **267 caracteres**, **534 variações**, cobertura de **100%** em PT-BR (104/104), EN (78/78), ES (96/96), RU (92/92), FR (114/114) e Matemática (69/69)). Digite um texto ou equações LaTeX na aba **Escrever**, clique em **Atualizar prévia** e salve o resultado com **Exportar PDF**.

### Exemplos rápidos via CLI

Os wrappers na raiz expõem o pipeline diretamente no terminal (use `python` no lugar de `.venv\Scripts\python.exe` no Linux/macOS):

```cmd
REM 1. Gerar folha-guia A4 (PT-BR) com 3 variações por caractere + layout JSON de fallback
.venv\Scripts\python.exe gerar_folha.py --tipo pt --variacoes 3 --pdf saida/folha_guia_pt.pdf --layout saida/layout_pt.json

REM Folha-guia completa em francês
.venv\Scripts\python.exe gerar_folha.py --tipo fr --variacoes 3 --pdf saida/folha_guia_fr.pdf --layout saida/layout_fr.json

REM 2. Extrair glifos RGBA de páginas escaneadas para uma pasta de saída
.venv\Scripts\python.exe extrair_glifos.py --imagens fotos/pagina1.png fotos/pagina2.png --layout saida/layout_pt.json --saida glifos

REM 3. Renderizar um arquivo .txt UTF-8 com pauta de 7 mm, LaTeX, ritmo humano e efeito escaneado
.venv\Scripts\python.exe renderizar_texto.py --texto entrada.txt --glifos assets/demo_profile --pasta-imagens figuras --pauta --pauta-mm 7 --cor "#141414" --latex --ritmo-humano --micro-variacao 0.5 --escaneado --saida saida/documento.pdf
```

## Fluxo Rápido e Preenchimento das Folhas-Guia

### Os 4 passos

1. **Gerar folha-guia:** abra **Folha-Guia & Scan**, escolha o tipo de folha (*Português (PT-BR)*, *Inglês (EN)*, *Espanhol (ES)*, *Russo (RU)*, *Francês (FR)* ou *Matemática & Física*), defina o número de variações por caractere e gere o PDF A4 (com o marcador OMR no topo; um arquivo `layout*.json` de fallback também é salvo junto).
2. **Preencher e escanear:** imprima a folha-guia, preencha cada célula com caneta escura e escaneie ou fotografe as páginas.
3. **Importar e extrair:** selecione ou arraste o PDF ou as imagens escaneadas (mesmo fora de ordem) — o **marcador OMR** no topo identifica automaticamente o tipo/idioma da folha e a ordem das páginas sem precisar selecionar `layout*.json` manualmente. Escolha o perfil de destino e clique em **Extrair Glifos** (a seleção manual de `layout*.json` continua disponível como fallback para folhas antigas ou scans de baixa qualidade).
4. **Escrever e exportar PDF:** na aba **Escrever**, selecione seu perfil e pauta (ou arraste uma folha de fundo personalizada), ajuste a divisória entre editor e prévia se desejar, revise as páginas e clique em **Exportar PDF**.

### Regras práticas de preenchimento e escaneamento

- **Caneta e papel:** use caneta esferográfica ou hidrográfica escura (**preta** ou **azul-escura**) sobre papel branco liso para alto contraste. Evite lápis, canetas claras ou papel texturizado/colorido.
- **Limites da caixa e linha de base:** escreva cada caractere **dentro da caixa sem encostar nas bordas internas**, respeitando a **linha de base tracejada** de cada célula (descendentes como `g`, `j`, `p`, `q`, `y` e `,` descem levemente abaixo da linha tracejada).
- **Preserve os marcadores fiduciais e OMR:** não rasure, dobre, recorte nem cubra os **4 marcadores quadrados pretos nos cantos (fiduciais)** nem o **marcador OMR no topo** — o alinhamento automático e a detecção de tipo/página dependem deles.
- **Escaneamento e fallback manual:** escaneie em **300 DPI** (ou tire foto bem iluminada, reta, de cima para baixo e sem sombras). Nas novas folhas-guia com OMR, as páginas podem ser escaneadas em qualquer ordem (evite misturar tipos diferentes no mesmo envio). Para folhas antigas (sem OMR) ou scans de baixa qualidade, selecione manualmente o arquivo `layout*.json` correspondente.

### Guia de caracteres que costumam confundir

| Categoria | Caracteres de atenção | Como diferenciar no preenchimento |
| --- | --- | --- |
| **Letras e números parecidos** | `0` vs `O` vs `o`<br>`1` vs `I` vs `l` | Faça `0` (zero) mais estreito (ou cortado) que `O` maiúsculo e deixe `o` minúsculo menor na linha de base. Diferencie `1` (com traço/base), `I` (com barras horizontais) e `l` (L minúsculo, mais alto que as minúsculas comuns). |
| **Maiúsculas e minúsculas de mesmo formato** | `S`/`s`, `C`/`c`, `V`/`v`, `W`/`w`, `X`/`x`, `Z`/`z`, `P`/`p`, `K`/`k` | Diferencie principalmente pela **altura em relação à linha de base tracejada** (maiúsculas mais altas, minúsculas na altura padrão; no `p` minúsculo, estenda a haste abaixo da linha tracejada). |
| **Ordinais e grau** | `ª` (`1ª`), `º` (`1º`) vs `°` (`90°`) | `ª` e `º` ficam elevados como pequenas letras sobrescritas (opcionalmente sublinhadas), enquanto `°` (grau) é um pequeno círculo aberto no topo. |
| **Pontuação e traços** | `-` vs `–`<br>`,` vs `'`<br>`:` vs `;`<br>`¿` e `¡` | Faça `-` (hífen) visivelmente mais curto que `–` (meia-risca). Posicione `,` **na/abaixo da linha de base** e `'` **no topo**. Destaque bem o ponto inferior de `:` em relação à cauda de `;`. Em Espanhol, `¿` e `¡` são invertidos e usados no início da frase. |
| **Símbolos especiais e matemáticos** | `*`, `#`, `&`, `@`<br>`×` vs `x`, `−` vs `-`<br>`α`, `β`, `γ`, `π`, `θ`, `Δ`, `Σ` | Mantenha `*`, `#`, `&` e `@` nítidos e centralizados na célula. No modo **Matemática**, desenhe `×` centralizado e simétrico (distinto de `x`) e `−` um pouco mais largo e centralizado que o hífen `-`. Diferencie as letras gregas (`α`, `β`, `γ`, `π`, `θ`, `Δ`, `Σ`) de letras latinas parecidas (`a`, `B`, `y`, `n`, `0`, `A`, `E`). |

> [!NOTE]
> **Russo (RU) vs. alfabeto latino:** o HandwritePy identifica cada glifo pelo seu código Unicode distinto (`U+XXXX`). Caracteres visualmente parecidos entre o alfabeto latino e o cirílico — como `A`/`А`, `B`/`В`, `C`/`С`, `E`/`Е`, `H`/`Н`, `K`/`К`, `M`/`М`, `O`/`О`, `P`/`Р`, `T`/`Т`, `X`/`Х`, `a`/`а`, `e`/`е`, `o`/`о`, `p`/`р`, `c`/`с`, `y`/`у` e `x`/`х` — **não** são compartilhados e ocupam células próprias na folha-guia em Russo. Preencha todas as células da folha em Russo mesmo quando parecerem idênticas às do alfabeto latino.

## Executável Windows e Privacidade

O binário oficial pronto para Windows está disponível exclusivamente no [itch.io](https://mkdv.itch.io/handwritepy). No modo executável:

- Perfis e configurações têm persistência segura em `%LOCALAPPDATA%\HandwritePy` (ou na própria pasta do executável em modo portátil, caso exista `portable.flag`, `.portable`, `perfis/`, `preferencias.json` ou `glifos/metadados.json`).
- É possível criar o atalho `HandwritePy.lnk` na Área de Trabalho diretamente em **Configurações**.
- Builds da loja verificam se há uma nova versão e direcionam para a página oficial no itch.io; também é possível atualizar pelo app itch.

Quem preferir pode clonar o código-fonte e executá-lo ou compilá-lo localmente para uso pessoal e não comercial, conforme a [licença Source-Available](LICENSE). O binário pronto pode acionar o Windows SmartScreen na primeira execução; consulte o aviso abaixo.

> [!WARNING]
> **Aviso do Windows SmartScreen:** o `HandwritePy.exe` portátil não possui certificado pago de assinatura de código. Na primeira execução, o Windows SmartScreen pode exibir *"O Windows protegeu o computador"*. Clique em **Mais informações → Executar assim mesmo** para abrir o aplicativo.

### Gerando o executável localmente

Com `pyinstaller` e `pywebview` instalados no `.venv`, execute [build_exe.bat](build_exe.bat):

```bat
build_exe.bat
```

O script usa o arquivo local `HandwritePy.spec` para gerar `dist\HandwritePy.exe` empacotando `ui/`, `assets/demo_profile/` e `assets/icon.ico` (o `assets/icon.png` não é incluído para reduzir o executável), gera o manifesto `dist\SHA256SUMS.txt` e também cria o atalho `HandwritePy.lnk` na Área de Trabalho.

### Privacidade

Nunca envie para um repositório público suas pastas de glifos pessoais, scans, PDFs gerados ou arquivos de projeto. O arquivo [.gitignore](.gitignore) já bloqueia `glifos/`, `perfis/`, `dropped_papers/`, `fotos/`, `scans/`, `saida/`, `entrada.txt`, `*.pdf`, `*.hwpy` e imagens soltas na raiz, mantendo `assets/demo_profile/` rastreado.

## Referência Técnica

<details>
<summary>Arquitetura e Estrutura do Repositório</summary>

```text
handwrite-py/
├── README.md                        # Documentação principal (PT-BR)
├── docs/
│   ├── README.en.md                 # Tradução em Inglês
│   ├── README.es.md                 # Tradução em Espanhol
│   ├── README.fr.md                 # Tradução em Francês
│   └── README.ru.md                 # Tradução em Russo
├── main.py                          # Entrypoint desktop principal (pywebview)
├── gerar_folha.py                   # Wrapper CLI -> handwrite.sheets
├── extrair_glifos.py                # Wrapper CLI -> handwrite.extractor
├── renderizar_texto.py              # Wrapper CLI -> handwrite.renderer / latex / paper / scanner
├── build_exe.bat                    # Script de empacotamento PyInstaller (Windows)
├── LICENSE                          # EULA Source-Available
├── LICENSE-MIT-1.5.0.txt            # Licença MIT histórica até v1.5.0
├── pyproject.toml                   # Configuração do ruff e pytest
├── requirements.txt                 # Dependências Python
├── requirements-dev.txt             # Dependências de desenvolvimento e teste
├── HandwritePy.spec                 # Configuração de empacotamento PyInstaller
├── .gitignore                       # Regras de privacidade e arquivos ignorados
├── assets/
│   ├── icon.ico                     # Ícone Windows
│   ├── icon.png                     # Ícone multiplataforma
│   └── demo_profile/                # Perfil Demo (267 chars / 534 variações; PT-BR 104/104, EN 78/78, ES 96/96, RU 92/92, FR 114/114, Matemática 69/69)
├── scripts/
│   ├── gerar_demo_profile.py        # Gerador do perfil sintético Demo
│   └── bump_version.py              # Verificação e atualização das âncoras de versão
├── src/handwrite/
│   ├── __init__.py                  # Versão (1.5.1) e exportações públicas
│   ├── artbook.py                   # Livreto 2-up (LTR/RTL) e ajustes não-destrutivos por página
│   ├── bridge.py                    # HandwriteBridge (js_api, DnD, split, updater)
│   ├── bridge_drops.py              # Drag-and-drop da ponte
│   ├── bridge_figures.py            # Resolução de figuras da ponte
│   ├── bridge_pdf_regions.py        # Exportação e preenchimento PDF por regiões
│   ├── bridge_updates.py            # Integração do verificador de atualizações
│   ├── bridge_utils.py              # Utilitários compartilhados da ponte
│   ├── comics.py                    # Estúdio de quadrinhos (balões, halo, rotação, presets, PNG/CBZ)
│   ├── updater.py                   # Verificação SHA-256 e troca atômica no Windows
│   ├── sheets.py                    # Folhas-guia A4, fiduciais e codificação OMR
│   ├── extractor.py                 # Retificação projetiva, OMR e extração RGBA
│   ├── renderer.py                  # Renderização A4 (PNG/PDF), ritmo e alinhamento
│   ├── renderer_compose.py          # Composição e paginação da renderização
│   ├── renderer_items.py            # Preparação e seleção de itens de renderização
│   ├── renderer_layout.py           # Layout e posicionamento da renderização
│   ├── renderer_patches.py          # Compatibilidade e patches da renderização
│   ├── renderer_pdf_regions.py      # Renderização para regiões de PDF
│   ├── markup.py                    # Destaques, sublinhado, rasura e blocos de figura
│   ├── latex.py                     # Parser/tokenizador LaTeX Nível 3
│   ├── latex_commands.py            # Comandos e handlers LaTeX
│   ├── logging_setup.py             # Configuração de logging rotativo UTF-8
│   ├── paper.py                     # Pautas A4 e detecção de folha personalizada
│   ├── scanner.py                   # Acabamento de folha escaneada (multiply/textura)
│   ├── profiles.py                  # Perfis, escrita atômica e diretório gravável
│   └── projects.py                  # Projetos .hwpy (schema 1.0) e limpar_texto_ia
├── ui/
│   ├── index.html                   # Layout das 4 abas (Escrever, Minha Caligrafia, Folha-Guia & Scan, Configurações)
│   ├── js/                          # app.js, digital_pad.js, dnd.js, editor.js, i18n.js, inspector.js, modals.js, pdf_regions.js, preview.js, project_io.js, settings.js, sheets.js
│   │   └── locales/                 # pt-BR.js, en.js, es.js, ru.js, fr.js
│   └── styles/                      # tokens.css e app.css
└── tests/
    ├── _i18n_helper.py              # Helper para extração de dicionários i18n
    ├── test_pipeline.py             # Pipeline ponta a ponta sintético
    ├── test_backend.py              # Perfis, projetos, Demo e HandwriteBridge
    ├── test_omr_autodetect.py       # Detecção OMR, reordenação e fallback manual
    ├── test_digital_pad.py          # Captura direta de glifos no Digital Pad
    ├── test_french_support.py       # Suporte FR, cobertura Demo e compatibilidade OMR
    ├── test_latex_level3.py         # Matrizes, sistemas, align/align* e \boxed
    ├── test_highlights_and_figures.py # Marcação inline e blocos de figura
    ├── test_pdf_regions.py          # Modo de preenchimento PDF por regiões
    ├── test_procedural_variation.py # Microvariação procedural e flag CLI
    ├── test_ui_dnd_split.py         # Divisória arrastável, drag-and-drop e paridade i18n
    ├── test_updates.py              # Verificador de atualizações e paridade i18n
    ├── test_audit_lote1.py          # Regressão e concorrência (auditoria Lote 1)
    ├── test_audit_lote2.py          # Regressão e integração (auditoria Lote 2)
    ├── test_bump_version.py         # Consistência e atualização das âncoras de versão
    ├── test_latex_tokenizer.py      # Handlers do tokenizador LaTeX e degradação segura
    ├── test_logging_setup.py        # Logging rotativo UTF-8 e hooks de exceção
    ├── test_renderer_compose.py     # Paginação, box mode e ordem de camadas
    ├── test_renderer_items.py       # Seleção de glifos e preparo de tokens
    ├── test_safe_port.py            # Portas restritas WHATWG/Chromium e drop nativo
    ├── test_updater.py              # Staging, verificação SHA-256 e ponte do updater
    ├── test_page_sizing_and_artbook.py # Presets físicos, DPI/mm e edição multi-página
    ├── test_export_quality_lossless.py # Exportação lossless pypdf/pypdfium2 e tinta escaneada
    ├── test_artbook_lote_b.py       # Livreto 2-up, ajustes por página e miniaturas
    └── test_comics_lote_c.py        # Balões, halo, rotação, presets e PNG/CBZ
```

Fluxo desktop: o frontend estático em `ui/` (`PT-BR`, `EN`, `ES`, `RU`, `FR`) comunica-se via `pywebview` (`js_api`) com `HandwriteBridge` em [src/handwrite/bridge.py](src/handwrite/bridge.py), que orquestra os módulos de [src/handwrite/](src/handwrite/__init__.py) usando servidor HTTP local embutido (`http_server=True`).

</details>

<details>
<summary>Detalhes Técnicos, Parâmetros CLI e Fluxo Interno</summary>

### Folha-guia A4, fiduciais e especificação OMR

- **Dimensões:** A4 (`210 × 297 mm`), resolução canônica `2480 × 3508 px` (`300 DPI`), grade `9 × 12` células.
- **Fiduciais:** 4 quadrados pretos de `10 × 10 mm` nos cantos (`[15, 15]`, `[195, 15]`, `[195, 282]`, `[15, 282]` mm).
- **Barra OMR no topo (`14` células):** `1` célula de calibração preta + `4` bits de tipo de folha (`1=pt-BR`, `2=en`, `3=es`, `4=ru`, `5=matematica`, `6=all_v1` legado sem FR, `7=fr`, `8=all` v1.1.0 com FR) + `4` bits de índice de página + `4` bits de checksum (`XOR 0xA`) + `1` célula de calibração branca.

### Pipeline interno de extração e renderização

1. **Extração ([src/handwrite/extractor.py](src/handwrite/extractor.py)):** normalização de iluminação por divisão do fundo local → detecção dos 4 fiduciais e cálculo do centro projetivo pela interseção das diagonais → retificação homográfica para `2480 × 3508 px` → leitura opcional da barra OMR → extração do canal alfa por célula com filtragem de ruído e cálculo de `baseline_offset` → gravação atômica de `metadados.json` com lock reentrante por perfil.
2. **Renderização e exportação ([src/handwrite/renderer.py](src/handwrite/renderer.py), [src/handwrite/latex.py](src/handwrite/latex.py), [src/handwrite/paper.py](src/handwrite/paper.py), [src/handwrite/scanner.py](src/handwrite/scanner.py), [src/handwrite/artbook.py](src/handwrite/artbook.py), [src/handwrite/comics.py](src/handwrite/comics.py)):** LaTeX Nível 3 (matrizes, sistemas, `align`/`align*`, `\boxed`), marcação inline (`[hl]`, `[u]`, `[s]`) e figuras `[img:...]` → quebra de linha com ritmo humano e microvariação procedural (ou quebra elíptica para balões em `PDF Regions`) → composição sobre pauta A4, tamanho físico configurado ou folha personalizada com ajustes não-destrutivos por página → efeito escaneado opcional (`ink_only` para preservar a arte ou `full_page`) → exportação PDF sem perda via pypdf e pypdfium2 (com imposição de livreto 2-up `LTR`/`RTL` opcional), PNGs numerados ou CBZ.

### Parâmetros CLI reais

| Script | Flag | Descrição / Padrão |
| --- | --- | --- |
| `gerar_folha.py` | `--tipo` | `texto`, `pt` (padrão), `en`, `es`, `ru`, `fr`, `matematica`, `math`, `all` |
| `gerar_folha.py` | `--pdf` | PDF de saída (padrão: `saida/folha_guia.pdf` ou `saida/folha_guia_<tipo>.pdf`) |
| `gerar_folha.py` | `--layout` | JSON de layout (padrão: `saida/layout.json` ou `saida/layout_<tipo>.json`) |
| `gerar_folha.py` | `--variacoes` | Número de variações por caractere (padrão: `3`) |
| `extrair_glifos.py` | `--imagens` | Obrigatório — lista ordenada de imagens (JPG/PNG) das páginas |
| `extrair_glifos.py` | `--layout` | Caminho do `layout.json` (padrão: `saida/layout.json`) |
| `extrair_glifos.py` | `--saida` | Pasta de saída para glifos e `metadados.json` (padrão: `glifos`) |
| `extrair_glifos.py` | `--acumular` | Acumula novas variações preservando glifos existentes |
| `renderizar_texto.py` | `--texto` | Obrigatório — arquivo `.txt` UTF-8 de entrada |
| `renderizar_texto.py` | `--glifos` | Pasta do perfil com `metadados.json` (padrão: `glifos`) |
| `renderizar_texto.py` | `--pasta-imagens` | Pasta permitida para resolver tags de figuras `[img:...]` |
| `renderizar_texto.py` | `--pauta` / `--pauta-mm` | Ativa pauta A4 e define espaçamento em mm (ex.: `6`, `7`, `8`, `10`) |
| `renderizar_texto.py` | `--fundo` | PDF ou imagem (PNG/JPG) de folha pautada personalizada |
| `renderizar_texto.py` | `--cor` | Cor da tinta em hexadecimal (padrão: `#1A1A1A`) |
| `renderizar_texto.py` | `--escala` / `--espacamento` | Fator de escala (padrão: `0.5`) e multiplicador de espaçamento (padrão: `1.0`) |
| `renderizar_texto.py` | `--saida` | Saída PDF e/ou PNGs (padrão: `saida/documento.pdf`) |
| `renderizar_texto.py` | `--seed` | Semente opcional para reprodutibilidade |
| `renderizar_texto.py` | `--latex` / `--sem-latex` | Ativa (padrão) ou desativa interpretação LaTeX Nível 3 |
| `renderizar_texto.py` | `--ritmo-humano` / `--sem-ritmo` | Ativa (padrão) ou desativa variação orgânica de margem, linha de base e pressão |
| `renderizar_texto.py` | `--micro-variacao` | Intensidade da microvariação procedural nos glifos (`0.0` a `1.0`; padrão `0.5`) |
| `renderizar_texto.py` | `--escaneado` | Aplica acabamento visual de folha escaneada |
| `renderizar_texto.py` | `--centralizar-equacoes` / `--sem-centralizar-equacoes` | Centraliza (padrão) ou alinha à esquerda equações em bloco |
| `renderizar_texto.py` | `--pular-primeira-linha` | Pula a primeira linha útil em todas as páginas renderizadas |
| `renderizar_texto.py` | `--pagina` | Preset físico de página: `original` (padrão), `a4`, `a5`, `b5`, `comic_us`, `square_21`, `a3`, `letter`, `legal`, `custom` |
| `renderizar_texto.py` | `--largura-mm` / `--altura-mm` | Largura e altura personalizadas em mm (`50`–`600 mm`, usadas com `--pagina custom`) |
| `renderizar_texto.py` | `--orientacao` | Orientação da página: `portrait` (padrão) ou `landscape` |
| `renderizar_texto.py` | `--ajuste-fundo` | Modo de ajuste da folha de fundo: `contain` (padrão), `cover` ou `stretch` |
| `renderizar_texto.py` | `--qualidade` | Perfil de qualidade do PDF exportado: `lossless` (padrão), `print_600`, `standard_300` ou `web` |

### Limites de interface e resolução de dados

- **Drag-and-drop:** até `50 MiB` por arquivo e até `64` arquivos por soltura, com limpeza automática de temporários ao fechar a janela.
- **Divisória do editor:** intervalo de `0.28` a `0.72` (padrão `0.50`).
- **Prévia rápida:** limitada a `10` páginas no modo contínuo (largura máx. `1100 px` no modo contínuo e `1600 px` em `PDF Regions`, JPEG qualidade `92` — `src/handwrite/bridge.py`); a exportação PDF inclui o documento completo.
- **Documentos PDF/imagens (PDF Regions):** até `200` páginas por documento, `50 MiB` por arquivo, dimensão máx. de raster `12000 px` e limite de `100.000.000` pixels (`src/handwrite/paper.py`).
- **Página personalizada e estúdio de quadrinhos:** dimensões físicas entre `50` e `600 mm`, até `32` presets personalizados de região por projeto, padding `0–25%`, rotação `-180°` a `+180°`, halo `0–12 px` e recorte de bordas por página `0–45%` (`src/handwrite/paper.py`, `src/handwrite/artbook.py`, `src/handwrite/comics.py`).
- **Persistência no executável:** usa `%LOCALAPPDATA%\HandwritePy` por padrão; ativa modo portátil se encontrar `portable.flag`, `.portable`, `perfis/`, `preferencias.json` ou `glifos/metadados.json` no diretório do `.exe`.
- **Projetos `.hwpy`:** até `250` regiões, `15 MiB` para PDF embutido, `64 MiB` no total para figuras e `128 MiB` para o projeto completo (`src/handwrite/projects.py`).
- **Logs:** `src/handwrite/logging_setup.py` grava `logs/app.log` em UTF-8 com rotação a cada `1 MiB` (`1_048_576` bytes) e mantém `3` backups.

</details>

<details>
<summary>Desenvolvimento e Testes</summary>

Execute toda a suíte automatizada com `pytest`:

```cmd
.venv\Scripts\python.exe -m pytest tests -q
```

Em ambientes com o `.venv` ativado:

```bash
pytest tests -q
```

O CI executa `ruff check`, `python scripts/bump_version.py --check`, `pytest tests -q` e a checagem de sintaxe JavaScript com `node --check` em `ui/js/**/*.js`.

### Arquivos de teste

| Arquivo | Cobertura principal |
| --- | --- |
| [tests/test_pipeline.py](tests/test_pipeline.py) | Teste sintético ponta a ponta do pipeline folha → extração → renderização |
| [tests/test_backend.py](tests/test_backend.py) | Gestão de perfis, projetos `.hwpy`, perfil `Demo` e `HandwriteBridge` |
| [tests/test_omr_autodetect.py](tests/test_omr_autodetect.py) | Detecção automática OMR, reordenação de páginas e fallback manual |
| [tests/test_digital_pad.py](tests/test_digital_pad.py) | Captura direta de glifos no Digital Pad |
| [tests/test_french_support.py](tests/test_french_support.py) | Suporte FR, cobertura de 100% do perfil `Demo` e compatibilidade OMR |
| [tests/test_latex_level3.py](tests/test_latex_level3.py) | Matrizes, sistemas, `align`/`align*` e `\boxed` |
| [tests/test_highlights_and_figures.py](tests/test_highlights_and_figures.py) | Marcação inline e blocos de figura |
| [tests/test_pdf_regions.py](tests/test_pdf_regions.py) | Modo de preenchimento PDF por regiões |
| [tests/test_procedural_variation.py](tests/test_procedural_variation.py) | Microvariação procedural e flag CLI |
| [tests/test_ui_dnd_split.py](tests/test_ui_dnd_split.py) | Divisória arrastável, drag-and-drop e paridade de chaves i18n |
| [tests/test_updates.py](tests/test_updates.py) | Verificação de atualizações das builds da loja e paridade i18n |
| [tests/test_audit_lote1.py](tests/test_audit_lote1.py) | Regressão e concorrência (auditoria Lote 1) |
| [tests/test_audit_lote2.py](tests/test_audit_lote2.py) | Regressão e integração (auditoria Lote 2) |
| [tests/test_bump_version.py](tests/test_bump_version.py) | Consistência e atualização atômica das âncoras de versão |
| [tests/test_latex_tokenizer.py](tests/test_latex_tokenizer.py) | Handlers do tokenizador LaTeX, moeda BRL, estilos e degradação segura |
| [tests/test_logging_setup.py](tests/test_logging_setup.py) | Logging rotativo UTF-8, idempotência e hooks de exceção |
| [tests/test_renderer_compose.py](tests/test_renderer_compose.py) | Paginação, `max_paginas`, `box mode`, ordem de camadas e bloco de figura |
| [tests/test_renderer_items.py](tests/test_renderer_items.py) | Contexto, escolha sem repetição imediata, warnings únicos e preparo de tokens |
| [tests/test_safe_port.py](tests/test_safe_port.py) | Filtro de portas restritas WHATWG/Chromium, porta localhost livre e drop nativo |
| [tests/test_updater.py](tests/test_updater.py) | Capacidades do updater, staging, verificação SHA-256 e ponte |
| [tests/test_page_sizing_and_artbook.py](tests/test_page_sizing_and_artbook.py) | Presets físicos de página, conversão DPI/mm, encaixe de fundo e montagem/edição multi-página |
| [tests/test_export_quality_lossless.py](tests/test_export_quality_lossless.py) | Exportação PDF lossless/vetorial via pypdf/pypdfium2, raster em 1 passo e modo escaneado apenas na tinta |
| [tests/test_artbook_lote_b.py](tests/test_artbook_lote_b.py) | Imposição de livreto (`LTR`/`RTL`), ajustes não-destrutivos por página, limpeza de scan e miniaturas |
| [tests/test_comics_lote_c.py](tests/test_comics_lote_c.py) | Estúdio de quadrinhos: balões elípticos/arredondados, contorno/halo, rotação livre, auto-ajuste, presets e exportação PNG/CBZ |

> **Nota:** para regenerar o perfil sintético embutido em `assets/demo_profile/`, execute `python scripts/gerar_demo_profile.py` (usa fontes TTF do sistema).

</details>

## Créditos e Licença

Projeto desenvolvido e mantido por [MKDV13](https://github.com/MKDV13) — repositório oficial [MKDV13/handwrite-py](https://github.com/MKDV13/handwrite-py) (`v1.5.1`).

Distribuído sob a [EULA Source-Available](LICENSE). As versões até `v1.5.0` permanecem sob MIT, conforme [LICENSE-MIT-1.5.0.txt](LICENSE-MIT-1.5.0.txt).
