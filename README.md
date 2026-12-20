<div align="center">

<img src="assets/icon.png" alt="HandwritePy" width="72" />

# HandwritePy

Aplicação desktop que transforma texto digitado e expressões LaTeX em páginas manuscritas realistas usando sua própria caligrafia capturada em folhas-guia A4.

[![Versão](https://img.shields.io/badge/versão-v1.0.1-2563EB?style=flat-square)](https://github.com/MKDV13/handwrite-py/releases/latest)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![UI](https://img.shields.io/badge/UI-pywebview-0F766E?style=flat-square)
![Stack](https://img.shields.io/badge/Stack-OpenCV%20%C2%B7%20Pillow%20%C2%B7%20ReportLab%20%C2%B7%20PyMuPDF-4B5563?style=flat-square)

🇧🇷 **Português** · [🇺🇸 English](docs/README.en.md) · [🇪🇸 Español](docs/README.es.md) · [🇫🇷 Français](docs/README.fr.md) · [🇷🇺 Русский](docs/README.ru.md)

[Visão Geral](#visão-geral) · [Recursos e Módulos](#recursos-e-módulos) · [Instalação e Início Rápido](#instalação-e-início-rápido) · [Folhas-Guia](#fluxo-rápido-e-preenchimento-das-folhas-guia) · [Executável e Privacidade](#executável-windows-e-privacidade) · [Referência Técnica](#referência-técnica) · [Créditos](#créditos)

</div>

## Visão Geral

O **HandwritePy** converte texto UTF-8 e fórmulas matemáticas em LaTeX em páginas A4 com aparência manuscrita natural, geradas a partir de múltiplas variações da sua própria letra extraídas de folhas-guia impressas e escaneadas.

Principais diferenciais:

- **Caligrafia real por folha-guia:** extraia múltiplas variações por caractere a partir de folhas-guia A4 escaneadas (*Português (PT-BR)*, *Inglês (EN)*, *Espanhol (ES)*, *Russo (RU)* e *Matemática & Física*) para evitar repetição mecânica.
- **Detecção automática de folha-guia (OMR):** as novas folhas-guia trazem um marcador OMR no topo que identifica automaticamente o tipo/idioma e a ordem das páginas (mesmo escaneadas fora de ordem), dispensando a seleção manual de `layout*.json` (a seleção manual continua disponível como fallback para folhas antigas ou scans de baixa qualidade).
- **Suporte a LaTeX (Níveis 1 e 2):** renderize frações (`\frac`), raízes (`\sqrt`), integrais (`\int`, `\iint`, `\iiint`, `\oint`), somatórios e produtórios (`\sum`, `\prod`), vetores (`\vec`), símbolos matemáticos/gregos e blocos de equação `$$...$$` centralizados.
- **Pautas em mm e folha personalizada:** escolha presets de pauta (`6 mm`, `7 mm`, `8 mm`, `10 mm` ou `Sem pauta`) ou importe uma folha própria em PDF/imagem (`Folha personalizada (PDF/Img)`) com detecção automática de linhas e margens úteis.
- **Ritmo humano e modo folha escaneada:** adicione variação orgânica de linha de base e espaçamento, alterne cores de caneta (`Preta`, `Azul`, `Vermelha` ou hexadecimal personalizada), limpe formatação de texto de IA (`Limpar texto de IA`) e aplique acabamento realista de folha escaneada (papel off-white, textura e micro-rotação).
- **Inspetor visual de glifos:** acompanhe em **Minha Caligrafia** a cobertura de caracteres (`PT-BR`, `EN`, `ES`, `RU` e `Matemática`), ajuste o deslocamento da linha de base por caractere, exclua variações indesejadas e gerencie múltiplos perfis.
- **Usabilidade desktop:**
  - **Drag-and-drop:** arraste e solte arquivos `.hwpy` em qualquer aba, PDFs/imagens/`layout*.json` na aba **Folha-Guia & Scan** e folha de fundo personalizada (PDF/imagem) na aba **Escrever**.
  - **Divisória arrastável:** redimensione os painéis do editor e da prévia entre `28%` e `72%` (duplo clique restaura `50%`; a preferência é salva automaticamente).
  - **Verificador de atualizações:** checagem automática e manual de novas versões via GitHub Releases (`MKDV13/handwrite-py`).
  - **Atalho no Windows e persistência segura:** botão nas **Configurações** para criar `HandwritePy.lnk` na Área de Trabalho e persistência segura em `%LOCALAPPDATA%\HandwritePy` no modo executável.
- **Projetos e localização:** salve e reabra projetos `.hwpy`, alterne o idioma da interface entre `PT-BR`, `EN`, `ES` e `RU`, e escolha o tema (`Sistema`, `Claro` ou `Escuro`).

> [!IMPORTANT]
> O **HandwritePy** trabalha com glifos individuais, entregando resultados mais realistas com **letra de forma (bastão) ou semi-cursiva**, e não com caligrafia cursiva totalmente conectada. Ao preencher e escanear folhas-guia, preserve intactos os **4 marcadores fiduciais nos cantos** e o **marcador OMR no topo** para garantir o alinhamento e a identificação automática das páginas.

## Recursos e Módulos

### Módulos e scripts principais

| Arquivo / Módulo | Papel no projeto | Interface / Ponto de entrada |
| --- | --- | --- |
| [main.py](main.py) | Aplicação desktop principal (`v1.0.1`) via `pywebview` com 4 abas: **Escrever**, **Minha Caligrafia**, **Folha-Guia & Scan** e **Configurações** | GUI desktop (`python main.py`) |
| [src/handwrite/bridge.py](src/handwrite/bridge.py) | Ponte `HandwriteBridge` (`js_api` do `pywebview`): renderização de prévias, exportação PDF, drag-and-drop, divisória, atalho Windows e verificador de atualizações | API interna |
| [src/handwrite/sheets.py](src/handwrite/sheets.py) · [gerar_folha.py](gerar_folha.py) | Geração de folhas-guia A4 em PDF com fiduciais, barra OMR no topo e `layout*.json` de fallback | CLI e API |
| [src/handwrite/extractor.py](src/handwrite/extractor.py) · [extrair_glifos.py](extrair_glifos.py) | Normalização de iluminação, detecção de fiduciais e OMR, retificação projetiva e extração de glifos RGBA + `metadados.json` | CLI e API |
| [src/handwrite/renderer.py](src/handwrite/renderer.py) · [renderizar_texto.py](renderizar_texto.py) | Composição tipográfica manuscrita, quebra de linha, blocos de equação, ritmo humano e exportação em PDF/PNG | CLI e API |
| [src/handwrite/latex.py](src/handwrite/latex.py) | Parser e tokenizador LaTeX Níveis 1 e 2 (`FractionToken`, `SqrtToken`, `TallOpToken`, delimitadores `2L` e `\vec`) | API interna |
| [src/handwrite/paper.py](src/handwrite/paper.py) | Criação de página A4 pautada/em branco e detecção automática de linhas e margens em folha personalizada (PDF/imagem) | API interna |
| [src/handwrite/scanner.py](src/handwrite/scanner.py) | Acabamento visual de folha escaneada (papel off-white, composição multiply, textura e micro-rotação) | API interna |
| [src/handwrite/profiles.py](src/handwrite/profiles.py) | Gestão de perfis (criação, clonagem, exclusão de variações, ajuste de linha de base, escrita atômica e resolução de diretório gravável) | API interna |
| [src/handwrite/projects.py](src/handwrite/projects.py) | Leitura/gravação de projetos `.hwpy` (schema `1.0`) e higienização de texto (`limpar_texto_ia`) | API interna |
| [app.py](app.py) | Interface desktop alternativa (legada) em `customtkinter` com 3 abas | GUI alternativa |
| [scripts/gerar_demo_profile.py](scripts/gerar_demo_profile.py) | Gerador do perfil sintético somente leitura `Demo` em `assets/demo_profile/` | Script utilitário |

### Formatos, pautas e opções suportadas

| Categoria | Valores suportados | Observações |
| --- | --- | --- |
| **Conjuntos de folha-guia** | `pt` / `texto` (PT-BR), `en`, `es`, `ru`, `matematica` / `math`, `all` | Padrão no CLI: `texto` (PT-BR); variações padrão: `3` por caractere |
| **Pautas embutidas** | `6 mm` (*Compacta*), `7 mm` (*Universitária*, padrão), `8 mm` (*Almaço*), `10 mm` (*Larga*), `Sem pauta` | Mais modo `Folha personalizada (PDF/Img)` com detecção automática |
| **Arquivos de scan / fundo** | `.pdf`, `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tif`, `.tiff` | Até `50 MiB` por arquivo e até `64` arquivos por soltura no drag-and-drop |
| **Projetos e layouts** | `.hwpy` (projetos), `layout*.json` (fallback manual de folha-guia) | `.hwpy` pode ser solto em qualquer aba |
| **Cores rápidas de caneta** | `Preta` (`#141414`), `Azul`, `Vermelha` | Também aceita cor hexadecimal `#RGB` ou `#RRGGBB` (`--cor` no CLI) |
| **Idiomas da interface** | `PT-BR`, `EN`, `ES`, `RU` | Temas: `Sistema`, `Claro` e `Escuro` |

## Instalação e Início Rápido

### Pré-requisitos

- **Python 3.10+**
- No Windows, **Microsoft Edge WebView2 Runtime** (necessário para o `pywebview`; normalmente já vem pré-instalado no Windows 10/11).
- As dependências completas estão listadas em [requirements.txt](requirements.txt): `opencv-python-headless`, `pillow`, `reportlab`, `numpy`, `pytest`, `customtkinter`, `pymupdf`, `pyinstaller` e `pywebview`.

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
> Para testar imediatamente sem escanear nenhuma folha, mantenha selecionado o perfil somente leitura **Demo** embutido ([assets/demo_profile/metadados.json](assets/demo_profile/metadados.json) — **245 caracteres**, **490 variações**). Digite um texto ou equações LaTeX na aba **Escrever**, clique em **Atualizar prévia** e salve o resultado com **Exportar PDF**.

### Exemplos rápidos via CLI

Os wrappers na raiz expõem o pipeline diretamente no terminal (use `python` no lugar de `.venv\Scripts\python.exe` no Linux/macOS):

```cmd
REM 1. Gerar folha-guia A4 (PT-BR) com 3 variações por caractere + layout JSON de fallback
.venv\Scripts\python.exe gerar_folha.py --tipo pt --variacoes 3 --pdf saida/folha_guia_pt.pdf --layout saida/layout_pt.json

REM 2. Extrair glifos RGBA de páginas escaneadas para uma pasta de saída
.venv\Scripts\python.exe extrair_glifos.py --imagens fotos/pagina1.png fotos/pagina2.png --layout saida/layout_pt.json --saida glifos

REM 3. Renderizar um arquivo .txt UTF-8 com pauta de 7 mm, LaTeX, ritmo humano e efeito escaneado
.venv\Scripts\python.exe renderizar_texto.py --texto entrada.txt --glifos assets/demo_profile --pauta --pauta-mm 7 --cor "#141414" --latex --ritmo-humano --escaneado --saida saida/documento.pdf
```

## Fluxo Rápido e Preenchimento das Folhas-Guia

### Os 4 passos

1. **Gerar folha-guia:** abra **Folha-Guia & Scan**, escolha o tipo de folha (*Português (PT-BR)*, *Inglês (EN)*, *Espanhol (ES)*, *Russo (RU)* ou *Matemática & Física*), defina o número de variações por caractere e gere o PDF A4 (com o marcador OMR no topo; um arquivo `layout*.json` de fallback também é salvo junto).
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

Baixe o executável portátil `HandwritePy.exe` diretamente em [GitHub Releases](https://github.com/MKDV13/handwrite-py/releases/latest). No modo executável:

- Perfis e configurações têm persistência segura em `%LOCALAPPDATA%\HandwritePy` (ou na própria pasta do executável em modo portátil, caso exista `portable.flag`, `.portable`, `perfis/`, `preferencias.json` ou `glifos/metadados.json`).
- É possível criar o atalho `HandwritePy.lnk` na Área de Trabalho diretamente em **Configurações**.
- O aplicativo verifica atualizações automática e manualmente via GitHub Releases (`MKDV13/handwrite-py`) com validação estrita de URL e SemVer.

> [!WARNING]
> **Aviso do Windows SmartScreen:** o `HandwritePy.exe` portátil não possui certificado pago de assinatura de código. Na primeira execução, o Windows SmartScreen pode exibir *"O Windows protegeu o computador"*. Clique em **Mais informações → Executar assim mesmo** para abrir o aplicativo.

### Gerando o executável localmente

Com `pyinstaller` e `pywebview` instalados no `.venv`, execute [build_exe.bat](build_exe.bat):

```bat
build_exe.bat
```

O script usa o arquivo local `HandwritePy.spec` (não rastreado no Git) para gerar `dist\HandwritePy.exe` empacotando `ui/`, `assets/demo_profile/`, `assets/icon.ico` e `assets/icon.png`, e também cria o atalho `HandwritePy.lnk` na Área de Trabalho.

### Privacidade

Nunca envie para um repositório público suas pastas de glifos pessoais, scans, PDFs gerados ou arquivos de projeto. O arquivo [.gitignore](.gitignore) já bloqueia `glifos/`, `perfis/`, `fotos/`, `scans/`, `saida/`, `entrada.txt`, `*.pdf`, `*.hwpy` e imagens soltas na raiz, mantendo `assets/demo_profile/` rastreado.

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
├── app.py                           # Interface desktop alternativa/legada (CustomTkinter)
├── gerar_folha.py                   # Wrapper CLI -> handwrite.sheets
├── extrair_glifos.py                # Wrapper CLI -> handwrite.extractor
├── renderizar_texto.py              # Wrapper CLI -> handwrite.renderer / latex / paper / scanner
├── build_exe.bat                    # Script de empacotamento PyInstaller (Windows)
├── requirements.txt                 # Dependências Python
├── .gitignore                       # Regras de privacidade e arquivos ignorados
├── assets/
│   ├── icon.ico                     # Ícone Windows
│   ├── icon.png                     # Ícone multiplataforma
│   └── demo_profile/                # Perfil sintético Demo (245 chars / 490 variações)
├── scripts/
│   └── gerar_demo_profile.py        # Gerador do perfil sintético Demo
├── src/handwrite/
│   ├── __init__.py                  # Versão (1.0.1) e exportações públicas
│   ├── bridge.py                    # HandwriteBridge (js_api, DnD, split, updater)
│   ├── sheets.py                    # Folhas-guia A4, fiduciais e codificação OMR
│   ├── extractor.py                 # Retificação projetiva, OMR e extração RGBA
│   ├── renderer.py                  # Renderização A4 (PNG/PDF), ritmo e alinhamento
│   ├── latex.py                     # Parser/tokenizador LaTeX Níveis 1 e 2
│   ├── paper.py                     # Pautas A4 e detecção de folha personalizada
│   ├── scanner.py                   # Acabamento de folha escaneada (multiply/textura)
│   ├── profiles.py                  # Perfis, escrita atômica e diretório gravável
│   └── projects.py                  # Projetos .hwpy (schema 1.0) e limpar_texto_ia
├── ui/
│   ├── index.html                   # Layout das 4 abas (Escrever, Minha Caligrafia, Folha-Guia & Scan, Configurações)
│   ├── js/                          # app.js, editor.js, i18n.js, inspector.js, preview.js, sheets.js
│   └── styles/                      # tokens.css e app.css
└── tests/
    ├── test_pipeline.py             # Pipeline ponta a ponta sintético
    ├── test_backend.py              # Perfis, projetos, Demo e HandwriteBridge
    ├── test_omr_autodetect.py       # Detecção OMR, reordenação e fallback manual
    ├── test_ui_dnd_split.py         # Divisória arrastável, drag-and-drop e paridade i18n
    ├── test_updates.py              # Verificador de atualizações e paridade i18n
    ├── test_audit_lote1.py          # Regressão e concorrência (auditoria Lote 1)
    └── test_audit_lote2.py          # Regressão e integração (auditoria Lote 2)
```

Fluxo desktop: o frontend estático em `ui/` (`PT-BR`, `EN`, `ES`, `RU`) comunica-se via `pywebview` (`js_api`) com `HandwriteBridge` em [src/handwrite/bridge.py](src/handwrite/bridge.py), que orquestra os módulos de [src/handwrite/](src/handwrite/__init__.py) usando servidor HTTP local embutido (`http_server=True`).

</details>

<details>
<summary>Detalhes Técnicos, Parâmetros CLI e Fluxo Interno</summary>

### Folha-guia A4, fiduciais e especificação OMR

- **Dimensões:** A4 (`210 × 297 mm`), resolução canônica `2480 × 3508 px` (`300 DPI`), grade `9 × 12` células.
- **Fiduciais:** 4 quadrados pretos de `10 × 10 mm` nos cantos (`[15, 15]`, `[195, 15]`, `[195, 282]`, `[15, 282]` mm).
- **Barra OMR no topo (`14` células):** `1` célula de calibração preta + `4` bits de tipo de folha (`1=pt-BR`, `2=en`, `3=es`, `4=ru`, `5=matematica`, `6=all`) + `4` bits de índice de página + `4` bits de checksum (`XOR 0xA`) + `1` célula de calibração branca.

### Pipeline interno de extração e renderização

1. **Extração ([src/handwrite/extractor.py](src/handwrite/extractor.py)):** normalização de iluminação por divisão do fundo local → detecção dos 4 fiduciais e cálculo do centro projetivo pela interseção das diagonais → retificação homográfica para `2480 × 3508 px` → leitura opcional da barra OMR → extração do canal alfa por célula com filtragem de ruído e cálculo de `baseline_offset` → gravação atômica de `metadados.json` com lock reentrante por perfil.
2. **Renderização ([src/handwrite/renderer.py](src/handwrite/renderer.py), [src/handwrite/latex.py](src/handwrite/latex.py), [src/handwrite/paper.py](src/handwrite/paper.py), [src/handwrite/scanner.py](src/handwrite/scanner.py)):** tokenização de texto colorido e expressões LaTeX (`FractionToken`, `SqrtToken`, `TallOpToken`, delimitadores `2L`, `\vec`) → quebra de linha com variação orgânica de ritmo humano → composição sobre pauta A4 gerada ou folha personalizada (com detecção morfológica de linhas horizontais e margens) → acabamento escaneado opcional (papel off-white, iluminação suave, absorção multiply, textura e micro-rotação).

### Parâmetros CLI reais

| Script | Flag | Descrição / Padrão |
| --- | --- | --- |
| `gerar_folha.py` | `--tipo` | `texto`, `pt` (padrão), `en`, `es`, `ru`, `matematica`, `math`, `all` |
| `gerar_folha.py` | `--pdf` | PDF de saída (padrão: `saida/folha_guia.pdf` ou `saida/folha_guia_<tipo>.pdf`) |
| `gerar_folha.py` | `--layout` | JSON de layout (padrão: `saida/layout.json` ou `saida/layout_<tipo>.json`) |
| `gerar_folha.py` | `--variacoes` | Número de variações por caractere (padrão: `3`) |
| `extrair_glifos.py` | `--imagens` | Obrigatório — lista ordenada de imagens (JPG/PNG) das páginas |
| `extrair_glifos.py` | `--layout` | Caminho do `layout.json` (padrão: `saida/layout.json`) |
| `extrair_glifos.py` | `--saida` | Pasta de saída para glifos e `metadados.json` (padrão: `glifos`) |
| `extrair_glifos.py` | `--acumular` | Acumula novas variações preservando glifos existentes |
| `renderizar_texto.py` | `--texto` | Obrigatório — arquivo `.txt` UTF-8 de entrada |
| `renderizar_texto.py` | `--glifos` | Pasta do perfil com `metadados.json` (padrão: `glifos`) |
| `renderizar_texto.py` | `--pauta` / `--pauta-mm` | Ativa pauta A4 e define espaçamento em mm (ex.: `6`, `7`, `8`, `10`) |
| `renderizar_texto.py` | `--fundo` | PDF ou imagem (PNG/JPG) de folha pautada personalizada |
| `renderizar_texto.py` | `--cor` | Cor da tinta em hexadecimal (padrão: `#1A1A1A`) |
| `renderizar_texto.py` | `--escala` / `--espacamento` | Fator de escala (padrão: `0.5`) e multiplicador de espaçamento (padrão: `1.0`) |
| `renderizar_texto.py` | `--saida` | Saída PDF e/ou PNGs (padrão: `saida/documento.pdf`) |
| `renderizar_texto.py` | `--seed` | Semente opcional para reprodutibilidade |
| `renderizar_texto.py` | `--latex` / `--sem-latex` | Ativa (padrão) ou desativa interpretação LaTeX Níveis 1 e 2 |
| `renderizar_texto.py` | `--ritmo-humano` / `--sem-ritmo` | Ativa (padrão) ou desativa variação orgânica de margem, linha de base e pressão |
| `renderizar_texto.py` | `--escaneado` | Aplica acabamento visual de folha escaneada |
| `renderizar_texto.py` | `--centralizar-equacoes` / `--sem-centralizar-equacoes` | Centraliza (padrão) ou alinha à esquerda equações em bloco |
| `renderizar_texto.py` | `--pular-primeira-linha` | Pula a primeira linha útil em todas as páginas renderizadas |

### Limites de interface e resolução de dados

- **Drag-and-drop:** até `50 MiB` por arquivo e até `64` arquivos por soltura, com limpeza automática de temporários ao fechar a janela.
- **Divisória do editor:** intervalo de `0.28` a `0.72` (padrão `0.50`).
- **Prévia rápida:** limitada a `10` páginas (largura máx. `1100 px`, JPEG qualidade `88`); a exportação PDF inclui o documento completo.
- **Persistência no executável:** usa `%LOCALAPPDATA%\HandwritePy` por padrão; ativa modo portátil se encontrar `portable.flag`, `.portable`, `perfis/`, `preferencias.json` ou `glifos/metadados.json` no diretório do `.exe`.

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

### Arquivos de teste

| Arquivo | Cobertura principal |
| --- | --- |
| [tests/test_pipeline.py](tests/test_pipeline.py) | Teste sintético ponta a ponta do pipeline folha → extração → renderização |
| [tests/test_backend.py](tests/test_backend.py) | Gestão de perfis, projetos `.hwpy`, perfil `Demo` e `HandwriteBridge` |
| [tests/test_omr_autodetect.py](tests/test_omr_autodetect.py) | Detecção automática OMR, reordenação de páginas e fallback manual |
| [tests/test_ui_dnd_split.py](tests/test_ui_dnd_split.py) | Divisória arrastável, drag-and-drop e paridade de chaves i18n |
| [tests/test_updates.py](tests/test_updates.py) | Verificador de atualizações via GitHub Releases, SemVer e segurança de URL |
| [tests/test_audit_lote1.py](tests/test_audit_lote1.py) | Regressão e concorrência (auditoria Lote 1) |
| [tests/test_audit_lote2.py](tests/test_audit_lote2.py) | Regressão e integração (auditoria Lote 2) |

> **Nota:** para regenerar o perfil sintético embutido em `assets/demo_profile/`, execute `python scripts/gerar_demo_profile.py` (usa fontes TTF do sistema).

</details>

## Créditos

Projeto desenvolvido e mantido por [MKDV13](https://github.com/MKDV13) — repositório oficial [MKDV13/handwrite-py](https://github.com/MKDV13/handwrite-py) (`v1.0.1`).
