# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# NORDICA-LIB (Nordica)

A aplicação chama-se **NORDICA-LIB**; o projeto continua `explorer` (pasta `/projects/explorer`) e o
repositório `file-explorer`. Nos textos para o utilizador usar sempre "NORDICA-LIB", em maiúsculas.

Explorador de ficheiros web, com aspeto de Windows Explorer, para pesquisar ficheiros numa **partilha de um
servidor Windows** por nome (ou parte do nome), extensão e data, e para os ver e descarregar. **Só leitura.**
Uso interno: acesso pela rede da empresa e pela VPN.

Antes de mudar código, ler [`docs/dev/roadmap.md`](docs/dev/roadmap.md): é a memória entre sessões, com
as decisões, o estado de cada fase e o registo de progresso. Fases: 0 preparação, 1 núcleo (`fs.py`),
2 índice (`index.py`), 3 interface + login, 4 produção (container próprio + Caddy, em
`~/infra/config-docker-prod/python/nordica-lib`, rede `nordica-prod-net`; atualizar com `deploy.sh` depois do commit, ver [`docs/dev/production.md`](docs/dev/production.md)).

## Idioma

- Conversa com o utilizador: **português de Portugal**, com respostas curtas e simples.
- Código, docstrings, logs e mensagens de erro em pt-PT (`ficheiro`, `utilizador`, `pasta`). Nomes de
  atributos, funções e classes em inglês.

## Infraestrutura

```text
Servidor Linux NDGDKR (10.250.30.23, Docker, rede nordica-dev-net)
 └─ nordica-python   Python 3.14 (gerido pelo uv) + uv; código no volume nordica-python-projects
        │  /data  volume nordica-fileserver (CIFS, só leitura)
        └── SMB 445 ──► Servidor Windows ndgfs01 (10.250.30.11): \\ndgfs01\DATA$
```

- **O código vive só dentro do container**, em `/projects/explorer` (no host:
  `/var/lib/docker/volumes/nordica-python-projects/_data/explorer`, acesso com `sudo`). Nada é espelhado
  na máquina Windows. Os ficheiros são criados e editados por `docker exec` / `tar` através do SSH.
- O container não tem `python` fora do uv: usar sempre `uv run`.
- **Git corre no container.** Repositório `git@github.com:dev-nordica/file-explorer.git`, branch `main`.
  O acesso ao GitHub usa a chave do servidor (`~/.ssh/github_ed25519`, conta `nordica-dev`), montada só de
  leitura com um `~/.ssh/config` que desliga o agente (`IdentityAgent none`): o agente reencaminhado pelo
  VS Code pode não responder e deixar `git push`/`fetch` parados.
- Acesso do Windows: `ssh servidor-linux` (alias em `~/.ssh/config`, com a chave
  `~/.ssh/servidores/ubuntu_docker`). O contexto Docker `remote-docker-python` aponta para o IP sem essa
  chave e falha com `Permission denied (publickey)`.
- Portas em `127.0.0.1` do servidor: 8000/8001 (API e docs da API), **8002** (explorer) e **8003** (docs do
  explorer). Do Windows: `ssh -N -L 8002:localhost:8002 -L 8003:localhost:8003 servidor-linux`.
- O compose do `nordica-python` está em `/home/dockeruser1/infra/config-docker-dev/python` e é partilhado
  com o projeto `api`. **Não o alterar sem confirmação** (recria o container da API). A partilha é montada
  por um volume CIFS com as variáveis `FS_*` do `.env` dessa pasta; o host não resolve `ndgfs01`, por isso
  usa o IP. Detalhes em [`docs/dev/infrastructure.md`](docs/dev/infrastructure.md).

## Comandos

```bash
alias ex='ssh servidor-linux docker exec -w /projects/explorer nordica-python'

ex uv sync                        # dependências
ex uv run task dev                # servidor com reload (porta 8002)
ex uv run pytest                  # testes
ex uv run pytest tests/test_health.py::test_health   # um teste
ex uv run task lint               # ruff check + ruff format --check
ex uv run ruff format .           # formatação
ex uv run task docs-install       # ambiente da documentação (.venv-docs)
ex uv run task docs-serve         # documentação na porta 8003
ex uv run task docs-build         # gera site/ e falha em avisos
```

Para copiar ficheiros do Windows para o container (a partir de uma pasta de trabalho temporária):

```bash
tar -C <pasta> -cf - . | ssh servidor-linux docker exec -i -w /projects/explorer nordica-python tar -xf -
```

Dependências: `uv add <pacote>` / `uv add --dev <pacote>`.

## Arquitetura

- `app/config.py`: configuração por `python-decouple` (`.env`). Uma variável nova entra também em
  `.env.example`.
- `app/fs.py`: listar pastas, pesquisa direta (percurso iterativo com `os.scandir`, sem seguir symlinks) e
  **validação de caminhos**: todo o caminho recebido é resolvido e tem de ficar dentro de `ROOT_DIR`.
- `app/index.py`: índice SQLite com FTS5 (trigram), indexação completa e depois periódica numa thread.
  Escreve numa tabela nova e troca-a no fim. Pela latência do SMB, a pesquisa usa o índice por defeito.
- `app/content.py`: texto dos PDF em `var/content.db` (FTS5 `unicode61`), incremental, depois de cada índice de
  nomes. Extração `pypdfium2` num processo filho (`spawn`, tempo máximo); scripts que o usem precisam de
  `if __name__ == '__main__':`. `/api/search` junta pelo nome e, depois, pelo conteúdo (com `snippet`).
- `app/preview.py`: miniaturas (PDF com `pypdfium2`, imagens com Pillow) num processo filho `spawn`, cache em
  `var/thumbs/` (chave com tamanho e data). `INLINE_TYPES`: o que abre no browser, com MIME fixo, `nosniff` e
  `sandbox` (exceto PDF). Nunca acrescentar SVG/HTML aos tipos que abrem no browser.
- `app/main.py`: rotas `/api/tree`, `/api/list`, `/api/search` (NDJSON; índice por defeito, `live=true` para
  a direta), `/api/download` (GET e HEAD), `/api/view` (abrir no browser), `/api/thumbnail`, `/api/preview-types`, `/api/index/status`, `/api/file-types` (filtro Tipo, `FILE_TYPES`); `/` serve `static/index.html`. Login a seguir.
- Ocultos: `fs.is_hidden` lê o atributo do Windows (`user.cifs.dosattrib`); `read_folder`, `list_folder` e
  `resolve_path` aplicam-no, por isso tudo o que passa por eles já os exclui. Nos testes o atributo escreve-se
  com `os.setxattr` (ver `tests/test_hidden.py`). Mudar o que entra no índice obriga a subir `SCHEMA_VERSION`.
- `app/auth.py`: login. `Authenticator` (`MockAuthenticator` com `AUTH_MOCK_USERS`, um utilizador por empresa, ou
  `ad.KerberosAuthenticator` com `AUTH_BACKEND=kerberos`), sessão em
  cookie assinado com `SECRET_KEY`, `LoginLimiter`. O middleware `require_login` em `main.py` protege tudo
  exceto `PUBLIC_PATHS` e `/static/`. Nos testes, `client` já tem sessão; `anon_client` não.
- `app/ad.py`: login AD por Kerberos (os DCs não têm LDAPS). TGT do utilizador, prova do KDC por U2U com a conta
  de serviço `adsearch` (sem SPN: a IT não o cria; o modo SPN só se `KERBEROS_SERVICE_PRINCIPAL` estiver
  preenchido), nome e empresa (`company`) por LDAP cifrado pelo Kerberos. O TGT da conta de serviço fica em
  cache e, se o AD a recusar, há uma pausa de 10 min para não a bloquear. Nunca baixar o log das
  bibliotecas (`minikerberos`, `msldap`, `asyauth`) para DEBUG. Testes em `tests/test_ad.py`, sem rede. Para
  testar contra o AD sem credenciais, usar um utilizador inexistente (não conta para bloqueios).
- `app/access.py`: permissões de cada utilizador (modelo híbrido). Todos veem os nomes; abrir, pré-visualizar,
  descarregar e resultados pelo texto confirmam por SMB (`aiosmb`), com o bilhete `cifs` do utilizador pedido no
  login e guardado cifrado nos cookies `explorer_files*`, que o Windows o deixa ler. `FILE_ACCESS_CHECK` (desligado
  nos testes; ver `tests/test_access.py`).
- `app/blocked.py`: pastas proibidas (`config/blocked.json`, fora do git). Entram pelo `EntryBuilder.blocked`:
  todo o caminho passa por `fs.resolve_path(..., blocked)`; listagem, pesquisa e índice saltam essas pastas.
  JSON inválido = 503 (falhar fechado).
- `static/`: interface em HTML/CSS/JS sem framework nem build. Estado no endereço (`#path=...&q=...`).
  Identidade por empresa (ICA ou Nordigal, `User.company`; ver `docs/dev/architecture.md`, "Identidade visual
  por empresa"): `/` sai com `<html data-company>`, `app.css` tem um bloco de variáveis por empresa,
  `brand/<empresa>/` e `fonts/` vêm das pastas de Marketing da partilha. Não redesenhar nem recolorir os
  logótipos (regra dos dois manuais).
  Nomes de ficheiros só por `textContent`. Sem testes de JS: verificar no browser pelo túnel.
- Os caminhos mostrados ao utilizador usam o prefixo UNC (`UNC_PREFIX`) no lugar de `ROOT_DIR`.

## Documentação

Zensical + mkdocstrings, como na API (`mkdocs.yml`, dependências em `docs/requirements.txt`). Duas partes
separadas: **funcional** em `docs/utilizador/` (linguagem simples, centrada em tarefas) e **técnica** em
`docs/dev/`. A referência das docstrings está em `docs/reference/`. Uma funcionalidade nova atualiza as duas
partes e o roadmap.

## Convenções

- Ruff: linha de 120, **aspas simples**, regras `I, F, E, W, PL, PT`, `preview`. Números mágicos em
  constantes.
- Docstrings no formato Google, em pt-PT. `logger = logging.getLogger(__name__)`, nunca `print`.
- Segredos (ex.: credenciais da partilha) só no `.env` ou no host, nunca no código nem na imagem.

## Forma de trabalhar

- **Um passo de cada vez.** No fim de cada passo: `task lint`, `pytest`, `task docs-build`, atualizar
  `docs/dev/roadmap.md` (estado e registo) e os docs afetados, e **parar** para o utilizador testar e aprovar.
- Não fazer commit nem push sem pedido explícito.
