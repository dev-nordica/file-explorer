# Configuração

## Aplicação (`/projects/explorer/.env`)

Lido por `python-decouple` em `app/config.py`. Modelo em `.env.example`. Uma variável nova entra nos três
sítios: `app/config.py`, `.env.example` e esta página.

| Variável | Por omissão | Descrição |
|---|---|---|
| `DEBUG` | `False` | logging em `DEBUG` |
| `ROOT_DIR` | `/data` | pasta raiz da pesquisa: a montagem da partilha ou uma subpasta dela (hoje `/data/PARTILHA`) |
| `TIMEZONE` | `Europe/Lisbon` | fuso das datas devolvidas e dos filtros de data |
| `UNC_PREFIX` | vazio | prefixo mostrado no lugar de `ROOT_DIR`, ex. `\\ndgfs01\DATA$\PARTILHA`; tem de corresponder a `ROOT_DIR` |
| `INDEX_PATH` | `var/index.db` | ficheiro SQLite do índice |
| `REINDEX_MINUTES` | `30` | idade máxima do índice antes de nova indexação |
| `BLOCKED_FOLDERS_FILE` | `config/blocked.json` | pastas proibidas (JSON); sem ficheiro ou vazio, nada é bloqueado |
| `SECRET_KEY` | vazio | assina o cookie de sessão; **obrigatória** (sem ela ninguém entra). Gerar com `uv run python -c "import secrets; print(secrets.token_urlsafe(48))"`. Mudá-la termina todas as sessões |
| `SESSION_HOURS` | `8` | duração da sessão |
| `COOKIE_SECURE` | `True` | cookie só por HTTPS; `False` no túnel de desenvolvimento (`http://localhost`) |
| `AUTH_BACKEND` | `mock` | como validar as credenciais: `mock` (utilizadores de teste) ou `kerberos` (contas do AD) |
| `AUTH_MOCK_USERS` | vazio | utilizadores de teste do `mock`: `utilizador:empresa:palavra-passe`, separados por `;` (a palavra-passe pode ter `:` mas não `;`). A empresa (`ica` ou `nordigal`) escolhe a identidade visual. Entradas sem palavra-passe são ignoradas; sem nenhuma, ninguém entra. O `.env` de desenvolvimento tem `ica` e `nordigal` |
| `KERBEROS_REALM` | `PSM.LOCAL` | domínio Kerberos (aceita-se também `PSM\nome`) |
| `KERBEROS_DCS` | `ndgdc01.psm.local=10.250.30.10,ndgsagetstdb01.psm.local=10.250.30.30` | controladores de domínio, por ordem: `nome=ip` |
| `KERBEROS_VERIFY_KDC` | `True` | prova que o KDC é verdadeiro (exige as três seguintes). `False` só para testar antes de existir a conta de serviço |
| `KERBEROS_SERVICE_PRINCIPAL` | vazio | vazio: prova do KDC por U2U, sem SPN. Só se a IT registar um SPN na conta de serviço (ex.: `HTTP/explorer.psm.local`) |
| `KERBEROS_SERVICE_USER`, `KERBEROS_SERVICE_PASSWORD` | vazio | conta de serviço da NORDICA-LIB (nome da conta, sem domínio); **segredo** |
| `KERBEROS_SERVICE_SALT` | vazio | só se o AD usar outro sal que não `PSM.LOCAL<conta>` |
| `KERBEROS_TIMEOUT` | `10` | segundos por pedido a um controlador |
| `FILE_ACCESS_CHECK` | `True` com `kerberos`, senão `False` | antes de abrir, pré-visualizar, descarregar ou mostrar um resultado pelo texto, confirma no servidor de ficheiros, com o bilhete do utilizador, se ele pode ler o ficheiro (ver "Permissões de cada utilizador") |
| `FILE_SERVER` | `ndgfs01.psm.local=10.250.30.11` | servidor de ficheiros: `nome=ip`. O nome dá o bilhete `cifs/<nome>`; a ligação SMB vai pelo IP |
| `LOGIN_MAX_FAILURES`, `LOGIN_WINDOW_MINUTES` | `3`, `30` | limite de falhas por conta; manter abaixo do bloqueio do AD (5 em 30 minutos) |
| `INDEX_ENABLED` | `True` | indexação em segundo plano neste processo (desligada nos testes) |
| `MAX_RESULTS` | `5000` | máximo de resultados por pesquisa (o parâmetro `limit` só pode baixar) |
| `FILE_TYPES` | PDF, Word, Excel, PowerPoint, Imagens, Email, Compactados, Texto | opções do filtro **Tipo**, pela ordem do menu: `Nome=ext,ext;Nome=ext`. Com vários, há ainda "Todos" e "Outro…". Com **um só** (ex.: `PDF=pdf`), o menu fica fixo e todas as pesquisas usam esse tipo; abrir uma pasta continua a mostrar tudo |
| `CONTENT_TYPES` | `pdf` | extensões pesquisadas no texto, separadas por vírgulas; só contam as que têm extrator (por agora `pdf`). Vazio desliga |
| `CONTENT_INDEX_PATH` | `var/content.db` | índice do conteúdo (na mesma pasta do `INDEX_PATH`) |
| `CONTENT_MAX_MB` | `50` | ficheiros maiores não se leem |
| `CONTENT_MAX_CHARS` | `500000` | texto guardado por ficheiro (o resto não é pesquisável) |
| `CONTENT_TIMEOUT_SECONDS` | `60` | tempo máximo para ler um ficheiro |
| `CONTENT_MAX_RESULTS` | `200` | máximo de resultados encontrados pelo conteúdo, por pesquisa (cada excerto relê o texto do ficheiro: 200 ≈ 0,5 s) |
| `SEARCH_TIMEOUT_SECONDS` | `120` | tempo máximo de uma pesquisa direta |
| `PREVIEW_CACHE_DIR` | `var/thumbs` | pasta das miniaturas (ao lado de `INDEX_PATH`; num volume gravável em produção) |
| `PREVIEW_MAX_MB` | `50` | ficheiros maiores ficam sem miniatura (abrem-se e descarregam-se na mesma) |
| `PREVIEW_TIMEOUT_SECONDS` | `20` | tempo máximo para gerar uma miniatura |
| `PREVIEW_MAX_CACHED` | `20000` | miniaturas guardadas (uma por página, ~65 KB cada); acima disto apagam-se as mais antigas |

## Montagem da partilha (`~/infra/config-docker-dev/python/.env` no host)

Lidas pelo `docker-compose.yml` do `nordica-python` para criar o volume CIFS `nordica-fileserver`.
O ficheiro tem `chmod 600` e não entra em nenhum repositório.

| Variável | Exemplo | Descrição |
|---|---|---|
| `FS_HOST` | `ndgfs01` | nome do servidor Windows (informativo; a montagem usa o IP) |
| `FS_IP` | `10.250.30.11` | IP do servidor (o host Linux não resolve `ndgfs01`) |
| `FS_SHARE` | `'DATA$'` | nome da partilha; entre **aspas simples** se tiver `$` (partilha oculta), senão o compose interpreta-o como variável |
| `FS_DOMAIN` | `PSM` | domínio da conta |
| `FS_USER` | | conta de serviço só de leitura |
| `FS_PASSWORD` | | palavra-passe da conta |

Mudar a partilha: alterar `FS_*` e `UNC_PREFIX`, e recriar o volume (ver [Infraestrutura](infrastructure.md)).

Mudar só a pasta de partida dentro da partilha: alterar `ROOT_DIR` e `UNC_PREFIX` e reiniciar a aplicação. O indexador vê que o índice é de outra raiz e reconstrói-o logo.

## Pastas proibidas

`config/blocked.json` (fora do git; o modelo é `config/blocked.example.json`):

```json
{
  "_comentario": "chaves começadas por _ são ignoradas",
  "global": ["RH", "*confidencial*", "CORREIO/NORDIGAL/ADMINISTRACAO"]
}
```

| Entrada | Bloqueia |
|---|---|
| nome sem `/` (ex. `RH`) | todas as pastas com esse nome, em qualquer nível |
| nome com `*` ou `?` (ex. `*confidencial*`) | todas as pastas cujo nome corresponde ao padrão |
| caminho com `/` ou `\` (ex. `CORREIO/NORDIGAL/ADMINISTRACAO`) | só essa pasta, a partir de `ROOT_DIR` |

- Sem maiúsculas nem acentos: `Administração` = `ADMINISTRACAO`.
- Só bloqueia **pastas** (e tudo o que têm dentro); um ficheiro chamado `RH.xlsx` não é afetado.
- Uma pasta bloqueada desaparece da árvore, da lista, das pesquisas e do download; pedida pelo endereço dá 404.
- O ficheiro é relido quando muda, sem reiniciar. O índice é refeito sozinho em menos de um minuto
  (sem as pastas proibidas); até lá, os resultados do índice já são filtrados.
- **Ficheiro inválido** (JSON mal formado ou estrutura errada): a aplicação responde 503 a tudo e não
  reindexa, até ser corrigido. É de propósito: ignorar o erro mostraria o que se queria esconder. O erro
  aparece no log (`app.blocked`).
- Mais tarde, com login, os perfis podem ter listas próprias (outras chaves ao lado de `global`).
