"""Aplicação FastAPI do explorador de ficheiros."""

import json
import logging
from collections.abc import Iterator
from datetime import date
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse

from app import config, fs
from app.schemas import FolderContent

logging.basicConfig(
    level=logging.DEBUG if config.DEBUG else logging.INFO,
    format='%(asctime)s %(levelname)s %(name)s: %(message)s',
)
logger = logging.getLogger(__name__)

app = FastAPI(title='Explorer', version='0.1.0')

PathParam = Annotated[str, Query(description='Caminho relativo à raiz, com `/` ou `\\`; vazio para a raiz.')]


def get_builder() -> fs.EntryBuilder:
    """Construtor de entradas com a configuração atual."""
    return fs.EntryBuilder(root=config.ROOT_DIR, unc_prefix=config.UNC_PREFIX, tz=config.TIMEZONE)


Builder = Annotated[fs.EntryBuilder, Depends(get_builder)]


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, 'Caminho não encontrado.')


def _forbidden() -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, 'Sem permissão para ler este caminho.')


@app.get('/', include_in_schema=False)
def root() -> RedirectResponse:
    """Abre o Swagger enquanto não existe a interface (fase 3)."""
    return RedirectResponse('/docs')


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


def _ndjson(builder: fs.EntryBuilder, path: str, criteria: fs.SearchCriteria, max_results: int) -> Iterator[str]:
    """Linhas NDJSON: uma por resultado (`type=item`) e um resumo no fim (`type=end`)."""
    stats = fs.SearchStats()
    try:
        for entry in fs.search(
            builder, path, criteria, fs.SearchLimits(max_results, config.SEARCH_TIMEOUT_SECONDS), stats
        ):
            yield json.dumps({'type': 'item', **entry.model_dump(mode='json')}, ensure_ascii=False) + '\n'
    finally:
        logger.info(
            'Pesquisa em %r q=%r ext=%s: %d resultados, %d pastas, %.1fs',
            path,
            criteria.query,
            sorted(criteria.extensions),
            stats.count,
            stats.folders,
            stats.elapsed,
        )
    yield json.dumps({'type': 'end', **stats.__dict__}) + '\n'


@app.get('/api/search')
def search(  # noqa: PLR0913, PLR0917
    builder: Builder,
    path: PathParam = '',
    q: Annotated[str, Query(description='Parte do nome, ou padrão com `*` e `?`.')] = '',
    ext: Annotated[
        list[str] | None, Query(description='Extensões (repetir o parâmetro ou separar por vírgulas).')
    ] = None,
    date_from: Annotated[date | None, Query(alias='from', description='Modificado a partir de (AAAA-MM-DD).')] = None,
    date_to: Annotated[date | None, Query(alias='to', description='Modificado até (AAAA-MM-DD), inclusive.')] = None,
    limit: Annotated[int | None, Query(ge=1, description='Máximo de resultados (até MAX_RESULTS).')] = None,
) -> StreamingResponse:
    """Pesquisa direta: percorre a pasta e as subpastas e devolve os ficheiros em streaming (NDJSON).

    Cada linha é um objeto JSON: `{"type": "item", ...}` por ficheiro encontrado e, no fim,
    `{"type": "end", "count", "folders", "skipped", "truncated", "timed_out", "elapsed"}`.
    A pesquisa pára se o cliente desligar.

    Args:
        builder: Construtor de entradas.
        path: Pasta onde começar.
        q: Parte do nome ou padrão.
        ext: Extensões aceites.
        date_from: Data de modificação mínima.
        date_to: Data de modificação máxima.
        limit: Máximo de resultados.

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
        folder = fs.resolve_path(builder.root, path)
    except fs.PathNotFoundError:
        raise _not_found() from None
    if not folder.is_dir():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, 'O caminho não é uma pasta.')

    max_results = min(limit or config.MAX_RESULTS, config.MAX_RESULTS)
    return StreamingResponse(_ndjson(builder, path, criteria, max_results), media_type='application/x-ndjson')


@app.get('/api/download')
def download(builder: Builder, path: PathParam) -> FileResponse:
    """Descarrega um ficheiro.

    Args:
        builder: Construtor de entradas.
        path: Caminho relativo do ficheiro.

    Returns:
        O ficheiro, como anexo.
    """
    try:
        target = fs.open_file(builder.root, path)
    except fs.PathNotFoundError:
        raise _not_found() from None
    except fs.NotAFilePathError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, 'O caminho não é um ficheiro.') from None
    try:
        with target.open('rb'):
            pass
    except PermissionError:
        raise _forbidden() from None
    logger.info('Download: %s', fs.to_relative(builder.root, target))
    return FileResponse(target, filename=target.name, content_disposition_type='attachment')
