# Documentação para desenvolvedores

Guia técnico para quem mantém e evolui o Explorer.

!!! warning "Estado do projeto"
    Fase 1 concluída: listar pastas, pesquisa direta em streaming e download, sem interface nem login.
    A partilha
    `\\ndgfs01\DATA$` está montada em `/data` no `nordica-python` (só leitura). Ver o [Roadmap](roadmap.md).

## Por onde começar

1. [Primeiros passos](getting-started.md): ambiente e comandos.
2. [Configuração](configuration.md): variáveis de ambiente.
3. [Infraestrutura](infrastructure.md): servidores, container e montagem da partilha.
4. [Arquitetura](architecture.md): módulos, pesquisa e índice.
5. [Pontos de atenção](known-issues.md) e [Roadmap](roadmap.md).

## Mapa rápido do código

```text
app/
├── config.py   # configuração (.env)
├── main.py     # FastAPI e rotas
├── schemas.py  # modelos de resposta (Entry, FolderContent)
├── fs.py       # listar, pesquisa direta, validação de caminhos
├── index.py    # (fase 2) índice SQLite FTS5
└── auth.py     # (fase 3) login
static/         # (fase 3) interface HTML/CSS/JS
tests/
docs/           # esta documentação
```
