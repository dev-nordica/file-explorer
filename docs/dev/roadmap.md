# Roadmap

Memória entre sessões: o objetivo, as decisões, o estado de cada fase e o registo de progresso.
Ler antes de mudar código.

## Objetivo

Uma ferramenta interna (rede da empresa + VPN) para pesquisar ficheiros na partilha Windows
`\\ndgfs01\DATA$` por nome ou parte do nome, extensão e data, percorrendo toda a árvore. A interface é
parecida com o Windows Explorer e permite ver e descarregar (só leitura). Tem de ser leve.

## Decisões

| Data | Decisão | Motivo |
|---|---|---|
| 2026-12-12 | Python + FastAPI em vez de Rust | o trabalho depende do disco e da rede (SMB), não do CPU; o `os.scandir` está implementado em C; o ganho real vem do índice |
| 2026-12-12 | Índice SQLite FTS5 desde o início | percorrer pastas por SMB é lento |
| 2026-12-12 | Frontend HTML/CSS/JS sem framework | simples, sem build, leve |
| 2026-12-12 | Desenvolvimento no `nordica-python`, código só no volume | o mesmo modelo do projeto `api` |
| 2026-12-12 | Partilha montada por volume Docker CIFS, só leitura, com `FS_*` no `.env` do compose | sem `sudo` nem `cifs-utils` no host; a partilha definitiva ainda não está decidida |
| 2026-12-12 | Conta de serviço de domínio dedicada, só leitura | todos os utilizadores veem o que essa conta lê |
| 2026-12-13 | Interface sem framework nem build (HTML/CSS/JS), estado no endereço (`#path=...`) | leve, sem dependências de Node; Anterior/Seguinte e links partilháveis |
| 2026-12-13 | Pastas proibidas num JSON (`global`), nomes em qualquer nível ou caminhos; inválido = 503 | pedido do utilizador; preparado para listas por perfil com o login; falhar fechado para não mostrar o que se quer esconder |
| 2026-12-13 | Pesquisa enquanto se escreve (3 letras, 300 ms, 200 resultados); Enter para tudo | pedido do utilizador; o índice responde em ms, o custo é desenhar muitas linhas |
| 2026-12-13 | Raiz passa a `\\ndgfs01\DATA$\PARTILHA` (`ROOT_DIR=/data/PARTILHA`) | pedido do utilizador |
| 2026-12-14 | Login no Active Directory em vez do login da API | pedido do utilizador; contas e empresa já estão no AD |
| 2026-12-14 | Kerberos (`minikerberos`/`msldap`, Python puro) em vez de LDAP simples | os DCs não têm LDAPS e o utilizador preferiu não mexer neles; a palavra-passe nunca passa na rede; sem alterar o compose |
| 2026-12-14 | Empresa do atributo `company` do AD (Nordigal ou, no resto, ICA); entra qualquer conta ativa | escolha do utilizador; grupo de acesso fica para depois |
| 2026-12-14 | Limite de login: 3 falhas por conta em 30 min | o AD bloqueia ao fim de 5 em 30 min |
| 2026-12-13 | Página de login neutra com as duas marcas; um utilizador de teste por empresa (`AUTH_MOCK_USERS`) | pedido do utilizador: a empresa só se sabe depois de entrar; testar e demonstrar as duas ao mesmo tempo |
| 2026-12-13 | Ficheiros e pastas ocultos do Windows nunca aparecem nem se descarregam (404, como as pastas proibidas) | pedido do utilizador; igual ao Explorador do Windows; o atributo lê-se pela montagem sem custo |
| 2026-12-13 | Identidade visual conforme a empresa do utilizador (ICA ou Nordigal), guardada na sessão | o sistema serve as duas empresas; a API ainda não diz a empresa (fica para a 3c) |
| 2026-12-13 | Identidade ICA com Roboto (não Sora) e modo escuro; logótipos e fontes copiados da pasta de Marketing | pedido do utilizador; o brandbook admite a Roboto para usos administrativos |
| 2026-12-13 | Login primeiro com utilizador de teste, depois o da API; sessão própria em cookie assinado (não os JWT da API) | pedido do utilizador; o browser nunca vê tokens da API e trocar a validação não mexe no resto |
| 2026-12-13 | Login fica para depois da interface | decisão do utilizador; forma de autenticação por decidir |
| 2026-12-13 | Índice também com pastas; pastas nos resultados só sem filtro de extensões | encontrar pastas pelo nome (ex. "Viana do Castelo") |
| 2026-12-13 | Reindexação a cada 30 min, sempre completa, num ficheiro novo trocado com `os.replace` | o Linux não recebe avisos de alterações numa partilha SMB; a indexação completa demora ~34 s |
| 2026-12-13 | Git no container com a chave GitHub do servidor montada e `IdentityAgent none` | o agente do VS Code não respondia; a chave do servidor já tinha acesso (`nordica-dev`) |
| 2026-12-16 | Permissões híbridas: a conta da montagem indexa e pesquisa tudo; o conteúdo só abre a quem o Windows deixa, com o bilhete `cifs` do próprio utilizador | pedido do utilizador; os nomes podem aparecer a todos; sem SPN novo; o bilhete vai cifrado num cookie para sobreviver a reinícios |
| 2026-12-16 | Produção em `~/infra/config-docker-prod/python/nordica-lib` (fora do git; pastas por tecnologia), rede `nordica-prod-net` e Caddy (`config-docker-prod/caddy`) partilhados por todos os projetos de produção, imagem construída do último commit (`deploy.sh`), Caddy com `tls internal` até chegar o certificado da CA interna | pedido do utilizador: pôr a funcionar o mais rápido possível; não mexe no compose do `nordica-python` |
| 2026-12-12 | Documentação funcional (`utilizador/`) e técnica (`dev/`) separadas, com Zensical | o mesmo modelo do projeto `api` |

## Fases

| Fase | Conteúdo | Estado |
|---|---|---|
| 0 | projeto uv, ruff, taskipy, CLAUDE.md, documentação, montagem da partilha | feita, exceto a conta de serviço (montada com conta pessoal) |
| 1 | `fs.py`: `/api/tree`, `/api/list`, `/api/download`, pesquisa direta, testes | feita (2026-12-12) |
| 2 | `index.py`: indexação, pesquisa por índice, `/api/index/status`, testes | feita (2026-12-13) |
| 3 | interface estilo Explorer | feita (2026-12-13) |
| 3b | login com utilizador de teste (`mock`), sessão em cookie, limite de tentativas | feita (2026-12-13) |
| 3c | login no Active Directory por Kerberos (`AUTH_BACKEND=kerberos`) | feita (2026-12-16): prova do KDC por U2U com a conta `adsearch`, sem SPN; testada com conta real |
| 3d | identidade visual por empresa (ICA e Nordigal: cores, fonte, logótipos) e tema claro/escuro | feita (2026-12-13) |
| 3e | pesquisa no texto dos PDF (mesma caixa, excertos) e filtro Tipo configurável (`FILE_TYPES`) | feita (2026-12-14) |
| 3f | pré-visualização (miniaturas) e abrir no browser (PDF, imagens, texto) | feita (2026-12-16) |
| 3g | permissões de cada utilizador ao abrir, pré-visualizar e nos resultados pelo texto (`app/access.py`) | feita (2026-12-16), falta testar com conta real |
| 4 | produção: container próprio + Caddy, rede, DNS, HTTPS | em curso (2026-12-16): no ar em `https://10.250.30.23` com a CA do Caddy; faltam DNS, certificado da CA interna e firewall (ver [Produção](production.md)) |

### Fase 4: requisitos para acesso na rede e na VPN

1. Só o Caddy publica portas: `443` (e `80` para redirecionar), ligado ao IP interno (`10.250.30.23:443:443`).
2. Firewall do NDGDKR: 443 só das sub-redes da empresa e da VPN. O Docker contorna o `ufw`: controlar pelo
   IP de ligação e/ou pela cadeia `DOCKER-USER`.
3. IT: encaminhamento e firewall das sub-redes de utilizadores e da pool da VPN até `10.250.30.23:443`.
4. DNS interno: `nordica-lib.psm.local` para `10.250.30.23`, resolvível pela VPN.
5. HTTPS com certificado da CA interna `PSM-NDGTOOLS-CA`.
6. NDGDKR → ndgfs01 TCP 445 (já aberta) e conta de serviço com credenciais fora da imagem e do git.

## Registo de progresso

- **2026-12-12**: plano aprovado. Criado `/projects/explorer` (uv, Python 3.14.4, FastAPI, ruff, taskipy,
  `/api/health` com teste). Confirmado que o NDGDKR e o container chegam a `10.250.30.11:445`; o host não
  resolve `ndgfs01`. Criada a documentação funcional e técnica. Preparada a montagem CIFS.
- **2026-12-12**: montagem aplicada no `nordica-python` (volume `nordica-fileserver` em `/data`, só leitura;
  portas 8002/8003 publicadas em `127.0.0.1`). A partilha é `DATA$`, não `data`; o `device` tem de usar o IP.
  Conta pessoal por agora.
- **2026-12-12**: medição da partilha com `find` (conta pessoal): 306 759 ficheiros e 23 673 pastas; ~33 s por percurso completo (66 s para os dois `find`). Confirma o índice como pesquisa por defeito; reindexar a cada 60 min é viável.
- **2026-12-12**: fase 1. `app/fs.py` (validação de caminhos, listagem, pesquisa direta em gerador),
  `app/schemas.py` e rotas `/api/tree`, `/api/list`, `/api/search` (NDJSON) e `/api/download`. Novas
  variáveis `TIMEZONE` e `SEARCH_TIMEOUT_SECONDS`. 62 testes (árvore temporária, `..`, symlinks, permissões,
  datas no fuso de Lisboa, limites). Na partilha real: listar 0,01–0,1 s; pesquisa na partilha toda ~20 s
  (23 506 pastas, 167 sem permissão); download de nome com acentos OK. A pesquisa ainda é sempre direta.
- **2026-12-13**: repositório `nordica-dev/file-explorer` criado (commit inicial). O push ficava parado por
  causa do agente SSH do VS Code; montada no `nordica-python` a chave GitHub do servidor com `ssh/config`
  próprio (compose anterior em `docker-compose.yml.bak-20261213`). `GET /` redireciona para `/docs`.
- **2026-12-13**: fase 2. `app/index.py` (construção num ficheiro novo + `os.replace`, bloqueio com `flock`,
  FTS5 trigram, `Indexer` em thread no `lifespan`), `/api/search` usa o índice (`live=true` para a direta;
  sem índice cai na direta), `/api/index/status`. Pastas nos resultados (índice e direta). Novas variáveis
  `INDEX_ENABLED`; `REINDEX_MINUTES` passa a 30. 102 testes, incluindo índice = pesquisa direta. Partilha
  real: indexação 34 s, 147 MB, pesquisas 2–190 ms.
- **2026-12-13**: fase 3 (interface). `static/` com árvore, breadcrumb, lista ordenável, filtros (tipo,
  datas, tempo real), pesquisa em streaming com **Parar**, download (com `HEAD` antes), abrir pasta, copiar
  caminho UNC, atalhos de teclado e estado do índice. `GET /` serve a interface; `HEAD /api/download`;
  `/static` com `no-cache`. 105 testes. Verificada no browser com a partilha real. Login adiado (fase 3b).
- **2026-12-13**: raiz em `PARTILHA` (índice: 109 926 ficheiros, 11 948 pastas, 13 s). Pastas proibidas
  (`app/blocked.py`, `config/blocked.json`, `BLOCKED_FOLDERS_FILE`): escondidas na árvore, lista, pesquisas,
  índice e download; reindexação automática quando a lista muda. Pesquisa enquanto se escreve na
  interface. 134 testes. Verificado no browser com `IDRH` e `*confidencial*` bloqueados.
- **2026-12-13**: fase 3b (login). `app/auth.py` (`Authenticator`/`MockAuthenticator`, cookie HMAC, `LoginLimiter`),
  middleware que protege tudo exceto login, health e estáticos, `/login`, `/api/auth/login|logout|me`, nome e
  **Sair** na barra, regresso ao login com o mesmo endereço. Novas variáveis `SECRET_KEY`, `SESSION_HOURS`,
  `COOKIE_SECURE`, `AUTH_*`. Downloads registados com o utilizador. 165 testes. Verificado no browser.
- **2026-12-13**: identidade visual ICA. Cores do brandbook (preto e laranja `#da7f30`), Roboto em woff2 servida
  pela aplicação, logótipos oficiais de 2025 na barra e no login, favicon com o ícone, tema claro/escuro
  (`light-dark()`, botão na barra, segue o sistema por defeito). Verificado no browser nos dois temas.
- **2026-12-13**: identidade por empresa. `User.company` na sessão (`AUTH_MOCK_COMPANY` no teste), `/` marcado
  com `data-company`, variáveis por empresa em `app.css`, Nordigal com azul `#17385D`, verde `#00AC94`, Barlow e
  os logótipos oficiais. A página de login usa a empresa do último utilizador no browser. 182 testes.
  Verificado no browser com as duas empresas, nos dois temas.
- **2026-12-13**: ficheiros ocultos. `fs.is_hidden` lê `user.cifs.dosattrib`; lista, árvore, pesquisa em tempo real
  e índice saltam ocultos e o conteúdo de pastas ocultas; `resolve_path` dá 404. Índice `SCHEMA_VERSION` 2.
  Na partilha: 1 147 ficheiros a menos no índice (108 779), indexação em 16,2 s. 196 testes.
- **2026-12-13**: login misto e dois utilizadores de teste. A página de login é neutra (`data-company="mixed"`), com
  os logótipos da ICA e da Nordigal. `AUTH_MOCK_USERS` substitui `AUTH_MOCK_USERNAME`/`PASSWORD`/`COMPANY`;
  o `.env` tem `ica` e `nordigal`. 199 testes. Verificado no browser com os dois utilizadores. 
- **2026-12-13**: imagem de fundo no login (fornecida pelo utilizador, já com as duas marcas); os logótipos saíram
  do cartão para não aparecerem duplicados; em ecrãs estreitos o cartão fica por baixo deles. 200 testes.
- **2026-12-13**: botão mostrar/ocultar a palavra-passe no login (o olho do Edge fica escondido para não duplicar;
  ao submeter volta a ocultar).
- **2026-12-13**: filtros aplicados logo que mudam (também sem texto e ao limpar); marcar a pesquisa em
  tempo real faz logo a pesquisa. Sem botão "aplicar".
- **2026-12-14**: login AD por Kerberos (fase 3c). `app/ad.py` com TGT, prova do KDC pelo SPN da conta de serviço
  e LDAP cifrado (nome, `company`). Palavra-passe expirada 403, AD em baixo 503. Limite por conta (3 em 30 min).
  Medido no AD: sem LDAPS em nenhum DC; bloqueio a 5 falhas/30 min. Prova no KDC real com utilizador
  inexistente e passagem ao controlador seguinte. 261 testes. Falta a conta de serviço (IT) para ativar.
- **2026-12-14**: pesquisa no texto dos PDF (fase 3e). `app/content.py`: índice próprio (`var/content.db`, FTS5),
  incremental, com extração `pypdfium2` num processo filho com tempo máximo. A caixa de pesquisa junta nome e
  texto; excertos com as palavras realçadas. Filtro Tipo a partir de `FILE_TYPES` (`/api/file-types`).
  Sem OCR por agora. Primeira passagem na partilha: 19,5 min, 10 318 PDF com texto, 206 MB; pesquisa na partilha inteira
  0,4–0,8 s. 286 testes.
- **2026-12-14**: conta de serviço `adsearch` no `.env` (palavra-passe válida, LDAP cifrado lido), mas sem SPN.
  Login com uma conta real com `KERBEROS_VERIFY_KDC=False` só no servidor de verificação: 200 em ~0,15 s, nome e
  empresa (Nordigal) lidos do AD. Falta o `setspn` para ligar a prova do KDC.
- **2026-12-14**: com um só tipo em `FILE_TYPES`, o menu Tipo fica fixo e as pesquisas usam-no; a pesquisa em tempo
  real ficou escondida. Corrigido: um índice feito para outra `ROOT_DIR` era usado na pesquisa (caminhos errados);
  agora é ignorado até ser refeito (`index.current_info`). 288 testes.
- **2026-12-16**: repositório transferido de `nordica-dev/file-explorer` para `dev-nordica/file-explorer`; remote
  do container atualizado. A chave do servidor continua a ser da conta `nordica-dev`, com escrita no novo dono.
- **2026-12-16**: a IT recusou o SPN. Prova do KDC por **U2U** (`request_u2u_ticket`, `ServiceTicketCache`): bilhete
  dirigido à conta de serviço, cifrado com a chave de sessão do TGT dela. `KERBEROS_SERVICE_PRINCIPAL` passa a
  vazio por omissão (modo SPN opcional). Pausa de 10 min depois de o AD recusar a conta de serviço, para não a
  bloquear. Testado no AD real (conta de serviço e login com conta real, prova ligada). 299 testes.
- **2026-12-16**: a aplicação passa a chamar-se **NORDICA-LIB** (títulos, cabeçalho, login, documentação). O projeto
  continua `explorer` e o repositório `file-explorer`.
- **2026-12-16**: nome em maiúsculas: **NORDICA-LIB**.
- **2026-12-16**: pré-visualização (`app/preview.py`). Cartão "Visualizar" (olho na linha, botão ou Espaço) com a
  miniatura da primeira página do PDF ou da imagem (Pillow, processo filho, cache em `var/thumbs/`). Duplo clique e
  Abrir abrem PDF, imagens e texto no browser (`/api/view`, MIME fixo, `nosniff`, `sandbox` exceto PDF); Word,
  Excel, SVG e HTML descarregam-se. Testado com PDF reais da BIBLIOTECA (ao alto e ao baixo). 323 testes.
- **2026-12-16**: ajustes pedidos. Botões Abrir e Pré-visualização ao lado do nome, no lugar da coluna Pasta. Rodapé
  retirado com as suas funções (contagens, estado do índice, Abrir pasta, Copiar caminho, Ctrl+C). Sem botão
  Descarregar para PDF, imagens e texto (descarrega-se no leitor do browser); Word, Excel e outros continuam a
  descarregar pelo botão da linha.
- **2026-12-16**: pré-visualização ao passar o rato no olho: cartão só com o documento, duas primeiras páginas dos
  PDF com rolagem (`/api/thumbnail?page=`, miniaturas de 760 px). Clicar no olho abre o ficheiro. Sem Copiar
  caminho.
- **2026-12-16**: permissões de cada utilizador (`app/access.py`). No login pede-se o bilhete `cifs/ndgfs01` do
  utilizador e guarda-se cifrado (AES-GCM) num cookie; abrir, pré-visualizar e descarregar confirmam por SMB
  (`aiosmb`) que o Windows o deixa ler (403 se não); os resultados pelo texto só aparecem a quem os pode ler. Testado
  com a `adsearch` contra o servidor real (permitido, recusado ao listar, inexistente). 353 testes.
- **2026-12-16**: produção no ar (`~/infra/config-docker-prod`: `python/nordica-lib/` e `caddy/`, rede `nordica-prod-net`; partilha montada com a `adsearch`). Container só de leitura, não-root, com
  healthcheck; partilha num volume CIFS próprio; índices copiados do desenvolvimento. HTTPS pelo IP e pelo nome com a
  CA do Caddy (`certs/caddy-root.crt`). Faltam DNS, certificado da CA interna e firewall.
