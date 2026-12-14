"""Testes dos endpoints."""

import json
from http import HTTPStatus

import pytest

from app import config, fs, index


def _lines(response):
    return [json.loads(line) for line in response.text.splitlines() if line]


# --- tree / list --------------------------------------------------------------


def test_tree_root(client):
    response = client.get('/api/tree')
    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert not body['path']
    assert [e['name'] for e in body['entries']] == ['Faturas', 'Relatórios', 'sem_acesso']


def test_list_folder_with_backslashes(client):
    response = client.get('/api/list', params={'path': '\\Relatórios'})
    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body['path'] == 'Relatórios'
    assert body['unc'] == '\\\\ndgfs01\\DATA$\\Relatórios'
    assert [e['name'] for e in body['entries']] == ['sub', 'relatório anual 2026.docx']


@pytest.mark.parametrize('path', ['../fora', 'atalho', 'nao_existe'])
def test_list_outside_or_missing_is_404(client, path):
    assert client.get('/api/list', params={'path': path}).status_code == HTTPStatus.NOT_FOUND


def test_list_file_is_400(client):
    assert client.get('/api/list', params={'path': 'raiz.txt'}).status_code == HTTPStatus.BAD_REQUEST


def test_list_without_permission_is_403(client, is_root):
    if is_root:
        pytest.skip('como root as permissões não se aplicam')
    assert client.get('/api/list', params={'path': 'sem_acesso'}).status_code == HTTPStatus.FORBIDDEN


# --- search -------------------------------------------------------------------


def test_search_streams_items_and_summary(client):
    response = client.get('/api/search', params={'q': 'fatura', 'ext': 'pdf'})
    assert response.status_code == HTTPStatus.OK
    assert response.headers['content-type'].startswith('application/x-ndjson')
    lines = _lines(response)
    items = [line for line in lines if line['type'] == 'item']
    assert sorted(i['name'] for i in items) == ['Fatura_2026_03.pdf', 'fatura_antiga.PDF']
    end = lines[-1]
    assert end['type'] == 'end'
    assert end['count'] == len(items)
    assert not end['truncated']


def test_search_repeated_ext_and_dates(client):
    params = [('ext', 'pdf'), ('ext', 'xlsx'), ('from', '2026-03-01'), ('to', '2026-03-31'), ('path', 'Faturas')]
    lines = _lines(client.get('/api/search', params=params))
    assert sorted(i['name'] for i in lines if i['type'] == 'item') == ['Fatura_2026_03.pdf', 'resumo.xlsx']


def test_search_limit(client):
    end = _lines(client.get('/api/search', params={'ext': 'pdf', 'limit': 1}))[-1]
    assert end['count'] == 1
    assert end['truncated']


@pytest.mark.parametrize(
    'params',
    [{}, {'q': '  '}, {'q': 'a', 'from': '2026-02-01', 'to': '2026-01-01'}, {'q': 'a', 'path': 'raiz.txt'}],
)
def test_search_bad_request(client, params):
    assert client.get('/api/search', params=params).status_code == HTTPStatus.BAD_REQUEST


def test_search_outside_root_is_404(client):
    assert client.get('/api/search', params={'q': 'a', 'path': '../fora'}).status_code == HTTPStatus.NOT_FOUND


# --- download -----------------------------------------------------------------


def test_download(client):
    response = client.get('/api/download', params={'path': 'raiz.txt'})
    assert response.status_code == HTTPStatus.OK
    assert response.text == 'olá'
    assert response.headers['content-disposition'].startswith('attachment')


def test_download_non_ascii_name(client):
    response = client.get('/api/download', params={'path': 'Relatórios/relatório anual 2026.docx'})
    assert response.status_code == HTTPStatus.OK
    assert "filename*=utf-8''relat%C3%B3rio" in response.headers['content-disposition']


@pytest.mark.parametrize(
    ('path', 'expected'),
    [
        ('../fora/segredo.pdf', HTTPStatus.NOT_FOUND),
        ('atalho/segredo.pdf', HTTPStatus.NOT_FOUND),
        ('Faturas', HTTPStatus.BAD_REQUEST),
    ],
)
def test_download_errors(client, path, expected):
    assert client.get('/api/download', params={'path': path}).status_code == expected


def test_download_requires_path(client):
    assert client.get('/api/download').status_code == HTTPStatus.UNPROCESSABLE_ENTITY


# --- índice -------------------------------------------------------------------


def _build(tree):
    return index.build_index(tree, config.INDEX_PATH)


def test_search_without_index_falls_back_to_live(client):
    end = _lines(client.get('/api/search', params={'q': 'fatura'}))[-1]
    assert end['source'] == 'live'
    assert end['reason']
    assert end['index_built_at'] is None


def test_search_uses_index_when_available(client, tree):
    _build(tree)
    lines = _lines(client.get('/api/search', params={'q': 'fatur'}))
    end = lines[-1]
    assert end['source'] == 'index'
    assert end['index_built_at']
    items = lines[:-1]
    assert items[0]['name'] == 'Faturas'
    assert items[0]['is_dir']
    assert end['count'] == len(items)


def test_search_live_param_skips_index(client, tree):
    _build(tree)
    end = _lines(client.get('/api/search', params={'q': 'fatura', 'live': 'true'}))[-1]
    assert end['source'] == 'live'
    assert end['reason'] is None


def test_search_index_with_path(client, tree):
    _build(tree)
    lines = _lines(client.get('/api/search', params={'q': 'relat', 'path': '\\Relatórios\\'}))
    assert sorted(i['path'] for i in lines[:-1]) == [
        'Relatórios/relatório anual 2026.docx',
        'Relatórios/sub/relatorio_2026_final.pdf',
    ]


def test_index_status_without_index(client):
    body = client.get('/api/index/status').json()
    assert body['available'] is False
    assert body['enabled'] is False
    assert body['running'] is False


def test_index_status_with_index(client, tree):
    info = _build(tree)
    body = client.get('/api/index/status').json()
    assert body['available'] is True
    assert body['files'] == info.files
    assert body['folders'] == info.folders
    assert body['age_minutes'] is not None


def test_download_head_checks_without_body(client):
    response = client.head('/api/download', params={'path': 'raiz.txt'})
    assert response.status_code == HTTPStatus.OK
    assert not response.content
    assert client.head('/api/download', params={'path': 'nao_existe.pdf'}).status_code == HTTPStatus.NOT_FOUND


def test_file_types_come_from_configuration(client, monkeypatch):
    monkeypatch.setattr(config, 'FILE_TYPES', 'PDF=pdf; Desenhos = .DWG, dxf ,dwg;Vazio=;=txt')
    assert client.get('/api/file-types').json() == [
        {'label': 'PDF', 'extensions': ['pdf']},
        {'label': 'Desenhos', 'extensions': ['dwg', 'dxf']},
    ]


def test_default_file_types_keep_the_menu():
    labels = [t.label for t in fs.parse_file_types(config.DEFAULT_FILE_TYPES)]
    assert labels == ['PDF', 'Word', 'Excel', 'PowerPoint', 'Imagens', 'Email', 'Compactados', 'Texto']


def test_index_of_another_root_is_not_used(client, tree):
    """Com `ROOT_DIR` mudado, o índice antigo tem caminhos de outra raiz: a pesquisa vai às pastas no momento."""
    index.build_index(tree / 'Comercial', config.INDEX_PATH)
    lines = [json.loads(line) for line in client.get('/api/search', params={'q': 'a'}).text.splitlines()]
    assert lines[-1]['source'] == 'live'
    assert lines[-1]['reason'] == 'índice ainda não disponível'
    assert client.get('/api/index/status').json()['available'] is False
