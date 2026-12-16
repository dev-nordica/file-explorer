# NORDICA-LIB

Explorador de ficheiros web, com o aspeto do Windows Explorer, para **encontrar ficheiros na partilha
de rede da empresa** por nome (ou parte do nome), tipo, data e texto dos PDF, e para os **pré-visualizar e abrir no browser**.

A ferramenta é só de leitura: não altera, move nem apaga ficheiros. É de uso interno, acessível
na rede da empresa e pela VPN.

<div class="grid cards" markdown>

-   **Utilizadores**

    ---

    Como aceder, pesquisar, filtrar, pré-visualizar e abrir ficheiros.

    [Ver guia](utilizador/index.md)

-   **Desenvolvedores**

    ---

    Infraestrutura, arquitetura, configuração e forma de trabalhar.

    [Começar](dev/index.md)

</div>

## Stack

| Camada | Tecnologia |
|---|---|
| Linguagem | Python 3.14 |
| Framework web | FastAPI + Uvicorn |
| Índice de pesquisa | SQLite com FTS5 |
| Interface | HTML, CSS e JavaScript, sem framework |
| Acesso aos ficheiros | partilha Windows (SMB/CIFS), montada só de leitura |
| Gestor de pacotes | uv |
| Lint / format | Ruff |
| Documentação | Zensical + mkdocstrings |
