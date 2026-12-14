"""Índice SQLite das pastas e ficheiros de `ROOT_DIR`, para pesquisas rápidas.

O índice é um ficheiro SQLite com uma linha por pasta ou ficheiro (nome, caminho, extensão, tamanho e
data) e um índice FTS5 com tokenizador `trigram` sobre o nome normalizado, para encontrar texto em
qualquer posição do nome.

Cada indexação escreve um ficheiro **novo** (`<índice>.tmp`) e, no fim, troca-o pelo atual com
`os.replace`. O ficheiro em uso nunca é alterado: as pesquisas leem-no sem bloqueios e nunca veem um
índice a meio. Se a indexação falhar, fica o índice anterior.
"""

import fcntl
import logging
import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath

from app import fs
from app.blocked import EMPTY, Blocklist, BlocklistError
from app.schemas import Entry

logger = logging.getLogger(__name__)

BATCH_SIZE = 5000
MIN_TRIGRAM = 3
SCHEMA_VERSION = '2'  # 2: sem ficheiros e pastas ocultos (um índice antigo é reconstruído)

_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE entries (
    id        INTEGER PRIMARY KEY,
    path      TEXT    NOT NULL,
    parent    TEXT    NOT NULL,
    name      TEXT    NOT NULL,
    name_norm TEXT    NOT NULL,
    ext       TEXT    NOT NULL,
    is_dir    INTEGER NOT NULL,
    size      INTEGER,
    mtime     REAL
);
"""

# Criados depois das inserções: é mais rápido do que manter os índices durante a carga.
_INDEXES = """
CREATE INDEX ix_entries_path ON entries (path);
CREATE INDEX ix_entries_ext_mtime ON entries (ext, mtime);
CREATE INDEX ix_entries_mtime ON entries (mtime);
CREATE VIRTUAL TABLE names USING fts5 (name_norm, content = '', tokenize = 'trigram');
INSERT INTO names (rowid, name_norm) SELECT id, name_norm FROM entries;
"""

_COLUMNS = 'name, path, parent, is_dir, ext, size, mtime'


class IndexBusyError(Exception):
    """Outra indexação já está a correr (noutra thread ou noutro processo)."""


class IndexCancelledError(Exception):
    """A indexação foi interrompida (ex.: a aplicação está a parar)."""


@dataclass(frozen=True)
class IndexInfo:
    """Resumo de um índice construído.

    Attributes:
        built_at: Fim da indexação (UTC).
        duration: Duração em segundos.
        files: Ficheiros indexados.
        folders: Pastas indexadas (sem contar a raiz).
        skipped: Pastas que não foi possível ler.
        root: Pasta raiz indexada.
        blocked: Assinatura das pastas proibidas excluídas (`Blocklist.signature`; vazio se nenhuma).
    """

    built_at: datetime
    duration: float
    files: int
    folders: int
    skipped: int
    root: str
    blocked: str = ''

    def age(self, now: datetime | None = None) -> timedelta:
        """Tempo desde o fim da indexação."""
        return (now or datetime.now(UTC)) - self.built_at


# ---------------------------------------------------------------------------
# Construção
# ---------------------------------------------------------------------------


@contextmanager
def _exclusive(index_path: Path) -> Iterator[None]:
    """Garante uma só indexação de cada vez, mesmo com vários processos (ficheiro `.lock`)."""
    lock_path = index_path.with_name(index_path.name + '.lock')
    with lock_path.open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise IndexBusyError(str(index_path)) from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _row(entry: os.DirEntry, prefix_len: int, is_dir: bool) -> tuple:
    rel = entry.path[prefix_len:]
    parent = rel.rpartition('/')[0]
    st = fs.stat_entry(entry)
    return (
        rel,
        parent,
        entry.name,
        fs.normalize(entry.name),
        '' if is_dir else fs.file_extension(entry.name),
        int(is_dir),
        None if is_dir or st is None else st.st_size,
        None if st is None else st.st_mtime,
    )


def _insert(con: sqlite3.Connection, rows: list[tuple]) -> None:
    con.executemany(
        'INSERT INTO entries (path, parent, name, name_norm, ext, is_dir, size, mtime) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        rows,
    )
    rows.clear()


def _walk_into(
    con: sqlite3.Connection, root: Path, stop: threading.Event | None, blocklist: Blocklist
) -> tuple[int, int, int]:
    """Percorre `root` e insere pastas e ficheiros, sem as pastas proibidas.

    Returns:
        `(ficheiros, pastas, ignoradas)`.
    """
    root_str = str(root)
    prefix_len = len(root_str) + 1
    stats = fs.SearchStats()
    files = folders = 0
    rows: list[tuple] = []
    stack = [root_str]
    while stack:
        if stop is not None and stop.is_set():
            raise IndexCancelledError
        subfolders, entries = fs.read_folder(stack.pop(), stats)
        if blocklist:
            subfolders = [e for e in subfolders if not blocklist.blocks(e.path[prefix_len:], is_dir=True)]
        for entry in subfolders:
            stack.append(entry.path)
            rows.append(_row(entry, prefix_len, is_dir=True))
        for entry in entries:
            rows.append(_row(entry, prefix_len, is_dir=False))
        folders += len(subfolders)
        files += len(entries)
        if len(rows) >= BATCH_SIZE:
            _insert(con, rows)
    _insert(con, rows)
    return files, folders, stats.skipped


def _write_index(db_path: Path, root: Path, stop: threading.Event | None, blocklist: Blocklist) -> IndexInfo:
    """Escreve um índice completo de `root` em `db_path` (ficheiro novo)."""
    started = time.monotonic()
    with closing(sqlite3.connect(db_path)) as con:
        con.execute('PRAGMA journal_mode = OFF')
        con.execute('PRAGMA synchronous = OFF')
        con.executescript(_SCHEMA)
        files, folders, skipped = _walk_into(con, root, stop, blocklist)
        con.executescript(_INDEXES)
        info = IndexInfo(
            built_at=datetime.now(UTC),
            duration=round(time.monotonic() - started, 1),
            files=files,
            folders=folders,
            skipped=skipped,
            root=str(root),
            blocked=blocklist.signature,
        )
        con.executemany(
            'INSERT INTO meta (key, value) VALUES (?, ?)',
            [
                ('schema_version', SCHEMA_VERSION),
                ('built_at', info.built_at.isoformat()),
                ('duration', str(info.duration)),
                ('files', str(info.files)),
                ('folders', str(info.folders)),
                ('skipped', str(info.skipped)),
                ('root', info.root),
                ('blocked', info.blocked),
            ],
        )
        con.commit()
    return info


def build_index(
    root: Path, index_path: Path, stop: threading.Event | None = None, blocklist: Blocklist = EMPTY
) -> IndexInfo:
    """Constrói o índice de `root` num ficheiro novo e troca-o pelo atual.

    Args:
        root: Pasta raiz a indexar.
        index_path: Ficheiro do índice.
        stop: Evento que, quando ativado, interrompe a indexação.
        blocklist: Pastas proibidas, que ficam fora do índice.

    Returns:
        Resumo do índice construído.

    Raises:
        IndexBusyError: Se já houver outra indexação a correr.
        IndexCancelledError: Se `stop` for ativado.
    """
    root = root.resolve()
    index_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = index_path.with_name(index_path.name + '.tmp')

    with _exclusive(index_path):
        tmp_path.unlink(missing_ok=True)
        logger.info('Indexação iniciada: %s', root)
        try:
            info = _write_index(tmp_path, root, stop, blocklist)
            os.replace(tmp_path, index_path)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
    logger.info(
        'Indexação concluída em %.1fs: %d ficheiros, %d pastas, %d ignoradas',
        info.duration,
        info.files,
        info.folders,
        info.skipped,
    )
    return info


# ---------------------------------------------------------------------------
# Leitura
# ---------------------------------------------------------------------------


def _connect_ro(index_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f'file:{index_path}?mode=ro', uri=True)


def read_info(index_path: Path) -> IndexInfo | None:
    """Resumo do índice atual, ou `None` se ainda não existir (ou estiver ilegível)."""
    if not index_path.is_file():
        return None
    try:
        with closing(_connect_ro(index_path)) as con:
            meta = dict(con.execute('SELECT key, value FROM meta'))
    except sqlite3.Error as exc:
        logger.warning('Índice ilegível %s: %s', index_path, exc)
        return None
    if meta.get('schema_version') != SCHEMA_VERSION:
        return None
    return IndexInfo(
        built_at=datetime.fromisoformat(meta['built_at']),
        duration=float(meta['duration']),
        files=int(meta['files']),
        folders=int(meta['folders']),
        skipped=int(meta['skipped']),
        root=meta['root'],
        blocked=meta.get('blocked', ''),
    )


def current_info(index_path: Path, root: Path) -> IndexInfo | None:
    """Como `read_info`, mas só se o índice for de `root`: um índice de outra raiz (ex.: `ROOT_DIR` mudou) não serve.

    Os caminhos no índice são relativos à raiz em que foi feito; com outra raiz apontariam para outros ficheiros.
    """
    info = read_info(index_path)
    if info is None or info.root != str(root.resolve()):
        return None
    return info


def _fts_phrase(text: str) -> str:
    return '"' + text.replace('"', '""') + '"'


def _where(path: str, criteria: fs.SearchCriteria) -> tuple[list[str], list]:
    """Condições SQL e parâmetros correspondentes aos critérios e à pasta de partida."""
    clauses: list[str] = []
    params: list = []

    if path:
        # Tudo o que está dentro de `path/`: '0' é o carácter a seguir a '/' na tabela ASCII.
        clauses.append('path > ? AND path < ?')
        params += [path + '/', path + '0']

    query = criteria.normalized_query
    if query:
        if criteria.is_pattern:
            chunks = [c for c in re.split(r'[*?\[\]]+', query) if len(c) >= MIN_TRIGRAM]
            clauses.append('name_norm GLOB ?')
            params.append(query)
        elif len(query) >= MIN_TRIGRAM:
            chunks = [query]
        else:
            chunks = []
            clauses.append('instr(name_norm, ?) > 0')
            params.append(query)
        if chunks:
            # O FTS reduz as candidatas; o GLOB (nos padrões) confirma o nome inteiro.
            clauses.append('id IN (SELECT rowid FROM names WHERE names MATCH ?)')
            params.append(' '.join(_fts_phrase(c) for c in chunks))

    if criteria.extensions:
        clauses.append(f'is_dir = 0 AND ext IN ({", ".join("?" * len(criteria.extensions))})')
        params += sorted(criteria.extensions)

    start, end = criteria.mtime_bounds()
    if start is not None:
        clauses.append('mtime >= ?')
        params.append(start)
    if end is not None:
        clauses.append('mtime < ?')
        params.append(end)

    return clauses, params


def _entry(builder: fs.EntryBuilder, row: tuple) -> Entry:
    name, path, parent, is_dir, ext, size, mtime = row
    return Entry(
        name=name,
        path=path,
        parent=parent,
        is_dir=bool(is_dir),
        ext=ext,
        size=size,
        mtime=None if mtime is None else datetime.fromtimestamp(mtime, tz=builder.tz),
        unc=fs.to_unc(builder.unc_prefix, path),
    )


def search_index(
    builder: fs.EntryBuilder,
    index_path: Path,
    path: str,
    criteria: fs.SearchCriteria,
    max_results: int,
) -> tuple[list[Entry], bool]:
    """Pesquisa no índice. Mesmos critérios e resultados que `fs.search`, ordenados (pastas primeiro).

    Args:
        builder: Construtor de entradas (UNC, fuso).
        index_path: Ficheiro do índice.
        path: Pasta de partida, relativa à raiz e já validada (vazio para a raiz).
        criteria: Critérios de pesquisa.
        max_results: Número máximo de resultados.

    Returns:
        `(resultados, truncated)`; `truncated` indica que havia mais resultados.
    """
    clauses, params = _where(str(PurePosixPath(path)) if path else '', criteria)
    sql = f'SELECT {_COLUMNS} FROM entries'
    if clauses:
        sql += ' WHERE ' + ' AND '.join(f'({c})' for c in clauses)
    sql += ' ORDER BY is_dir DESC, name_norm, path LIMIT ?'
    params.append(max_results + 1)

    with closing(_connect_ro(index_path)) as con:
        rows = con.execute(sql, params).fetchall()
    entries = [_entry(builder, row) for row in rows]
    if builder.blocked:
        # O índice pode ser anterior a uma alteração da lista: filtra também aqui.
        entries = [e for e in entries if not builder.blocked.blocks(e.path, is_dir=e.is_dir)]
    truncated = len(entries) > max_results
    return entries[:max_results], truncated


# ---------------------------------------------------------------------------
# Indexação periódica
# ---------------------------------------------------------------------------


class Indexer:
    """Mantém o índice atualizado numa thread em segundo plano.

    No arranque indexa logo se não houver índice (ou se for de outra raiz ou de outra lista de pastas
    proibidas); depois, sempre que o índice tiver mais de `interval` de idade. Verifica a lista de pastas
    proibidas a cada `CHECK_SECONDS`, para que uma alteração chegue ao índice em pouco tempo.
    """

    CHECK_SECONDS = 60.0

    def __init__(
        self,
        root: Path,
        index_path: Path,
        interval: timedelta,
        blocklist: Callable[[], Blocklist] = lambda: EMPTY,
    ) -> None:
        self.root = root
        self.index_path = index_path
        self.interval = interval
        self.blocklist = blocklist
        self.running = False
        self.last_error: str | None = None
        self.next_run: datetime | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Arranca a thread de indexação."""
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name='indexer', daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Pede à thread que pare (interrompe uma indexação em curso) e espera por ela."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    def run_once(self) -> IndexInfo | None:
        """Indexa agora. Devolve o resumo, ou `None` se não foi possível (o erro fica em `last_error`)."""
        self.running = True
        try:
            # Com a lista inválida não se indexa (BlocklistError vai para last_error): fica o índice anterior.
            info = build_index(self.root, self.index_path, self._stop, self.blocklist())
        except IndexBusyError:
            logger.info('Indexação já a correr noutro processo; ignorada')
            return None
        except IndexCancelledError:
            logger.info('Indexação interrompida')
            return None
        except Exception as exc:
            self.last_error = f'{type(exc).__name__}: {exc}'
            logger.exception('Falha na indexação')
            return None
        else:
            self.last_error = None
            return info
        finally:
            self.running = False

    def _seconds_until_due(self) -> float:
        info = current_info(self.index_path, self.root)
        if info is None:
            return 0.0
        try:
            if info.blocked != self.blocklist().signature:
                return 0.0
        except BlocklistError:
            pass  # lista inválida: as rotas respondem 503 e o índice fica como está
        return max(0.0, (self.interval - info.age()).total_seconds())

    def _loop(self) -> None:
        while not self._stop.is_set():
            wait = self._seconds_until_due()
            if wait <= 0:
                self.run_once()
                wait = self.interval.total_seconds()
            self.next_run = datetime.now(UTC) + timedelta(seconds=wait)
            self._stop.wait(min(wait, self.CHECK_SECONDS))
