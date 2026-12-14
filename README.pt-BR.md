# HandwritePy v1.0

[Read in English](README.md)

O **HandwritePy** é uma aplicação desktop que transforma texto digitado e expressões em LaTeX em páginas manuscritas realistas a partir da sua própria caligrafia capturada em folhas-guia A4.

## Visão Geral

- **Caligrafia real por folha-guia:** Extraia múltiplas variações por caractere a partir de folhas-guia A4 escaneadas (*Texto PT-BR* e *Matemática & Física*) para evitar repetição mecânica.
- **Suporte a LaTeX:** Renderize frações (`\frac`), raízes (`\sqrt`), integrais (`\int`, `\iint`, `\iiint`, `\oint`), vetores (`\vec`), símbolos matemáticos/gregos e blocos de equação `$$...$$` centralizados.
- **Pautas em mm e folha personalizada:** Use presets de pauta (`6 mm`, `7 mm`, `8 mm`, `10 mm` ou `Sem pauta`) ou importe uma folha própria em PDF/imagem com detecção automática das linhas.
- **Ritmo humano e modo folha escaneada:** Adicione variação natural de alinhamento e espaçamento, alterne cores de caneta (`Preta`, `Azul`, `Vermelha`), limpe formatação de texto de IA e aplique acabamento de folha escaneada.
- **Inspetor visual de glifos:** Acompanhe a cobertura (*Texto PT-BR* e *Matemática*), ajuste a linha de base de cada caractere, exclua variações indesejadas e gerencie múltiplos perfis.
- **Projetos e idiomas:** Salve e reabra projetos `.hwpy`, alterne entre `PT-BR` e `EN` e escolha o tema (`Sistema`, `Claro` ou `Escuro`).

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

1. **Gerar folha-guia:** Na aba **Folha-Guia & Scan**, escolha *Texto PT-BR* ou *Matemática & Física*, defina as variações por caractere e gere o PDF A4 (junto com o arquivo `layout.json`).
2. **Preencher e escanear:** Imprima a folha-guia, preencha as células com caneta escura e escaneie ou fotografe as páginas.
3. **Importar:** Selecione o PDF ou imagens escaneadas e o `layout.json` correspondente, escolha o perfil de destino e clique em **Extrair Glifos**.
4. **Escrever e exportar PDF:** Na aba **Escrever**, selecione seu perfil e pauta, visualize a prévia e clique em **Exportar PDF**.

## Gerando o Executável `.exe`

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
