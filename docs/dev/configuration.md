# Configuração

## Aplicação (`/projects/explorer/.env`)

Lido por `python-decouple` em `app/config.py`. Modelo em `.env.example`. Uma variável nova entra nos três
sítios: `app/config.py`, `.env.example` e esta página.

| Variável | Por omissão | Descrição |
|---|---|---|
| `DEBUG` | `False` | logging em `DEBUG` |
| `ROOT_DIR` | `/data` | pasta raiz da pesquisa (montagem da partilha) |
| `TIMEZONE` | `Europe/Lisbon` | fuso das datas devolvidas e dos filtros de data |
| `UNC_PREFIX` | vazio | prefixo mostrado no lugar de `ROOT_DIR`, ex. `\\ndgfs01\DATA$` |
| `INDEX_PATH` | `var/index.db` | ficheiro SQLite do índice |
| `REINDEX_MINUTES` | `30` | idade máxima do índice antes de nova indexação |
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
