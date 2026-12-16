"""Permissões de cada utilizador nos ficheiros (`app.access`), com o servidor de ficheiros simulado."""

import json
import time
from http import HTTPStatus

import pytest

from app import access, auth, config, content, index, main
from app.main import app
from tests.conftest import TEST_USER
from tests.test_content import make_pdf

SECRET = 'chave-de-teste'
TICKET = b'ccache do utilizador' * 40


# --- cookie com o bilhete ------------------------------------------------------------------


def test_seal_and_open_ticket():
    token = access.seal_ticket(TICKET, 'Jose', SECRET, 3600)
    assert access.open_ticket(token, 'jose', SECRET) == TICKET  # o nome não distingue maiúsculas


@pytest.mark.parametrize(
    'change',
    [
        lambda t: ('outro', SECRET, t),  # bilhete de outro utilizador
        lambda t: ('jose', 'outra-chave', t),
        lambda t: ('jose', SECRET, t[:-3] + ('AAA' if not t.endswith('AAA') else 'BBB')),  # adulterado
        lambda t: ('jose', SECRET, str(int(t.split('.')[0]) + 999) + '.' + t.split('.')[1]),  # validade mudada
        lambda t: ('jose', SECRET, 'lixo'),
        lambda t: ('jose', SECRET, None),
    ],
)
def test_open_ticket_rejects_anything_else(change):
    username, secret, token = change(access.seal_ticket(TICKET, 'jose', SECRET, 3600))
    assert access.open_ticket(token, username, secret) is None


def test_open_ticket_expired():
    token = access.seal_ticket(TICKET, 'jose', SECRET, 60, now=time.time() - 120)
    assert access.open_ticket(token, 'jose', SECRET) is None


def test_cookie_split_and_join():
    value = 'x' * (access.COOKIE_CHUNK * 2 + 10)
    chunks = access.split_cookie(value)
    assert len(chunks) == 3  # noqa: PLR2004
    assert access.join_cookie(chunks) == value
    assert access.join_cookie({}) is None
    with pytest.raises(ValueError, match='grande demais'):
        access.split_cookie('x' * (access.COOKIE_CHUNK * access.MAX_CHUNKS + 1))


def test_parse_file_server_and_unc():
    assert access.parse_file_server('NDGFS01.psm.local = 10.250.30.11') == access.FileServer(
        'ndgfs01.psm.local', '10.250.30.11'
    )
    assert access.parse_file_server('') is None
    assert access.parse_file_server('ndgfs01') is None
    assert access.unc_parts('\\\\ndgfs01\\DATA$\\PARTILHA\\a b.pdf') == ('DATA$', 'PARTILHA\\a b.pdf')
    with pytest.raises(ValueError, match='UNC'):
        access.unc_parts('\\\\ndgfs01\\DATA$')


# --- cache do verificador ----------------------------------------------------------------


def test_checker_caches_answers_per_user(monkeypatch):
    checker = access.AccessChecker(access.FileServer('fs', '10.0.0.1'), 'psm.local', '10.0.0.2')
    calls = []

    async def smb(ticket, username, uncs):
        calls.append(list(uncs))
        return dict.fromkeys(uncs, access.Access.ALLOWED)

    monkeypatch.setattr(checker, '_check_smb', smb)
    assert checker.check_many(TICKET, 'jose', ['a', 'b', 'a']) == {
        'a': access.Access.ALLOWED,
        'b': access.Access.ALLOWED,
    }
    checker.check_many(TICKET, 'JOSE', ['a', 'c'])
    checker.check(TICKET, 'maria', 'a')
    assert calls == [['a', 'b'], ['c'], ['a']]
    checker.forget('jose')
    checker.check(TICKET, 'jose', 'a')
    assert calls[-1] == ['a']


# --- rotas ---------------------------------------------------------------------------------


class FakeChecker:
    """Verificador simulado: `answers` por caminho (fim do UNC); `error` é levantado em vez de responder."""

    def __init__(self):
        self.answers, self.error, self.calls = {}, None, []

    def check_many(self, ticket, username, uncs):
        self.calls.append((ticket, username, list(uncs)))
        if self.error:
            raise self.error
        return {u: self.answers.get(u.rsplit('\\', 1)[-1], access.Access.ALLOWED) for u in uncs}

    def check(self, ticket, username, unc):
        return self.check_many(ticket, username, [unc])[unc]

    def forget(self, username):
        pass


@pytest.fixture
def checker(client, monkeypatch):
    """Verificação ligada, com o bilhete do utilizador de teste no cookie e o servidor simulado."""
    monkeypatch.setattr(config, 'FILE_ACCESS_CHECK', True)
    fake = FakeChecker()
    monkeypatch.setattr(app.state, 'access_checker', fake, raising=False)
    for name, value in access.split_cookie(access.seal_ticket(TICKET, TEST_USER, SECRET, 3600)).items():
        client.cookies.set(name, value)
    return fake


ROUTES = ['/api/download', '/api/view']


@pytest.mark.parametrize('route', ROUTES)
def test_file_routes_allowed(client, checker, route):
    assert client.get(route, params={'path': 'raiz.txt'}).status_code == HTTPStatus.OK
    ticket, username, uncs = checker.calls[-1]
    assert (ticket, username) == (TICKET, TEST_USER)
    assert uncs == ['\\\\ndgfs01\\DATA$\\raiz.txt']


@pytest.mark.parametrize('route', ROUTES)
def test_file_routes_denied(client, checker, route):
    checker.answers['raiz.txt'] = access.Access.DENIED
    response = client.get(route, params={'path': 'raiz.txt'})
    assert response.status_code == HTTPStatus.FORBIDDEN
    assert 'permissão' in response.json()['detail']
    checker.answers['raiz.txt'] = access.Access.MISSING
    assert client.get(route, params={'path': 'raiz.txt'}).status_code == HTTPStatus.NOT_FOUND


def test_thumbnail_checks_access_before_the_cache(client, checker, tree):
    make_pdf(tree / 'Docs' / 'contrato.pdf', 'Contrato')
    checker.answers['contrato.pdf'] = access.Access.DENIED
    assert client.get('/api/thumbnail', params={'path': 'Docs/contrato.pdf'}).status_code == HTTPStatus.FORBIDDEN


@pytest.mark.parametrize(
    ('error', 'expected'),
    [
        (access.TicketRejectedError('expirado'), HTTPStatus.UNAUTHORIZED),
        (access.AccessUnavailableError('sem rede'), HTTPStatus.SERVICE_UNAVAILABLE),
    ],
)
def test_file_routes_when_check_fails(client, checker, error, expected):
    checker.error = error
    assert client.get('/api/view', params={'path': 'raiz.txt'}).status_code == expected


def test_without_ticket_cookie_must_log_in_again(client, checker):
    for name in access.cookie_names():
        client.cookies.delete(name)
    response = client.get('/api/view', params={'path': 'raiz.txt'})
    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert 'explorer_session=' in response.headers['set-cookie']  # termina a sessão: o login não volta atrás
    assert 'Max-Age=0' in response.headers['set-cookie']
    assert checker.calls == []


def test_ticket_of_another_user_is_ignored(client, checker):
    for name, value in access.split_cookie(access.seal_ticket(TICKET, 'outro', SECRET, 3600)).items():
        client.cookies.set(name, value)
    assert client.get('/api/view', params={'path': 'raiz.txt'}).status_code == HTTPStatus.UNAUTHORIZED


def test_check_off_does_not_ask(client):
    assert client.get('/api/view', params={'path': 'raiz.txt'}).status_code == HTTPStatus.OK


# --- pesquisa pelo texto -------------------------------------------------------------------


@pytest.fixture
def indexed(tree):
    make_pdf(tree / 'Docs' / 'aberto.pdf', 'Relatório de vendas em Viana')
    make_pdf(tree / 'Docs' / 'fechado.pdf', 'Relatório de vendas confidencial')
    index.build_index(tree, config.INDEX_PATH)
    extractor = content.Extractor(max_chars=10_000, timeout=20)
    try:
        content.update_content_index(main.content_settings(), extractor)
    finally:
        extractor.close()
    return tree


def _found(response):
    return sorted(json.loads(line)['name'] for line in response.text.splitlines() if '"item"' in line)


def test_content_results_only_when_readable(client, checker, indexed):
    checker.answers['fechado.pdf'] = access.Access.DENIED
    assert _found(client.get('/api/search', params={'q': 'vendas'})) == ['aberto.pdf']


@pytest.mark.parametrize('error', [access.TicketRejectedError('x'), access.AccessUnavailableError('y')])
def test_content_results_hidden_when_check_fails(client, checker, indexed, error):
    checker.error = error
    assert _found(client.get('/api/search', params={'q': 'vendas'})) == []


def test_name_results_are_never_filtered(client, checker, indexed):
    checker.answers['fechado.pdf'] = access.Access.DENIED
    assert _found(client.get('/api/search', params={'q': 'fechado'})) == ['fechado.pdf']


# --- login e logout ------------------------------------------------------------------------


def test_login_stores_ticket_and_logout_clears_it(anon_client, monkeypatch):
    monkeypatch.setattr(config, 'FILE_ACCESS_CHECK', True)

    class WithTicket:
        @staticmethod
        def authenticate(username, password):
            return auth.User(username, 'Nome', 'ica', file_ticket=TICKET * 3)

    monkeypatch.setattr(main, 'get_authenticator', WithTicket)
    response = anon_client.post('/api/auth/login', json={'username': 'jose', 'password': 'certa'})
    assert response.status_code == HTTPStatus.OK
    value = access.join_cookie(anon_client.cookies)
    assert access.open_ticket(value, 'jose', SECRET) == TICKET * 3
    session = anon_client.cookies.get(auth.COOKIE_NAME)
    assert 'ccache' not in session  # o bilhete nunca vai no cookie de sessão
    anon_client.post('/api/auth/logout')
    assert access.join_cookie(anon_client.cookies) is None
