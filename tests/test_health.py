"""Testes do endpoint de estado."""

from http import HTTPStatus

HTTP_OK = 200


def test_health(client):
    response = client.get('/api/health')
    assert response.status_code == HTTP_OK
    assert response.json() == {'status': 'ok'}


def test_root_redirects_to_docs(client):
    response = client.get('/', follow_redirects=False)
    assert response.status_code == HTTPStatus.TEMPORARY_REDIRECT
    assert response.headers['location'] == '/docs'
