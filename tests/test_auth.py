"""Testes do login: sessão assinada, utilizador de teste, limite de tentativas e proteção das rotas."""

from http import HTTPStatus

import pytest

from app import auth, config
from tests.conftest import TEST_PASSWORD, TEST_USER

SECRET = 'segredo'
HOUR = 3600
USER = auth.User('jose', 'José')


# --- sessão -----------------------------------------------------------------------


def test_session_round_trip():
    token = auth.create_session(USER, SECRET, HOUR, now=1000)
    assert auth.read_session(token, SECRET, now=1000 + HOUR - 1) == USER


@pytest.mark.parametrize(
    ('mutate', 'secret', 'now'),
    [
        (lambda t: t, SECRET, 1000 + HOUR + 1),  # expirou
        (lambda t: t, 'outra-chave', 1000),  # outra SECRET_KEY
        (lambda t: t[:-2] + ('AA' if not t.endswith('AA') else 'BB'), SECRET, 1000),  # assinatura alterada
        (lambda t: 'eyJ1IjoiYWRtaW4ifQ' + t[t.index('.') :], SECRET, 1000),  # dados trocados
        (lambda _t: 'lixo', SECRET, 1000),
        (lambda _t: '', SECRET, 1000),
        (lambda t: t, '', 1000),  # sem SECRET_KEY ninguém entra
    ],
)
def test_session_rejected(mutate, secret, now):
    token = mutate(auth.create_session(USER, SECRET, HOUR, now=1000))
    assert auth.read_session(token, secret, now=now) is None


# --- utilizador de teste ------------------------------------------------------------


def test_mock_authenticator():
    mock = auth.MockAuthenticator('teste', 'segredo123')
    assert mock.authenticate(' Teste ', 'segredo123') == auth.User('teste', 'Utilizador de teste')
    assert mock.authenticate('teste', 'Segredo123') is None
    assert mock.authenticate('outro', 'segredo123') is None


def test_mock_authenticator_without_configuration_lets_nobody_in():
    assert auth.MockAuthenticator('', '').authenticate('', '') is None
    assert auth.MockAuthenticator('teste', '').authenticate('teste', '') is None


# --- limite de tentativas -------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_limiter_blocks_after_failures_and_releases_after_window():
    clock = Clock()
    limiter = auth.LoginLimiter(max_failures=3, window=60, clock=clock)
    for _ in range(3):
        assert limiter.retry_after('1.1.1.1', 'Teste') == 0
        limiter.failure('1.1.1.1', 'teste')
    assert limiter.retry_after('1.1.1.1', 'TESTE') > 0
    assert limiter.retry_after('2.2.2.2', 'teste') == 0  # outro endereço
    assert limiter.retry_after('1.1.1.1', 'outro') == 0  # outro utilizador
    clock.now = 61
    assert limiter.retry_after('1.1.1.1', 'teste') == 0


def test_limiter_success_clears_failures():
    limiter = auth.LoginLimiter(max_failures=2, window=60, clock=Clock())
    limiter.failure('ip', 'teste')
    limiter.success('ip', 'teste')
    limiter.failure('ip', 'teste')
    assert limiter.retry_after('ip', 'teste') == 0


# --- API --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    'path', ['/api/list', '/api/tree', '/api/search?q=fatura', '/api/index/status', '/api/auth/me']
)
def test_api_requires_session(anon_client, path):
    response = anon_client.get(path)
    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert 'Entre de novo' in response.json()['detail']


def test_download_requires_session(anon_client):
    response = anon_client.get('/api/download', params={'path': 'raiz.txt'})
    assert response.status_code == HTTPStatus.UNAUTHORIZED


@pytest.mark.parametrize('path', ['/', '/docs', '/openapi.json'])
def test_pages_redirect_to_login(anon_client, path):
    response = anon_client.get(path, follow_redirects=False)
    assert response.status_code == HTTPStatus.SEE_OTHER
    assert response.headers['location'] == '/login'


@pytest.mark.parametrize('path', ['/login', '/api/health', '/static/app.css', '/static/login.js'])
def test_public_paths(anon_client, path):
    assert anon_client.get(path).status_code == HTTPStatus.OK


def test_login_sets_secure_session_cookie(anon_client, monkeypatch):
    monkeypatch.setattr(config, 'COOKIE_SECURE', True)
    response = anon_client.post('/api/auth/login', json={'username': TEST_USER, 'password': TEST_PASSWORD})
    assert response.status_code == HTTPStatus.OK
    assert response.json() == {'username': TEST_USER, 'full_name': 'Utilizador de teste'}
    cookie = response.headers['set-cookie']
    assert cookie.startswith(f'{auth.COOKIE_NAME}=')
    for attribute in ('HttpOnly', 'Secure', 'SameSite=lax', f'Max-Age={config.SESSION_HOURS * HOUR}', 'Path=/'):
        assert attribute in cookie


def test_login_then_me_then_logout(anon_client):
    anon_client.post('/api/auth/login', json={'username': TEST_USER, 'password': TEST_PASSWORD})
    assert anon_client.get('/api/auth/me').json()['username'] == TEST_USER
    assert anon_client.get('/login', follow_redirects=False).headers['location'] == '/'
    assert anon_client.post('/api/auth/logout').status_code == HTTPStatus.NO_CONTENT
    assert anon_client.get('/api/auth/me').status_code == HTTPStatus.UNAUTHORIZED


def test_login_wrong_password(anon_client):
    response = anon_client.post('/api/auth/login', json={'username': TEST_USER, 'password': 'errada'})
    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert response.json()['detail'] == 'Utilizador ou palavra-passe incorretos.'
    assert auth.COOKIE_NAME not in response.cookies


def test_login_is_rate_limited(anon_client):
    for _ in range(5):
        anon_client.post('/api/auth/login', json={'username': TEST_USER, 'password': 'errada'})
    response = anon_client.post('/api/auth/login', json={'username': TEST_USER, 'password': TEST_PASSWORD})
    assert response.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert int(response.headers['retry-after']) > 0


def test_login_without_secret_key_is_refused(anon_client, monkeypatch):
    monkeypatch.setattr(config, 'SECRET_KEY', '')
    response = anon_client.post('/api/auth/login', json={'username': TEST_USER, 'password': TEST_PASSWORD})
    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE


def test_login_validates_input(anon_client):
    response = anon_client.post('/api/auth/login', json={'username': 'x', 'password': ''})
    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
