# HandwritePy v1.0.0

[English](README.md) | **Português (PT-BR)** | [Español](README.es.md) | [Русский](README.ru.md)

O **HandwritePy** é uma aplicação desktop que transforma texto digitado e expressões em LaTeX em páginas manuscritas realistas a partir da sua própria caligrafia capturada em folhas-guia A4.

## Visão Geral

- **Caligrafia real por folha-guia:** Extraia múltiplas variações por caractere a partir de folhas-guia A4 escaneadas (*Português (PT-BR)*, *Inglês (EN)*, *Espanhol (ES)*, *Russo (RU)* e *Matemática & Física*) para evitar repetição mecânica.
- **Detecção automática de folha-guia (OMR):** As novas folhas-guia trazem um marcador OMR no topo que identifica automaticamente o tipo/idioma e a ordem das páginas (mesmo escaneadas fora de ordem), dispensando a seleção manual de `layout*.json` (a seleção manual continua disponível como fallback para folhas antigas ou scans de baixa qualidade).
- **Suporte a LaTeX:** Renderize frações (`\frac`), raízes (`\sqrt`), integrais (`\int`, `\iint`, `\iiint`, `\oint`), vetores (`\vec`), símbolos matemáticos/gregos e blocos de equação `$$...$$` centralizados.
- **Pautas em mm e folha personalizada:** Use presets de pauta (`6 mm`, `7 mm`, `8 mm`, `10 mm` ou `Sem pauta`) ou importe uma folha própria em PDF/imagem (`Folha personalizada (PDF/Img)`) com detecção automática das linhas e grade.
- **Ritmo humano e modo folha escaneada:** Adicione variação natural de alinhamento e espaçamento, alterne cores de caneta (`Preta`, `Azul`, `Vermelha`), limpe formatação de texto de IA (`Limpar texto de IA`) e aplique acabamento de folha escaneada.
- **Inspetor visual de glifos:** Acompanhe em **Minha Caligrafia** a cobertura de caracteres (`PT-BR`, `EN`, `ES`, `RU` e `Matemática`), ajuste a linha de base de cada caractere, exclua variações indesejadas e gerencie múltiplos perfis.
- **Usabilidade e interface desktop:**
  - **Drag-and-drop:** Arraste e solte arquivos de projeto `.hwpy` em qualquer aba, PDFs/imagens/`layout*.json` na aba **Folha-Guia & Scan** e folha de fundo personalizada (PDF/imagem) na aba **Escrever**.
  - **Divisória arrastável:** Redimensione os painéis do editor e da prévia (duplo clique restaura 50%; a largura escolhida é salva automaticamente).
  - **Verificador de atualizações:** Checagem automática e manual de novas versões via GitHub Releases (`MKDV13/handwrite-py`).
  - **Atalho na Área de Trabalho (Windows) e persistência segura:** Botão nas **Configurações** para criar o atalho `HandwritePy.lnk` na Área de Trabalho, além de persistência segura em `%LOCALAPPDATA%\HandwritePy` no modo executável.
- **Projetos e idiomas:** Salve e reabra projetos `.hwpy`, alterne o idioma da interface entre `PT-BR`, `EN`, `ES` e `RU`, e escolha o tema (`Sistema`, `Claro` ou `Escuro`).

## Como Testar na Hora com o Perfil `Demo`

O repositório já inclui o perfil somente leitura **Demo** (`assets/demo_profile/`), pronto para gerar prévias e exportar PDFs sem precisar escanear nenhuma folha antes.

### Executar pelo código-fonte (Windows)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install pywebview
python main.py
```

1. Inicie o aplicativo (`python main.py`).
2. Mantenha o perfil **Demo** selecionado no topo.
3. Digite um texto ou insira equações LaTeX na aba **Escrever**, clique em **Atualizar prévia** e salve com **Exportar PDF**.

## Fluxo Rápido de Uso

1. **Gerar folha-guia:** Na aba **Folha-Guia & Scan**, escolha o tipo de folha (*Português (PT-BR)*, *Inglês (EN)*, *Espanhol (ES)*, *Russo (RU)* ou *Matemática & Física*), defina as variações por caractere e gere o PDF A4 (com o marcador OMR no topo; um arquivo `layout*.json` de fallback também é salvo junto).
2. **Preencher e escanear:** Imprima a folha-guia, preencha as células com caneta escura e escaneie ou fotografe as páginas.
3. **Importar e extrair:** Selecione ou arraste o PDF ou as imagens escaneadas (mesmo fora de ordem) — o **marcador OMR** no topo identifica automaticamente o tipo/idioma da folha e a ordem das páginas, sem precisar selecionar `layout*.json` manualmente. Escolha o perfil de destino e clique em **Extrair Glifos** (a seleção manual de `layout*.json` continua disponível como fallback para folhas antigas ou scans de baixa qualidade).
4. **Escrever e exportar PDF:** Na aba **Escrever**, selecione seu perfil e pauta (ou arraste uma folha de fundo personalizada), ajuste a divisória entre editor e prévia se desejar, visualize as páginas e clique em **Exportar PDF**.

## Como Preencher as Folhas-Guia sem Erro

Seguir alguns cuidados simples ao imprimir, preencher e escanear as folhas-guia evita falhas na extração e impede confusões entre caracteres parecidos.

### Regras Práticas de Preenchimento e Escaneamento

- **Caneta e papel:** Use caneta esferográfica ou hidrográfica escura (**preta** ou **azul-escura**) sobre papel branco liso para garantir bom contraste. Evite lápis, canetas claras ou papel texturizado/colorido.
- **Limites da caixa e linha de base:** Escreva cada caractere **dentro da caixa sem encostar nas bordas internas**, respeitando a **linha de base tracejada** de cada célula (letras com descendente como `g`, `j`, `p`, `q`, `y` e a `,` descem um pouco abaixo da linha tracejada).
- **Preserve os marcadores fiduciais e OMR:** Não rasure, dobre, recorte nem cubra os **4 marcadores quadrados pretos nos cantos da folha (fiduciais)** nem o **marcador OMR no topo** — o alinhamento automático e a identificação da folha e das páginas dependem deles para endireitar a página, detectar o tipo de folha e localizar cada célula com precisão.
- **Escaneamento e detecção automática (fallback `layout*.json`):** Escaneie em **300 DPI** (ou tire uma foto bem iluminada, reta, de cima para baixo e sem sombras). Nas novas folhas-guia com OMR, não é necessário selecionar `layout*.json` manualmente e as páginas podem ser escaneadas em qualquer ordem (evite apenas misturar tipos de folha diferentes no mesmo envio). Para folhas antigas (sem marcador OMR) ou scans de baixa qualidade, selecione manualmente o arquivo `layout*.json` correspondente como fallback.

### Guia de Caracteres que Costumam Confundir

| Categoria | Caracteres de Atenção | Como Diferenciar no Preenchimento |
| --- | --- | --- |
| **Letras e números parecidos** | `0` vs `O` vs `o`<br>`1` vs `I` vs `l` | Faça `0` (zero) mais estreito (ou cortado) que `O` maiúsculo e deixe `o` minúsculo menor na linha de base. Diferencie `1` (com traço/base), `I` (i maiúsculo, de preferência com barras horizontais) e `l` (L minúsculo, mais alto que as minúsculas comuns). |
| **Maiúsculas e minúsculas iguais no formato** | `S`/`s`, `C`/`c`, `V`/`v`, `W`/`w`, `X`/`x`, `Z`/`z`, `P`/`p`, `K`/`k` | Diferencie principalmente pela **altura em relação à linha de base tracejada** (maiúsculas mais altas, minúsculas na altura padrão; no `p` minúsculo, estenda a haste abaixo da linha tracejada). |
| **Ordinais e grau** | `ª` (`1ª`), `º` (`1º`) vs `°` (`90°`) | `ª` (ordinal feminino) e `º` (ordinal masculino) ficam elevados como pequenas letras sobrescritas (opcionalmente sublinhadas), enquanto `°` (grau) é um pequeno círculo aberto no topo. |
| **Pontuação e traços** | `-` vs `–`<br>`,` vs `'`<br>`:` vs `;`<br>`¿` e `¡` | Faça `-` (hífen) visivelmente mais curto que `–` (meia-risca / travessão curto). Posicione `,` (vírgula) **na/abaixo da linha de base** e `'` (apóstrofo) **no topo**. Destaque bem o ponto inferior de `:` em relação à cauda de `;`. Em Espanhol, `¿` e `¡` são invertidos e usados no início da frase. |
| **Símbolos especiais e matemáticos** | `*`, `#`, `&`, `@`<br>`×` vs `x`, `−` vs `-`<br>`α`, `β`, `γ`, `π`, `θ`, `Δ`, `Σ` | Mantenha `*` (asterisco), `#` (cerquilha), `&` (e comercial) e `@` (arroba) nítidos e centralizados na célula. No modo **Matemática**, desenhe `×` (multiplicação) centralizado e simétrico — distinto do `x` — e `−` (menos matemático) um pouco mais largo e centralizado que o hífen `-`. Diferencie as letras gregas (`α`, `β`, `γ`, `π`, `θ`, `Δ`, `Σ`) de letras latinas parecidas (`a`, `B`, `y`, `n`, `0`, `A`, `E`). |

> **Nota sobre Russo (RU) vs. alfabeto latino:** O HandwritePy identifica cada glifo pelo seu código Unicode distinto (`U+XXXX`). Por isso, caracteres visualmente parecidos entre o alfabeto latino e o cirílico — como `A`/`А`, `B`/`В`, `C`/`С`, `E`/`Е`, `H`/`Н`, `K`/`К`, `M`/`М`, `O`/`О`, `P`/`Р`, `T`/`Т`, `X`/`Х`, `a`/`а`, `e`/`е`, `o`/`о`, `p`/`р`, `c`/`с`, `y`/`у` e `x`/`х` — **não** são compartilhados e ocupam posições próprias se você gerar a folha-guia em Russo. Preencha todas as células da folha em Russo mesmo quando parecerem idênticas às do alfabeto latino.

## Limitações e Dicas

O HandwritePy trabalha com glifos individuais, entregando resultados mais realistas com **letra de forma (bastão) ou semi-cursiva**, e não com caligrafia cursiva totalmente conectada.

## Download e Executável Windows (`.exe`)

Baixe o executável portátil `HandwritePy.exe` em [GitHub Releases](https://github.com/MKDV13/handwrite-py/releases/latest). No modo executável, os perfis e configurações têm persistência segura em `%LOCALAPPDATA%\HandwritePy`, é possível criar um atalho na Área de Trabalho (`HandwritePy.lnk`) pelas **Configurações**, e o aplicativo verifica atualizações de forma automática ou manual via GitHub Releases (`MKDV13/handwrite-py`).

> **Aviso do Windows SmartScreen:** O `HandwritePy.exe` portátil não possui certificado pago de assinatura de código; portanto, na primeira execução o Windows SmartScreen pode exibir *"O Windows protegeu o computador"*. Clique em **Mais informações → Executar assim mesmo** para abrir o aplicativo.

### Gerando o Executável Localmente

Com `pyinstaller` e `pywebview` instalados no `.venv`, execute:

```bat
build_exe.bat
```

O executável será gerado em `dist\HandwritePy.exe` já empacotando `ui/` e `assets/demo_profile/`.

## Executando os Testes

```powershell
pytest tests -q
```

## Aviso de Privacidade

Nunca envie para o GitHub suas pastas de glifos pessoais, scans, PDFs gerados ou projetos pessoais. O arquivo `.gitignore` já bloqueia `glifos/`, `perfis/`, `fotos/`, `scans/`, `saida/`, `*.pdf`, `*.hwpy` e imagens soltas na raiz, mantendo apenas `assets/demo_profile/` rastreável.
