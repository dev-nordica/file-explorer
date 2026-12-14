"""Índice e pesquisa no conteúdo dos ficheiros (`app.content`), com PDF verdadeiros gerados aqui."""

import os
import time
from dataclasses import replace
from datetime import date
from http import HTTPStatus
from pathlib import Path

import pytest

from app import blocked, config, content, fs, index
from tests.conftest import TZ, UNC


def make_pdf(path: Path, text: str | None = None) -> Path:
    """Escreve um PDF de uma página (com `text`, ou sem texto nenhum, como uma digitalização)."""
    escaped = (text or '').replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
    stream = f'BT /F1 14 Tf 40 700 Td ({escaped}) Tj ET' if text else ''
    objects = [
        '<< /Type /Catalog /Pages 2 0 R >>',
        '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R '
        '/Resources << /Font << /F1 5 0 R >> >> >>',
        f'<< /Length {len(stream.encode("latin-1"))} >>\nstream\n{stream}\nendstream',
        '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>',
    ]
    data = b'%PDF-1.4\n'
    offsets = []
    for n, body in enumerate(objects, 1):
        offsets.append(len(data))
        data += f'{n} 0 obj\n{body}\nendobj\n'.encode('latin-1')
    xref = len(data)
    data += f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n'.encode()
    data += ''.join(f'{o:010d} 00000 n \n' for o in offsets).encode()
    data += f'trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


VENDAS = 'Relatório de vendas de Viana do Castelo em 2026'


@pytest.fixture
def docs(tmp_path: Path) -> Path:
    """Partilha de teste com PDF de vários tipos."""
    root = tmp_path / 'partilha'
    make_pdf(root / 'Comercial' / 'vendas.pdf', VENDAS)
    make_pdf(root / 'Comercial' / 'sub' / 'contrato.pdf', 'Contrato de fornecimento de azeite (anexo III)')
    make_pdf(root / 'Comercial' / 'digitalizado.pdf')
    make_pdf(root / 'Qualidade' / 'auditoria.pdf', 'Auditoria interna: vendas e qualidade')
    (root / 'Qualidade' / 'danificado.pdf').write_bytes(b'isto nao e um pdf')
    (root / 'Qualidade' / 'notas.txt').write_text('vendas em texto simples')
    big = make_pdf(root / 'Grande' / 'grande.pdf', 'vendas grandes')
    with big.open('ab') as f:
        f.write(b'\0' * 4096)
    old = date(2020, 1, 15)
    stamp = time.mktime(old.timetuple())
    os.utime(root / 'Qualidade' / 'auditoria.pdf', (stamp, stamp))
    return root


@pytest.fixture
def settings(docs: Path, tmp_path: Path) -> content.ContentSettings:
    index_path = tmp_path / 'var' / 'index.db'
    index.build_index(docs, index_path)
    return content.ContentSettings(
        root=docs,
        index_path=index_path,
        content_path=tmp_path / 'var' / 'content.db',
        types=('pdf',),
        max_bytes=4000,
        max_chars=10_000,
        timeout=20,
    )


@pytest.fixture
def extractor():
    ex = content.Extractor(max_chars=10_000, timeout=20)
    yield ex
    ex.close()


@pytest.fixture
def indexed(settings, extractor) -> dict[str, int]:
    return content.update_content_index(settings, extractor)


def _builder(settings, blocklist=blocked.EMPTY) -> fs.EntryBuilder:
    return fs.EntryBuilder(root=settings.root, unc_prefix=UNC, tz=TZ, blocked=blocklist)


def _search(settings, query, path='', blocklist=blocked.EMPTY, max_results=100, **kwargs):
    criteria = fs.SearchCriteria(query=query, tz=TZ, **kwargs)
    entries, _ = content.search_content(_builder(settings, blocklist), settings, path, criteria, max_results)
    return [e.path for e in entries], entries


# --- extração ----------------------------------------------------------------------------


def test_extract_pdf_reads_text_with_accents(docs):
    status, text = content.extract_pdf(str(docs / 'Comercial' / 'vendas.pdf'), 10_000)
    assert status == 'ok'
    assert text == VENDAS


def test_extract_pdf_without_text_or_broken(docs):
    assert content.extract_pdf(str(docs / 'Comercial' / 'digitalizado.pdf'), 10_000) == ('empty', '')
    assert content.extract_pdf(str(docs / 'Qualidade' / 'danificado.pdf'), 10_000)[0] == 'error'


def test_extract_pdf_respects_max_chars(docs):
    assert content.extract_pdf(str(docs / 'Comercial' / 'vendas.pdf'), 25) == ('ok', VENDAS[:25])


def test_extractor_runs_in_child_process(docs, extractor):
    assert extractor.extract(str(docs / 'Comercial' / 'vendas.pdf'), 'pdf') == ('ok', VENDAS)
    assert extractor._process.pid != os.getpid()
    assert extractor.extract(str(docs / 'nao-existe.pdf'), 'pdf')[0] == 'error'


def test_extractor_reports_unreadable_files(docs, extractor, is_root):
    if is_root:
        pytest.skip('como root as permissões não se aplicam')
    target = docs / 'Comercial' / 'vendas.pdf'
    target.chmod(0)
    try:
        assert extractor.extract(str(target), 'pdf') == ('denied', '')
    finally:
        target.chmod(0o644)


def test_extractor_gives_up_on_stuck_file_and_recovers(docs, tmp_path):
    stuck = tmp_path / 'encravado.pdf'
    os.mkfifo(stuck)  # abrir um FIFO sem quem escreva fica parado: simula um ficheiro que encrava a leitura
    ex = content.Extractor(max_chars=1000, timeout=2)
    try:
        status, message = ex.extract(str(stuck), 'pdf')
        assert status == 'error'
        assert 'demorou' in message
        assert ex.extract(str(docs / 'Comercial' / 'vendas.pdf'), 'pdf') == ('ok', VENDAS)  # processo novo
    finally:
        ex.close()


# --- índice incremental ----------------------------------------------------------------------


def test_update_counts_by_status(indexed, settings):
    assert indexed == {'ok': 3, 'empty': 1, 'denied': 0, 'too_big': 1, 'error': 1, 'removed': 0}
    assert content.content_stats(settings.content_path) == {'ok': 3, 'empty': 1, 'too_big': 1, 'error': 1}


def test_update_reads_only_new_or_changed_files(indexed, settings, extractor, docs):
    progress = content.Progress()
    again = content.update_content_index(settings, extractor, progress=progress)
    assert sum(again.values()) == 0
    assert (progress.total, progress.pending) == (6, 0)

    make_pdf(docs / 'Comercial' / 'vendas.pdf', 'Novo texto sobre exportações')  # outro tamanho
    (docs / 'Comercial' / 'sub' / 'contrato.pdf').unlink()
    index.build_index(docs, settings.index_path)
    changed = content.update_content_index(settings, extractor)
    assert changed['ok'] == 1
    assert changed['removed'] == 1
    assert _search(settings, 'exportacoes')[0] == ['Comercial/vendas.pdf']
    assert _search(settings, 'Viana')[0] == []
    assert _search(settings, 'azeite')[0] == []


def test_update_without_name_index_does_nothing(tmp_path, extractor):
    settings = content.ContentSettings(
        tmp_path, tmp_path / 'index.db', tmp_path / 'content.db', ('pdf',), 10**6, 1000, 10
    )
    assert sum(content.update_content_index(settings, extractor).values()) == 0
    assert not settings.content_path.exists()


def test_update_and_search_ignore_name_index_of_another_root(indexed, settings, extractor, docs):
    other = replace(settings, root=docs / 'Comercial')
    assert sum(content.update_content_index(other, extractor).values()) == 0
    criteria = fs.SearchCriteria(query='vendas', tz=TZ)
    assert content.search_content(_builder(other), other, '', criteria, 10) == ([], False)
    assert content.content_stats(settings.content_path)['ok'] == 3  # noqa: PLR2004 — nada foi apagado


def test_update_is_exclusive(settings, extractor):
    with index._exclusive(settings.content_path), pytest.raises(index.IndexBusyError):
        content.update_content_index(settings, extractor)


def test_unknown_content_types_are_ignored():
    assert content.supported_types(('pdf', 'docx')) == ('pdf',)


# --- pesquisa ---------------------------------------------------------------------------------


def test_fts_query():
    assert content.fts_query('Relatório  vendas-2026') == '"relatorio"* "vendas"* "2026"*'
    assert not content.fts_query('*.pdf')
    assert not content.fts_query('  ')
    assert content.fts_query('"aspas" AND OR') == '"aspas"* "and"* "or"*'


@pytest.mark.usefixtures('indexed')
def test_search_finds_words_without_accents_or_case_and_by_prefix(settings):
    assert _search(settings, 'relatorio')[0] == ['Comercial/vendas.pdf']
    assert _search(settings, 'VIANA cast')[0] == ['Comercial/vendas.pdf']
    assert sorted(_search(settings, 'vendas')[0]) == ['Comercial/vendas.pdf', 'Qualidade/auditoria.pdf']
    assert _search(settings, 'vendas azeite')[0] == []  # todas as palavras


@pytest.mark.usefixtures('indexed')
def test_search_snippet_marks_the_words(settings):
    _, entries = _search(settings, 'azeite')
    start, end = content.HIGHLIGHT
    assert f'{start}azeite{end}' in entries[0].snippet
    assert entries[0].name == 'contrato.pdf'
    assert entries[0].unc == UNC + '\\Comercial\\sub\\contrato.pdf'


@pytest.mark.usefixtures('indexed')
def test_search_applies_folder_type_and_date_filters(settings):
    assert _search(settings, 'vendas', path='Qualidade')[0] == ['Qualidade/auditoria.pdf']
    assert _search(settings, 'vendas', path='Comer')[0] == []  # pasta, não prefixo
    assert _search(settings, 'vendas', extensions=frozenset({'docx'}))[0] == []
    assert _search(settings, 'vendas', date_to=date(2021, 1, 1))[0] == ['Qualidade/auditoria.pdf']


@pytest.mark.usefixtures('indexed')
def test_search_ignores_patterns_and_respects_blocked_folders(settings, tmp_path):
    assert _search(settings, '*.pdf')[0] == []
    rules = tmp_path / 'blocked.json'
    rules.write_text('{"global": ["Qualidade"]}')
    assert _search(settings, 'vendas', blocklist=blocked.load(rules))[0] == ['Comercial/vendas.pdf']


@pytest.mark.usefixtures('indexed')
def test_search_limit(settings):
    criteria = fs.SearchCriteria(query='vendas', tz=TZ)
    entries, truncated = content.search_content(_builder(settings), settings, '', criteria, 1)
    assert len(entries) == 1
    assert truncated


@pytest.mark.usefixtures('indexed')
def test_search_excludes_paths_already_found(settings):
    criteria = fs.SearchCriteria(query='vendas', tz=TZ)
    entries, truncated = content.search_content(
        _builder(settings), settings, '', criteria, 1, exclude=frozenset({'Comercial/vendas.pdf'})
    )
    assert [e.path for e in entries] == ['Qualidade/auditoria.pdf']
    assert not truncated


def test_search_without_content_index(settings):
    assert _search(settings, 'vendas') == ([], [])


# --- API ---------------------------------------------------------------------------------------


@pytest.fixture
def content_client(client, docs, settings, indexed, monkeypatch):
    monkeypatch.setattr(config, 'ROOT_DIR', docs)
    monkeypatch.setattr(config, 'INDEX_PATH', settings.index_path)
    monkeypatch.setattr(config, 'CONTENT_INDEX_PATH', settings.content_path)
    return client


def _items(response):
    import json  # noqa: PLC0415

    lines = [json.loads(line) for line in response.text.splitlines()]
    return [line for line in lines if line['type'] == 'item'], lines[-1]


def test_api_search_lists_name_matches_then_content_matches(content_client):
    response = content_client.get('/api/search', params={'q': 'vendas'})
    assert response.status_code == HTTPStatus.OK
    items, end = _items(response)
    assert [i['path'] for i in items][:1] == ['Comercial/vendas.pdf']  # pelo nome, sem excerto
    assert items[0]['snippet'] is None
    by_content = [i for i in items if i['snippet']]
    assert [i['path'] for i in by_content] == ['Qualidade/auditoria.pdf']
    assert end['count'] == len(items)


def test_api_live_search_does_not_read_content(content_client):
    items, _ = _items(content_client.get('/api/search', params={'q': 'azeite', 'live': 'true'}))
    assert items == []


def test_api_status_reports_content(content_client):
    status = content_client.get('/api/index/status').json()
    assert status['content_types'] == ['pdf']
    assert status['content_files'] == 3  # noqa: PLR2004
    assert status['content_without_text'] == 1
    assert status['content_unreadable'] == 2  # noqa: PLR2004


def test_content_indexer_run_once(settings):
    indexer = content.ContentIndexer(settings)
    counts = indexer.run_once()
    assert counts['ok'] == 3  # noqa: PLR2004
    assert indexer.last_run is not None
    assert not indexer.running
    assert indexer.progress.pending == 0
