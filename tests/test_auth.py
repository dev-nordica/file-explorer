"""Testes do login: sessão assinada, utilizador de teste, limite de tentativas e proteção das rotas."""

import json
from http import HTTPStatus

import pytest

from app import ad, auth, config, main
from tests.conftest import TEST_PASSWORD, TEST_USER, TEST_USER_NORDIGAL

SECRET = 'segredo'
HOUR = 3600
USER = auth.User('jose', 'José', 'nordigal')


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


def test_session_without_company_uses_default():
    """Sessões abertas antes de haver empresa continuam válidas, com a empresa por omissão."""
    payload = auth._b64(json.dumps({'u': 'jose', 'n': 'José', 'exp': 9999999999}).encode())
    token = f'{payload}.{auth._sign(payload, SECRET)}'
    assert auth.read_session(token, SECRET) == auth.User('jose', 'José', auth.DEFAULT_COMPANY)


@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        ('nordigal', 'nordigal'),
        (' Nordigal ', 'nordigal'),
        ('ica', 'ica'),
        ('outra', 'ica'),
        ('', 'ica'),
        (None, 'ica'),
    ],
)
def test_normalize_company(value, expected):
    assert auth.normalize_company(value) == expected


# --- utilizador de teste ------------------------------------------------------------


def _mock(text: str = 'teste:ica:segredo123;outro:nordigal:a:b') -> auth.MockAuthenticator:
    return auth.MockAuthenticator(auth.parse_mock_users(text))


def test_mock_authenticator():
    mock = _mock()
    assert mock.authenticate(' Teste ', 'segredo123') == auth.User('teste', 'Teste ICA', 'ica')
    assert mock.authenticate('outro', 'a:b') == auth.User('outro', 'Teste Nordigal', 'nordigal')
    assert mock.authenticate('teste', 'Segredo123') is None
    assert mock.authenticate('teste', 'a:b') is None  # palavra-passe de outro utilizador
    assert mock.authenticate('ninguem', 'segredo123') is None


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('', ()),
        ('a:ica:x', (auth.MockUser('a', 'x', 'ica'),)),
        (' a : nordigal :x ; b:outra:y;', (auth.MockUser('a', 'x', 'nordigal'), auth.MockUser('b', 'y', 'ica'))),
        ('a:ica:;:ica:x;so-nome', ()),  # sem palavra-passe, sem utilizador, incompleto
    ],
)
def test_parse_mock_users(text, expected):
    assert auth.parse_mock_users(text) == expected


def test_mock_authenticator_without_users_lets_nobody_in():
    assert _mock('').authenticate('', '') is None
    assert _mock('teste:ica:').authenticate('teste', '') is None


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
    assert limiter.retry_after('2.2.2.2', 'teste') > 0  # conta por conta, de qualquer endereço
    assert limiter.retry_after('1.1.1.1', 'PSM\\teste') > 0  # a mesma conta escrita de outra forma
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


@pytest.mark.parametrize(
    'path',
    [
        '/login',
        '/api/health',
        '/static/app.css',
        '/static/login.js',
        '/static/theme.js',
        '/static/brand/ica/logo-negativo.png',
        '/static/brand/nordigal/logo-negativo.png',
        '/static/brand/nordigal/icone-64.png',
        '/static/fonts/roboto-regular.woff2',
        '/static/fonts/barlow-regular.woff2',
    ],
)
def test_public_paths(anon_client, path):
    assert anon_client.get(path).status_code == HTTPStatus.OK


def test_login_sets_secure_session_cookie(anon_client, monkeypatch):
    monkeypatch.setattr(config, 'COOKIE_SECURE', True)
    response = anon_client.post('/api/auth/login', json={'username': TEST_USER, 'password': TEST_PASSWORD})
    assert response.status_code == HTTPStatus.OK
    assert response.json() == {'username': TEST_USER, 'full_name': 'Teste ICA', 'company': 'ica'}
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


# --- identidade visual por empresa ------------------------------------------------------


def test_interface_page_is_marked_with_the_company(client):
    response = client.get('/')
    assert '<html lang="pt-PT" data-company="ica">' in response.text
    assert response.headers['cache-control'] == 'no-cache'


def test_company_comes_from_the_user(anon_client):
    anon_client.post('/api/auth/login', json={'username': TEST_USER_NORDIGAL, 'password': TEST_PASSWORD})
    assert anon_client.get('/api/auth/me').json()['company'] == 'nordigal'
    assert 'data-company="nordigal"' in anon_client.get('/').text


def test_login_page_is_neutral(anon_client):
    """Sem sessão não se sabe a empresa: a página de login é neutra (as marcas estão no fundo)."""
    html = anon_client.get('/login').text
    assert '<html lang="pt-PT" data-company="mixed">' in html
    assert '/static/brand/ica/' not in html
    assert '/static/brand/nordigal/' not in html


def test_login_background_is_public(anon_client):
    response = anon_client.get('/static/brand/login-fundo.jpg')
    assert response.status_code == HTTPStatus.OK
    assert response.headers['content-type'] == 'image/jpeg'


@pytest.mark.parametrize('text', ['teste', ' Teste ', 'PSM\\teste', 'psm.local\\TESTE', 'teste@psm.local'])
def test_account_key(text):
    assert auth.account_key(text) == 'teste'


def test_limiter_defaults_stay_below_ad_lockout():
    """O AD bloqueia a conta ao fim de 5 falhas em 30 minutos: a NORDICA-LIB tem de parar antes."""
    assert config.LOGIN_MAX_FAILURES < 5  # noqa: PLR2004 — limite do AD
    assert config.LOGIN_WINDOW_MINUTES >= 30  # noqa: PLR2004 — janela do AD


class _Raising:
    def __init__(self, error):
        self.error = error

    def authenticate(self, username, password):
        raise self.error


def test_login_with_expired_password(anon_client, monkeypatch):
    monkeypatch.setattr(main, 'get_authenticator', lambda: _Raising(auth.PasswordExpiredError()))
    for _ in range(config.LOGIN_MAX_FAILURES + 1):  # não conta como falha
        response = anon_client.post('/api/auth/login', json={'username': 'jose', 'password': 'certa'})
        assert response.status_code == HTTPStatus.FORBIDDEN
    assert 'expirou' in response.json()['detail']


def test_login_when_ad_is_unavailable(anon_client, monkeypatch):
    monkeypatch.setattr(main, 'get_authenticator', lambda: _Raising(auth.AuthUnavailableError('em baixo')))
    for _ in range(config.LOGIN_MAX_FAILURES + 1):  # não conta como falha
        response = anon_client.post('/api/auth/login', json={'username': 'jose', 'password': 'qualquer'})
        assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert 'em baixo' not in response.json()['detail']  # o pormenor fica nos logs


def test_kerberos_backend_is_selected(monkeypatch):
    monkeypatch.setattr(config, 'AUTH_BACKEND', 'kerberos')
    authenticator = main.get_authenticator()
    assert isinstance(authenticator, ad.KerberosAuthenticator)
    assert authenticator.settings.realm == config.KERBEROS_REALM
    assert authenticator.settings.domain_controllers
