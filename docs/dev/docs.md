# Documentação

Feita com [Zensical](https://zensical.org/) (tema `classic`) e [mkdocstrings](https://mkdocstrings.github.io/)
para a referência, como na API. O Zensical lê o `mkdocs.yml` diretamente.

## Dependências separadas

Ficam em `docs/requirements.txt`, fora do `pyproject.toml`, num ambiente próprio (`.venv-docs`).

```bash
uv run task docs-install   # recria o .venv-docs e instala docs/requirements.txt
uv run task docs-serve     # porta 8003 com live reload
uv run task docs-build     # gera ./site do zero e falha em avisos
```

O `serve` não tem modo estrito: validar sempre com `docs-build`.

## Estrutura

```text
mkdocs.yml            # configuração e navegação
docs/
├── index.md          # página inicial
├── utilizador/       # documentação funcional (utilizadores)
├── dev/              # documentação técnica (desenvolvedores)
└── reference/        # referência gerada das docstrings
```

## Regras

- **Funcional** (`utilizador/`): linguagem simples, sem termos técnicos, centrada em tarefas.
- **Técnica** (`dev/`): infraestrutura, arquitetura, configuração e decisões.
- Uma funcionalidade nova atualiza as duas partes e o [Roadmap](roadmap.md).
