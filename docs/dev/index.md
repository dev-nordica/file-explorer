# Documentação para desenvolvedores

Guia técnico para quem mantém e evolui a NORDICA-LIB (projeto `explorer`).

!!! warning "Estado do projeto"
    Fase 3 concluída: interface no browser e login (utilizadores de teste; o login no Active Directory por Kerberos está feito e espera a
    conta de serviço).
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
├── schemas.py  # modelos de resposta (Entry, FolderContent, IndexStatus)
├── fs.py       # listar, pesquisa direta, validação de caminhos
├── index.py    # índice SQLite FTS5 e indexação periódica
├── content.py  # texto dos PDF e pesquisa no conteúdo
├── blocked.py  # pastas proibidas (config/blocked.json)
└── auth.py     # login: validação, sessão, limite de tentativas
static/         # interface HTML/CSS/JS, sem build; brand/ (logótipos ICA), fonts/ (Roboto)
tests/
docs/           # esta documentação
```
