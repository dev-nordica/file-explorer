"""Login no Active Directory por Kerberos (`app.ad`), sem rede: o KDC e o LDAP são simulados."""

import asyncio
import datetime
from types import SimpleNamespace

import pytest
from minikerberos.protocol.asn1_structs import EncTicketPart
from minikerberos.protocol.encryption import Enctype, Key, encrypt
from minikerberos.protocol.errors import KerberosError, KerberosErrorCode

from app import ad, auth

REALM = 'PSM.LOCAL'
DC1 = ad.DomainController('dc1.psm.local', '10.0.0.1')
DC2 = ad.DomainController('dc2.psm.local', '10.0.0.2')
SETTINGS = ad.KerberosSettings(
    realm=REALM,
    domain_controllers=(DC1, DC2),
    service_principal='HTTP/explorer.psm.local',
    service_user='svc-explorer',
    service_password='Servico#123',
)
U2U_SETTINGS = ad.KerberosSettings(
    realm=REALM, domain_controllers=(DC1, DC2), service_user='svc-explorer', service_password='Servico#123'
)


# --- nomes, empresa, configuração ------------------------------------------------------------


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('jose.ferreira', 'jose.ferreira'),
        ('  Jose.Ferreira ', 'Jose.Ferreira'),
        ('PSM\\jose.ferreira', 'jose.ferreira'),
        ('psm.local\\jose.ferreira', 'jose.ferreira'),
        ('jose.ferreira@PSM.local', 'jose.ferreira'),
        ('joão-silva', 'joão-silva'),
        ('jose.ferreira@ica.pt', None),  # um email não é o nome da conta
        ('OUTRO\\jose', None),
        ('', None),
        ('.escondido', None),
        ('a*', None),
        ('a)(cn=*', None),
        ('x' * 65, None),
    ],
)
def test_parse_account(text, expected):
    assert ad.parse_account(text, REALM) == expected


@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        ('NORDIGAL', 'nordigal'),
        ('Nordigal', 'nordigal'),
        (' nordigal, S.A.', 'nordigal'),
        ('ICA', 'ica'),
        ('PAMARELLI', 'ica'),
        ('NORDICA', 'ica'),
        ('', 'ica'),
        (None, 'ica'),
    ],
)
def test_company_from(value, expected):
    assert ad.company_from(value) == expected


def test_ldap_escape():
    assert ad.ldap_escape('a*b(c)d\\e\0') == 'a\\2ab\\28c\\29d\\5ce\\00'
    assert ad.ldap_escape('jose.ferreira') == 'jose.ferreira'


def test_parse_domain_controllers():
    assert ad.parse_domain_controllers(' DC1.psm.local = 10.0.0.1 ,dc2.psm.local=10.0.0.2,,sem-ip=') == (DC1, DC2)


def test_settings_problems():
    assert SETTINGS.problems() == []
    assert ad.KerberosSettings(realm=REALM, domain_controllers=(DC1,)).problems() == [
        'KERBEROS_SERVICE_USER',
        'KERBEROS_SERVICE_PASSWORD',
    ]
    assert ad.KerberosSettings(realm=REALM, domain_controllers=(DC1,), verify_kdc=False).problems() == []
    assert ad.KerberosSettings(realm='', domain_controllers=()).problems()[:2] == ['KERBEROS_REALM', 'KERBEROS_DCS']


def test_password_is_not_in_repr():
    assert 'Servico#123' not in repr(SETTINGS)


# --- bilhete de serviço (cifra real) -----------------------------------------------------------


def _ticket(username: str, realm: str, key, etype: int = int(Enctype.AES256)) -> dict:
    now = datetime.datetime.now(datetime.UTC).replace(microsecond=0)
    part = EncTicketPart({
        'flags': set(),
        'key': {'keytype': 18, 'keyvalue': b'\0' * 32},
        'crealm': realm,
        'cname': {'name-type': 1, 'name-string': [username]},
        'transited': {'tr-type': 0, 'contents': b''},
        'authtime': now,
        'endtime': now + datetime.timedelta(hours=10),
    })
    return {'enc-part': {'etype': etype, 'cipher': encrypt(key, ad.TICKET_KEY_USAGE, part.dump())}}


@pytest.mark.parametrize('etype', [Enctype.AES256, Enctype.AES128, Enctype.RC4])
def test_verify_service_ticket_accepts_genuine_ticket(etype):
    keys = ad.service_keys(SETTINGS)
    ticket = _ticket('Jose.Ferreira', 'psm.local', keys[int(etype)], int(etype))
    assert ad.verify_service_ticket(ticket, keys, 'jose.ferreira', REALM)


def test_verify_service_ticket_rejects_forged_or_foreign_tickets():
    keys = ad.service_keys(SETTINGS)
    forged_key = ad.service_keys(ad.KerberosSettings(**{**SETTINGS.__dict__, 'service_password': 'outra'}))[18]
    assert not ad.verify_service_ticket(_ticket('jose', REALM, forged_key), keys, 'jose', REALM)  # KDC falso
    assert not ad.verify_service_ticket(_ticket('outro', REALM, keys[18]), keys, 'jose', REALM)
    assert not ad.verify_service_ticket(_ticket('jose', 'OUTRO.LOCAL', keys[18]), keys, 'jose', REALM)
    assert not ad.verify_service_ticket(_ticket('jose', REALM, keys[18], etype=99), keys, 'jose', REALM)


def test_service_keys_use_ad_salt():
    custom = ad.KerberosSettings(**{**SETTINGS.__dict__, 'service_salt': f'{REALM}svc-explorer'})
    assert ad.service_keys(custom)[18].contents == ad.service_keys(SETTINGS)[18].contents
    other = ad.KerberosSettings(**{**SETTINGS.__dict__, 'service_salt': 'OUTRO'})
    assert ad.service_keys(other)[18].contents != ad.service_keys(SETTINGS)[18].contents


# --- KerberosAuthenticator (controladores simulados) -------------------------------------------


class FakeDirectory:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    async def login(self, dc, username, password):
        self.calls.append((dc.hostname, username, password))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


ACCOUNT = ad.Account('jose.ferreira', 'José Ferreira', 'nordigal')


def _authenticator(*results, settings=SETTINGS):
    directory = FakeDirectory(*results)
    return ad.KerberosAuthenticator(settings, directory=directory), directory


def test_authenticate_returns_user_from_directory():
    authenticator, directory = _authenticator(ACCOUNT)
    assert authenticator.authenticate('PSM\\jose.ferreira', 'certa') == auth.User(
        'jose.ferreira', 'José Ferreira', 'nordigal'
    )
    assert directory.calls == [('dc1.psm.local', 'jose.ferreira', 'certa')]


def test_authenticate_rejects_wrong_credentials():
    authenticator, _ = _authenticator(ad.InvalidCredentialsError())
    assert authenticator.authenticate('jose.ferreira', 'errada') is None


@pytest.mark.parametrize(('username', 'password'), [('jose', ''), ('jose@ica.pt', 'x'), ('a*', 'x')])
def test_authenticate_never_asks_without_password_or_valid_name(username, password):
    authenticator, directory = _authenticator()
    assert authenticator.authenticate(username, password) is None
    assert directory.calls == []


def test_authenticate_tries_next_domain_controller():
    authenticator, directory = _authenticator(ad.DomainControllerUnreachableError('recusada'), ACCOUNT)
    assert authenticator.authenticate('jose.ferreira', 'certa').company == 'nordigal'
    assert [call[0] for call in directory.calls] == ['dc1.psm.local', 'dc2.psm.local']


def test_authenticate_does_not_try_next_controller_after_a_refusal():
    authenticator, directory = _authenticator(ad.InvalidCredentialsError(), ACCOUNT)
    assert authenticator.authenticate('jose.ferreira', 'errada') is None
    assert len(directory.calls) == 1


def test_authenticate_without_any_controller_is_unavailable():
    authenticator, _ = _authenticator(
        ad.DomainControllerUnreachableError('a'), ad.DomainControllerUnreachableError('b')
    )
    with pytest.raises(auth.AuthUnavailableError):
        authenticator.authenticate('jose.ferreira', 'certa')


def test_authenticate_passes_on_expired_password():
    authenticator, _ = _authenticator(auth.PasswordExpiredError())
    with pytest.raises(auth.PasswordExpiredError):
        authenticator.authenticate('jose.ferreira', 'certa')


def test_authenticate_without_configuration_is_unavailable():
    settings = ad.KerberosSettings(realm=REALM, domain_controllers=(DC1,))
    authenticator, directory = _authenticator(settings=settings)
    with pytest.raises(auth.AuthUnavailableError):
        authenticator.authenticate('jose.ferreira', 'certa')
    assert directory.calls == []


# --- KerberosDirectory (cliente Kerberos e LDAP simulados) ---------------------------------------


def _kerberos_error(code: KerberosErrorCode) -> KerberosError:
    return KerberosError(SimpleNamespace(native={'error-code': code.value}))


@pytest.mark.parametrize(
    ('code', 'expected'),
    [
        (KerberosErrorCode.KDC_ERR_PREAUTH_FAILED, ad.InvalidCredentialsError),
        (KerberosErrorCode.KDC_ERR_C_PRINCIPAL_UNKNOWN, ad.InvalidCredentialsError),
        (KerberosErrorCode.KDC_ERR_CLIENT_REVOKED, ad.InvalidCredentialsError),
        (KerberosErrorCode.KDC_ERR_KEY_EXPIRED, auth.PasswordExpiredError),
        (KerberosErrorCode.KDC_ERR_S_PRINCIPAL_UNKNOWN, auth.AuthUnavailableError),
        (KerberosErrorCode.KDC_ERR_BADOPTION, ad.InvalidCredentialsError),
    ],
)
def test_directory_translates_kerberos_errors(code, expected):
    assert isinstance(ad.KerberosDirectory(SETTINGS)._translate(_kerberos_error(code), 'jose'), expected)


class FakeKerberosClient:
    """Cliente Kerberos simulado: `tgt` e `tgs` são o resultado (ou a exceção) de cada pedido."""

    tgt: object = None
    tgs: object = None

    def __init__(self, credential, target):
        self.credential, self.target = credential, target

    async def get_TGT(self):  # noqa: N802 — nome da biblioteca
        if isinstance(self.tgt, Exception):
            raise self.tgt

    async def get_TGS(self, spn):  # noqa: N802 — nome da biblioteca
        if isinstance(self.tgs, Exception):
            raise self.tgs
        return {'ticket': self.tgs}, None, None


@pytest.fixture
def kerberos(monkeypatch):
    client = type('Client', (FakeKerberosClient,), {})
    monkeypatch.setattr(ad, 'AIOKerberosClient', client)
    directory = ad.KerberosDirectory(SETTINGS)

    async def read_account(dc, username, password):
        return ad.Account(username, 'Nome', 'ica')

    monkeypatch.setattr(directory, '_read_account', read_account)
    return client, directory


def test_directory_login_with_genuine_kdc(kerberos):
    client, directory = kerberos
    client.tgs = _ticket('jose', REALM, ad.service_keys(SETTINGS)[18])
    account = asyncio.run(directory.login(DC1, 'jose', 'certa'))
    assert account == ad.Account('jose', 'Nome', 'ica')


def test_directory_login_rejects_fake_kdc(kerberos):
    client, directory = kerberos
    fake_key = ad.service_keys(ad.KerberosSettings(**{**SETTINGS.__dict__, 'service_password': 'falsa'}))[18]
    client.tgs = _ticket('jose', REALM, fake_key)
    with pytest.raises(ad.InvalidCredentialsError):
        asyncio.run(directory.login(DC1, 'jose', 'qualquer'))


def test_directory_login_maps_network_and_kerberos_errors(kerberos):
    client, directory = kerberos
    client.tgt = ConnectionRefusedError('recusada')
    with pytest.raises(ad.DomainControllerUnreachableError):
        asyncio.run(directory.login(DC1, 'jose', 'x'))
    client.tgt = _kerberos_error(KerberosErrorCode.KDC_ERR_PREAUTH_FAILED)
    with pytest.raises(ad.InvalidCredentialsError):
        asyncio.run(directory.login(DC1, 'jose', 'x'))


# --- U2U: prova do KDC sem SPN ---------------------------------------------------------------------


def _session_key(byte: int = 1) -> Key:
    return Key(int(Enctype.AES256), bytes([byte]) * 32)


def _service_ticket(key: Key | None = None, hours: float = 10) -> ad.ServiceTicket:
    expires = datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=hours)
    return ad.ServiceTicket({'ticket': {}}, key or _session_key(), expires)


class FakeServiceTickets:
    """Cache simulada: devolve `ticket` (ou levanta-o, se for uma exceção) e regista o que foi esquecido."""

    def __init__(self, ticket):
        self.ticket, self.forgotten = ticket, 0

    async def get(self, settings, dc):
        if isinstance(self.ticket, Exception):
            raise self.ticket
        return self.ticket

    def forget(self, settings):
        self.forgotten += 1


@pytest.fixture
def u2u(monkeypatch):
    """Diretório em modo U2U, com o KDC simulado: `state.ticket` é a resposta ao pedido U2U."""
    monkeypatch.setattr(ad, 'AIOKerberosClient', type('Client', (FakeKerberosClient,), {}))
    state = SimpleNamespace(ticket=None, requests=[])

    async def request(client, service, realm, service_user):
        state.requests.append((realm, service_user))
        if isinstance(state.ticket, Exception):
            raise state.ticket
        return state.ticket

    monkeypatch.setattr(ad, 'request_u2u_ticket', request)
    tickets = FakeServiceTickets(_service_ticket())
    directory = ad.KerberosDirectory(U2U_SETTINGS, tickets)

    async def read_account(dc, username, password):
        return ad.Account(username, 'Nome', 'ica')

    monkeypatch.setattr(directory, '_read_account', read_account)
    return state, tickets, directory


def test_u2u_login_with_genuine_kdc(u2u):
    state, tickets, directory = u2u
    state.ticket = _ticket('Jose', REALM, tickets.ticket.session_key)  # o AD devolve o nome com outra capitalização
    assert asyncio.run(directory.login(DC1, 'jose', 'certa')) == ad.Account('jose', 'Nome', 'ica')
    assert state.requests == [(REALM, 'svc-explorer')]


@pytest.mark.parametrize(
    'ticket',
    [
        _ticket('jose', REALM, _session_key(2)),  # KDC falso: não conhece a chave de sessão da conta de serviço
        _ticket('outro', REALM, _session_key(1)),  # bilhete de outra conta
        _ticket('jose', 'OUTRO.DOMINIO', _session_key(1)),
    ],
)
def test_u2u_login_rejects_forged_or_foreign_tickets(u2u, ticket):
    state, tickets, directory = u2u
    state.ticket = ticket
    with pytest.raises(ad.InvalidCredentialsError):
        asyncio.run(directory.login(DC1, 'jose', 'qualquer'))
    assert tickets.forgotten == 1  # o próximo login pede um TGT novo da conta de serviço


def test_u2u_refused_by_kdc_is_unavailable(u2u):
    state, tickets, directory = u2u
    state.ticket = _kerberos_error(KerberosErrorCode.KDC_ERR_BADOPTION)
    with pytest.raises(auth.AuthUnavailableError):
        asyncio.run(directory.login(DC1, 'jose', 'certa'))
    assert tickets.forgotten == 1


def test_u2u_without_service_ticket_is_unavailable(u2u):
    state, tickets, directory = u2u
    tickets.ticket = ad.ServiceUnavailableError('recusada')
    with pytest.raises(auth.AuthUnavailableError):
        asyncio.run(directory.login(DC1, 'jose', 'certa'))
    assert state.requests == []


def test_u2u_service_ticket_network_error_tries_next_controller(u2u):
    _, tickets, directory = u2u
    tickets.ticket = ConnectionRefusedError('recusada')
    with pytest.raises(ad.DomainControllerUnreachableError):
        asyncio.run(directory.login(DC1, 'jose', 'certa'))


# --- ServiceTicketCache ----------------------------------------------------------------------------


class FakeServiceClient:
    """Cliente Kerberos da conta de serviço: conta os pedidos; `error` é levantado em vez de responder."""

    calls = 0
    error: object = None
    hours = 10.0

    def __init__(self, credential, target):
        self.credential = credential

    async def get_TGT(self):  # noqa: N802 — nome da biblioteca
        type(self).calls += 1
        if self.error is not None:
            raise self.error
        self.kerberos_TGT = {'ticket': {'n': type(self).calls}}
        self.kerberos_session_key = _session_key(type(self).calls)
        end = datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=self.hours)
        self.kerberos_TGT_encpart = {'endtime': end.replace(tzinfo=None)}  # como o minikerberos, às vezes sem fuso


@pytest.fixture
def service_client(monkeypatch):
    client = type('ServiceClient', (FakeServiceClient,), {})
    monkeypatch.setattr(ad, 'AIOKerberosClient', client)
    return client


def test_service_ticket_cache_reuses_ticket_until_close_to_expiry(service_client):
    cache = ad.ServiceTicketCache()
    first = asyncio.run(cache.get(U2U_SETTINGS, DC1))
    assert asyncio.run(cache.get(U2U_SETTINGS, DC2)) is first  # serve para todos os controladores
    assert service_client.calls == 1
    assert first.expires.tzinfo is not None
    cache.forget(U2U_SETTINGS)
    asyncio.run(cache.get(U2U_SETTINGS, DC1))
    assert service_client.calls == 2  # noqa: PLR2004


def test_service_ticket_cache_renews_ticket_near_expiry(service_client):
    service_client.hours = 0.25  # menos do que a margem de renovação
    cache = ad.ServiceTicketCache()
    asyncio.run(cache.get(U2U_SETTINGS, DC1))
    asyncio.run(cache.get(U2U_SETTINGS, DC1))
    assert service_client.calls == 2  # noqa: PLR2004


def test_service_ticket_cache_pauses_after_refusal(service_client):
    """Sem a pausa, cada login voltava a tentar e o AD bloqueava a conta de serviço."""
    now = [1000.0]
    cache = ad.ServiceTicketCache(clock=lambda: now[0])
    service_client.error = _kerberos_error(KerberosErrorCode.KDC_ERR_PREAUTH_FAILED)
    for _ in range(5):
        with pytest.raises(ad.ServiceUnavailableError):
            asyncio.run(cache.get(U2U_SETTINGS, DC1))
    assert service_client.calls == 1
    service_client.error = None
    now[0] += ad.SERVICE_FAILURE_PAUSE + 1
    assert asyncio.run(cache.get(U2U_SETTINGS, DC1)) is not None
    assert service_client.calls == 2  # noqa: PLR2004


def test_service_ticket_cache_does_not_pause_on_network_errors(service_client):
    cache = ad.ServiceTicketCache()
    service_client.error = TimeoutError()
    for _ in range(2):
        with pytest.raises(TimeoutError):
            asyncio.run(cache.get(U2U_SETTINGS, DC1))
    assert service_client.calls == 2  # noqa: PLR2004


class FakeLdapClient:
    def __init__(self, entries=(), connect_error=None):
        self.entries, self.connect_error = list(entries), connect_error
        self.queries = []

    async def connect(self):
        return (self.connect_error is None), self.connect_error

    async def pagedsearch(self, query, attributes):
        self.queries.append(query)
        for entry in self.entries:
            yield entry, None


def test_directory_search_reads_name_and_company():
    client = FakeLdapClient([
        {'attributes': {'sAMAccountName': 'Jose.Ferreira', 'displayName': 'José Ferreira', 'company': 'Nordigal'}}
    ])
    account = asyncio.run(ad.KerberosDirectory._search(client, 'jose.ferreira'))
    assert account == ad.Account('Jose.Ferreira', 'José Ferreira', 'nordigal')
    assert 'sAMAccountName=jose.ferreira' in client.queries[0]


def test_directory_search_without_entry_or_with_error():
    assert asyncio.run(ad.KerberosDirectory._search(FakeLdapClient(), 'jose')) is None
    with pytest.raises(OSError, match='sem rede'):
        asyncio.run(ad.KerberosDirectory._search(FakeLdapClient(connect_error=OSError('sem rede')), 'jose'))


def test_read_account_falls_back_to_defaults_when_ldap_fails(monkeypatch):
    class Factory:
        @staticmethod
        def from_url(url):
            assert 'certa' in url  # a palavra-passe vai só no endereço de ligação, nunca em logs
            return SimpleNamespace(get_client=FailingClient)

    class FailingClient(FakeLdapClient):
        def __init__(self):
            super().__init__(connect_error=OSError('LDAP em baixo'))

        @staticmethod
        async def disconnect():
            return None

    monkeypatch.setattr(ad, 'LDAPConnectionFactory', Factory)
    account = asyncio.run(ad.KerberosDirectory(SETTINGS)._read_account(DC1, 'jose', 'certa'))
    assert account == ad.Account('jose', 'jose', 'ica')
