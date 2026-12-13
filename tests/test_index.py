"""Testes de `app.index`: construção, troca atómica, pesquisa e indexação periódica."""

import sqlite3
import threading
import time
from datetime import date, timedelta
from pathlib import Path

import pytest

from app import fs, index

MANY = 1000
NO_TIMEOUT = 60.0
FILES_IN_TREE = 6
FOLDERS_IN_TREE = 4
WAIT_SECONDS = 10


@pytest.fixture
def index_path(tmp_path: Path) -> Path:
    """Ficheiro do índice, fora da árvore indexada."""
    return tmp_path / 'var' / 'index.db'


@pytest.fixture
def built(tree: Path, index_path: Path) -> index.IndexInfo:
    """Índice construído sobre a árvore de teste."""
    return index.build_index(tree, index_path)


def _criteria(builder, **kwargs) -> fs.SearchCriteria:
    return fs.SearchCriteria(tz=builder.tz, **kwargs)


def _from_index(builder, index_path, path='', max_results=MANY, **kwargs):
    entries, truncated = index.search_index(builder, index_path, path, _criteria(builder, **kwargs), max_results)
    return [e.path for e in entries], truncated


def _from_live(builder, path='', **kwargs):
    found = fs.search(builder, path, _criteria(builder, **kwargs), fs.SearchLimits(MANY, NO_TIMEOUT))
    return sorted(e.path for e in found)


# --- construção ---------------------------------------------------------------


def test_build_counts(built, tree, is_root):
    assert built.files == FILES_IN_TREE
    assert built.folders == FOLDERS_IN_TREE
    assert built.root == str(tree.resolve())
    if not is_root:
        assert built.skipped == 1


def test_build_leaves_no_temporary_files(built, index_path):
    assert sorted(p.name for p in index_path.parent.iterdir()) == ['index.db', 'index.db.lock']


def test_read_info(built, index_path):
    info = index.read_info(index_path)
    assert info == built
    assert info.age() < timedelta(minutes=1)


def test_read_info_missing_or_invalid(tmp_path):
    assert index.read_info(tmp_path / 'nao_existe.db') is None
    bad = tmp_path / 'mau.db'
    bad.write_text('isto não é sqlite')
    assert index.read_info(bad) is None


def test_build_is_exclusive(tree, index_path):
    index_path.parent.mkdir(parents=True)
    with index._exclusive(index_path), pytest.raises(index.IndexBusyError):
        index.build_index(tree, index_path)


def test_build_cancelled_keeps_previous_index(built, tree, index_path):
    stop = threading.Event()
    stop.set()
    with pytest.raises(index.IndexCancelledError):
        index.build_index(tree, index_path, stop)
    assert index.read_info(index_path) == built
    assert not index_path.with_name('index.db.tmp').exists()


def test_rebuild_sees_changes_and_open_readers_keep_old_index(built, builder, tree, index_path):
    old = sqlite3.connect(f'file:{index_path}?mode=ro', uri=True)
    (tree / 'Faturas' / 'fatura_antiga.PDF').unlink()
    (tree / 'novo_relatorio.txt').write_text('novo')

    index.build_index(tree, index_path)

    found, _ = _from_index(builder, index_path, query='relat')
    assert 'novo_relatorio.txt' in found
    found, _ = _from_index(builder, index_path, query='antiga')
    assert found == []
    # Uma ligação aberta antes da troca continua a ler o índice anterior, completo.
    assert old.execute("SELECT count(*) FROM entries WHERE name = 'fatura_antiga.PDF'").fetchone() == (1,)
    old.close()


# --- pesquisa -------------------------------------------------------------------


@pytest.mark.parametrize(
    'kwargs',
    [
        {'query': 'RELATORIO'},
        {'query': 'fatur'},
        {'query': 'fa'},
        {'query': 'relat*2026*.pdf'},
        {'query': '*.pdf'},
        {'query': '?atura*'},
        {'extensions': frozenset({'pdf'})},
        {'extensions': frozenset({'pdf', 'xlsx'}), 'query': 'a'},
        {'date_from': date(2026, 3, 1), 'date_to': date(2026, 3, 31)},
        {'date_to': date(2025, 12, 31)},
        {'query': 'relat', 'path': 'Relatórios'},
        {'query': 'pdf', 'path': 'Relatórios/sub'},
        {'query': 'segredo'},
        {'query': 'secreto'},
    ],
)
def test_index_matches_live_search(built, builder, index_path, kwargs):
    path = kwargs.pop('path', '')
    found, truncated = _from_index(builder, index_path, path=path, **kwargs)
    assert sorted(found) == _from_live(builder, path=path, **kwargs)
    assert not truncated


def test_index_orders_folders_first_then_by_name(built, builder, index_path):
    found, _ = _from_index(builder, index_path, query='r')
    assert found[:2] == ['Faturas', 'Relatórios']
    files = found[2:]
    assert files == sorted(files, key=lambda p: fs.normalize(p.rsplit('/', 1)[-1]))


def test_index_folder_scope_excludes_siblings_with_same_prefix(tree, builder, index_path):
    (tree / 'Faturas_old').mkdir()
    (tree / 'Faturas_old' / 'fatura_velha.pdf').write_text('x')
    index.build_index(tree, index_path)
    found, _ = _from_index(builder, index_path, path='Faturas', query='fatura')
    assert found == ['Faturas/Fatura_2026_03.pdf', 'Faturas/fatura_antiga.PDF']


def test_index_entries(built, builder, index_path):
    entries, _ = index.search_index(builder, index_path, '', _criteria(builder, query='Fatura_2026'), MANY)
    (pdf,) = entries
    assert pdf.parent == 'Faturas'
    assert pdf.ext == 'pdf'
    assert pdf.size == len('pdf')
    assert pdf.mtime.date() == date(2026, 3, 15)
    assert pdf.unc == '\\\\ndgfs01\\DATA$\\Faturas\\Fatura_2026_03.pdf'


def test_index_truncated(built, builder, index_path):
    found, truncated = _from_index(builder, index_path, max_results=1, extensions=frozenset({'pdf'}))
    assert len(found) == 1
    assert truncated


def test_index_query_with_quotes(built, builder, index_path):
    found, _ = _from_index(builder, index_path, query='"fatura"')
    assert found == []


# --- indexação periódica ----------------------------------------------------------


def _wait_for(condition) -> bool:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False


def test_indexer_builds_on_start(tree, index_path):
    indexer = index.Indexer(tree, index_path, timedelta(minutes=30))
    indexer.start()
    try:
        assert _wait_for(lambda: index.read_info(index_path) is not None and indexer.next_run is not None)
        assert not indexer.running
        assert indexer.last_error is None
    finally:
        indexer.stop()


def test_indexer_does_not_rebuild_fresh_index(built, tree, index_path):
    indexer = index.Indexer(tree, index_path, timedelta(minutes=30))
    assert indexer._seconds_until_due() > 0


def test_indexer_rebuilds_index_of_another_root(built, tree, index_path, tmp_path):
    other = tmp_path / 'outra'
    other.mkdir()
    indexer = index.Indexer(other, index_path, timedelta(minutes=30))
    assert indexer._seconds_until_due() == 0


def test_indexer_records_errors(tree, index_path, monkeypatch):
    def fail(*_args, **_kwargs):
        raise OSError('disco cheio')

    monkeypatch.setattr(index, 'build_index', fail)
    indexer = index.Indexer(tree, index_path, timedelta(minutes=30))
    assert indexer.run_once() is None
    assert indexer.last_error == 'OSError: disco cheio'
    assert not indexer.running
