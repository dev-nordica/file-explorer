"""Aplicação FastAPI do explorador de ficheiros."""

import json
import logging
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles

from app import access, ad, auth, blocked, config, content, fs, index, preview
from app.schemas import Entry, FileTypeOption, FolderContent, IndexStatus, LoginRequest, PreviewTypes, UserInfo

STATIC_DIR = Path(__file__).resolve().parent.parent / 'static'

logging.basicConfig(
    level=logging.DEBUG if config.DEBUG else logging.INFO,
    format='%(asctime)s %(levelname)s %(name)s: %(message)s',
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Arranca os indexadores em segundo plano (nomes e conteúdo, se `INDEX_ENABLED`) e pára-os no fim."""
    indexer = content_indexer = None
    if config.INDEX_ENABLED:
        indexer = index.Indexer(
            config.ROOT_DIR,
            config.INDEX_PATH,
            timedelta(minutes=config.REINDEX_MINUTES),
            lambda: blocked.load(config.BLOCKED_FOLDERS_FILE),
        )
        indexer.start()
        content_indexer = content.ContentIndexer(content_settings())
        content_indexer.start()
    app.state.indexer = indexer
    app.state.content_indexer = content_indexer
    yield
    if (thumbnailer := getattr(app.state, 'thumbnailer', None)) is not None:
        thumbnailer.close()
    if content_indexer is not None:
        content_indexer.stop()
    if indexer is not None:
        indexer.stop()


def content_settings() -> content.ContentSettings:
    """Configuração do índice de conteúdo (lida a cada uso, para os testes a poderem mudar)."""
    return content.ContentSettings(
        root=config.ROOT_DIR,
        index_path=config.INDEX_PATH,
        content_path=config.CONTENT_INDEX_PATH,
        types=config.CONTENT_TYPES,
        max_bytes=config.CONTENT_MAX_MB * 1024 * 1024,
        max_chars=config.CONTENT_MAX_CHARS,
        timeout=config.CONTENT_TIMEOUT_SECONDS,
    )


def preview_settings() -> preview.PreviewSettings:
    """Configuração das miniaturas."""
    return preview.PreviewSettings(
        cache_dir=config.PREVIEW_CACHE_DIR,
        max_bytes=config.PREVIEW_MAX_MB * 1024 * 1024,
        timeout=config.PREVIEW_TIMEOUT_SECONDS,
        max_cached=config.PREVIEW_MAX_CACHED,
    )


_thumbnailer_lock = threading.Lock()


def get_thumbnailer(request: Request) -> preview.Thumbnailer:
    """O gerador de miniaturas da aplicação, criado no primeiro pedido (o processo filho só arranca se for preciso)."""
    state = request.app.state
    with _thumbnailer_lock:
        if getattr(state, 'thumbnailer', None) is None:
            state.thumbnailer = preview.Thumbnailer(preview_settings())
        return state.thumbnailer


app = FastAPI(title='NORDICA-LIB', version='0.1.0', lifespan=lifespan)

PathParam = Annotated[str, Query(description='Caminho relativo à raiz, com `/` ou `\\`; vazio para a raiz.')]


def get_builder() -> fs.EntryBuilder:
    """Construtor de entradas com a configuração atual e as pastas proibidas.

    Se o ficheiro de pastas proibidas for inválido, responde 503 em vez de mostrar tudo.
    """
    try:
        blocklist = blocked.load(config.BLOCKED_FOLDERS_FILE)
    except blocked.BlocklistError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            'A lista de pastas proibidas tem um erro. Avise o administrador da aplicação.',
        ) from None
    return fs.EntryBuilder(root=config.ROOT_DIR, unc_prefix=config.UNC_PREFIX, tz=config.TIMEZONE, blocked=blocklist)


Builder = Annotated[fs.EntryBuilder, Depends(get_builder)]


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, 'Caminho não encontrado.')


def _forbidden() -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, 'Sem permissão para ler este caminho.')


@app.middleware('http')
async def revalidate_static(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """Obriga o browser a confirmar (ETag) o JS e o CSS a cada carregamento: uma atualização chega logo a todos."""
    response = await call_next(request)
    if request.url.path.startswith('/static/'):
        response.headers['Cache-Control'] = 'no-cache'
    return response


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------

# Tudo o resto exige sessão. Uma rota nova fica protegida por defeito.
PUBLIC_PATHS = frozenset({'/login', '/api/auth/login', '/api/health'})

login_limiter = auth.LoginLimiter(config.LOGIN_MAX_FAILURES, config.LOGIN_WINDOW_MINUTES * 60.0)


def get_authenticator() -> auth.Authenticator:
    """Validador de credenciais escolhido em `AUTH_BACKEND`."""
    if config.AUTH_BACKEND == 'mock':
        return auth.MockAuthenticator(auth.parse_mock_users(config.AUTH_MOCK_USERS))
    if config.AUTH_BACKEND == 'kerberos':
        return ad.KerberosAuthenticator(
            ad.KerberosSettings(
                realm=config.KERBEROS_REALM,
                domain_controllers=ad.parse_domain_controllers(config.KERBEROS_DCS),
                service_principal=config.KERBEROS_SERVICE_PRINCIPAL,
                service_user=config.KERBEROS_SERVICE_USER,
                service_password=config.KERBEROS_SERVICE_PASSWORD,
                service_salt=config.KERBEROS_SERVICE_SALT,
                verify_kdc=config.KERBEROS_VERIFY_KDC,
                timeout=config.KERBEROS_TIMEOUT,
                file_server=_file_server_name(),
            )
        )
    msg = f'AUTH_BACKEND desconhecido: {config.AUTH_BACKEND!r}'
    raise RuntimeError(msg)


def _file_server_name() -> str:
    """Nome do servidor de ficheiros para o bilhete `cifs`, se a verificação de permissões estiver ligada."""
    server = access.parse_file_server(config.FILE_SERVER) if config.FILE_ACCESS_CHECK else None
    return server.name if server else ''


_access_lock = threading.Lock()


def get_access_checker(application: FastAPI) -> access.AccessChecker | None:
    """O verificador de permissões da aplicação (criado no primeiro uso); `None` se a configuração estiver errada."""
    with _access_lock:
        if getattr(application.state, 'access_checker', None) is None:
            server = access.parse_file_server(config.FILE_SERVER)
            controllers = ad.parse_domain_controllers(config.KERBEROS_DCS)
            if server is None or not controllers or not config.UNC_PREFIX:
                logger.error('Verificação de permissões sem configuração (FILE_SERVER, KERBEROS_DCS ou UNC_PREFIX)')
                return None
            application.state.access_checker = access.AccessChecker(
                server, config.KERBEROS_REALM, controllers[0].ip, config.KERBEROS_TIMEOUT
            )
        return application.state.access_checker


def _file_ticket(request: Request) -> bytes | None:
    """Bilhete do utilizador para o servidor de ficheiros, do cookie cifrado; `None` se faltar ou não servir."""
    return access.open_ticket(access.join_cookie(request.cookies), request.state.user.username, config.SECRET_KEY)


def _login_again(message: str = 'Para abrir ficheiros, entre de novo na aplicação.') -> HTTPException:
    """401 que termina também a sessão: sem isto, o login via a sessão válida e voltava logo para trás."""
    cookie = f'{auth.COOKIE_NAME}=""; Max-Age=0; Path=/; HttpOnly; SameSite=lax' + (
        '; Secure' if config.COOKIE_SECURE else ''
    )
    return HTTPException(status.HTTP_401_UNAUTHORIZED, message, headers={'Set-Cookie': cookie})


def require_file_access(request: Request, builder: fs.EntryBuilder, target: Path) -> None:
    """Confirma no servidor de ficheiros, com o bilhete do utilizador, que ele pode ler `target` (ver `access.py`).

    Raises:
        HTTPException: 401 sem bilhete válido (entrar de novo), 403 sem permissão, 404 se já não existir, 503 se
            não for possível confirmar.
    """
    if not config.FILE_ACCESS_CHECK:
        return
    user = request.state.user
    ticket = _file_ticket(request)
    if ticket is None:
        raise _login_again()
    checker = get_access_checker(request.app)
    if checker is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, 'A verificação de permissões não está configurada.')
    rel = fs.to_relative(builder.root, target)
    try:
        result = checker.check(ticket, user.username, fs.to_unc(builder.unc_prefix, rel))
    except access.TicketRejectedError:
        raise _login_again() from None
    except access.AccessUnavailableError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            'Não foi possível confirmar a permissão agora. Tente de novo dentro de alguns minutos.',
        ) from None
    if result is access.Access.DENIED:
        logger.info('Sem permissão no servidor de ficheiros: %s em %s', user.username, rel)
        raise HTTPException(status.HTTP_403_FORBIDDEN, 'Não tem permissão para abrir este ficheiro.')
    if result is access.Access.MISSING:
        raise _not_found()


def readable_by_user(request: Request) -> Callable[[list[Entry]], list[Entry]]:
    """Filtro dos resultados encontrados pelo **texto**: só ficam os que o utilizador pode ler.

    Um resultado pelo texto revela conteúdo (o excerto, e o próprio facto de o ficheiro ter as palavras), por
    isso, sem permissão confirmada, não aparece. Sem bilhete ou sem resposta do servidor, não aparece nenhum.
    """
    if not config.FILE_ACCESS_CHECK:
        return lambda entries: entries
    username = request.state.user.username
    ticket = _file_ticket(request)
    checker = get_access_checker(request.app)

    def keep(entries: list[Entry]) -> list[Entry]:
        if not entries:
            return entries
        if ticket is None or checker is None:
            logger.info('Resultados pelo texto omitidos para %s: sem bilhete ou sem verificação', username)
            return []
        try:
            allowed = checker.check_many(ticket, username, [e.unc for e in entries])
        except (access.TicketRejectedError, access.AccessUnavailableError) as error:
            logger.warning('Resultados pelo texto omitidos para %s: %s', username, error)
            return []
        return [e for e in entries if allowed.get(e.unc) is access.Access.ALLOWED]

    return keep


def session_user(request: Request) -> auth.User | None:
    """Utilizador da sessão (cookie), ou `None` se não houver sessão válida."""
    return auth.read_session(request.cookies.get(auth.COOKIE_NAME), config.SECRET_KEY)


@app.middleware('http')
async def require_login(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """Sem sessão: 401 nas rotas `/api/` e redirecionamento para `/login` nas páginas (incluindo `/docs`)."""
    path = request.url.path
    if path in PUBLIC_PATHS or path.startswith('/static/'):
        return await call_next(request)
    user = session_user(request)
    if user is None:
        if path.startswith('/api/'):
            return JSONResponse(
                {'detail': 'Sessão expirada ou inexistente. Entre de novo.'}, status_code=status.HTTP_401_UNAUTHORIZED
            )
        return RedirectResponse('/login', status_code=status.HTTP_303_SEE_OTHER)
    request.state.user = user
    return await call_next(request)


def _client_address(request: Request) -> str:
    return request.client.host if request.client else ''


def _user_info(user: auth.User) -> UserInfo:
    return UserInfo(username=user.username, full_name=user.full_name, company=user.company)


def _page(name: str, company: str | None = None) -> HTMLResponse:
    """Serve uma página de `static/`, marcada com a empresa (`data-company`), que escolhe a identidade visual.

    Sem empresa (página de login), `theme.js` usa a do último utilizador neste browser.
    """
    html = (STATIC_DIR / name).read_text(encoding='utf-8')
    if company:
        html = html.replace('<html lang="pt-PT">', f'<html lang="pt-PT" data-company="{company}">', 1)
    return HTMLResponse(html, headers={'Cache-Control': 'no-cache'})


@app.get('/login', include_in_schema=False)
def login_page(request: Request) -> Response:
    """Página de login; com sessão válida, vai para a interface."""
    if session_user(request) is not None:
        return RedirectResponse('/', status_code=status.HTTP_303_SEE_OTHER)
    return _page('login.html')


@app.post('/api/auth/login')
def login(credentials: LoginRequest, request: Request, response: Response) -> UserInfo:
    """Valida as credenciais e abre a sessão (cookie `HttpOnly` assinado).

    Depois de `LOGIN_MAX_FAILURES` falhas em `LOGIN_WINDOW_MINUTES` para a mesma conta (de qualquer endereço),
    responde 429 até passar a janela. Palavra-passe expirada: 403. Sem forma de validar (AD em baixo ou
    configuração em falta): 503. Nenhum destes dois conta como falha.

    Args:
        credentials: Utilizador e palavra-passe.
        request: Pedido HTTP (endereço do cliente).
        response: Resposta, onde fica o cookie.

    Returns:
        O utilizador autenticado.
    """
    if not config.SECRET_KEY:
        logger.error('SECRET_KEY não está definida: login impossível')
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, 'O login não está configurado. Avise o administrador da aplicação.'
        )
    address = _client_address(request)
    wait = login_limiter.retry_after(address, credentials.username)
    if wait:
        logger.warning('Login bloqueado por tentativas: %r de %s', credentials.username, address)
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f'Demasiadas tentativas falhadas. Tente de novo dentro de {-(-wait // 60)} min.',
            headers={'Retry-After': str(wait)},
        )
    try:
        user = get_authenticator().authenticate(credentials.username, credentials.password)
    except auth.PasswordExpiredError:
        logger.info('Login com palavra-passe expirada: %r de %s', credentials.username, address)
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            'A sua palavra-passe expirou. Mude-a no Windows (Ctrl+Alt+Del, "Alterar uma palavra-passe") '
            'e tente de novo.',
        ) from None
    except auth.AuthUnavailableError as error:
        logger.error('Login impossível (%s): %r de %s', error, credentials.username, address)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            'Não foi possível validar o utilizador agora. Tente de novo dentro de alguns minutos.',
        ) from None
    if user is None:
        login_limiter.failure(address, credentials.username)
        logger.warning('Login falhado: %r de %s', credentials.username, address)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, 'Utilizador ou palavra-passe incorretos.')
    login_limiter.success(address, credentials.username)
    max_age = config.SESSION_HOURS * 3600
    response.set_cookie(
        auth.COOKIE_NAME,
        auth.create_session(user, config.SECRET_KEY, max_age),
        max_age=max_age,
        httponly=True,
        secure=config.COOKIE_SECURE,
        samesite='lax',
    )
    _set_file_ticket(response, user, max_age)
    logger.info('Login: %s de %s', user.username, address)
    return _user_info(user)


def _set_file_ticket(response: Response, user: auth.User, max_age: int) -> None:
    """Guarda o bilhete do servidor de ficheiros, cifrado, nos cookies próprios (e apaga restos de outro login)."""
    names = access.cookie_names()
    chunks = {}
    if config.FILE_ACCESS_CHECK:
        if user.file_ticket is None:
            logger.warning(
                'Login de %s sem bilhete do servidor de ficheiros: não vai conseguir abrir ficheiros', user.username
            )
        else:
            sealed = access.seal_ticket(user.file_ticket, user.username, config.SECRET_KEY, max_age)
            chunks = access.split_cookie(sealed)
            logger.debug('Bilhete do servidor de ficheiros: %d carateres em %d cookie(s)', len(sealed), len(chunks))
    for name in names:
        if name in chunks:
            response.set_cookie(
                name, chunks[name], max_age=max_age, httponly=True, secure=config.COOKIE_SECURE, samesite='lax'
            )
        else:
            response.delete_cookie(name, httponly=True, secure=config.COOKIE_SECURE, samesite='lax')


@app.post('/api/auth/logout', status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request) -> Response:
    """Termina a sessão (apaga o cookie)."""
    logger.info('Logout: %s', request.state.user.username)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    for name in (auth.COOKIE_NAME, *access.cookie_names()):
        response.delete_cookie(name, httponly=True, secure=config.COOKIE_SECURE, samesite='lax')
    if (checker := getattr(request.app.state, 'access_checker', None)) is not None:
        checker.forget(request.state.user.username)
    return response


@app.get('/api/auth/me')
def me(request: Request) -> UserInfo:
    """Utilizador da sessão atual."""
    user: auth.User = request.state.user
    return _user_info(user)


app.mount('/static', StaticFiles(directory=STATIC_DIR), name='static')


@app.get('/', include_in_schema=False)
def root(request: Request) -> HTMLResponse:
    """Interface web (página única em `static/index.html`), com a identidade da empresa do utilizador."""
    return _page('index.html', request.state.user.company)


@app.get('/api/health')
def health() -> dict[str, str]:
    """Indica que a aplicação está a responder.

    Returns:
        Estado da aplicação.
    """
    return {'status': 'ok'}


def _list(builder: fs.EntryBuilder, path: str, *, dirs_only: bool) -> FolderContent:
    try:
        return fs.list_folder(builder, path, dirs_only=dirs_only)
    except fs.PathNotFoundError:
        raise _not_found() from None
    except fs.NotADirectoryPathError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, 'O caminho não é uma pasta.') from None
    except PermissionError:
        raise _forbidden() from None


@app.get('/api/tree')
def tree(builder: Builder, path: PathParam = '') -> FolderContent:
    """Subpastas de uma pasta, para a árvore lateral.

    Args:
        builder: Construtor de entradas.
        path: Pasta a abrir.

    Returns:
        Só as subpastas, por nome.
    """
    return _list(builder, path, dirs_only=True)


@app.get('/api/list')
def list_folder(builder: Builder, path: PathParam = '') -> FolderContent:
    """Conteúdo de uma pasta: subpastas e ficheiros.

    Args:
        builder: Construtor de entradas.
        path: Pasta a abrir.

    Returns:
        Pastas primeiro e depois ficheiros, por nome.
    """
    return _list(builder, path, dirs_only=False)


def _item(entry: Entry) -> str:
    return json.dumps({'type': 'item', **entry.model_dump(mode='json')}, ensure_ascii=False) + '\n'


def _end(**summary: object) -> str:
    return json.dumps({'type': 'end', **summary}, ensure_ascii=False) + '\n'


def _live_ndjson(
    builder: fs.EntryBuilder, path: str, criteria: fs.SearchCriteria, max_results: int, reason: str | None
) -> Iterator[str]:
    """Pesquisa direta em NDJSON: uma linha por resultado (`type=item`) e um resumo no fim (`type=end`)."""
    stats = fs.SearchStats()
    try:
        for entry in fs.search(
            builder, path, criteria, fs.SearchLimits(max_results, config.SEARCH_TIMEOUT_SECONDS), stats
        ):
            yield _item(entry)
    finally:
        logger.info(
            'Pesquisa direta em %r q=%r ext=%s: %d resultados, %d pastas, %.1fs',
            path,
            criteria.query,
            sorted(criteria.extensions),
            stats.count,
            stats.folders,
            stats.elapsed,
        )
    yield _end(source='live', reason=reason, index_built_at=None, **asdict(stats))


def _index_ndjson(  # noqa: PLR0913, PLR0917
    builder: fs.EntryBuilder,
    rel: str,
    criteria: fs.SearchCriteria,
    max_results: int,
    info: index.IndexInfo,
    readable: Callable[[list[Entry]], list[Entry]] = lambda entries: entries,
) -> Iterator[str]:
    """Pesquisa no índice em NDJSON, no mesmo formato da pesquisa direta.

    Primeiro os encontrados pelo nome; depois, se houver texto na pesquisa, os ficheiros que o têm no
    conteúdo (até `CONTENT_MAX_RESULTS`), com o excerto em `snippet`; destes, só os que `readable` deixa (os que o
    utilizador pode ler).
    """
    started = time.monotonic()
    entries, truncated = index.search_index(builder, config.INDEX_PATH, rel, criteria, max_results)
    by_content = 0
    if criteria.query.strip() and not truncated:
        room = min(max_results - len(entries), config.CONTENT_MAX_RESULTS)
        extra, truncated = content.search_content(
            builder, content_settings(), rel, criteria, room, exclude=frozenset(e.path for e in entries)
        )
        extra = readable(extra)
        entries += extra
        by_content = len(extra)
    elapsed = round(time.monotonic() - started, 3)
    logger.info(
        'Pesquisa no índice em %r q=%r ext=%s: %d resultados (%d pelo conteúdo), %.3fs',
        rel,
        criteria.query,
        sorted(criteria.extensions),
        len(entries),
        by_content,
        elapsed,
    )
    for entry in entries:
        yield _item(entry)
    yield _end(
        source='index',
        reason=None,
        index_built_at=info.built_at.isoformat(),
        count=len(entries),
        folders=0,
        skipped=0,
        truncated=truncated,
        timed_out=False,
        elapsed=elapsed,
    )


@app.get('/api/search')
def search(  # noqa: PLR0913, PLR0917
    builder: Builder,
    request: Request,
    path: PathParam = '',
    q: Annotated[str, Query(description='Parte do nome, ou padrão com `*` e `?`.')] = '',
    ext: Annotated[
        list[str] | None, Query(description='Extensões (repetir o parâmetro ou separar por vírgulas).')
    ] = None,
    date_from: Annotated[date | None, Query(alias='from', description='Modificado a partir de (AAAA-MM-DD).')] = None,
    date_to: Annotated[date | None, Query(alias='to', description='Modificado até (AAAA-MM-DD), inclusive.')] = None,
    limit: Annotated[int | None, Query(ge=1, description='Máximo de resultados (até MAX_RESULTS).')] = None,
    live: Annotated[bool, Query(description='Pesquisa direta nas pastas, em vez do índice.')] = False,
) -> StreamingResponse:
    """Pesquisa pastas e ficheiros e devolve-os em NDJSON.

    Por defeito usa o índice (rápido, mas com o estado da última indexação). Com `live=true`, ou
    enquanto não existir índice, percorre as pastas no momento e envia os resultados à medida que os
    encontra; essa pesquisa pára se o cliente desligar.

    Cada linha é um objeto JSON: `{"type": "item", ...}` por resultado e, no fim, `{"type": "end",
    "source", "reason", "index_built_at", "count", "folders", "skipped", "truncated", "timed_out",
    "elapsed"}`. As pastas só entram quando não há filtro de extensões.

    Args:
        builder: Construtor de entradas.
        request: Pedido HTTP (o utilizador, para filtrar os resultados pelo texto pelas permissões dele).
        path: Pasta onde começar.
        q: Parte do nome ou padrão.
        ext: Extensões aceites.
        date_from: Data de modificação mínima.
        date_to: Data de modificação máxima.
        limit: Máximo de resultados.
        live: Pesquisa direta em vez do índice.

    Returns:
        Resposta `application/x-ndjson`.
    """
    criteria = fs.SearchCriteria(
        query=q,
        extensions=fs.parse_extensions(ext),
        date_from=date_from,
        date_to=date_to,
        tz=config.TIMEZONE,
    )
    if criteria.is_empty:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, 'Indique pelo menos um critério de pesquisa.')
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, 'A data inicial é posterior à data final.')

    # Validar a pasta antes de começar o streaming, para devolver um erro HTTP normal.
    try:
        folder = fs.resolve_path(builder.root, path, builder.blocked)
    except fs.PathNotFoundError:
        raise _not_found() from None
    if not folder.is_dir():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, 'O caminho não é uma pasta.')

    max_results = min(limit or config.MAX_RESULTS, config.MAX_RESULTS)
    media_type = 'application/x-ndjson'
    if not live:
        info = index.current_info(config.INDEX_PATH, config.ROOT_DIR)
        if info is not None:
            rel = fs.to_relative(builder.root, folder)
            stream = _index_ndjson(builder, rel, criteria, max_results, info, readable_by_user(request))
            return StreamingResponse(stream, media_type=media_type)
        reason = 'índice ainda não disponível'
    else:
        reason = None
    return StreamingResponse(_live_ndjson(builder, path, criteria, max_results, reason), media_type=media_type)


@app.get('/api/file-types')
def file_types() -> list[FileTypeOption]:
    """Opções do filtro "Tipo", pela ordem do menu (`FILE_TYPES`).

    Returns:
        Nome e extensões de cada opção.
    """
    return [
        FileTypeOption(label=t.label, extensions=list(t.extensions)) for t in fs.parse_file_types(config.FILE_TYPES)
    ]


@app.get('/api/index/status')
def index_status() -> IndexStatus:
    """Estado do índice: última indexação e se está a indexar agora.

    Returns:
        Estado do índice.
    """
    info = index.current_info(config.INDEX_PATH, config.ROOT_DIR)
    indexer: index.Indexer | None = getattr(app.state, 'indexer', None)
    content_indexer: content.ContentIndexer | None = getattr(app.state, 'content_indexer', None)
    stats = content.content_stats(config.CONTENT_INDEX_PATH)
    return IndexStatus(
        available=info is not None,
        built_at=None if info is None else info.built_at.astimezone(config.TIMEZONE),
        age_minutes=None if info is None else round(info.age().total_seconds() / 60, 1),
        duration=None if info is None else info.duration,
        files=None if info is None else info.files,
        folders=None if info is None else info.folders,
        skipped=None if info is None else info.skipped,
        interval_minutes=config.REINDEX_MINUTES,
        enabled=indexer is not None,
        running=indexer is not None and indexer.running,
        next_run=None if indexer is None or indexer.next_run is None else indexer.next_run.astimezone(config.TIMEZONE),
        last_error=None if indexer is None else indexer.last_error,
        content_types=list(content.supported_types(config.CONTENT_TYPES)),
        content_files=stats.get('ok', 0),
        content_without_text=stats.get('empty', 0),
        content_unreadable=sum(stats.get(s, 0) for s in ('denied', 'error', 'too_big')),
        content_pending=0 if content_indexer is None else content_indexer.progress.pending,
        content_running=content_indexer is not None and content_indexer.running,
    )


def _readable_file(builder: fs.EntryBuilder, path: str) -> Path:
    """Valida o caminho de um ficheiro e confirma que se pode ler (404, 400 ou 403 se não)."""
    try:
        target = fs.open_file(builder.root, path, builder.blocked)
    except fs.PathNotFoundError:
        raise _not_found() from None
    except fs.NotAFilePathError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, 'O caminho não é um ficheiro.') from None
    try:
        with target.open('rb'):
            pass
    except PermissionError:
        raise _forbidden() from None
    return target


def _extension(target: Path) -> str:
    return target.suffix.lstrip('.').casefold()


@app.api_route('/api/download', methods=['GET', 'HEAD'])
def download(builder: Builder, path: PathParam, request: Request) -> FileResponse:
    """Descarrega um ficheiro.

    Com `HEAD` só verifica se o ficheiro existe e pode ser lido, sem o enviar: a interface usa-o antes do
    download, para avisar quando um resultado do índice já não existe.

    Args:
        builder: Construtor de entradas.
        path: Caminho relativo do ficheiro.
        request: Pedido HTTP (para distinguir `HEAD` de `GET` no registo).

    Returns:
        O ficheiro, como anexo.
    """
    target = _readable_file(builder, path)
    require_file_access(request, builder, target)
    if request.method == 'GET':
        logger.info('Download por %s: %s', request.state.user.username, fs.to_relative(builder.root, target))
    return FileResponse(target, filename=target.name, content_disposition_type='attachment')


@app.get('/api/preview-types')
def preview_types() -> PreviewTypes:
    """Extensões que abrem no browser e extensões com miniatura (para a interface escolher os botões)."""
    return PreviewTypes(inline=sorted(preview.INLINE_TYPES), thumbnail=sorted(preview.THUMBNAIL_TYPES))


@app.api_route('/api/view', methods=['GET', 'HEAD'])
def view(builder: Builder, path: PathParam, request: Request) -> FileResponse:
    """Abre um ficheiro no browser (PDF, imagens, texto), em vez de o descarregar.

    O tipo MIME vem de `preview.INLINE_TYPES`, nunca do conteúdo (`nosniff`). Imagens e texto vão isolados
    (`Content-Security-Policy: sandbox`); outros tipos respondem 415 e a interface descarrega-os.

    Args:
        builder: Construtor de entradas.
        path: Caminho relativo do ficheiro.
        request: Pedido HTTP (com `HEAD` só verifica, como no download).

    Returns:
        O ficheiro, para mostrar no browser.
    """
    target = _readable_file(builder, path)
    kind = preview.INLINE_TYPES.get(_extension(target))
    if kind is None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, 'Este tipo de ficheiro não abre no browser.')
    media_type, sandbox = kind
    require_file_access(request, builder, target)
    if request.method == 'GET':
        logger.info('Aberto por %s: %s', request.state.user.username, fs.to_relative(builder.root, target))
    headers = {'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-cache'}
    if sandbox:
        headers['Content-Security-Policy'] = "sandbox; default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"
    return FileResponse(
        target, media_type=media_type, filename=target.name, content_disposition_type='inline', headers=headers
    )


@app.get('/api/thumbnail', responses={200: {'content': {'image/jpeg': {}}}})
def thumbnail(
    builder: Builder,
    request: Request,
    path: PathParam,
    thumbnailer: Annotated[preview.Thumbnailer, Depends(get_thumbnailer)],
    page: Annotated[int, Query(ge=1, le=preview.MAX_PAGES, description='Página do PDF, a contar de 1.')] = 1,
) -> Response:
    """Miniatura de uma página de um ficheiro (uma das primeiras páginas de um PDF, ou a imagem), em JPEG.

    Responde 404 se a página não existir, 415 se o tipo não tiver miniatura, 422 se não foi possível gerá-la
    (ficheiro danificado, protegido, grande demais ou demorado) e 503 se o gerador estiver ocupado. A interface
    mostra então o ícone (ou, na página 2, só a primeira).

    Args:
        builder: Construtor de entradas.
        request: Pedido HTTP (o utilizador, para confirmar a permissão).
        path: Caminho relativo do ficheiro.
        thumbnailer: Gerador de miniaturas.
        page: Página, a contar de 1 (até `preview.MAX_PAGES`).

    Returns:
        A miniatura em JPEG.
    """
    target = _readable_file(builder, path)
    ext = _extension(target)
    if ext not in preview.THUMBNAIL_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, 'Este tipo de ficheiro não tem miniatura.')
    require_file_access(request, builder, target)
    try:
        data = thumbnailer.thumbnail(target, ext, page)
    except preview.PageNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, 'Esta página não existe.') from None
    except preview.PreviewBusyError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, 'Miniaturas ocupadas: tente de novo.') from None
    except preview.PreviewError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, 'Sem pré-visualização para este ficheiro.') from None
    return Response(data, media_type='image/jpeg', headers={'Cache-Control': 'private, max-age=3600'})
