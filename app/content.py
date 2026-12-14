"""Índice do conteúdo dos ficheiros (por agora o texto dos PDF), para pesquisar dentro deles.

- **Que ficheiros**: os do índice de nomes (`index.py`) com uma extensão de `CONTENT_TYPES` que tenha extrator
  (`EXTRACTORS`). Como a lista vem do índice de nomes, as pastas proibidas e os ficheiros ocultos já estão
  de fora.
- **Incremental**: cada ficheiro fica registado com o tamanho e a data; só se volta a ler quando mudam. Os que
  desaparecem do índice de nomes saem também daqui. Depois da primeira passagem, cada atualização lê só o
  que é novo ou alterado.
- **Estado de cada ficheiro** (`docs.status`): `ok` (com texto), `empty` (sem texto: digitalizações, que só
  com OCR), `denied` (a conta da partilha não o pode ler), `too_big`, `error` (PDF danificado, protegido por
  palavra-passe ou extração demorada). Só os `ok` entram na pesquisa; os outros não se repetem até mudarem.
- **Processo à parte**: a extração corre num processo filho (`Extractor`), com prioridade baixa e um tempo
  máximo por ficheiro. Se a biblioteca de PDF rebentar ou encravar com um ficheiro, cai só esse processo,
  que é recriado; o servidor continua.
- **Base de dados própria** (`CONTENT_INDEX_PATH`), em modo WAL: as pesquisas leem enquanto o indexador
  escreve. Texto em FTS5 com o tokenizador `unicode61` (palavras, sem acentos nem maiúsculas).
"""

import json
import logging
import multiprocessing
import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import closing, suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from multiprocessing.connection import Connection
from pathlib import Path, PurePosixPath

from app import fs, index
from app.schemas import Entry

logger = logging.getLogger(__name__)

SCHEMA_VERSION = '1'
COMMIT_EVERY = 50  # ficheiros entre gravações (e entre verificações de paragem)
MIN_TEXT = 20  # menos do que isto conta como "sem texto"
SNIPPET_TOKENS = 10  # palavras no excerto: cabe em duas linhas da tabela
HIGHLIGHT = ('\x02', '\x03')  # marcam as palavras encontradas no excerto (a interface realça-as)
STATUSES = ('ok', 'empty', 'denied', 'too_big', 'error')

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS docs (
    id         INTEGER PRIMARY KEY,
    path       TEXT    NOT NULL UNIQUE,
    file_size  INTEGER,
    file_mtime REAL,
    status     TEXT    NOT NULL,
    chars      INTEGER NOT NULL DEFAULT 0,
    indexed_at REAL    NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS texts USING fts5 (body, tokenize = 'unicode61 remove_diacritics 2');
"""


# ---------------------------------------------------------------------------
# Extração (no processo filho)
# ---------------------------------------------------------------------------


def _clean(text: str) -> str:
    """Junta os espaços e as quebras de linha (o texto dos PDF vem cheio deles)."""
    return re.sub(r'\s+', ' ', text.replace('\x00', ' ')).strip()


def extract_pdf(path: str, max_chars: int) -> tuple[str, str]:
    """Texto de um PDF, página a página, até `max_chars` caracteres.

    Returns:
        `(estado, texto)`, com o estado `ok`, `empty` ou `error`.
    """
    import pypdfium2 as pdfium  # noqa: PLC0415 — só no processo filho

    try:
        pdf = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as exc:
        return 'error', str(exc)[:200]
    parts: list[str] = []
    total = 0
    try:
        for i in range(len(pdf)):
            page = pdf[i]
            textpage = page.get_textpage()
            try:
                chunk = _clean(textpage.get_text_bounded())
            finally:
                textpage.close()
                page.close()
            if chunk:
                parts.append(chunk)
                total += len(chunk) + 1
            if total >= max_chars:
                break
    finally:
        pdf.close()
    text = ' '.join(parts)[:max_chars]
    return ('ok', text) if len(text) >= MIN_TEXT else ('empty', '')


EXTRACTORS: dict[str, Callable[[str, int], tuple[str, str]]] = {'pdf': extract_pdf}


def _worker(conn: Connection, max_chars: int) -> None:
    """Ciclo do processo filho: recebe `(caminho, extensão)` e devolve `(estado, texto)`."""
    with suppress(OSError):
        os.nice(10)  # não competir com o servidor pelos 2 CPUs
    while True:
        try:
            request = conn.recv()
        except EOFError:
            return
        if request is None:
            return
        path, ext = request
        try:
            with open(path, 'rb'):  # noqa: PTH123 — só para distinguir "sem permissão" de "danificado"
                pass
            result = EXTRACTORS[ext](path, max_chars)
        except PermissionError:
            result = ('denied', '')
        except Exception as exc:  # noqa: BLE001 — qualquer falha de um ficheiro fica registada como erro
            result = ('error', f'{type(exc).__name__}: {exc}'[:200])
        conn.send(result)


class Extractor:
    """Extrai texto num processo filho, com tempo máximo por ficheiro; recria o processo se ele falhar."""

    def __init__(self, max_chars: int, timeout: float) -> None:
        self.max_chars = max_chars
        self.timeout = timeout
        self._ctx = multiprocessing.get_context('spawn')
        self._process: multiprocessing.process.BaseProcess | None = None
        self._conn: Connection | None = None

    def _start(self) -> None:
        parent, child = self._ctx.Pipe()
        self._process = self._ctx.Process(
            target=_worker, args=(child, self.max_chars), daemon=True, name='explorer-extractor'
        )
        self._process.start()
        child.close()
        self._conn = parent

    def _kill(self) -> None:
        if self._process is not None:
            self._process.kill()
            self._process.join(5)
        if self._conn is not None:
            self._conn.close()
        self._process = self._conn = None

    def extract(self, path: str, ext: str) -> tuple[str, str]:
        """Extrai o texto de um ficheiro. Devolve `(estado, texto ou mensagem de erro)`."""
        if self._process is None or not self._process.is_alive():
            self._kill()
            self._start()
        try:
            self._conn.send((path, ext))
            if self._conn.poll(self.timeout):
                return self._conn.recv()
            message = f'extração demorou mais de {self.timeout:.0f} s'
        except (EOFError, OSError) as exc:
            message = f'o processo de extração falhou ({type(exc).__name__})'
        self._kill()  # encravado ou morto: o próximo ficheiro arranca um processo novo
        return 'error', message

    def close(self) -> None:
        """Termina o processo filho."""
        if self._conn is not None:
            with suppress(OSError):
                self._conn.send(None)
        if self._process is not None:
            self._process.join(5)
        self._kill()


# ---------------------------------------------------------------------------
# Construção (incremental)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ContentSettings:
    """Configuração do índice de conteúdo (ver `config.py`)."""

    root: Path
    index_path: Path  # índice de nomes (a lista de ficheiros vem daqui)
    content_path: Path
    types: tuple[str, ...]
    max_bytes: int
    max_chars: int
    timeout: float


@dataclass
class Progress:
    """Andamento da passagem atual (para o estado na interface)."""

    total: int = 0
    pending: int = 0
    done: int = 0


def supported_types(types: tuple[str, ...]) -> tuple[str, ...]:
    """As extensões de `types` que têm extrator (as outras são ignoradas, com aviso)."""
    unknown = [t for t in types if t not in EXTRACTORS]
    if unknown:
        logger.warning('CONTENT_TYPES sem extrator, ignorados: %s', ', '.join(unknown))
    return tuple(t for t in types if t in EXTRACTORS)


def _connect(content_path: Path) -> sqlite3.Connection:
    content_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(content_path, timeout=30)
    con.execute('PRAGMA journal_mode = WAL')
    con.execute('PRAGMA synchronous = NORMAL')
    version = None
    with suppress(sqlite3.Error):
        version = dict(con.execute('SELECT key, value FROM meta')).get('schema_version')
    if version not in {None, SCHEMA_VERSION}:
        logger.info('Índice de conteúdo de outra versão (%s): recomeça do zero', version)
        con.executescript('DROP TABLE IF EXISTS meta; DROP TABLE IF EXISTS docs; DROP TABLE IF EXISTS texts;')
    con.executescript(_SCHEMA)
    con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
    con.commit()
    return con


def _candidates(index_path: Path, types: tuple[str, ...]) -> dict[str, tuple[str, int | None, float | None]]:
    """Ficheiros a indexar, do índice de nomes: `{caminho: (extensão, tamanho, data)}`."""
    marks = ', '.join('?' * len(types))
    with closing(index._connect_ro(index_path)) as con:  # noqa: SLF001 — mesmo pacote
        rows = con.execute(
            f'SELECT path, ext, size, mtime FROM entries WHERE is_dir = 0 AND ext IN ({marks})', types
        ).fetchall()
    return {path: (ext, size, mtime) for path, ext, size, mtime in rows}


def _save(con: sqlite3.Connection, doc_id: int | None, path: str, meta: tuple, result: tuple[str, str]) -> None:
    """Grava o estado e o texto de um ficheiro (substitui o anterior)."""
    _, size, mtime = meta
    status, text = result
    if doc_id is not None:
        con.execute('DELETE FROM texts WHERE rowid = ?', (doc_id,))
    cur = con.execute(
        'INSERT INTO docs (path, file_size, file_mtime, status, chars, indexed_at) VALUES (?, ?, ?, ?, ?, ?) '
        'ON CONFLICT (path) DO UPDATE SET file_size = excluded.file_size, file_mtime = excluded.file_mtime, '
        'status = excluded.status, chars = excluded.chars, indexed_at = excluded.indexed_at RETURNING id',
        (path, size, mtime, status, len(text) if status == 'ok' else 0, time.time()),
    )
    new_id = cur.fetchone()[0]
    if status == 'ok':
        con.execute('INSERT INTO texts (rowid, body) VALUES (?, ?)', (new_id, text))


def update_content_index(
    settings: ContentSettings,
    extractor: Extractor,
    stop: threading.Event | None = None,
    progress: Progress | None = None,
) -> dict[str, int]:
    """Põe o índice de conteúdo em dia com o índice de nomes (só lê o que é novo ou mudou).

    Args:
        settings: Configuração.
        extractor: Extrator (processo filho).
        stop: Evento que interrompe a passagem (o que já foi lido fica gravado).
        progress: Onde registar o andamento.

    Returns:
        Contagem dos ficheiros lidos nesta passagem, por estado, mais `removed`.

    Raises:
        index.IndexBusyError: Se outro processo já estiver a atualizar este índice.
    """
    progress = progress if progress is not None else Progress()
    counts = dict.fromkeys((*STATUSES, 'removed'), 0)
    types = supported_types(settings.types)
    if not types or index.current_info(settings.index_path, settings.root) is None:
        return counts
    with index._exclusive(settings.content_path), closing(_connect(settings.content_path)) as con:  # noqa: SLF001
        wanted = _candidates(settings.index_path, types)
        known = {
            path: (doc_id, size, mtime)
            for doc_id, path, size, mtime in con.execute('SELECT id, path, file_size, file_mtime FROM docs')
        }
        gone = [doc_id for path, (doc_id, _, _) in known.items() if path not in wanted]
        for doc_id in gone:
            con.execute('DELETE FROM texts WHERE rowid = ?', (doc_id,))
            con.execute('DELETE FROM docs WHERE id = ?', (doc_id,))
        con.commit()
        counts['removed'] = len(gone)
        todo = [
            path for path, (_, size, mtime) in wanted.items() if path not in known or known[path][1:] != (size, mtime)
        ]
        todo.sort(key=lambda p: wanted[p][2] or 0, reverse=True)  # os mais recentes primeiro
        progress.total, progress.pending, progress.done = len(wanted), len(todo), 0
        for n, path in enumerate(todo, 1):
            meta = wanted[path]
            if meta[1] is not None and meta[1] > settings.max_bytes:
                status, text = 'too_big', ''
            else:
                status, text = extractor.extract(str(settings.root / path), meta[0])
                if status == 'error':
                    logger.info('Conteúdo não lido %s: %s', path, text)
                    text = ''
            _save(con, known.get(path, (None,))[0], path, meta, (status, text))
            counts[status] += 1
            progress.done, progress.pending = n, len(todo) - n
            if n % COMMIT_EVERY == 0:
                con.commit()
                if stop is not None and stop.is_set():
                    break
        con.commit()
    return counts


def content_stats(content_path: Path) -> dict[str, int]:
    """Ficheiros no índice de conteúdo, por estado (vazio se ainda não existir)."""
    if not content_path.is_file():
        return {}
    try:
        with closing(sqlite3.connect(f'file:{content_path}?mode=ro', uri=True)) as con:
            return dict(con.execute('SELECT status, count(*) FROM docs GROUP BY status'))
    except sqlite3.Error:
        return {}


# ---------------------------------------------------------------------------
# Pesquisa
# ---------------------------------------------------------------------------


def fts_query(text: str) -> str:
    """Pergunta FTS5 a partir do que se escreveu: todas as palavras, cada uma como início de palavra.

    Ex.: `relatório vendas 2026` → `"relatorio"* "vendas"* "2026"*`. Vazio se não houver palavras ou se for um
    padrão de nome (`*.pdf`).
    """
    if set(text) & fs.WILDCARDS:
        return ''
    words = re.findall(r'\w+', fs.normalize(text))
    return ' '.join(f'"{w}"*' for w in words)


def search_content(  # noqa: PLR0913, PLR0917
    builder: fs.EntryBuilder,
    settings: ContentSettings,
    path: str,
    criteria: fs.SearchCriteria,
    max_results: int,
    exclude: frozenset[str] = frozenset(),
) -> tuple[list[Entry], bool]:
    """Ficheiros cujo texto contém as palavras de `criteria.query`, com o excerto onde aparecem.

    Aplica a pasta de partida e os filtros de tipo e data (pelo índice de nomes). Ordena pela relevância.
    `exclude` são caminhos que já estão nos resultados (encontrados pelo nome): ficam de fora sem gastar excerto.

    Returns:
        `(resultados, truncated)`; cada resultado traz `snippet`, com as palavras entre `HIGHLIGHT`.
    """
    match = fts_query(criteria.query)
    if not match or max_results <= 0 or not settings.content_path.is_file():
        return [], False
    if index.current_info(settings.index_path, settings.root) is None:
        return [], False
    clauses, params = index._where(  # noqa: SLF001 — mesmos filtros (pasta, tipo, data) que a pesquisa por nome
        str(PurePosixPath(path)) if path else '', replace(criteria, query='')
    )
    clauses.append('is_dir = 0')
    # Dois passos: os melhores primeiro (milissegundos), depois o excerto só dos que ficam (cerca de 1 ms cada: o
    # excerto volta a ler o texto todo do ficheiro).
    best_sql = (
        'SELECT texts.rowid, name, path, parent, is_dir, ext, size, mtime '
        'FROM texts JOIN docs ON docs.id = texts.rowid JOIN n.entries USING (path) '
        'WHERE texts MATCH ? AND ' + ' AND '.join(f'({c})' for c in clauses) + ' ORDER BY rank LIMIT ?'
    )
    snippet_sql = (
        f"SELECT rowid, snippet(texts, 0, '{HIGHLIGHT[0]}', '{HIGHLIGHT[1]}', '…', {SNIPPET_TOKENS}) "
        'FROM texts WHERE texts MATCH ? AND rowid IN (SELECT value FROM json_each(?))'
    )
    with closing(sqlite3.connect(f'file:{settings.content_path}?mode=ro', uri=True)) as con:
        con.execute('ATTACH DATABASE ? AS n', (f'file:{settings.index_path}?mode=ro',))
        try:
            rows = con.execute(best_sql, [match, *params, max_results + 1 + len(exclude)]).fetchall()
            rows = [
                row
                for row in rows
                if row[2] not in exclude and not (builder.blocked and builder.blocked.blocks(row[2], is_dir=False))
            ][: max_results + 1]
            ids = json.dumps([row[0] for row in rows[:max_results]])
            snippets = dict(con.execute(snippet_sql, (match, ids)).fetchall())
        except sqlite3.OperationalError as exc:  # pergunta FTS inválida: sem resultados, em vez de erro
            logger.info('Pesquisa no conteúdo falhou (%r): %s', match, exc)
            return [], False
    entries = [
        index._entry(builder, row[1:]).model_copy(update={'snippet': snippets.get(row[0], '')})  # noqa: SLF001
        for row in rows[:max_results]
    ]
    return entries, len(rows) > max_results


# ---------------------------------------------------------------------------
# Indexação em segundo plano
# ---------------------------------------------------------------------------


class ContentIndexer:
    """Mantém o índice de conteúdo em dia numa thread: depois de cada novo índice de nomes, lê o que mudou."""

    CHECK_SECONDS = 60.0

    def __init__(self, settings: ContentSettings) -> None:
        self.settings = settings
        self.running = False
        self.last_error: str | None = None
        self.last_run: datetime | None = None
        self.progress = Progress()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._done_for: datetime | None = None  # índice de nomes já tratado

    def start(self) -> None:
        """Arranca a thread."""
        if self._thread is None and supported_types(self.settings.types):
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name='content-indexer', daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        """Pede à thread que pare (no próximo lote) e espera por ela."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    def run_once(self) -> dict[str, int] | None:
        """Uma passagem agora. Devolve a contagem, ou `None` se não foi possível."""
        self.running = True
        extractor = Extractor(self.settings.max_chars, self.settings.timeout)
        started = time.monotonic()
        try:
            counts = update_content_index(self.settings, extractor, self._stop, self.progress)
        except index.IndexBusyError:
            logger.info('Índice de conteúdo já a ser atualizado noutro processo')
            return None
        except Exception as exc:
            self.last_error = f'{type(exc).__name__}: {exc}'
            logger.exception('Falha no índice de conteúdo')
            return None
        else:
            self.last_error = None
            self.last_run = datetime.now(UTC)
            logger.info('Índice de conteúdo atualizado em %.0fs: %s', time.monotonic() - started, counts)
            return counts
        finally:
            extractor.close()
            self.running = False
            self.progress.pending = 0

    def _loop(self) -> None:
        while not self._stop.is_set():
            info = index.current_info(self.settings.index_path, self.settings.root)
            if info is not None and info.built_at != self._done_for:
                if self.run_once() is not None and not self._stop.is_set():
                    self._done_for = info.built_at
            self._stop.wait(self.CHECK_SECONDS)
