# Primeiros passos

O projeto corre **só dentro do container `nordica-python`**, no servidor Linux NDGDKR. O código está em
`/projects/explorer` (volume `nordica-python-projects`). Não há cópia na máquina Windows.

## Acesso

Do Windows, por SSH com o alias `servidor-linux` (`~/.ssh/config`, chave `~/.ssh/servidores/ubuntu_docker`):

```bash
alias ex='ssh servidor-linux docker exec -w /projects/explorer nordica-python'
```

!!! note "Contexto Docker"
    O contexto `remote-docker-python` aponta para o IP sem a chave configurada e falha com
    `Permission denied (publickey)`. Usar o alias `servidor-linux`.

## Instalação

```bash
ex cp .env.example .env    # e preencher
ex uv sync
```

O container não tem `python` fora do uv: usar sempre `uv run`.

## Comandos

| Comando | O que faz |
|---|---|
| `ex uv run task dev` | servidor com reload na porta 8002 |
| `ex uv run task start` | servidor sem reload |
| `ex uv run pytest` | testes (`pytest tests/test_x.py::test_nome` para um só) |
| `ex uv run task lint` | `ruff check` + `ruff format --check` |
| `ex uv run ruff format .` | formatação |
| `ex uv run task docs-install` | cria o `.venv-docs` da documentação |
| `ex uv run task docs-serve` | documentação com live reload na porta 8003 |
| `ex uv run task docs-build` | gera `site/` e falha em avisos |

## Abrir no browser

As portas 8002 e 8003 estão publicadas só em `127.0.0.1` do servidor. Do Windows, abrir um túnel:

```bash
ssh -N -L 8002:localhost:8002 -L 8003:localhost:8003 servidor-linux
```

e usar `http://localhost:8002` (interface; a API está em `/docs`) e `http://localhost:8003`
(documentação). O terminal do túnel não mostra nada: é normal, basta deixá-lo aberto. O `0.0.0.0` que o
uvicorn mostra quer dizer "todas as interfaces" do container, não é um endereço para o browser.

## Entrar na aplicação

Por agora há dois utilizadores de teste, um por empresa, definidos no `.env` em `AUTH_MOCK_USERS`:
`ica` (identidade ICA) e `nordigal` (identidade Nordigal). As palavras-passe estão lá, depois do segundo `:` de
cada um. Podem estar os dois com sessão ao mesmo tempo, em browsers diferentes ou numa janela anónima. O `.env`
tem também a `SECRET_KEY` e `COOKIE_SECURE=False` (necessário no túnel, que é `http://`). Ver
[Configuração](configuration.md).

Depois de 3 palavras-passe erradas, o login fica bloqueado 30 minutos para essa conta (de qualquer endereço);
reiniciar a aplicação limpa o bloqueio.

Para entrar com contas do AD (`AUTH_BACKEND=kerberos`), o `.env` precisa da conta de serviço
(`KERBEROS_SERVICE_USER` e `KERBEROS_SERVICE_PASSWORD`, ver [Configuração](configuration.md)). Não precisa de
SPN (prova do KDC por U2U). `KERBEROS_VERIFY_KDC=False` só para diagnóstico (aviso no log a cada login).

## Git

O git corre **dentro do container** (terminal do VS Code ou `ex git ...`).

- Repositório: `git@github.com:dev-nordica/file-explorer.git`, branch `main` (até 2026-12-16 em `nordica-dev`;
  o endereço antigo redireciona).
- O acesso ao GitHub usa a chave do servidor `~/.ssh/github_ed25519` (conta `nordica-dev`), montada só de
  leitura no container com um `ssh config` próprio. Ver [Infraestrutura](infrastructure.md#acesso-ao-github).
- A identidade (`user.name`, `user.email`) vem do VS Code, que copia o `~/.gitconfig` do Windows ao ligar.
  Num `docker exec` sem VS Code, não há identidade: configurar com `git config --global` se for preciso.

## Copiar ficheiros para o container

```bash
tar -C <pasta-local> -cf - . | ssh servidor-linux docker exec -i -w /projects/explorer nordica-python tar -xf -
```
