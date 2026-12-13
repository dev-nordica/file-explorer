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
| `AUTH_BACKEND` | `mock` | como validar as credenciais; por agora só `mock` |
| `AUTH_MOCK_USERS` | vazio | utilizadores de teste do `mock`: `utilizador:empresa:palavra-passe`, separados por `;` (a palavra-passe pode ter `:` mas não `;`). A empresa (`ica` ou `nordigal`) escolhe a identidade visual. Entradas sem palavra-passe são ignoradas; sem nenhuma, ninguém entra. O `.env` de desenvolvimento tem `ica` e `nordigal` |
| `INDEX_ENABLED` | `True` | indexação em segundo plano neste processo (desligada nos testes) |
| `MAX_RESULTS` | `5000` | máximo de resultados por pesquisa (o parâmetro `limit` só pode baixar) |
| `SEARCH_TIMEOUT_SECONDS` | `120` | tempo máximo de uma pesquisa direta |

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
