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
- **Conta de serviço `adsearch` partilhada**: o login depende da palavra-passe dela. Se a IT a mudar, os logins dão
  503 até atualizar `KERBEROS_SERVICE_PASSWORD` (e a NORDICA-LIB pára de tentar 10 min de cada vez, para não a
  bloquear). Pedir à IT que avise antes de a mudar, ou que crie uma conta só para a NORDICA-LIB.
- **Sem SPN, prova por U2U**: a IT não quis registar o SPN. O U2U dá a mesma garantia; se um dia o SPN existir,
  basta preencher `KERBEROS_SERVICE_PRINCIPAL`.
- **Sem LDAPS nos controladores**: por isso o login usa Kerberos. Se um dia a IT ativar o LDAPS, o Kerberos
  continua válido; não é preciso mudar.
- **Bloqueio de contas**: a NORDICA-LIB para ao fim de 3 falhas em 30 minutos, mas o AD conta as falhas de todo o
  lado. Quem já errou 2 vezes no Windows e erra 3 na NORDICA-LIB fica com a conta do Windows bloqueada 30 minutos.
- **Todas as contas ativas entram**: falta limitar a um grupo do AD (decisão adiada).
- **Limite de tentativas em memória**: perde-se ao reiniciar e não é partilhado entre processos. Atrás de um
  proxy (fase 4), o endereço do cliente é o do proxy: arrancar o uvicorn com `--proxy-headers` e
  `--forwarded-allow-ips` para ver o endereço real; senão, as falhas de todos contam juntas.
- **Sessão não se revoga individualmente**: o cookie é válido até expirar (`SESSION_HOURS`). Para cortar todas
  as sessões, mudar a `SECRET_KEY`.
- **Muitos resultados**: até `MAX_RESULTS` (5000) linhas na tabela; ordenar 5000 linhas demora uma fração
  de segundo. Não há paginação.
- **Permissões nos nomes**: todos veem os **nomes** do que a conta da montagem lê (decisão do utilizador). As
  permissões de cada pessoa aplicam-se ao conteúdo: abrir, pré-visualizar, descarregar e resultados pelo texto.
- **Abrir pede novo login ao fim de ~10 h**: o bilhete do servidor de ficheiros expira com o TGT do AD. Se a sessão
  durar mais, abrir um ficheiro termina a sessão e pede login.
- **Permissões mudadas no Windows**: demoram até 5 minutos a refletir-se (cache das respostas).
- **Container partilhado**: alterar o compose do `nordica-python` interrompe a API.
- **Aviso do pytest**: `StarletteDeprecationWarning` sobre o `httpx` no `TestClient`. Sem impacto por agora.
- **Empresa no AD**: vem do atributo `company`, preenchido à mão e nem sempre (115 contas ativas sem valor em
  2026-12-14). Contas sem valor, ou de outras empresas (PAMARELLI, NORDICA), ficam com a ICA. O domínio do email
  não serve (há contas da Nordigal com email `@ica.pt`).
- **Ocultos e o índice**: um ficheiro marcado como oculto depois da última indexação continua na pesquisa por
  índice até à seguinte (no máximo `REINDEX_MINUTES`); abri-lo ou descarregá-lo já dá "não encontrado". O
  contrário também: um ficheiro que deixe de ser oculto só aparece na pesquisa por índice depois de reindexar.
- **PDF sem texto**: cerca de 58% dos PDF são digitalizações e só se encontram pelo nome. OCR fica para depois
  (lento: horas na primeira passagem, e precisa de mais CPU).
- **PDF sem permissão**: com a conta pessoal da montagem, os PDF de IDQA, IDRH e ISECRETARIADO dão
  `PermissionError` e ficam com estado `denied`. Trocar a montagem para a conta de serviço; os ficheiros só voltam
  a ser lidos quando mudarem, por isso depois da troca apagar `var/content.db` (refaz-se sozinho).
- **Excertos custam tempo**: cada excerto relê o texto do ficheiro (~1 ms). Por isso há no máximo
  `CONTENT_MAX_RESULTS` (200) resultados pelo texto; subir este valor torna a pesquisa mais lenta.
- **Espaço do índice de conteúdo**: 206 MB com a conta pessoal (só 64% dos PDF legíveis). Com a conta de serviço
  deve passar dos 300 MB.
- **Pesquisa no conteúdo com atraso**: o texto de um PDF só fica pesquisável depois do índice de nomes o ver
  (até 30 min) e de o indexador de conteúdo o ler.
- **Extração num processo à parte (`spawn`)**: um script que chame `content.Extractor` tem de ter
  `if __name__ == '__main__':`, senão cada processo filho volta a correr o script.
- **Mudar `ROOT_DIR` refaz os índices**: o de nomes leva segundos, mas o de conteúdo volta a ler todos os PDF da
  nova raiz (~20 min para a `PARTILHA` inteira) e apaga os da raiz anterior. Voltar atrás custa o mesmo.
