"""Testes das pastas proibidas: leitura do JSON, regras e efeito na listagem, pesquisa, índice e API."""

import json
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path

import pytest

from app import blocked, fs, index

MANY = 1000


def _write(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


def _blocklist(*entries: str) -> blocked.Blocklist:
    return blocked.parse({'global': list(entries)})


def _with_blocklist(builder: fs.EntryBuilder, *entries: str) -> fs.EntryBuilder:
    return fs.EntryBuilder(builder.root, builder.unc_prefix, builder.tz, _blocklist(*entries))


def _live(builder, **kwargs) -> list[str]:
    criteria = fs.SearchCriteria(tz=builder.tz, **kwargs)
    return sorted(e.path for e in fs.search(builder, '', criteria, fs.SearchLimits(MANY, 60.0)))


# --- ficheiro e regras ------------------------------------------------------------


def test_missing_or_empty_file_blocks_nothing(tmp_path):
    assert blocked.load(tmp_path / 'nao_existe.json') == blocked.EMPTY
    empty = tmp_path / 'vazio.json'
    empty.write_text('  \n')
    assert blocked.load(empty) == blocked.EMPTY
    assert blocked.load(_write(tmp_path / 'sem_global.json', {})) == blocked.EMPTY
    assert not blocked.EMPTY
    assert not blocked.EMPTY.signature


@pytest.mark.parametrize('content', ['{"global": ["RH"', '["RH"]', '{"global": "RH"}', '{"global": [1]}'])
def test_invalid_file_raises(tmp_path, content):
    path = tmp_path / 'mau.json'
    path.write_text(content)
    with pytest.raises(blocked.BlocklistError):
        blocked.load(path)


def test_parse_separates_names_and_paths():
    rules = _blocklist('Recursos Humanos', ' \\CORREIO\\Administração\\ ', '*Confidencial*', '', '_x')
    assert rules.names == {'recursos humanos', '*confidencial*', '_x'}
    assert rules.paths == {'correio/administracao'}


def test_file_is_reloaded_when_it_changes(tmp_path):
    path = _write(tmp_path / 'blocked.json', {'global': ['RH']})
    assert blocked.load(path).names == {'rh'}
    _write(path, {'global': ['RH', 'Contabilidade']})
    assert blocked.load(path).names == {'rh', 'contabilidade'}


@pytest.mark.parametrize(
    ('rel', 'is_dir', 'expected'),
    [
        ('RH', True, True),
        ('Departamentos/rh', True, True),
        ('Departamentos/RH/folha.xlsx', False, True),
        ('Departamentos/RH.xlsx', False, False),  # um ficheiro não é bloqueado pelo próprio nome
        ('Departamentos/RHumanos', True, False),
        ('Dados CONFIDENCIAIS', True, True),
        ('Correio/Administração', True, True),
        ('correio/administracao/sub/a.pdf', False, True),
        ('Outro/Correio/Administracao', True, False),  # caminho: só a partir da raiz
        ('', True, False),
    ],
)
def test_blocks(rel, is_dir, expected):
    rules = _blocklist('rh', '*confidencia*', 'Correio/Administracao')
    assert rules.blocks(rel, is_dir=is_dir) is expected


# --- sistema de ficheiros -------------------------------------------------------------


def test_list_and_tree_hide_blocked_folders(builder):
    hidden = _with_blocklist(builder, 'faturas')
    assert 'Faturas' not in [e.name for e in fs.list_folder(hidden, '').entries]
    assert 'Faturas' not in [e.name for e in fs.list_folder(hidden, '', dirs_only=True).entries]
    assert 'Faturas' in [e.name for e in fs.list_folder(builder, '').entries]


@pytest.mark.parametrize('path', ['Faturas', 'faturas/', 'Faturas/Fatura_2026_03.pdf'])
def test_blocked_paths_are_not_found(builder, path):
    hidden = _with_blocklist(builder, 'Faturas')
    with pytest.raises(fs.PathNotFoundError):
        fs.resolve_path(hidden.root, path, hidden.blocked)


def test_blocked_file_cannot_be_opened(builder):
    hidden = _with_blocklist(builder, 'Relatórios/sub')
    with pytest.raises(fs.PathNotFoundError):
        fs.open_file(hidden.root, 'Relatórios/sub/relatorio_2026_final.pdf', hidden.blocked)
    assert fs.open_file(hidden.root, 'Relatórios/relatório anual 2026.docx', hidden.blocked).is_file()


def test_live_search_skips_blocked_folders(builder):
    assert _live(_with_blocklist(builder, 'sub'), query='relat') == [
        'Relatórios',
        'Relatórios/relatório anual 2026.docx',
    ]
    assert _live(_with_blocklist(builder, 'relatorios'), query='relat') == []


# --- índice ---------------------------------------------------------------------------


def test_index_excludes_blocked_folders(builder, tree, tmp_path):
    index_path = tmp_path / 'var' / 'index.db'
    rules = _blocklist('Faturas')
    info = index.build_index(tree, index_path, blocklist=rules)
    assert info.blocked == rules.signature
    assert index.read_info(index_path).blocked == rules.signature
    criteria = fs.SearchCriteria(query='fatura', tz=builder.tz)
    entries, _ = index.search_index(builder, index_path, '', criteria, MANY)
    assert entries == []


def test_index_search_filters_folders_blocked_after_build(builder, tree, tmp_path):
    index_path = tmp_path / 'var' / 'index.db'
    index.build_index(tree, index_path)
    criteria = fs.SearchCriteria(query='fatura', tz=builder.tz)
    entries, _ = index.search_index(_with_blocklist(builder, 'Faturas'), index_path, '', criteria, MANY)
    assert entries == []


def test_indexer_rebuilds_when_blocklist_changes(tree, tmp_path):
    index_path = tmp_path / 'var' / 'index.db'
    index.build_index(tree, index_path)
    rules = blocked.EMPTY
    indexer = index.Indexer(tree, index_path, timedelta(minutes=30), lambda: rules)
    assert indexer._seconds_until_due() > 0
    rules = _blocklist('Faturas')
    assert indexer._seconds_until_due() == 0
    indexer.run_once()
    assert index.read_info(index_path).blocked == rules.signature
    assert indexer._seconds_until_due() > 0


def test_indexer_does_not_build_with_invalid_blocklist(tree, tmp_path):
    def invalid() -> blocked.Blocklist:
        raise blocked.BlocklistError('mau')

    index_path = tmp_path / 'var' / 'index.db'
    indexer = index.Indexer(tree, index_path, timedelta(minutes=30), invalid)
    assert indexer.run_once() is None
    assert indexer.last_error == 'BlocklistError: mau'
    assert not index_path.exists()


# --- API --------------------------------------------------------------------------------


def _lines(response) -> list[dict]:
    return [json.loads(line) for line in response.text.splitlines()]


def test_api_hides_blocked_folders(client, tree):
    _write(tree.parent / 'blocked.json', {'global': ['faturas']})
    names = [e['name'] for e in client.get('/api/list').json()['entries']]
    assert 'Faturas' not in names
    assert 'Relatórios' in names
    assert client.get('/api/list', params={'path': 'Faturas'}).status_code == HTTPStatus.NOT_FOUND
    download = client.get('/api/download', params={'path': 'Faturas/Fatura_2026_03.pdf'})
    assert download.status_code == HTTPStatus.NOT_FOUND
    assert client.get('/api/search', params={'q': 'fatura', 'path': 'Faturas'}).status_code == HTTPStatus.NOT_FOUND
    for live in ('false', 'true'):
        end = _lines(client.get('/api/search', params={'q': 'fatura', 'live': live}))[-1]
        assert end['count'] == 0


def test_api_invalid_blocklist_returns_503(client, tree):
    (tree.parent / 'blocked.json').write_text('{"global": [')
    response = client.get('/api/list')
    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert 'pastas proibidas' in response.json()['detail']
