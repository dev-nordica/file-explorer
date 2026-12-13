"""Testes do endpoint de estado e da interface web."""

from http import HTTPStatus


def test_health(client):
    response = client.get('/api/health')
    assert response.status_code == HTTPStatus.OK
    assert response.json() == {'status': 'ok'}


def test_root_serves_interface(client):
    response = client.get('/')
    assert response.status_code == HTTPStatus.OK
    assert response.headers['content-type'].startswith('text/html')
    assert response.headers['cache-control'] == 'no-cache'
    assert '/static/app.js' in response.text


def test_static_files(client):
    for name, media_type in [('app.js', 'text/javascript'), ('app.css', 'text/css')]:
        response = client.get(f'/static/{name}')
        assert response.status_code == HTTPStatus.OK
        assert response.headers['content-type'].startswith(media_type)
        assert response.headers['cache-control'] == 'no-cache'


def test_static_does_not_leave_its_folder(client):
    assert client.get('/static/../app/config.py').status_code == HTTPStatus.NOT_FOUND
