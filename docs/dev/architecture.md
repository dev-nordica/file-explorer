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
| `GET /api/search?path=&q=&ext=&from=&to=&limit=&live=` | feito | pesquisa em NDJSON; usa o índice e, com `live=true` (ou sem índice), percorre as pastas |
| `GET /api/download?path=` | feito | descarregar ficheiro (anexo, nome UTF-8) |
| `GET /api/index/status` | feito | estado do índice: última indexação, contagens, próxima execução, erro |
| `POST /login`, `POST /logout` | fase 3 | sessão |

### Respostas

`/api/tree` e `/api/list` devolvem `FolderContent`: `path`, `unc`, `entries` e `skipped`. Cada entrada
(`Entry`) tem `name`, `path` (relativo, com `/`), `parent`, `is_dir`, `ext` (minúsculas, sem ponto),
`size` (bytes; `null` nas pastas), `mtime` (ISO 8601 no fuso `TIMEZONE`) e `unc`.

`/api/search` devolve `application/x-ndjson`, uma linha JSON por resultado:

```text
{"type": "item", "name": "...", "path": "...", "unc": "...", "size": 123, "mtime": "...", ...}
{"type": "end", "source": "index", "reason": null, "index_built_at": "2026-12-13T11:22:14+00:00",
 "count": 9, "folders": 0, "skipped": 0, "truncated": false, "timed_out": false, "elapsed": 0.002}
```

- `source`: `index` ou `live`. `reason` explica quando é `live` sem ter sido pedido (ex. índice ainda não
  disponível). `index_built_at` só existe com `source=index`.
- `folders` e `skipped` (pastas percorridas e ignoradas) só têm valor na pesquisa direta.
- `truncated`: havia mais resultados do que `limit`/`MAX_RESULTS`. `timed_out`: a pesquisa direta passou
  `SEARCH_TIMEOUT_SECONDS`. Se o cliente desligar a meio de uma pesquisa direta, ela pára e não há linha `end`.
- No índice os resultados vêm **ordenados** (pastas primeiro, depois por nome); na pesquisa direta vêm pela
  ordem do percurso.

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

- **Índice (por defeito):** o SMB é lento a percorrer pastas, por isso a pesquisa normal usa o índice
  (ver abaixo). Sem índice (ex. primeiro arranque), usa a direta automaticamente.
- **Direta (`fs.search`, `live=true`):** gerador com percurso iterativo (`os.scandir` e uma pilha), sem seguir symlinks.
  Só faz `stat` aos ficheiros cujo nome já passou o filtro. Ignora pastas sem permissão (conta-as em
  `skipped`), pára se o cliente desligar e respeita `SearchLimits` (`MAX_RESULTS`, `SEARCH_TIMEOUT_SECONDS`).
- Devolve **pastas e ficheiros**. As pastas só entram quando não há filtro de extensões
  (`SearchCriteria.includes_folders`); a pasta de partida nunca entra.
- Filtros (`SearchCriteria`):
    - `q` sem `*`/`?`: parte do nome; com `*`/`?`: padrão sobre o nome inteiro (`fnmatch`). Ambos sem
      maiúsculas nem acentos (`fs.normalize`).
    - `ext`: repetido ou separado por vírgulas; aceita `pdf`, `.PDF` e `*.pdf`.
    - `from`/`to`: datas de modificação inclusive, no fuso `TIMEZONE` (o container está em UTC).
- Medido na partilha real (2026-12-12, conta pessoal): ~20 s para percorrer as 23 506 pastas. Listar uma
  pasta: 0,01–0,1 s.

## Índice

`app/index.py`. Um ficheiro SQLite em `INDEX_PATH` com:

| Objeto | Conteúdo |
|---|---|
| `entries` | uma linha por pasta ou ficheiro: `path`, `parent`, `name`, `name_norm` (`fs.normalize`), `ext`, `is_dir`, `size`, `mtime` (epoch) |
| índices | `path`, `(ext, mtime)`, `mtime` |
| `names` | FTS5 *contentless* com tokenizador `trigram` sobre `name_norm` (`rowid` = `entries.id`) |
| `meta` | `schema_version`, `built_at`, `duration`, `files`, `folders`, `skipped`, `root` |

### Construção e troca

- `build_index` percorre `ROOT_DIR` com `fs.read_folder` (o mesmo percurso da pesquisa direta), insere em
  lotes de 5000 e só no fim cria os índices e o FTS.
- Escreve **sempre um ficheiro novo** (`index.db.tmp`) e troca-o com `os.replace`. O ficheiro em uso nunca é
  alterado: as pesquisas abrem-no só de leitura, sem bloqueios, e uma ligação aberta antes da troca continua
  a ler o índice antigo completo. Se a indexação falhar ou for interrompida, o `.tmp` é apagado e fica o
  índice anterior.
- `index.db.lock` (`fcntl.flock`) garante uma só indexação de cada vez, mesmo com vários processos.
- Mudar `schema_version` (estrutura nova) ou `ROOT_DIR` faz o indexador reconstruir logo.

### Indexação periódica

`Indexer` corre numa thread arrancada no `lifespan` da aplicação (se `INDEX_ENABLED`). Indexa no arranque se
não houver índice válido e depois quando o índice tiver mais de `REINDEX_MINUTES`. Ao parar a aplicação,
uma indexação em curso é interrompida.

### Como a pesquisa usa o índice

| Critério | SQL |
|---|---|
| parte do nome com 3+ caracteres | `id IN (SELECT rowid FROM names WHERE names MATCH '"texto"')` |
| parte do nome com 1–2 caracteres | `instr(name_norm, ?) > 0` (o trigram precisa de 3) |
| padrão `*`/`?` | `name_norm GLOB ?`, com o FTS a filtrar antes pelos pedaços fixos de 3+ caracteres |
| extensões | `is_dir = 0 AND ext IN (...)` |
| datas | `mtime >= início AND mtime < fim` (`SearchCriteria.mtime_bounds`) |
| pasta de partida | `path > 'pasta/' AND path < 'pasta0'` (`'0'` é o carácter a seguir a `/`) |

O teste `test_index_matches_live_search` garante que o índice devolve o mesmo que a pesquisa direta.

### Medições (2026-12-13, partilha real, conta pessoal)

| | |
|---|---|
| Indexação completa | 34 s (306 762 ficheiros, 23 672 pastas, 167 ignoradas) |
| Tamanho do índice | 147 MB |
| Pesquisas | 2–20 ms; 150–190 ms quando chegam às 5000 (ex. todos os PDF) |

## Segurança

- Só leitura: montagem `ro`, sem endpoints de escrita.
- Validação de caminhos contra `../` e symlinks para fora de `ROOT_DIR`.
- Login obrigatório e rate limit no login (fase 3).
