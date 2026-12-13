# Pontos de atenção

- **Contexto Docker `remote-docker-python`**: falha com `Permission denied (publickey)` porque aponta
  para o IP sem a chave. Usar `ssh servidor-linux`.
- **DNS do host**: o NDGDKR não resolve `ndgfs01` (nem `ndgfs01.psm.local`). A montagem usa o IP em `FS_IP`.
  Se o IP do servidor Windows mudar, a montagem deixa de funcionar.
- **Montagem com credenciais pessoais**: desde 2026-12-12 a partilha está montada com a conta de um
  programador (temporário). Trocar `FS_USER`/`FS_PASSWORD` pela conta de serviço e recriar o volume.
- **`$` no `.env` do compose**: valores com `$` (ex. `DATA$`) têm de estar entre aspas simples.
- **Falha da montagem pára a API**: se o volume CIFS não montar, o `nordica-python` não arranca.
  O compose anterior está em `docker-compose.yml.bak-20261212` na pasta do compose.
- **Pastas pessoais em `UTILIZADORES/`**: a partilha `DATA$` inclui as pastas pessoais. Com a conta pessoal,
  167 pastas não eram legíveis, mas outras eram. A conta de serviço tem de ser definida com o IT
  para não expor pastas pessoais a todos (ou a raiz passar a ser uma subpasta, ex. `PARTILHA`).
- **Pesquisa direta lenta na partilha toda**: ~20 s. A fase 2 (índice) resolve; até lá, pesquisar numa
  subpasta.
- **Logs em `DEBUG=True`**: cada pasta sem permissão gera uma linha `DEBUG`. Em produção, `DEBUG=False`.
- **Agente SSH do VS Code**: não respondia e deixava o `git push` parado. Resolvido com a chave do
  servidor montada e `IdentityAgent none` (ver [Infraestrutura](infrastructure.md#acesso-ao-github)).
- **Índice com até 30 minutos de atraso**: ficheiros novos não aparecem e apagados ainda aparecem na
  pesquisa por índice. A navegação, o download e `live=true` usam sempre o estado real.
- **Tamanho do índice**: 147 MB para ~330 mil entradas, sobretudo o FTS trigram. Durante a indexação há
  dois ficheiros (o atual e o `.tmp`): prever o dobro em disco.
- **`uvicorn --reload`**: cada recarga arranca um indexador novo; como o índice continua válido, não
  reconstrói. Uma recarga a meio de uma indexação interrompe-a (fica o índice anterior).
- **Pastas proibidas iguais para todos**: até haver login, a lista é global. Quem tiver acesso à partilha
  pelo Windows continua a ver essas pastas lá; o bloqueio é só nesta aplicação.
- **Login de teste**: por agora há só os utilizadores de teste (`AUTH_BACKEND=mock`, um por empresa),
  partilhados por quem testa. Não publicar na rede assim: falta ligar ao login da API.
- **Limite de tentativas em memória**: perde-se ao reiniciar e não é partilhado entre processos. Atrás de um
  proxy (fase 4), o endereço do cliente é o do proxy: arrancar o uvicorn com `--proxy-headers` e
  `--forwarded-allow-ips` para ver o endereço real; senão, as falhas de todos contam juntas.
- **Sessão não se revoga individualmente**: o cookie é válido até expirar (`SESSION_HOURS`). Para cortar todas
  as sessões, mudar a `SECRET_KEY`.
- **Copiar caminho sem HTTPS**: fora de `localhost`, o browser só deixa copiar pelo método antigo
  (`execCommand`), que alguns browsers podem vir a bloquear. Em produção há HTTPS (fase 4).
- **Muitos resultados**: até `MAX_RESULTS` (5000) linhas na tabela; ordenar 5000 linhas demora uma fração
  de segundo. Não há paginação.
- **Permissões únicas**: todos os utilizadores veem o que a conta de serviço lê. As permissões NTFS
  de cada pessoa não são aplicadas.
- **Container partilhado**: alterar o compose do `nordica-python` interrompe a API.
- **Aviso do pytest**: `StarletteDeprecationWarning` sobre o `httpx` no `TestClient`. Sem impacto por agora.
- **Empresa no login da API**: o utilizador da API (`UserResponse`) não tem empresa. Na fase 3c é preciso
  decidir de onde vem: um campo novo na API, o domínio do email (`@ica.pt`, `@nordigal.pt`) ou uma lista no
  Explorer. Até lá, todos os utilizadores reais ficariam com a ICA.
- **Ocultos e o índice**: um ficheiro marcado como oculto depois da última indexação continua na pesquisa por
  índice até à seguinte (no máximo `REINDEX_MINUTES`); abri-lo ou descarregá-lo já dá "não encontrado". O
  contrário também: um ficheiro que deixe de ser oculto só aparece na pesquisa por índice depois de reindexar.
