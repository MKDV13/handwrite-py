# Guia de contribuicao

## Fluxo do repositorio

- Desenvolva em uma branch baseada em `main`; mantenha cada PR focado e revise
  `git status --short` antes de publicar.
- Preserve os contratos da API do `HandwriteBridge`, os imports existentes e
  os caminhos de monkeypatch usados pelos testes.
- Separe responsabilidades em módulos coesos e mantenha os arquivos de entrada
  como orquestradores. Reexporte nomes públicos/legados quando a divisão de
  módulos puder afetar imports existentes.
- Não altere regras de negócio durante uma refatoração estrutural.
- Isole arquivos, perfis, projetos e saídas de testes em `tmp_path`; não use
  dados pessoais nem grave artefatos no diretório do repositório.
- Para a interface, mantenha módulos ES compatíveis com `HandwritePy.spec`,
  evite `Promise.all`/`Promise.race` e não insira conteúdo por sinks HTML
  inseguros.

## Ambiente Windows (CMD)

Crie o ambiente virtual na raiz e use os executáveis diretamente:

```cmd
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\ruff.exe check src tests scripts main.py gerar_folha.py extrair_glifos.py renderizar_texto.py
.venv\Scripts\python.exe scripts\bump_version.py --check
.venv\Scripts\python.exe -m pytest tests -q
```

Valide a sintaxe JavaScript com Node.js:

```cmd
for /r ui\js %f in (*.js) do @node --check "%f"
```

Use `gh auth status` para conferir autenticação e `gh pr create --base main`
para publicar um PR após commit e push da branch.

## Regras de modularização

- Agrupe funções pelo domínio e mantenha dependências explícitas entre módulos.
- Preserve assinaturas, efeitos observáveis, nomes de reexportação e pontos de
  monkeypatch existentes.
- Não introduza sinks HTML inseguros ou concorrência que altere a ordem das
  operações da interface.
- Acrescente testes de regressão focados e execute as verificações de Python e
  JavaScript antes de publicar.
