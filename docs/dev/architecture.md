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
| `app/content.py` | índice do texto dos ficheiros (PDF) e pesquisa no conteúdo |
| `app/preview.py` | miniaturas (processo filho e cache) e tipos que abrem no browser |
| `app/auth.py` | login: `Authenticator`, sessão em cookie assinado, limite de tentativas |
| `app/ad.py` | login no Active Directory por Kerberos (`KerberosAuthenticator`) |
| `app/access.py` | permissões de cada utilizador nos ficheiros: bilhete `cifs` cifrado em cookie e verificação por SMB |
| `app/blocked.py` | pastas proibidas: leitura do JSON (com cache por data/tamanho) e regras |
| `static/` | interface estilo Windows Explorer com a identidade ICA: `index.html`, `app.css`, `app.js`, `theme.js`, `brand/` (logótipos por empresa), `fonts/` (Roboto e Barlow); sem framework nem build |

## Endpoints

| Endpoint | Estado | Função |
|---|---|---|
| `GET /` | feito | interface (`static/index.html`) |
| `GET /static/...` | feito | CSS, JS, logótipos e fontes da interface, com `Cache-Control: no-cache` (o browser revalida por ETag) |
| `GET /api/health` | feito | estado |
| `GET /api/tree?path=` | feito | só as subpastas (árvore, carregada sob pedido) |
| `GET /api/list?path=` | feito | conteúdo da pasta: pastas primeiro, depois ficheiros, por nome |
| `GET /api/search?path=&q=&ext=&from=&to=&limit=&live=` | feito | pesquisa em NDJSON; usa o índice e, com `live=true` (ou sem índice), percorre as pastas |
| `GET /api/download?path=` | feito | descarregar ficheiro (anexo, nome UTF-8) |
| `HEAD /api/download?path=` | feito | só confirma que o ficheiro existe e pode ser lido (a interface usa-o antes do download) |
| `GET`/`HEAD /api/view?path=` | feito | abre no browser (PDF, imagens, texto); outros tipos 415 |
| `GET /api/thumbnail?path=&page=` | feito | miniatura JPEG de uma página (1 ou 2 nos PDF; 1 nas imagens); 404 sem essa página, 415 sem miniatura, 422 se falhar, 503 ocupado |
| `GET /api/preview-types` | feito | extensões que abrem no browser e que têm miniatura |
| `GET /api/index/status` | feito | estado do índice: última indexação, contagens, próxima execução, erro; e do índice de conteúdo (`content_*`). A interface já não o mostra (sem rodapé); fica para diagnóstico |
| `GET /api/file-types` | feito | opções do filtro Tipo (`FILE_TYPES`): `[{"label", "extensions"}]` |
| `GET /login` | feito | página de login (com sessão, redireciona para `/`) |
| `POST /api/auth/login` | feito | `{"username", "password"}` → abre a sessão (cookie); 401 credenciais erradas; 429 tentativas a mais |
| `POST /api/auth/logout` | feito | termina a sessão (204) |
| `GET /api/auth/me` | feito | utilizador da sessão (`username`, `full_name`, `company`) |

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

### Raiz e índice

Os caminhos no índice são relativos à raiz em que foi feito. `index.current_info` só aceita um índice da
`ROOT_DIR` atual: com outra raiz, a pesquisa usa o tempo real, o estado diz "indisponível", o `Indexer` refaz o
índice e o `ContentIndexer` espera por ele. Depois, como os caminhos mudaram, o índice de conteúdo apaga os
antigos e lê os PDF da nova raiz.

### Interface: tipo fixo e tempo real escondido

- Com um só tipo em `FILE_TYPES`, `app.js` mostra só esse no menu (desativado) e junta as suas extensões a todas
  as pesquisas (`fixedExt`). Não entra no endereço nem conta como critério: abrir uma pasta mostra tudo.
- A caixa **Pesquisa em tempo real** está escondida (`hidden` na `label`, em `index.html`); `live=1` no endereço
  é ignorado. A API continua a aceitar `live=true`.

## Pesquisa no conteúdo (PDF)

A mesma caixa pesquisa o nome **e** o texto dos ficheiros. No índice (não na pesquisa em tempo real), depois dos
resultados pelo nome vêm os ficheiros com o texto no conteúdo, até `CONTENT_MAX_RESULTS`, cada um com um excerto
(`Entry.snippet`, palavras entre `\x02` e `\x03`, que a interface realça com `<mark>`). Por agora só PDF;
outro tipo precisa de um extrator em `content.EXTRACTORS`.

| Parte | Como |
|---|---|
| Base | `var/content.db` (`CONTENT_INDEX_PATH`), separada do índice de nomes, em WAL (lê-se enquanto se escreve) |
| Tabelas | `docs(path, file_size, file_mtime, status, chars, indexed_at)` e FTS5 `texts(body)` com `unicode61 remove_diacritics 2` |
| Que ficheiros | os do índice de nomes com extensão em `CONTENT_TYPES`: ocultos e pastas proibidas já ficam de fora |
| Quando | `ContentIndexer` (thread): depois de cada novo índice de nomes; o mais recente primeiro |
| Incremental | só lê os ficheiros novos ou com outro tamanho/data; os que saem do índice de nomes saem daqui |
| Extração | `pypdfium2`, num processo filho (`Extractor`, `spawn`, `nice 10`), com `CONTENT_TIMEOUT_SECONDS` por ficheiro; se encravar ou rebentar, é morto e recriado |
| Estados | `ok`, `empty` (sem texto: digitalizado), `denied` (sem permissão), `too_big` (> `CONTENT_MAX_MB`), `error` |
| Pergunta | cada palavra como início de palavra (`"relatorio"* "vendas"*`), todas obrigatórias; padrões com `*`/`?` não vão ao conteúdo |
| Filtros | pasta, tipo e data aplicam-se pelo índice de nomes (`ATTACH` e `index._where`); ordem por relevância (`rank`) |

### Medições (2026-12-14, partilha real, conta pessoal)

| | |
|---|---|
| Primeira passagem | 19,5 min para 40 310 PDF (~35 por segundo, 2 CPU) |
| Resultado | 10 318 com texto, 15 599 sem texto (digitalizados), 14 372 sem permissão (IDQA, IDRH, ISECRETARIADO), 14 maiores que 50 MB, 7 danificados |
| Tamanho | `content.db` com 206 MB (136 milhões de caracteres) |
| Pesquisa | a consulta FTS demora milissegundos; os excertos custam ~1 ms cada, porque o `snippet()` volta a ler o texto todo. Partilha inteira com 200 resultados pelo texto: 0,4–0,8 s; numa pasta: ~50 ms |
| Passagens seguintes | só os PDF novos ou alterados |

## Pré-visualização e abrir no browser

- **Coluna de ações** (no lugar da antiga coluna Pasta, também na pasta): botão Abrir (documento; seta de
  download nos tipos que não abrem no browser; abrir pasta nas pastas) e botão Pré-visualização (olho). Os dois
  abrem o ficheiro ao clicar; o olho mostra também o cartão ao passar o rato.
  Não há rodapé: nem contagens, nem estado do índice, nem Abrir pasta/Copiar caminho/Ctrl+C (copiar o caminho
  deixou de existir; o caminho completo aparece ao passar o rato pela linha). A interface não
  tem botão Descarregar para os tipos que abrem no browser (descarrega-se pelo leitor do browser);
  `/api/download` fica para os outros tipos.
- **Cartão de pré-visualização**: só o documento, sem botões nem informações. Abre ao parar o rato no olho
  (250 ms, para não abrir de passagem) e fica aberto enquanto o rato estiver no olho ou no cartão (200 ms para
  passar de um ao outro). Mostra as duas primeiras páginas de um PDF (`MAX_PAGES`), com rolagem, ou a imagem;
  a página 2 é pedida à parte e some se o PDF só tiver uma. Fica ao lado do olho (à direita se couber), dentro
  da janela. Fecha ao rolar a tabela, ao mudar de lista e com Esc; Espaço abre-o para a linha selecionada.
- **Miniaturas** (`preview.Thumbnailer`): primeiras páginas dos PDF (`pypdfium2`) e imagens (Pillow, incluindo
  BMP e TIFF), reduzidas a 760 px no lado maior (legíveis no cartão) e em JPEG (~65 KB). Uma página inexistente
  dá `PageNotFoundError` (404) e não fica registada como falha do ficheiro. Geradas num processo filho `spawn`, uma de cada vez, com
  `PREVIEW_TIMEOUT_SECONDS`; se encravar é morto e recriado. Quem espera mais do que esse tempo recebe 503.
  Imagens acima de 60 milhões de píxeis são recusadas antes de descodificar (só se lê o cabeçalho).
- **Cache** em `PREVIEW_CACHE_DIR` (`var/thumbs/`, fora do git): chave = SHA-256 de caminho + tamanho + data +
  página, por isso um ficheiro alterado gera outra miniatura. As falhas ficam num `.err` e não se repetem. Acima de
  `PREVIEW_MAX_CACHED` apagam-se as mais antigas (verificado a cada 100 novas).
- **Abrir no browser** (`/api/view`, duplo clique, Enter ou Abrir): só os tipos de `preview.INLINE_TYPES` (PDF,
  PNG, JPEG, GIF, WebP, TXT, LOG). Os outros (Word, Excel, …) descarregam-se. SVG e HTML ficam de fora de
  propósito: correriam scripts com a origem da aplicação (e com a sessão do utilizador).
  - O tipo MIME vem da tabela, nunca do conteúdo, e vai com `X-Content-Type-Options: nosniff`.
  - Imagens e texto levam `Content-Security-Policy: sandbox` (sem scripts, origem própria). O PDF não: o
    leitor de PDF do Chrome deixa de funcionar isolado. O leitor não corre o JavaScript dos PDF com a origem
    da página.
  - A interface abre o separador ainda dentro do clique (senão o browser bloqueia-o como pop-up), confirma o
    ficheiro com `HEAD` e só depois lhe dá o endereço; se falhar, fecha-o e mostra o aviso.
- O log regista cada abertura (`Aberto por ...`), como os downloads. As miniaturas não ficam no log.

## Login

- **Tudo exige sessão** exceto `/login`, `/api/auth/login`, `/api/health` e `/static/`. O middleware
  `require_login` (em `main.py`) responde 401 nas rotas `/api/` e redireciona as páginas (incluindo `/docs`)
  para `/login`. Uma rota nova fica protegida por defeito.
- **Sessão**: cookie `explorer_session` = dados (utilizador, nome, fim da validade) + assinatura HMAC-SHA256
  com `SECRET_KEY`. `HttpOnly` (o JavaScript não o lê), `SameSite=Lax` (não vai em pedidos de outros sites,
  o que protege o login/logout de CSRF), `Secure` se `COOKIE_SECURE`. Sem estado no servidor: reiniciar não
  termina sessões; mudar a `SECRET_KEY` termina todas.
- **Credenciais**: `get_authenticator()` escolhe pelo `AUTH_BACKEND`, e todos têm o mesmo
  `authenticate(username, password) -> User | None`:
    - `mock`: os utilizadores de teste de `AUTH_MOCK_USERS` (um por empresa, para testar e demonstrar), com
      comparação em tempo constante.
    - `kerberos`: contas do Active Directory (ver a secção seguinte).
- **Respostas do login**: certo → cookie; errado → 401 (conta como falha); palavra-passe expirada → 403
  (`auth.PasswordExpiredError`); sem forma de validar, por configuração em falta ou AD em baixo → 503
  (`auth.AuthUnavailableError`, o pormenor fica nos logs). 403 e 503 não contam como falha.
- **Limite de tentativas** (`LoginLimiter`): `LOGIN_MAX_FAILURES` (3) falhas em `LOGIN_WINDOW_MINUTES` (30) para
  a mesma **conta**, venham de onde vierem → 429 com `Retry-After`. Conta por conta e não por endereço, e abaixo
  do bloqueio do AD (5 falhas em 30 minutos), para a NORDICA-LIB nunca bloquear sozinha uma conta do Windows.
  `auth.account_key` junta `nome`, `PSM\nome` e `nome@psm.local`. Em memória.

## Login no Active Directory (Kerberos)

Os controladores de domínio (`ndgdc01` e `ndgsagetstdb01`) **não têm LDAPS** (sem certificado; o AD não tem CA
empresarial). Um bind LDAP simples mandaria a palavra-passe em claro, por isso o login usa **Kerberos**, em
Python puro (`minikerberos` e `msldap`), sem pacotes de sistema nem alterações ao compose.

1. **TGT do utilizador** pedido ao KDC (porta 88). A palavra-passe não passa na rede. O KDC recusa
   palavras-passe erradas, contas inexistentes, desativadas ou bloqueadas (tudo 401, sem dizer qual) e avisa
   quando a palavra-passe expirou (403).
2. **Prova de que o KDC é verdadeiro** (`KERBEROS_VERIFY_KDC`). Sem isto, quem controlasse a rede podia
   responder como KDC a uma palavra-passe escolhida por si e entrar como qualquer pessoa. Usa a conta de
   serviço (`KERBEROS_SERVICE_USER`/`PASSWORD`, hoje `adsearch`) de uma de duas formas:
   - **U2U** (por omissão, `KERBEROS_SERVICE_PRINCIPAL` vazio; **não precisa de SPN**, que a IT não quis criar).
     `ServiceTicketCache` guarda um TGT da conta de serviço (só o KDC verdadeiro o consegue dar, porque só ele
     conhece a palavra-passe dela), partilhado por todos os logins e renovado 30 min antes de expirar.
     `request_u2u_ticket` pede, com o TGT do utilizador, um bilhete dirigido à conta de serviço (`sname` =
     nome da conta, `enc-tkt-in-skey`, TGT da conta de serviço em `additional-tickets`). O KDC cifra-o com a
     chave de sessão desse TGT, que só ele e a NORDICA-LIB conhecem.
   - **SPN** (se `KERBEROS_SERVICE_PRINCIPAL` estiver preenchido): bilhete para esse SPN, decifrado com a chave
     da conta derivada da palavra-passe (sal do AD: domínio em maiúsculas + nome da conta).

   Nos dois casos `verify_service_ticket` decifra o bilhete e confere o utilizador e o domínio. Um bilhete que
   não decifra é recusado (401, com `ERROR` no log) e o TGT da conta de serviço é pedido de novo.
   **Proteção da conta de serviço**: se o AD a recusar (palavra-passe mudada, conta bloqueada ou desativada), os
   logins respondem 503 e a NORDICA-LIB não volta a tentar durante 10 min (`SERVICE_FAILURE_PAUSE`). Sem isto,
   cada login seria uma tentativa errada e o AD bloqueava a conta ao fim de 5, também para as outras aplicações
   que a usem.
3. **Nome e empresa** por LDAP na porta 389, autenticado por Kerberos e cifrado por ele (o `msldap` pede
   confidencialidade e integridade). Filtro com o nome escapado (`ldap_escape`). Empresa: atributo `company`
   começado por "Nordigal" → `nordigal`; tudo o resto (ICA, PAMARELLI, NORDICA, vazio) → `ica`. Se o LDAP
   falhar, entra com o nome de utilizador e a ICA.

- **Nome de utilizador**: `nome`, `PSM\nome` ou `nome@psm.local` (`ad.parse_account`). Um email (`@ica.pt`)
  não é aceite. Sem palavra-passe nem chega ao AD (um bind sem palavra-passe seria anónimo).
- **Controladores** (`KERBEROS_DCS`, `nome=ip`): tentados por ordem; passa ao seguinte só se um não responder.
  O nome dá o SPN `ldap/<nome>`; liga-se pelo IP porque o container não resolve `psm.local`.
- **Quem entra**: qualquer conta ativa do domínio. Limitar a um grupo do AD fica para depois.
- **Logs**: as bibliotecas ficam em `WARNING` (em `DEBUG` mostrariam pedidos); a palavra-passe vai só no
  endereço de ligação do `msldap`, que nunca é registado.
- **Testes** (`tests/test_ad.py`): KDC e LDAP simulados; a verificação do bilhete usa cifra real (AES e RC4).
  O pedido U2U em si (`request_u2u_ticket`) só se testa contra o AD: entrar como a própria conta de serviço
  exercita todo o caminho sem precisar da palavra-passe de ninguém.
- **Interface**: o redirecionamento `/` → `/login` mantém o `#path=...`, e o login volta para lá. Um 401 a meio
  (sessão expirada) leva ao login pelo mesmo caminho (`apiFetch` em `app.js`).
- O log regista logins, falhas, logouts e **cada download com o utilizador**.

## Permissões de cada utilizador

Modelo **híbrido**: a conta da montagem lê tudo, para o índice e a pesquisa, e todos veem os **nomes**. O
**conteúdo** só aparece a quem o Windows deixa ler, confirmado com a identidade do próprio utilizador.

| Momento | O que acontece |
|---|---|
| Login | com o TGT do utilizador pede-se um bilhete para `cifs/<FILE_SERVER>` (`ad.KerberosDirectory._file_ticket`), em formato ccache |
| Resposta do login | o ccache vai cifrado com AES-GCM (chave derivada da `SECRET_KEY`; ligado ao utilizador e à validade) nos cookies `explorer_files0..3` (`HttpOnly`, um basta: ~1,9 KB) |
| Abrir, pré-visualizar, descarregar | `require_file_access` liga-se ao servidor por SMB com esse bilhete (`aiosmb`) e abre o ficheiro só para leitura: `ACCESS_DENIED` = 403 |
| Pesquisa | os resultados pelo **nome** não mudam; os encontrados pelo **texto** (e os excertos) só ficam se o utilizador os puder ler (`readable_by_user`, uma ligação SMB para todos) |
| Logout | apaga os cookies do bilhete e as respostas guardadas |

- As respostas ficam 5 minutos em memória por utilizador e ficheiro (`access.CACHE_SECONDS`).
- **Falha fechada**: sem cookie do bilhete, bilhete expirado ou de outro utilizador = 401 e a sessão termina
  ("entre de novo"); servidor sem resposta = 503 para abrir e resultados pelo texto omitidos na pesquisa. Uma
  resposta inesperada do Windows conta como recusa.
- A palavra-passe nunca é guardada. O bilhete só serve para o servidor de ficheiros e expira com o TGT
  (normalmente 10 h); a sessão pode durar mais (`SESSION_HOURS`), e então pede-se novo login ao abrir.
- O bilhete pede-se sem SPN novo: o `cifs/ndgfs01.psm.local` já existe (é o que o Windows usa).
- Testado com a `adsearch` (2026-12-16): PDF da BIBLIOTECA permitido; pastas ICOMERCIAL, IDAF, IDIRGERAL, NCOMPRAS,
  NDQA e NPRODUCAO recusadas (`ACCESS_DENIED`) ao listar.

## Pastas proibidas

`blocked.load()` devolve uma `Blocklist` (nomes/padrões e caminhos, normalizados). Entra em todo o lado
através do `EntryBuilder` (`builder.blocked`), que `get_builder()` cria em cada pedido:

- `fs.resolve_path(..., blocked)`: um caminho numa pasta proibida é tratado como inexistente (404). Cobre
  `/api/list`, `/api/tree`, `/api/search` (pasta de partida) e `/api/download`.
- `fs.list_folder` e `fs.search`: não mostram nem descem às pastas proibidas.
- `index.build_index(..., blocklist)`: não as indexa e guarda `Blocklist.signature` em `meta.blocked`. O
  `Indexer` compara a assinatura a cada minuto e reconstrói quando a lista muda.
- `index.search_index`: filtra também os resultados, para o intervalo entre a alteração e a reindexação.

## Ficheiros e pastas ocultos

Ficheiros e pastas com o atributo **oculto** do Windows não aparecem, como no Explorador do Windows com as
opções por omissão. Isto inclui os temporários do Office (`~$...`) e os `Thumbs.db`, que o Windows marca
como ocultos.

- **Como se lê o atributo**: a montagem CIFS expõe os atributos do Windows no atributo estendido
  `user.cifs.dosattrib` (4 bytes, little-endian; oculto = `0x2`). O cliente CIFS já os traz ao listar a
  pasta, por isso lê-los não faz pedidos à partilha. Medido: a indexação completa passou de 13,4 s para
  16,2 s. Fora de uma montagem CIFS, como nos testes ou em desenvolvimento local, não há atributo e nada é
  oculto (`fs.is_hidden`).
- **Onde se aplica**: `fs.read_folder` (pesquisa em tempo real e indexação) e `fs.list_folder` (lista e
  árvore) saltam as entradas ocultas; dentro de uma pasta oculta não se entra. `fs.resolve_path` responde
  404 a um caminho oculto ou dentro de uma pasta oculta, por isso também não se descarrega por endereço
  direto.
- **Índice**: `SCHEMA_VERSION` passou a `2`, o que obriga a reconstruir um índice antigo (que tinha os
  ocultos). Um ficheiro que fique oculto depois da indexação ainda aparece na pesquisa por índice até à
  próxima, mas abri-lo ou descarregá-lo já dá 404.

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
  passar por cada letra. Enter faz a pesquisa completa (até `MAX_RESULTS`). Mudar um filtro (tipo,
  extensões, datas, **Limpar filtros**) aplica-o logo, com o mesmo atraso, mesmo sem texto (só filtros =
  pesquisa por tipo/data); não há botão "aplicar". Marcar **Pesquisa em tempo real**, ou mudar um filtro com
  ela marcada, faz logo a pesquisa completa (`applyLive`); escrever na caixa com ela marcada só com Enter
  (percorre a partilha).
  Apagar a caixa (sem filtros) volta à pasta. ↓ na caixa salta para o primeiro resultado.
- **Ordenação**: na pasta, por nome (pastas sempre primeiro). Na pesquisa mantém a ordem da API até o
  utilizador clicar numa coluna.
- **Download**: `HEAD` antes do `GET`, para avisar quando um resultado do índice já não existe (404) ou não
  pode ser lido (403), em vez de o browser descarregar uma página de erro.
- **Datas**: mostradas tal como a API as envia (fuso `TIMEZONE`), sem conversão para o fuso do browser.
- **Atalhos**: ↑/↓, Home/End, Enter (abrir), Espaço (pré-visualização), Backspace ou Alt+↑ (subir), Alt+←/→, F5,
  Ctrl+F/F3 (pesquisa), Esc (parar).
- **Pesquisa interrompida** (Parar ou Esc): o número de resultados aparece na faixa de aviso por cima da tabela.

## Identidade visual por empresa

A interface usa a identidade da empresa do utilizador: **ICA** (por omissão) ou **Nordigal**.

- **De onde vem a empresa**: `User.company`, guardada na sessão (campo `c` do cookie; sessões antigas sem ele
  ficam com a empresa por omissão). Com `AUTH_BACKEND=mock` vem de `AUTH_MOCK_USERS`; com `kerberos`, do atributo `company` do AD. Valores desconhecidos
  passam a `ica` (`auth.normalize_company`). A lista está em `auth.COMPANIES`.
- **Como chega à página**: `GET /` serve `index.html` com `<html data-company="...">` (função `_page` em
  `main.py`), por isso a página abre logo com as cores certas. A página de login ainda não sabe quem é o
  utilizador, por isso é **neutra** (`<html data-company="mixed">`): fundo com a imagem
  `static/brand/login-fundo.jpg` (fornecida pela empresa, com os logótipos das duas marcas no canto superior
  direito), cartão no espaço livre a ~60% da largura, faixa metade laranja, metade verde, botão cinzento e o
  ícone genérico de pasta no separador. A imagem fica alinhada à direita para os logótipos nunca serem
  cortados; no tema escuro é escurecida. Depois de entrar,
  cada utilizador vê a sua empresa. `theme.js` troca o ícone do separador para o da empresa.
- **O que muda**: só variáveis no topo de `app.css`, num bloco por empresa (`:root` para a ICA,
  `:root[data-company="nordigal"]`). As regras usam `--accent`, `--on-accent`, `--ink`, `--bar-*`, `--font` e
  `--logo-*`. Os logótipos são fundos CSS (`.brand-logo`), para mudarem sem tocar no HTML.

| | ICA (brandbook 2025) | Nordigal (normas gráficas 2020) |
|---|---|---|
| Barra superior | preto `#000000` | azul `#17385D` |
| Destaque (botões, seleção, pastas) | laranja `#da7f30`, texto preto (7:1) | verde `#00AC94`, texto azul escuro (5,6:1) |
| Tipo de letra | Roboto (o brandbook admite-a para usos administrativos; a principal é a Sora) | Barlow (a institucional) |
| Logótipo na barra | sem assinatura, negativo, 65 px (mínimo 46 px) | horizontal, 1 cor negativo, 116 px (mínimo 108 px) |
| Ícone do separador | ícone (velas) isolado, permitido no brandbook | símbolo isolado |

- **Ficheiros**: os logótipos são os PNG oficiais das pastas de Marketing
  (`DEPARTAMENTOS/MARKETING/ICA/LOGOTIPOS ICA/LOGOTIPO 2025` e `.../NORDIGAL/LOGOTIPOS NORDIGAL/LOGOTIPO`),
  só recortados e reduzidos, em `static/brand/<empresa>/` com os mesmos nomes nas duas
  (`logo-negativo.png`, `icone-64.png`, `icone-180.png`). Os dois
  manuais proíbem redesenhar ou recolorir os logótipos. As fontes vêm de `.../FONTES`, reduzidas ao subconjunto
  latino em woff2 (cerca de 30 KB cada); o browser só descarrega as da empresa em uso. A licença (SIL OFL 1.1)
  está em `static/fonts/OFL.txt` e tem de acompanhar as fontes.
- **Claro e escuro**: independente da empresa. As cores usam `light-dark()` e seguem o tema do sistema; o
  botão ☾/☀ fixa um tema (`localStorage`, chave `explorer-theme`).
- **Nova empresa**: acrescentar o nome a `auth.COMPANIES` e a `COMPANIES` em `theme.js`, um bloco
  `:root[data-company="..."]` em `app.css`, a pasta `static/brand/<empresa>/` e, se usar outro tipo de letra,
  as fontes e o `@font-face`.

## Segurança

- Só leitura: montagem `ro`, sem endpoints de escrita.
- Validação de caminhos contra `../` e symlinks para fora de `ROOT_DIR`.
- Login obrigatório em tudo (exceto login, health e estáticos) e limite de tentativas no login.
- Na interface, os nomes de ficheiros e pastas entram sempre por `textContent`, nunca por `innerHTML`.
- Abrir no browser só para tipos sem código ativo, com MIME fixo, `nosniff` e `sandbox` (ver Pré-visualização).
