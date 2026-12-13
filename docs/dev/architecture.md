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
| `app/auth.py` | login: `Authenticator` (por agora `MockAuthenticator`), sessão em cookie assinado, limite de tentativas |
| `app/blocked.py` | pastas proibidas: leitura do JSON (com cache por data/tamanho) e regras |
| `static/` | interface estilo Windows Explorer: `index.html`, `app.css`, `app.js` (sem framework nem build) |

## Endpoints

| Endpoint | Estado | Função |
|---|---|---|
| `GET /` | feito | interface (`static/index.html`) |
| `GET /static/...` | feito | CSS e JS da interface, com `Cache-Control: no-cache` (o browser revalida por ETag) |
| `GET /api/health` | feito | estado |
| `GET /api/tree?path=` | feito | só as subpastas (árvore, carregada sob pedido) |
| `GET /api/list?path=` | feito | conteúdo da pasta: pastas primeiro, depois ficheiros, por nome |
| `GET /api/search?path=&q=&ext=&from=&to=&limit=&live=` | feito | pesquisa em NDJSON; usa o índice e, com `live=true` (ou sem índice), percorre as pastas |
| `GET /api/download?path=` | feito | descarregar ficheiro (anexo, nome UTF-8) |
| `HEAD /api/download?path=` | feito | só confirma que o ficheiro existe e pode ser lido (a interface usa-o antes do download) |
| `GET /api/index/status` | feito | estado do índice: última indexação, contagens, próxima execução, erro |
| `GET /login` | feito | página de login (com sessão, redireciona para `/`) |
| `POST /api/auth/login` | feito | `{"username", "password"}` → abre a sessão (cookie); 401 credenciais erradas; 429 tentativas a mais |
| `POST /api/auth/logout` | feito | termina a sessão (204) |
| `GET /api/auth/me` | feito | utilizador da sessão |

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

## Login

- **Tudo exige sessão** exceto `/login`, `/api/auth/login`, `/api/health` e `/static/`. O middleware
  `require_login` (em `main.py`) responde 401 nas rotas `/api/` e redireciona as páginas (incluindo `/docs`)
  para `/login`. Uma rota nova fica protegida por defeito.
- **Sessão**: cookie `explorer_session` = dados (utilizador, nome, fim da validade) + assinatura HMAC-SHA256
  com `SECRET_KEY`. `HttpOnly` (o JavaScript não o lê), `SameSite=Lax` (não vai em pedidos de outros sites,
  o que protege o login/logout de CSRF), `Secure` se `COOKIE_SECURE`. Sem estado no servidor: reiniciar não
  termina sessões; mudar a `SECRET_KEY` termina todas.
- **Credenciais**: `get_authenticator()` escolhe pelo `AUTH_BACKEND`. Hoje `MockAuthenticator` (um utilizador
  do `.env`, comparação em tempo constante). Para usar o login da API basta outra classe com o mesmo
  `authenticate(username, password) -> User | None`, que chame `POST /api/v1/auth/login` da API e devolva
  o `username` e `full_name` da resposta. O browser continua a ter só o cookie do Explorer; os tokens da API
  ficam no servidor (ou nem se guardam).
- **Limite de tentativas** (`LoginLimiter`): 5 falhas em 15 minutos para o mesmo utilizador e endereço → 429
  com `Retry-After`. Em memória.
- **Interface**: o redirecionamento `/` → `/login` mantém o `#path=...`, e o login volta para lá. Um 401 a meio
  (sessão expirada) leva ao login pelo mesmo caminho (`apiFetch` em `app.js`).
- O log regista logins, falhas, logouts e **cada download com o utilizador**.

## Pastas proibidas

`blocked.load()` devolve uma `Blocklist` (nomes/padrões e caminhos, normalizados). Entra em todo o lado
através do `EntryBuilder` (`builder.blocked`), que `get_builder()` cria em cada pedido:

- `fs.resolve_path(..., blocked)`: um caminho numa pasta proibida é tratado como inexistente (404). Cobre
  `/api/list`, `/api/tree`, `/api/search` (pasta de partida) e `/api/download`.
- `fs.list_folder` e `fs.search`: não mostram nem descem às pastas proibidas.
- `index.build_index(..., blocklist)`: não as indexa e guarda `Blocklist.signature` em `meta.blocked`. O
  `Indexer` compara a assinatura a cada minuto e reconstrói quando a lista muda.
- `index.search_index`: filtra também os resultados, para o intervalo entre a alteração e a reindexação.

## Interface

`static/app.js` fala só com a API acima. Pontos não óbvios:

- **Estado no endereço**: `#path=...&q=...&ext=...&from=...&to=...&live=1`. Cada navegação faz
  `history.pushState`, por isso o Anterior/Seguinte do browser e o recarregar funcionam, e uma pesquisa
  pode ser enviada a um colega como link.
- **Pesquisa**: lê o NDJSON com `ReadableStream` e desenha os resultados por lotes (`requestAnimationFrame`).
  O botão **Parar** (ou Esc) faz `AbortController.abort()`; do lado do servidor, a pesquisa direta pára ao
  detetar o cliente desligado. Cada carregamento tem um `loadToken`: respostas de pedidos antigos são
  ignoradas.
- **Pesquisa enquanto se escreve**: a partir de 3 letras, 300 ms depois da última tecla, pesquisa no índice
  com `limit=200` (`PREVIEW_LIMIT`) e substitui a entrada do histórico (`replaceState`), para o Anterior não
  passar por cada letra. Enter faz a pesquisa completa (até `MAX_RESULTS`). Mudar um filtro durante uma
  pesquisa também a repete. Com **Pesquisa em tempo real** marcada, só com Enter (percorre a partilha).
  Apagar a caixa (sem filtros) volta à pasta. ↓ na caixa salta para o primeiro resultado.
- **Ordenação**: na pasta, por nome (pastas sempre primeiro). Na pesquisa mantém a ordem da API até o
  utilizador clicar numa coluna.
- **Download**: `HEAD` antes do `GET`, para avisar quando um resultado do índice já não existe (404) ou não
  pode ser lido (403), em vez de o browser descarregar uma página de erro.
- **Datas**: mostradas tal como a API as envia (fuso `TIMEZONE`), sem conversão para o fuso do browser.
- **Copiar caminho**: `navigator.clipboard` só funciona em HTTPS ou `localhost`; fora disso usa
  `document.execCommand('copy')`.
- **Atalhos**: ↑/↓, Home/End, Enter (abrir), Backspace ou Alt+↑ (subir), Alt+←/→, F5, Ctrl+F/F3 (pesquisa),
  Esc (parar), Ctrl+C (copiar caminho).

## Segurança

- Só leitura: montagem `ro`, sem endpoints de escrita.
- Validação de caminhos contra `../` e symlinks para fora de `ROOT_DIR`.
- Login obrigatório em tudo (exceto login, health e estáticos) e limite de tentativas no login.
- Na interface, os nomes de ficheiros e pastas entram sempre por `textContent`, nunca por `innerHTML`.
