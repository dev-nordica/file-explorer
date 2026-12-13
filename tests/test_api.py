"""Testes dos endpoints."""

import json
from http import HTTPStatus

import pytest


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
