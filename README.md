# NORDICA-LIB

Aplicação **NORDICA-LIB** (projeto `explorer`, repositório `file-explorer`).

Explorador de ficheiros web, com o aspeto do Windows Explorer, para **encontrar ficheiros na partilha de rede da
empresa** por nome (ou parte do nome), tipo, data e texto dos PDF, e para os **pré-visualizar e abrir no browser**.

É só de leitura (não altera, move nem apaga ficheiros) e de uso interno: rede da empresa e VPN.

| | |
|---|---|
| Linguagem | Python 3.14, gerido com [uv](https://docs.astral.sh/uv/) |
| Web | FastAPI + Uvicorn |
| Índice de pesquisa | SQLite com FTS5 (tokenizador `trigram`) |
| Pesquisa no texto | PDF lidos com `pypdfium2`, índice SQLite FTS5 (`unicode61`) |
| Interface | HTML, CSS e JavaScript, sem framework nem build (`static/`); identidade da empresa do utilizador (ICA ou Nordigal), tema claro e escuro |
| Ficheiros | partilha Windows (SMB/CIFS), montada só de leitura em `/data` |
| Lint / format | Ruff |
| Documentação | Zensical + mkdocstrings |

## Como funciona

```text
Browser (rede / VPN)
   │  interface em /, API em /api
   ▼
Container nordica-python (servidor Linux NDGDKR)
   ├─ app/fs.py       lista pastas e pesquisa diretamente na partilha (lento: SMB)
   ├─ app/index.py    índice SQLite refeito a cada 30 min (≈15 s) → pesquisas em milissegundos
   ├─ app/content.py  texto dos PDF (só os novos ou alterados) → pesquisa dentro dos ficheiros
   ├─ app/blocked.py  pastas proibidas (config/blocked.json), escondidas em todo o lado
   ├─ app/auth.py     login (utilizadores de teste ou AD) e sessão em cookie assinado
   └─ app/ad.py       login no Active Directory por Kerberos (sem LDAPS nos DCs)
   │  /data ← volume Docker CIFS, só leitura
   ▼
Servidor Windows ndgfs01: \\ndgfs01\DATA$ (a raiz é a pasta PARTILHA)
```

- A pesquisa usa o índice por defeito; com `live=true` (ou sem índice) percorre as pastas no momento.
- Todo o caminho recebido é validado contra a raiz (`ROOT_DIR`): nada fora dela, nem em pastas proibidas, é
  servido.
- Ao utilizador mostram-se caminhos UNC (`\\ndgfs01\DATA$\PARTILHA\...`), para colar no Explorer do Windows.

## Arranque rápido

O código existe **só dentro do container `nordica-python`**, em `/projects/explorer`; os comandos correm lá
(terminal do VS Code ligado ao container, ou `docker exec`).

```bash
cp .env.example .env    # e rever os valores
uv sync
uv run task dev         # http://localhost:8002 (interface) e /docs (API)
```

No Windows, para abrir no browser (as portas só estão publicadas em `127.0.0.1` do servidor):

```bash
ssh -N -L 8002:localhost:8002 -L 8003:localhost:8003 servidor-linux
```

| Comando | O que faz |
|---|---|
| `uv run pytest` | testes (`uv run pytest tests/test_fs.py::test_nome` para um só) |
| `uv run task lint` | `ruff check` + `ruff format --check` |
| `uv run task docs-serve` | documentação em http://localhost:8003 (antes: `uv run task docs-install`) |
| `uv run task docs-build` | gera a documentação e falha em avisos |

## Configuração

- `.env` (a partir de `.env.example`): raiz (`ROOT_DIR`, `UNC_PREFIX`), índice, limites de pesquisa e login
  (`SECRET_KEY`, `AUTH_BACKEND`: utilizadores de teste `AUTH_MOCK_USERS` ou AD `KERBEROS_*`,
  `COOKIE_SECURE=False` no túnel).
- `config/blocked.json` (a partir de `config/blocked.example.json`, fora do git): pastas proibidas. Sem ficheiro,
  nada é bloqueado.
- A montagem da partilha e as credenciais estão no compose do `nordica-python`, fora deste repositório.

## Documentação

- [Guia do utilizador](docs/utilizador/index.md): aceder, pesquisar, pré-visualizar e abrir.
- [Primeiros passos](docs/dev/getting-started.md): acesso ao servidor, comandos, git.
- [Infraestrutura](docs/dev/infrastructure.md): container, montagem da partilha, conta de serviço.
- [Arquitetura](docs/dev/architecture.md): endpoints, pesquisa, índice, pastas proibidas, interface.
- [Configuração](docs/dev/configuration.md): todas as variáveis e o formato de `blocked.json`.
- [Pontos de atenção](docs/dev/known-issues.md) e [Roadmap](docs/dev/roadmap.md).
