"""Acesso ao sistema de ficheiros: validação de caminhos, listagem de pastas e pesquisa direta.

Todas as funções recebem a pasta raiz (`root`) e caminhos **relativos** a ela. Nenhum caminho vindo do
utilizador é usado sem passar por `resolve_path`, que garante que fica dentro da raiz.

Ficheiros e pastas com o atributo **oculto** do Windows nunca aparecem (como no Explorador do Windows com
as opções por omissão), e o conteúdo de uma pasta oculta também não: ver `is_hidden`.
"""

import fnmatch
import functools
import itertools
import logging
import os
import time
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from datetime import time as dtime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from app.schemas import Entry, FolderContent

if TYPE_CHECKING:
    from app.blocked import Blocklist

logger = logging.getLogger(__name__)

WILDCARDS = frozenset('*?')

# Atributos do Windows chegam pela montagem CIFS no atributo estendido `user.cifs.dosattrib`
# (4 bytes, little-endian). O cliente CIFS guarda-os ao listar a pasta: lê-los não faz pedidos à partilha.
DOS_ATTRIBUTES_XATTR = 'user.cifs.dosattrib'
FILE_ATTRIBUTE_HIDDEN = 0x2
DOS_ATTRIBUTES_SIZE = 4


class PathNotFoundError(Exception):
    """O caminho não existe ou está fora da pasta raiz."""


class NotADirectoryPathError(Exception):
    """Esperava-se uma pasta e o caminho é um ficheiro."""


class NotAFilePathError(Exception):
    """Esperava-se um ficheiro e o caminho é uma pasta."""


# ---------------------------------------------------------------------------
# Caminhos
# ---------------------------------------------------------------------------


def is_hidden(path: str | os.PathLike[str]) -> bool:
    """Indica se o Windows marca o ficheiro ou a pasta como oculto.

    Sem o atributo (fora de uma montagem CIFS, como nos testes ou em desenvolvimento local) é `False`.

    Args:
        path: Caminho absoluto (não segue symlinks).

    Returns:
        `True` se tiver o atributo oculto.
    """
    try:
        raw = os.getxattr(path, DOS_ATTRIBUTES_XATTR, follow_symlinks=False)
    except OSError:
        return False
    if len(raw) < DOS_ATTRIBUTES_SIZE:
        return False
    return bool(int.from_bytes(raw[:DOS_ATTRIBUTES_SIZE], 'little') & FILE_ATTRIBUTE_HIDDEN)


def _in_hidden(root: Path, candidate: Path) -> bool:
    """`True` se `candidate` ou alguma pasta entre ele e a raiz (exclusive) for oculta."""
    current = candidate
    while current != root:
        if is_hidden(current):
            return True
        current = current.parent
    return False


def clean_relative(path: str | None) -> str:
    """Normaliza um caminho relativo vindo do cliente.

    Aceita `\\` ou `/`, remove separadores no início e no fim e segmentos vazios ou `.`.
    Não resolve `..`: isso fica para `resolve_path`, que o rejeita se sair da raiz.

    Args:
        path: Caminho relativo, possivelmente com `\\`.

    Returns:
        Caminho com `/`, sem separador inicial; vazio para a raiz.
    """
    if not path:
        return ''
    parts = [p for p in path.replace('\\', '/').split('/') if p not in {'', '.'}]
    return '/'.join(parts)


def resolve_path(root: Path, path: str | None, blocked: Blocklist | None = None) -> Path:
    """Converte um caminho relativo num caminho absoluto dentro da raiz.

    Args:
        root: Pasta raiz.
        path: Caminho relativo à raiz.
        blocked: Pastas proibidas; um caminho numa delas é tratado como inexistente.

    Returns:
        Caminho absoluto resolvido (symlinks incluídos).

    Raises:
        PathNotFoundError: Se o caminho sair da raiz (por `..` ou symlink), não existir, estiver numa
            pasta proibida ou for oculto (ou estiver dentro de uma pasta oculta).
    """
    root_resolved = root.resolve()
    candidate = (root_resolved / clean_relative(path)).resolve()
    if not candidate.is_relative_to(root_resolved):
        logger.warning('Caminho fora da raiz rejeitado: %r', path)
        raise PathNotFoundError(path)
    if not candidate.exists():
        raise PathNotFoundError(path)
    if blocked and blocked.blocks(to_relative(root_resolved, candidate), is_dir=candidate.is_dir()):
        logger.warning('Caminho numa pasta proibida rejeitado: %r', path)
        raise PathNotFoundError(path)
    if _in_hidden(root_resolved, candidate):
        logger.info('Caminho oculto rejeitado: %r', path)
        raise PathNotFoundError(path)
    return candidate


def to_relative(root: Path, absolute: Path | str) -> str:
    """Caminho relativo à raiz, com `/` (vazio para a própria raiz)."""
    rel = PurePosixPath(os.path.relpath(absolute, root.resolve()))
    return '' if str(rel) == '.' else str(rel)


def to_unc(unc_prefix: str, relative: str) -> str | None:
    """Caminho para o Windows a partir do caminho relativo.

    Args:
        unc_prefix: Prefixo UNC da raiz (ex. `\\\\ndgfs01\\DATA$`); vazio desativa.
        relative: Caminho relativo à raiz, com `/`.

    Returns:
        Caminho UNC, ou `None` se não houver prefixo.
    """
    if not unc_prefix:
        return None
    prefix = unc_prefix.rstrip('\\')
    return prefix + ('\\' + relative.replace('/', '\\') if relative else '')


# ---------------------------------------------------------------------------
# Entradas
# ---------------------------------------------------------------------------


def file_extension(name: str) -> str:
    """Extensão em minúsculas, sem ponto. Ficheiros como `.bashrc` não têm extensão."""
    suffix = PurePosixPath(name).suffix
    return suffix[1:].lower() if suffix else ''


@dataclass(frozen=True)
class EntryBuilder:
    """Cria `Entry` com a raiz, o prefixo UNC e o fuso da configuração.

    Leva também as pastas proibidas (`blocked`), para que todas as funções que recebem o construtor as
    respeitem.
    """

    root: Path
    unc_prefix: str
    tz: ZoneInfo
    blocked: Blocklist | None = None

    @functools.cached_property
    def _root_prefix(self) -> str:
        return str(self.root.resolve()) + os.sep

    def is_blocked(self, entry: os.DirEntry, is_dir: bool) -> bool:
        """Indica se uma entrada (de `os.scandir` dentro da raiz) está numa pasta proibida."""
        if not self.blocked:
            return False
        prefix = self._root_prefix
        rel = entry.path[len(prefix) :] if entry.path.startswith(prefix) else to_relative(self.root, entry.path)
        return self.blocked.blocks(rel, is_dir=is_dir)

    def from_dir_entry(self, entry: os.DirEntry, is_dir: bool, st: os.stat_result | None) -> Entry:
        """Cria uma `Entry` a partir de um `os.DirEntry` já classificado.

        Args:
            entry: Entrada devolvida por `os.scandir`.
            is_dir: Se é uma pasta.
            st: Resultado de `stat`, se disponível.

        Returns:
            A entrada.
        """
        rel = to_relative(self.root, entry.path)
        parent = str(PurePosixPath(rel).parent)
        return Entry(
            name=entry.name,
            path=rel,
            parent='' if parent == '.' else parent,
            is_dir=is_dir,
            ext='' if is_dir else file_extension(entry.name),
            size=None if is_dir or st is None else st.st_size,
            mtime=None if st is None else datetime.fromtimestamp(st.st_mtime, tz=self.tz),
            unc=to_unc(self.unc_prefix, rel),
        )


def _classify(entry: os.DirEntry) -> tuple[bool, bool]:
    """Indica se a entrada é pasta e se é um symlink, sem seguir symlinks.

    Returns:
        `(is_dir, is_symlink)`.
    """
    is_symlink = entry.is_symlink()
    return entry.is_dir(follow_symlinks=False), is_symlink


def _stat(entry: os.DirEntry) -> os.stat_result | None:
    try:
        return entry.stat(follow_symlinks=False)
    except OSError as exc:
        logger.debug('Sem stat para %s: %s', entry.path, exc)
        return None


# ---------------------------------------------------------------------------
# Listagem
# ---------------------------------------------------------------------------


def _sort_key(entry: Entry) -> tuple[bool, str]:
    return (not entry.is_dir, normalize(entry.name))


def list_folder(builder: EntryBuilder, path: str | None, *, dirs_only: bool = False) -> FolderContent:
    """Lista o conteúdo de uma pasta (sem descer às subpastas).

    Symlinks e entradas ocultas são ignorados. Entradas que não se conseguem ler são contadas em `skipped`.

    Args:
        builder: Construtor de entradas (raiz, UNC, fuso).
        path: Caminho relativo da pasta.
        dirs_only: Devolver só as subpastas (para a árvore lateral).

    Returns:
        Pastas primeiro e depois ficheiros, por nome.

    Raises:
        PathNotFoundError: Se a pasta não existir ou estiver fora da raiz.
        NotADirectoryPathError: Se o caminho for um ficheiro.
        PermissionError: Se a pasta não puder ser lida.
    """
    folder = resolve_path(builder.root, path, builder.blocked)
    if not folder.is_dir():
        raise NotADirectoryPathError(path)

    entries: list[Entry] = []
    skipped = 0
    with os.scandir(folder) as it:
        for entry in it:
            try:
                is_dir, is_symlink = _classify(entry)
            except OSError:
                skipped += 1
                continue
            if is_symlink or (dirs_only and not is_dir) or (is_dir and builder.is_blocked(entry, is_dir)):
                continue
            if is_hidden(entry.path):
                continue
            entries.append(builder.from_dir_entry(entry, is_dir, _stat(entry)))

    entries.sort(key=_sort_key)
    rel = to_relative(builder.root, folder)
    return FolderContent(path=rel, unc=to_unc(builder.unc_prefix, rel), entries=entries, skipped=skipped)


def open_file(root: Path, path: str | None, blocked: Blocklist | None = None) -> Path:
    """Valida o caminho de um ficheiro para download.

    Args:
        root: Pasta raiz.
        path: Caminho relativo do ficheiro.
        blocked: Pastas proibidas.

    Returns:
        Caminho absoluto do ficheiro.

    Raises:
        PathNotFoundError: Se não existir, estiver fora da raiz ou numa pasta proibida.
        NotAFilePathError: Se for uma pasta.
    """
    target = resolve_path(root, path, blocked)
    if not target.is_file():
        raise NotAFilePathError(path)
    return target


# ---------------------------------------------------------------------------
# Pesquisa direta
# ---------------------------------------------------------------------------


def normalize(text: str) -> str:
    """Texto sem acentos e em minúsculas, para comparar nomes."""
    decomposed = unicodedata.normalize('NFKD', text)
    return ''.join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def parse_extensions(values: list[str] | None) -> frozenset[str]:
    """Normaliza extensões vindas do cliente: `PDF`, `.pdf`, `*.pdf` e `pdf,xlsx` são aceites."""
    result: set[str] = set()
    for value in values or []:
        for part in value.split(','):
            ext = part.strip().lstrip('*').lstrip('.').lower()
            if ext:
                result.add(ext)
    return frozenset(result)


@dataclass(frozen=True)
class FileType:
    """Opção do filtro "Tipo": nome mostrado e extensões (sem ponto, em minúsculas)."""

    label: str
    extensions: tuple[str, ...]


def parse_file_types(text: str) -> tuple[FileType, ...]:
    """Lê `FILE_TYPES`: `Nome=ext,ext;Nome=ext;...`, pela ordem do menu.

    Entradas sem nome ou sem extensões são ignoradas; extensões repetidas numa entrada contam uma vez.

    Args:
        text: Valor da variável.

    Returns:
        As opções do menu.
    """
    types = []
    for raw in text.split(';'):
        label, _, exts = raw.partition('=')
        extensions = tuple(dict.fromkeys(e.strip().lstrip('.').casefold() for e in exts.split(',') if e.strip(' .')))
        if label.strip() and extensions:
            types.append(FileType(label.strip(), extensions))
    return tuple(types)


@dataclass(frozen=True)
class SearchCriteria:
    """Critérios de pesquisa. Um critério vazio não filtra.

    Attributes:
        query: Parte do nome, ou padrão com `*` e `?` (aplicado ao nome inteiro).
        extensions: Extensões aceites, em minúsculas e sem ponto.
        date_from: Data de modificação mínima (inclusive), no fuso `tz`.
        date_to: Data de modificação máxima (inclusive), no fuso `tz`.
        tz: Fuso das datas.
    """

    query: str = ''
    extensions: frozenset[str] = field(default_factory=frozenset)
    date_from: date | None = None
    date_to: date | None = None
    tz: ZoneInfo = field(default_factory=lambda: ZoneInfo('UTC'))

    @property
    def is_empty(self) -> bool:
        """`True` se não houver nenhum critério."""
        return not (self.query.strip() or self.extensions or self.date_from or self.date_to)

    @property
    def normalized_query(self) -> str:
        """`query` sem espaços nas pontas, sem acentos e em minúsculas."""
        return normalize(self.query.strip())

    @property
    def is_pattern(self) -> bool:
        """`True` se `query` tiver `*` ou `?` (padrão sobre o nome inteiro)."""
        return bool(WILDCARDS & set(self.normalized_query))

    @property
    def includes_folders(self) -> bool:
        """As pastas entram nos resultados só quando não há filtro de extensões."""
        return not self.extensions

    def query_matcher(self) -> Callable[[str], bool]:
        """Função que diz se um nome satisfaz `query` (sem olhar para a extensão)."""
        query = self.normalized_query
        if not query:
            return lambda _name: True
        if self.is_pattern:
            return lambda name: fnmatch.fnmatchcase(normalize(name), query)
        return lambda name: query in normalize(name)

    def name_matcher(self) -> Callable[[str], bool]:
        """Função que diz se o nome de um ficheiro satisfaz `query` e `extensions`."""
        match_query = self.query_matcher()
        extensions = self.extensions
        if not extensions:
            return match_query
        return lambda name: file_extension(name) in extensions and match_query(name)

    def mtime_bounds(self) -> tuple[float | None, float | None]:
        """Limites de `st_mtime` (epoch): `[início, fim)`, no fuso `tz`. `None` quando não há limite.

        `date_to` é inclusive: o fim é o início do dia seguinte.
        """
        start = datetime.combine(self.date_from, dtime.min, tzinfo=self.tz).timestamp() if self.date_from else None
        end = (
            datetime.combine(self.date_to + timedelta(days=1), dtime.min, tzinfo=self.tz).timestamp()
            if self.date_to
            else None
        )
        return start, end

    def mtime_matcher(self) -> Callable[[os.stat_result | None], bool] | None:
        """Função que diz se um `stat` satisfaz as datas, ou `None` se não houver filtro de datas."""
        if not (self.date_from or self.date_to):
            return None
        start, end = self.mtime_bounds()

        def matches(st: os.stat_result | None) -> bool:
            if st is None:
                return False
            if start is not None and st.st_mtime < start:
                return False
            return end is None or st.st_mtime < end

        return matches


@dataclass(frozen=True)
class SearchLimits:
    """Limites de uma pesquisa direta.

    Attributes:
        max_results: Número máximo de resultados.
        timeout: Tempo máximo em segundos.
    """

    max_results: int
    timeout: float


@dataclass
class SearchStats:
    """Resumo de uma pesquisa direta.

    Attributes:
        count: Resultados devolvidos.
        folders: Pastas percorridas.
        skipped: Pastas que não foi possível ler.
        truncated: `True` se parou no limite de resultados.
        timed_out: `True` se parou por tempo.
        elapsed: Duração em segundos.
    """

    count: int = 0
    folders: int = 0
    skipped: int = 0
    truncated: bool = False
    timed_out: bool = False
    elapsed: float = 0.0


def read_folder(folder: str, stats: SearchStats) -> tuple[list[os.DirEntry], list[os.DirEntry]]:
    """Lê uma pasta e separa as subpastas dos ficheiros, ignorando symlinks e entradas ocultas.

    Usado pela pesquisa direta e pela indexação.

    Args:
        folder: Caminho absoluto da pasta.
        stats: Resumo a atualizar (`folders` ou `skipped`).

    Returns:
        `(subpastas, ficheiros)`; listas vazias se a pasta não puder ser lida.
    """
    try:
        with os.scandir(folder) as it:
            entries = list(it)
    except OSError as exc:
        stats.skipped += 1
        logger.debug('Pasta ignorada %s: %s', folder, exc)
        return [], []
    stats.folders += 1

    subfolders: list[os.DirEntry] = []
    files: list[os.DirEntry] = []
    for entry in entries:
        try:
            is_dir, is_symlink = _classify(entry)
        except OSError:
            continue
        if is_symlink or is_hidden(entry.path):
            continue
        if is_dir:
            subfolders.append(entry)
        else:
            files.append(entry)
    return subfolders, files


def stat_entry(entry: os.DirEntry) -> os.stat_result | None:
    """`stat` de uma entrada sem seguir symlinks, ou `None` se falhar."""
    return _stat(entry)


def search(
    builder: EntryBuilder,
    path: str | None,
    criteria: SearchCriteria,
    limits: SearchLimits,
    stats: SearchStats | None = None,
) -> Iterator[Entry]:
    """Percorre a pasta e as subpastas e devolve as pastas e os ficheiros que satisfazem os critérios.

    As pastas só entram quando não há filtro de extensões (`SearchCriteria.includes_folders`); a pasta de
    partida nunca entra. O percurso é iterativo (sem recursão), não segue symlinks e ignora pastas sem
    permissão. Só pede `stat` às entradas cujo nome já satisfaz os critérios. Como é um gerador, o
    percurso pára quando o consumidor deixa de pedir resultados (ex.: o cliente desligou).

    Args:
        builder: Construtor de entradas (raiz, UNC, fuso).
        path: Pasta onde começar, relativa à raiz.
        criteria: Critérios de pesquisa.
        limits: Máximo de resultados e tempo máximo.
        stats: Objeto a preencher com o resumo (opcional).

    Yields:
        Pastas e ficheiros encontrados, pela ordem do percurso.

    Raises:
        PathNotFoundError: Se a pasta não existir ou estiver fora da raiz.
        NotADirectoryPathError: Se o caminho for um ficheiro.
    """
    stats = stats if stats is not None else SearchStats()
    start_folder = resolve_path(builder.root, path, builder.blocked)
    if not start_folder.is_dir():
        raise NotADirectoryPathError(path)

    matches_file = criteria.name_matcher()
    matches_folder = criteria.query_matcher() if criteria.includes_folders else None
    matches_mtime = criteria.mtime_matcher()
    started = time.monotonic()
    deadline = started + limits.timeout
    stack = [str(start_folder)]

    def matching(entries: list[os.DirEntry], matches_name: Callable[[str], bool], is_dir: bool) -> Iterator[Entry]:
        for entry in entries:
            if not matches_name(entry.name):
                continue
            st = _stat(entry)
            if matches_mtime is not None and not matches_mtime(st):
                continue
            yield builder.from_dir_entry(entry, is_dir, st)

    try:
        while stack:
            if time.monotonic() > deadline:
                stats.timed_out = True
                logger.info('Pesquisa interrompida por tempo (%ss) em %r', limits.timeout, path)
                return
            subfolders, files = read_folder(stack.pop(), stats)
            if builder.blocked:
                subfolders = [e for e in subfolders if not builder.is_blocked(e, is_dir=True)]
            stack.extend(entry.path for entry in subfolders)

            found = matching(files, matches_file, is_dir=False)
            if matches_folder is not None:
                found = itertools.chain(matching(subfolders, matches_folder, is_dir=True), found)
            for result in found:
                if stats.count >= limits.max_results:
                    stats.truncated = True
                    return
                stats.count += 1
                yield result
    finally:
        stats.elapsed = round(time.monotonic() - started, 3)
