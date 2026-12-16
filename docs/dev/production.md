# Produção

A NORDICA-LIB de produção corre no NDGDKR (10.250.30.23), separada do ambiente de desenvolvimento
(`nordica-python`), em dois containers:

```text
Browser ──HTTPS 443──► nordica-caddy (Caddy) ──► nordica-lib (uvicorn :8000) ──CIFS──► \\ndgfs01\DATA$
         HTTP 80 ──► redireciona para HTTPS             │
                     (rede nordica-prod-net)            └─ volume nordica-lib-var (índices, miniaturas)
```

O Caddy é partilhado por todos os projetos de produção, na rede `nordica-prod-net` (criada uma vez com
`docker network create nordica-prod-net`). Só ele publica portas.

Endereços: `https://nordica-lib.psm.local` (quando a IT criar o registo DNS) e `https://10.250.30.23`.

## Ficheiros (`/home/dockeruser1/infra/config-docker-prod`, fora do git)

Por tecnologia e, dentro dela, uma pasta por projeto (`python/nordica-lib`; no futuro `postgres/`, `node/`);
o Caddy fica em `caddy/`, ao lado. O `README.md` da pasta explica como juntar um projeto novo.

| Ficheiro | Conteúdo |
|---|---|
| `python/nordica-lib/docker-compose.yml` | serviço `app` (container `nordica-lib`) e os volumes |
| `python/nordica-lib/app.env` | configuração e segredos **da aplicação** (`SECRET_KEY` própria, conta `adsearch`); `chmod 600` |
| `python/nordica-lib/.env` | só as variáveis `FS_*`, lidas **pelo compose** para montar a partilha; a aplicação não as vê; `chmod 600` |
| `python/nordica-lib/config/` | `blocked.json` (pastas proibidas), opcional, montado só de leitura |
| `python/nordica-lib/deploy.sh` | constrói a imagem a partir do último commit e recria a aplicação |
| `caddy/docker-compose.yml` | Caddy (container `nordica-caddy`), portas 80 e 443 |
| `caddy/Caddyfile` | um bloco por projeto; `tls internal` até haver certificado da CA interna |
| `caddy/certs/` | `caddy-root.crt` (CA do Caddy, para confiar nos browsers) e, mais tarde, o certificado da CA interna |

Porquê dois ficheiros de ambiente: o compose lê o `.env` sozinho para os `${...}` do `docker-compose.yml` (a
password da partilha vai para as opções do volume); o `app.env` entra no container. Assim a password da partilha
nunca fica nas variáveis da aplicação.

## Atualizar a aplicação

Depois do commit no projeto (no `nordica-python`):

```bash
ssh servidor-linux ~/infra/config-docker-prod/python/nordica-lib/deploy.sh
```

O `deploy.sh` faz `git archive HEAD` (só `Dockerfile`, `pyproject.toml`, `uv.lock`, `app/`, `static/`): o que não
tem commit não vai para a produção, e o `.env`, o `var/` e o `blocked.json` nunca entram na imagem.

## Comandos

```bash
cd ~/infra/config-docker-prod/python/nordica-lib
docker compose ps                  # estado (a aplicação deve estar "healthy")
docker compose logs -f app         # log da aplicação (logins, downloads, indexação)
docker compose up -d app           # depois de mudar o app.env

cd ~/infra/config-docker-prod/caddy
docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile   # depois de mudar o Caddyfile
```

## Imagem e container

- `Dockerfile` no projeto: `python:3.14-slim` + uv, dependências pelo `uv.lock` (`--frozen --no-dev`), utilizador
  `nordica` (uid 1000, o mesmo da montagem CIFS), `HEALTHCHECK` em `/api/health`.
- Um só processo uvicorn (o indexador e o gerador de miniaturas vivem nele), com `--proxy-headers` para o log ter
  o endereço real (só o Caddy chega à aplicação).
- Container com sistema de ficheiros só de leitura (`/tmp` em memória), sem capacidades, `no-new-privileges`,
  3 GB de memória e 1,5 CPU no máximo, log em rotação (5 × 20 MB).
- A partilha tem um volume próprio (`nordica-lib-fileserver`), montado com a conta `adsearch` (a mesma do
  login). O `.env` anterior, com a conta pessoal, ficou em `.env.bak-conta-pessoal`.

## HTTPS

- Enquanto não houver certificado da CA interna, o Caddy usa a CA própria. O browser avisa até se instalar
  `certs/caddy-root.crt` como autoridade de confiança (nos postos, por GPO).
- `default_sni` no Caddyfile: quem entra pelo IP não envia nome, e o Caddy usa o certificado do IP.
- Com o certificado da `PSM-NDGTOOLS-CA` (para `nordica-lib.psm.local`, e de preferência também o IP): pôr
  `nordica-lib.crt` (com a cadeia) e `nordica-lib.key` em `certs/`, trocar `tls internal` por
  `tls /certs/nordica-lib.crt /certs/nordica-lib.key` e recarregar o Caddy.

## Primeira instalação (2026-12-16)

- Os índices (`index.db`, `content.db`) foram copiados do desenvolvimento para o volume `nordica-lib-var`, para
  não esperar pela leitura dos PDF. Depois disso a aplicação reindexa sozinha a cada `REINDEX_MINUTES`.
- Reorganizada no mesmo dia para `config-docker-prod/` e a rede `nordica-prod-net`; a CA do Caddy foi copiada para
  o volume novo (`nordica-caddy-data`), por isso o `caddy-root.crt` não mudou.
- `UNC_PREFIX` no `app.env` entre plicas e com as barras duplicadas: o compose lê `\\` como uma barra.

## Por fazer

- DNS `nordica-lib.psm.local` → 10.250.30.23 (IT), também pela VPN.
- Certificado da CA interna (IT).
- Firewall: 80/443 só das redes da empresa e da VPN.
