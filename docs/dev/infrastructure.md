# Infraestrutura

```text
Utilizador (browser, rede/VPN)
        │  (fase 4: HTTPS 443 via Caddy)
        ▼
Servidor Linux NDGDKR (10.250.30.23, Docker, rede nordica-dev-net)
 └─ nordica-python   Python 3.14 + uv
       /projects  ← volume nordica-python-projects (código)
       /data      ← volume nordica-fileserver (CIFS, só leitura)
        │  SMB, TCP 445
        ▼
Servidor Windows ndgfs01 (10.250.30.11): partilha \\ndgfs01\DATA$
```

## Container `nordica-python`

- Compose em `/home/dockeruser1/infra/config-docker-dev/python/docker-compose.yml`.
- **Partilhado com o projeto `api`.** Qualquer alteração recria o container e interrompe a API.
- Portas publicadas em `127.0.0.1`: 8000 (API), 8001 (docs da API), 8002 (explorer), 8003 (docs do explorer).

## Montagem da partilha

O próprio Docker monta a partilha num volume `local` com `type: cifs`, sem `sudo` nem `cifs-utils` no host:

```yaml
services:
  nordica-python:
    volumes:
      - nordica-python-projects:/projects
      - fileserver:/data:ro

volumes:
  fileserver:
    name: nordica-fileserver
    driver: local
    driver_opts:
      type: cifs
      device: "//${FS_IP}/${FS_SHARE}" # IP: o host não resolve FS_HOST
      o: "addr=${FS_IP},username=${FS_USER},password=${FS_PASSWORD},domain=${FS_DOMAIN},vers=3.0,ro,uid=1000,gid=1000,file_mode=0444,dir_mode=0555"
```

- O `device` e o `addr=` usam o **IP**: o Docker tenta resolver o nome do `device` e o DNS do host não
  conhece `ndgfs01` (erro `lookup ndgfs01 on 127.0.0.53:53: server misbehaving`).
- A partilha é `DATA$` (oculta). Um nome errado dá `no such file or directory` ao montar. Para ver as
  partilhas, num PC Windows: `net view \\ndgfs01 /all`.
- `uid/gid=1000` é o utilizador `nordica` do container.
- `ro` na montagem e `:ro` no volume: dupla proteção contra escrita.
- As variáveis `FS_*` estão no `.env` da pasta do compose (ver [Configuração](configuration.md)).

### Conta de serviço

O SMB exige uma conta Windows. Usa-se uma **conta de serviço de domínio dedicada**, só com leitura na
partilha. Tudo o que essa conta lê fica visível a todos os utilizadores da NORDICA-LIB: pastas confidenciais
devem ficar fora do alcance dela.

### Testar sem mexer no `nordica-python`

Um nome de partilha ou credenciais errados impedem o `nordica-python` de arrancar (e a API com ele).
Antes de mudar a partilha, testar num volume e container temporários:

```bash
docker volume create --driver local --opt type=cifs --opt "device=//10.250.30.11/DATA\$" \
  --opt "o=addr=10.250.30.11,username=<user>,password=<pass>,domain=PSM,vers=3.0,ro" explorer-teste
docker run --rm -v explorer-teste:/data:ro --entrypoint sh nordica/python:dev -c "ls /data"
docker volume rm explorer-teste
```

### Aplicar ou mudar

```bash
cd ~/infra/config-docker-dev/python
docker compose down                       # pára o nordica-python (e a API)
docker volume rm nordica-fileserver       # só se mudaram as opções FS_*
docker compose up -d
docker exec nordica-python ls /data       # deve listar a partilha
docker exec nordica-python touch /data/x  # deve falhar (só leitura)
```

As opções de um volume ficam gravadas quando é criado: mudar o `.env` não chega, é preciso apagar o
volume (não apaga nada na partilha).

## Acesso ao GitHub

O container usa a chave SSH do servidor, montada só de leitura pelo compose do `nordica-python`:

| Host (`~/infra/config-docker-dev/python`) | Container |
|---|---|
| `/home/dockeruser1/.ssh/github_ed25519` | `/home/nordica/.ssh/github_ed25519` |
| `ssh/config` | `/home/nordica/.ssh/config` |
| `ssh/known_hosts_github` | `/home/nordica/.ssh/known_hosts_github` |

O `ssh/config` aplica-se só ao `github.com`: usa essa chave (`IdentitiesOnly yes`), as chaves públicas do
GitHub em `known_hosts_github`, e **não usa o agente** (`IdentityAgent none`).

!!! warning "Porquê sem agente"
    O VS Code reencaminha um agente SSH para o container (`SSH_AUTH_SOCK=/tmp/vscode-ssh-auth-*.sock`).
    A 2026-12-13 esse agente não respondia e o `ssh` ficava à espera sem fim: `git push` e `git fetch`
    pareciam travados, sem mensagem de erro. Com `IdentityAgent none` o ssh nunca o consulta.

Testar: `ex ssh -T git@github.com` deve responder `Hi nordica-dev!` (a conta da chave; o repositório está na
organização `dev-nordica`, onde esta conta tem escrita).

## Requisitos de rede

| De | Para | Porta | Estado |
|---|---|---|---|
| NDGDKR (e container) | ndgfs01 10.250.30.11 | TCP 445 | aberta (verificado a 2026-12-12) |
| NDGDKR (e container) | github.com | TCP 22 | aberta (verificado a 2026-12-13) |
| Utilizadores e VPN | NDGDKR | TCP 443 | fase 4 |

## Produção (fase 4)

Container próprio `nordica-explorer` (imagem `python:3.14-slim` + uv, utilizador não-root, `read_only`,
`HEALTHCHECK`) com o mesmo volume `:ro`, atrás de um **Caddy** que é o único a publicar portas (443 no IP
interno). Requisitos: firewall do NDGDKR e da VPN para 443, nome no DNS interno e certificado da CA
interna `PSM-NDGTOOLS-CA`. Detalhes no [Roadmap](roadmap.md).
