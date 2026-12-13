# Arquitetura

!!! info "Alvo"
    Descreve a arquitetura planeada. As partes ainda não feitas estão marcadas com a fase.

## Módulos

| Módulo | Responsabilidade |
|---|---|
| `app/config.py` | configuração (`python-decouple`) |
| `app/main.py` | aplicação FastAPI, rotas, ficheiros estáticos, arranque do indexador |
| `app/fs.py` *(fase 1)* | listar pastas, pesquisa direta, validação de caminhos |
| `app/index.py` *(fase 2)* | índice SQLite e consultas |
| `app/auth.py` *(fase 3)* | login e sessão |
| `static/` *(fase 3)* | interface estilo Windows Explorer |

## Endpoints

| Endpoint | Estado | Função |
|---|---|---|
| `GET /` | feito (provisório) | redireciona para o Swagger (`/docs`) até existir a interface (fase 3) |
| `GET /api/health` | feito | estado |
| `GET /api/tree?path=` | feito | só as subpastas (árvore, carregada sob pedido) |
| `GET /api/list?path=` | feito | conteúdo da pasta: pastas primeiro, depois ficheiros, por nome |
| `GET /api/search?path=&q=&ext=&from=&to=&limit=` | feito (só direta) | pesquisa em streaming NDJSON; na fase 2 passa a usar o índice e `live=true` fica para a direta |
| `GET /api/download?path=` | feito | descarregar ficheiro (anexo, nome UTF-8) |
| `GET /api/index/status` | fase 2 | última indexação |
| `POST /login`, `POST /logout` | fase 3 | sessão |

### Respostas

`/api/tree` e `/api/list` devolvem `FolderContent`: `path`, `unc`, `entries` e `skipped`. Cada entrada
(`Entry`) tem `name`, `path` (relativo, com `/`), `parent`, `is_dir`, `ext` (minúsculas, sem ponto),
`size` (bytes; `null` nas pastas), `mtime` (ISO 8601 no fuso `TIMEZONE`) e `unc`.

`/api/search` devolve `application/x-ndjson`, uma linha JSON por resultado:

```text
{"type": "item", "name": "...", "path": "...", "unc": "...", "size": 123, "mtime": "...", ...}
{"type": "end", "count": 9, "folders": 23506, "skipped": 167, "truncated": false, "timed_out": false, "elapsed": 19.9}
```

`truncated` indica que havia mais resultados do que `limit`/`MAX_RESULTS`; `timed_out`, que a pesquisa
passou `SEARCH_TIMEOUT_SECONDS`. Se o cliente desligar, a pesquisa pára e não há linha `end`.

### Erros

| HTTP | Quando |
|---|---|
| 400 | pesquisa sem critérios, datas trocadas, pasta esperada e é ficheiro (ou o contrário) |
| 403 | pasta ou ficheiro sem permissão de leitura para a conta da montagem |
| 404 | caminho inexistente **ou fora de `ROOT_DIR`** (não se distingue, para não revelar nada) |
| 422 | parâmetros inválidos (ex. data mal formatada, `path` em falta no download) |

## Caminhos

- O cliente envia sempre caminhos **relativos a `ROOT_DIR`**, com `/` ou `\` (`fs.clean_relative`).
- Cada caminho é resolvido com `Path.resolve()` e tem de ficar dentro de `ROOT_DIR`; caso contrário, 404.
- Para o utilizador, `ROOT_DIR` é trocado por `UNC_PREFIX` e `/` por `\`.

## Pesquisa

- **Índice (por defeito):** o SMB é lento a percorrer pastas, por isso a pesquisa normal usa um índice.
- **Direta (`fs.search`):** gerador com percurso iterativo (`os.scandir` e uma pilha), sem seguir symlinks.
  Só faz `stat` aos ficheiros cujo nome já passou o filtro. Ignora pastas sem permissão (conta-as em
  `skipped`), pára se o cliente desligar e respeita `SearchLimits` (`MAX_RESULTS`, `SEARCH_TIMEOUT_SECONDS`).
- Só devolve **ficheiros** (não pastas).
- Filtros (`SearchCriteria`):
    - `q` sem `*`/`?`: parte do nome; com `*`/`?`: padrão sobre o nome inteiro (`fnmatch`). Ambos sem
      maiúsculas nem acentos (`fs.normalize`).
    - `ext`: repetido ou separado por vírgulas; aceita `pdf`, `.PDF` e `*.pdf`.
    - `from`/`to`: datas de modificação inclusive, no fuso `TIMEZONE` (o container está em UTC).
- Medido na partilha real (2026-12-12, conta pessoal): ~20 s para percorrer as 23 506 pastas. Listar uma
  pasta: 0,01–0,1 s.

## Índice

- SQLite em `INDEX_PATH`: `files(path, parent, name, ext, size, mtime, is_dir)`, índices em `ext`, `mtime`
  e `parent`, e FTS5 com tokenizador `trigram` sobre o nome normalizado.
- Indexação completa no arranque se não houver índice e depois a cada `REINDEX_MINUTES`, numa thread.
- Escreve numa tabela nova e troca-a no fim: as pesquisas nunca veem um índice a meio.

## Segurança

- Só leitura: montagem `ro`, sem endpoints de escrita.
- Validação de caminhos contra `../` e symlinks para fora de `ROOT_DIR`.
- Login obrigatório e rate limit no login (fase 3).
