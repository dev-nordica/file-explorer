"""Login no Active Directory por Kerberos (os controladores de domínio não têm LDAPS).

Passos de um login (`KerberosAuthenticator`):

1. **Bilhete do utilizador (TGT)**: pedido ao KDC com a palavra-passe. A palavra-passe nunca passa na rede
   (só um valor cifrado com uma chave derivada dela). O KDC recusa palavras-passe erradas, contas
   desativadas e bloqueadas, e avisa quando a palavra-passe expirou.
2. **O KDC é verdadeiro?** Sem este passo, alguém na rede podia fazer-se passar pelo KDC e aceitar qualquer
   palavra-passe. Prova-se com a conta de serviço (`KERBEROS_SERVICE_USER`), de uma de duas formas:

   - **U2U** (*user-to-user*, por omissão, não precisa de SPN): a NORDICA-LIB tem um TGT da conta de serviço
     (`ServiceTicketCache`; só o KDC verdadeiro o consegue dar, porque só ele conhece a palavra-passe dessa
     conta). Com o TGT do utilizador, pede-se um bilhete dirigido à conta de serviço com esse TGT em anexo
     (`enc-tkt-in-skey`); o KDC cifra-o com a chave de sessão do TGT da conta de serviço, que só ele e o
     NORDICA-LIB conhecem. Se decifrar e for do utilizador, o KDC é verdadeiro.
   - **SPN** (se `KERBEROS_SERVICE_PRINCIPAL` estiver preenchido): pede-se um bilhete para esse SPN da conta de
     serviço e decifra-se com as chaves derivadas da palavra-passe dela.
3. **Dados da conta** por LDAP (porta 389) autenticado por Kerberos e cifrado por ele (*sealing*): nome e
   empresa (atributo `company`). Se o LDAP falhar, o login segue com o nome de utilizador e a empresa por
   omissão (as credenciais já foram validadas).
4. **Bilhete para o servidor de ficheiros** (se `file_server`): `cifs/<servidor>`, pedido com o TGT do utilizador
   e devolvido como ccache em `Account.file_ticket`, para `access.py` confirmar as permissões dele nos ficheiros.

Os controladores são tentados por ordem; passa-se ao seguinte só quando um não responde.
"""

import asyncio
import contextlib
import datetime
import logging
import re
import secrets
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from minikerberos.aioclient import AIOKerberosClient
from minikerberos.common.ccache import CCACHE
from minikerberos.common.creds import KerberosCredential
from minikerberos.common.spn import KerberosSPN
from minikerberos.common.target import KerberosTarget
from minikerberos.protocol.asn1_structs import (
    AP_REQ,
    KDC_REQ_BODY,
    TGS_REQ,
    APOptions,
    Authenticator,
    Checksum,
    EncryptedData,
    EncTicketPart,
    KDCOptions,
    PrincipalName,
    Realm,
    Ticket,
    krb5_pvno,
)
from minikerberos.protocol.constants import MESSAGE_TYPE, NAME_TYPE, PaDataType
from minikerberos.protocol.encryption import Enctype, decrypt, string_to_key
from minikerberos.protocol.errors import KerberosError, KerberosErrorCode
from minikerberos.protocol.tgs_checksum import tgs_checksum
from msldap.commons.factory import LDAPConnectionFactory

from app import auth

logger = logging.getLogger(__name__)

# As bibliotecas registam pedidos em DEBUG; nunca deixar que isso chegue aos logs da aplicação.
for _name in ('minikerberos', 'msldap', 'asyauth', 'asysocks', 'unicrypto'):
    logging.getLogger(_name).setLevel(logging.WARNING)

TICKET_KEY_USAGE = 2  # RFC 4120: a parte cifrada de um bilhete usa a chave do serviço com o uso 2
AUTHENTICATOR_KEY_USAGE = 7  # RFC 4120: autenticador de um pedido TGS, com a chave de sessão do TGT
SERVICE_TGT_MARGIN = datetime.timedelta(minutes=30)  # renova o TGT da conta de serviço antes de expirar
# Depois de o AD recusar a conta de serviço, não volta a tentar durante este tempo: o AD bloqueia contas ao fim de 5
# falhas em 30 minutos, e cada login tentaria outra vez (a conta pode ser usada por outras aplicações).
SERVICE_FAILURE_PAUSE = 600.0
SERVICE_REFUSED_CODES = frozenset({
    KerberosErrorCode.KDC_ERR_PREAUTH_FAILED,
    KerberosErrorCode.KDC_ERR_C_PRINCIPAL_UNKNOWN,
    KerberosErrorCode.KDC_ERR_CLIENT_REVOKED,
    KerberosErrorCode.KDC_ERR_KEY_EXPIRED,
})
SERVICE_ETYPES = (Enctype.AES256, Enctype.AES128, Enctype.RC4)
MAX_ACCOUNT_LENGTH = 64
# Nome de conta: letras (com acentos), dígitos, ponto, hífen, sublinhado e apóstrofo; não pode começar por ponto.
ACCOUNT_RE = re.compile(r"[^\W_][\w.'\-]*", re.UNICODE)
INVALID_CODES = frozenset({
    KerberosErrorCode.KDC_ERR_PREAUTH_FAILED,  # palavra-passe errada
    KerberosErrorCode.KDC_ERR_C_PRINCIPAL_UNKNOWN,  # utilizador inexistente
    KerberosErrorCode.KDC_ERR_CLIENT_REVOKED,  # conta desativada, bloqueada ou fora de horas
    KerberosErrorCode.KRB_AP_ERR_BAD_INTEGRITY,
})


class InvalidCredentialsError(Exception):
    """Utilizador ou palavra-passe recusados (a razão exata não se mostra a quem tenta entrar)."""


class DomainControllerUnreachableError(Exception):
    """O controlador de domínio não respondeu (rede ou tempo esgotado)."""


@dataclass(frozen=True)
class DomainController:
    """Controlador de domínio: nome (para o SPN `ldap/<nome>`) e IP (o container não resolve `psm.local`)."""

    hostname: str
    ip: str


def parse_domain_controllers(text: str) -> tuple[DomainController, ...]:
    """Lê `KERBEROS_DCS`: `nome=ip` separados por vírgulas, por ordem de preferência.

    Args:
        text: Valor da variável (ex.: `ndgdc01.psm.local=10.250.30.10,ndgsagetstdb01.psm.local=10.250.30.30`).

    Returns:
        Os controladores; entradas incompletas são ignoradas.
    """
    result = []
    for raw in text.split(','):
        hostname, _, ip = raw.partition('=')
        if hostname.strip() and ip.strip():
            result.append(DomainController(hostname.strip().lower(), ip.strip()))
    return tuple(result)


@dataclass(frozen=True)
class KerberosSettings:
    """Configuração do login AD (ver `config.py`)."""

    realm: str
    domain_controllers: tuple[DomainController, ...]
    service_principal: str = ''
    service_user: str = ''
    service_password: str = field(default='', repr=False)
    service_salt: str = ''
    verify_kdc: bool = True
    timeout: int = 10
    file_server: str = ''  # nome do servidor de ficheiros (ex.: ndgfs01.psm.local); vazio = sem bilhete cifs

    @property
    def netbios(self) -> str:
        """Primeira parte do domínio (ex.: `PSM`), aceite como `PSM\\utilizador`."""
        return self.realm.split('.', 1)[0]

    def problems(self) -> list[str]:
        """O que falta configurar (vazio se estiver tudo)."""
        missing = []
        if not self.realm:
            missing.append('KERBEROS_REALM')
        if not self.domain_controllers:
            missing.append('KERBEROS_DCS')
        if self.verify_kdc:
            missing += [
                name
                for name, value in (
                    ('KERBEROS_SERVICE_USER', self.service_user),
                    ('KERBEROS_SERVICE_PASSWORD', self.service_password),
                )
                if not value
            ]
        return missing


def parse_account(text: str, realm: str) -> str | None:
    """Nome da conta a partir do que se escreveu: `nome`, `DOMINIO\\nome` ou `nome@dominio`.

    Args:
        text: O que o utilizador escreveu.
        realm: Domínio Kerberos (ex.: `PSM.LOCAL`); aceita também a primeira parte (`PSM`).

    Returns:
        O nome da conta, ou `None` se o domínio for outro ou o nome tiver caracteres inválidos (um email
        como `nome@ica.pt` não é um nome de conta).
    """
    value = text.strip()
    domains = {realm.casefold(), realm.split('.', 1)[0].casefold()}
    if '\\' in value:
        domain, _, value = value.partition('\\')
        if domain.strip().casefold() not in domains:
            return None
    elif '@' in value:
        value, _, domain = value.rpartition('@')
        if domain.strip().casefold() not in domains:
            return None
    value = value.strip()
    if not value or len(value) > MAX_ACCOUNT_LENGTH or not ACCOUNT_RE.fullmatch(value):
        return None
    return value


def company_from(value: object) -> str:
    """Empresa (identidade visual) a partir do atributo `company` do AD: Nordigal ou, em tudo o resto, ICA."""
    return 'nordigal' if str(value or '').strip().casefold().startswith('nordigal') else auth.DEFAULT_COMPANY


def ldap_escape(value: str) -> str:
    """Escapa um valor para um filtro LDAP (RFC 4515)."""
    return ''.join(f'\\{ord(char):02x}' if char in '\\*()\0' else char for char in value)


def service_keys(settings: KerberosSettings) -> dict[int, Any]:
    """Chaves da conta de serviço, derivadas da palavra-passe, por tipo de cifra.

    O sal no AD é o domínio em maiúsculas seguido do nome da conta (`KERBEROS_SERVICE_SALT` substitui-o).
    """
    salt = (settings.service_salt or f'{settings.realm.upper()}{settings.service_user}').encode()
    return {int(etype): string_to_key(etype, settings.service_password, salt) for etype in SERVICE_ETYPES}


def verify_service_ticket(ticket: dict, keys: dict[int, Any], username: str, realm: str) -> bool:
    """Confirma que o bilhete de serviço foi emitido pelo KDC verdadeiro, para este utilizador.

    Args:
        ticket: O bilhete (`Ticket` nativo, como devolvido por `get_TGS`).
        keys: Chaves da conta de serviço (`service_keys`).
        username: Conta que fez login.
        realm: Domínio Kerberos.

    Returns:
        `True` se a chave da conta de serviço decifra o bilhete e ele é desse utilizador nesse domínio.
    """
    enc_part = ticket['enc-part']
    key = keys.get(int(enc_part['etype']))
    if key is None:
        logger.error('Bilhete de serviço com uma cifra sem chave configurada: %s', enc_part['etype'])
        return False
    try:
        part = EncTicketPart.load(decrypt(key, TICKET_KEY_USAGE, enc_part['cipher'])).native
    except Exception:  # noqa: BLE001 — chave errada ou dados inválidos: o bilhete não é de confiança
        logger.exception('O bilhete de serviço não decifra com a chave da conta de serviço')
        return False
    names = part['cname']['name-string']
    same_user = len(names) == 1 and names[0].casefold() == username.casefold()
    return same_user and part['crealm'].casefold() == realm.casefold()


@dataclass(frozen=True)
class ServiceTicket:
    """TGT da conta de serviço e a chave de sessão dele (para o U2U)."""

    tgt: dict
    session_key: Any = field(repr=False)
    expires: datetime.datetime


class ServiceUnavailableError(Exception):
    """Não há TGT da conta de serviço: o AD recusou-a (palavra-passe, conta) ou está em pausa depois disso."""


class ServiceTicketCache:
    """TGT da conta de serviço, partilhado por todos os logins e renovado antes de expirar.

    Os controladores de um domínio partilham a chave do `krbtgt`, por isso um TGT de um serve para os outros.
    Se o AD recusar a conta de serviço, fica em pausa `SERVICE_FAILURE_PAUSE` segundos (ver a constante).
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._tickets: dict[tuple[str, str], ServiceTicket] = {}
        self._refused_at: dict[tuple[str, str], float] = {}

    def clear(self) -> None:
        """Esquece os bilhetes e as pausas (testes, ou depois de um bilhete não decifrar)."""
        with self._lock:
            self._tickets.clear()
            self._refused_at.clear()

    def forget(self, settings: KerberosSettings) -> None:
        """Esquece o bilhete desta conta de serviço (o próximo login pede outro)."""
        with self._lock:
            self._tickets.pop((settings.realm.upper(), settings.service_user.casefold()), None)

    async def get(self, settings: KerberosSettings, dc: DomainController) -> ServiceTicket:
        """O TGT da conta de serviço, pedido a `dc` se não houver um válido.

        Raises:
            ServiceUnavailableError: O AD recusou a conta de serviço (agora ou há menos de `SERVICE_FAILURE_PAUSE`).
            KerberosError: Outro erro do KDC.
            OSError, TimeoutError: O controlador não respondeu.
        """
        key = (settings.realm.upper(), settings.service_user.casefold())
        now = datetime.datetime.now(datetime.UTC)
        with self._lock:
            ticket = self._tickets.get(key)
            if ticket is not None and ticket.expires - SERVICE_TGT_MARGIN > now:
                return ticket
            refused = self._refused_at.get(key)
            if refused is not None and self._clock() - refused < SERVICE_FAILURE_PAUSE:
                raise ServiceUnavailableError('conta de serviço recusada há pouco; em pausa')
        credential = KerberosCredential()
        credential.username, credential.domain = settings.service_user, settings.realm
        credential.password = settings.service_password
        client = AIOKerberosClient(credential, KerberosTarget(dc.ip, timeout=settings.timeout))
        try:
            await client.get_TGT()
        except KerberosError as error:
            if error.errorcode in SERVICE_REFUSED_CODES:
                with self._lock:
                    self._refused_at[key] = self._clock()
                name = getattr(error.errorcode, 'name', error.errorcode)
                logger.error('O AD recusou a conta de serviço %r (%s): logins em pausa', settings.service_user, name)
                raise ServiceUnavailableError(str(name)) from None
            raise
        ticket = ServiceTicket(client.kerberos_TGT, client.kerberos_session_key, _endtime(client.kerberos_TGT_encpart))
        with self._lock:
            self._tickets[key] = ticket
            self._refused_at.pop(key, None)
        logger.info('TGT da conta de serviço %r obtido; válido até %s', settings.service_user, ticket.expires)
        return ticket


def _endtime(enc_part: dict) -> datetime.datetime:
    """Fim de validade de um TGT (parte decifrada da resposta), sempre com fuso."""
    end = enc_part['endtime']
    return end if end.tzinfo else end.replace(tzinfo=datetime.UTC)


SERVICE_TICKETS = ServiceTicketCache()


async def request_u2u_ticket(client: AIOKerberosClient, service: ServiceTicket, realm: str, service_user: str) -> dict:
    """Pede, com o TGT de `client`, um bilhete U2U dirigido à conta de serviço (sem SPN).

    O pedido leva o TGT da conta de serviço em `additional-tickets` e a opção `enc-tkt-in-skey`: o KDC cifra o
    bilhete com a chave de sessão desse TGT.

    Returns:
        O bilhete (`Ticket` nativo), por decifrar.

    Raises:
        KerberosError: O KDC recusou o pedido.
    """
    now = datetime.datetime.now(datetime.UTC)
    body = KDC_REQ_BODY({
        'kdc-options': KDCOptions({'forwardable', 'renewable', 'canonicalize', 'enc-tkt-in-skey'}),
        'realm': realm.upper(),
        'sname': PrincipalName({'name-type': NAME_TYPE.PRINCIPAL.value, 'name-string': [service_user]}),
        'till': (now + datetime.timedelta(hours=1)).replace(microsecond=0),
        'nonce': secrets.randbits(31),
        'etype': [int(e) for e in SERVICE_ETYPES],
        'additional-tickets': [Ticket(service.tgt['ticket'])],
    })
    authenticator = {
        'authenticator-vno': krb5_pvno,
        'crealm': Realm(client.kerberos_TGT['crealm']),
        'cname': client.kerberos_TGT['cname'],
        'cusec': now.microsecond,
        'ctime': now.replace(microsecond=0),
    }
    checksum = tgs_checksum(client.kerberos_session_key, body.dump())
    if checksum is not None:
        authenticator['cksum'] = Checksum(checksum)
    sealed = client.kerberos_cipher.encrypt(
        client.kerberos_session_key, AUTHENTICATOR_KEY_USAGE, Authenticator(authenticator).dump(), None
    )
    ap_req = AP_REQ({
        'pvno': krb5_pvno,
        'msg-type': MESSAGE_TYPE.KRB_AP_REQ.value,
        'ap-options': APOptions(set()),
        'ticket': Ticket(client.kerberos_TGT['ticket']),
        'authenticator': EncryptedData({'etype': client.kerberos_cipher_type, 'cipher': sealed}),
    })
    request = TGS_REQ({
        'pvno': krb5_pvno,
        'msg-type': MESSAGE_TYPE.KRB_TGS_REQ.value,
        'padata': [{'padata-type': PaDataType.TGS_REQ.value, 'padata-value': ap_req.dump()}],
        'req-body': body,
    })
    reply = await client.ksoc.sendrecv(request.dump())
    if reply.name == 'KRB_ERROR':
        raise KerberosError(reply, 'U2U recusado')
    return reply.native['ticket']


@dataclass(frozen=True)
class Account:
    """Dados de uma conta do AD."""

    username: str
    full_name: str
    company: str
    file_ticket: bytes | None = field(default=None, repr=False, compare=False)


def ccache_bytes(tgs: dict, encpart: dict) -> bytes:
    """Um bilhete de serviço (e a chave de sessão dele) num ccache, o formato que o `aiosmb` usa."""
    cache = CCACHE()
    cache.add_tgs(tgs, encpart)
    return cache.to_bytes()


def _first(value: object) -> str:
    """Primeiro valor de um atributo LDAP (que pode vir como lista)."""
    if isinstance(value, list | tuple):
        value = value[0] if value else ''
    if isinstance(value, bytes):
        value = value.decode(errors='replace')
    return str(value or '').strip()


class KerberosDirectory:
    """Fala com o AD: bilhete Kerberos, verificação do KDC e leitura da conta por LDAP."""

    def __init__(self, settings: KerberosSettings, service_tickets: ServiceTicketCache | None = None):
        self.settings = settings
        self.service_tickets = SERVICE_TICKETS if service_tickets is None else service_tickets

    async def login(self, dc: DomainController, username: str, password: str) -> Account:
        """Valida as credenciais num controlador e devolve a conta.

        Raises:
            InvalidCredentialsError: Credenciais recusadas (ou bilhete de serviço inválido).
            auth.PasswordExpiredError: Palavra-passe certa mas expirada.
            auth.AuthUnavailableError: Configuração errada (ex.: SPN inexistente).
            DomainControllerUnreachableError: O controlador não respondeu.
        """
        settings = self.settings
        credential = KerberosCredential()
        credential.username, credential.domain, credential.password = username, settings.realm, password
        client = AIOKerberosClient(credential, KerberosTarget(dc.ip, timeout=settings.timeout))
        try:
            await self._verified_tgt(client, dc, username)
            file_ticket = await self._file_ticket(client, username)
        except ServiceUnavailableError:
            raise auth.AuthUnavailableError('conta de serviço da NORDICA-LIB recusada pelo AD') from None
        except KerberosError as error:
            raise self._translate(error, username) from None
        except (OSError, TimeoutError) as error:
            raise DomainControllerUnreachableError(str(error)) from error
        account = await self._read_account(dc, username, password)
        return Account(account.username, account.full_name, account.company, file_ticket)

    async def _file_ticket(self, client: AIOKerberosClient, username: str) -> bytes | None:
        """Bilhete do utilizador para o servidor de ficheiros (`cifs/<file_server>`), em ccache; `None` sem servidor."""
        settings = self.settings
        if not settings.file_server:
            return None
        spn = KerberosSPN.from_spn(f'cifs/{settings.file_server}@{settings.realm.upper()}')
        try:
            tgs, encpart, _ = await client.get_TGS(spn)
        except KerberosError as error:
            name = getattr(error.errorcode, 'name', error.errorcode)
            logger.error('O AD recusou o bilhete do servidor de ficheiros para %r: %s', username, name)
            raise auth.AuthUnavailableError('bilhete do servidor de ficheiros recusado') from None
        return ccache_bytes(tgs, encpart)

    async def _verified_tgt(self, client: AIOKerberosClient, dc: DomainController, username: str) -> None:
        """Pede o TGT e, se configurado, prova que o KDC é verdadeiro (U2U, ou SPN se houver)."""
        settings = self.settings
        await client.get_TGT()
        if not settings.verify_kdc:
            return
        if settings.service_principal:
            spn = KerberosSPN.from_spn(f'{settings.service_principal}@{settings.realm.upper()}')
            ticket, _, _ = await client.get_TGS(spn)
            keys = service_keys(settings)
        else:
            service = await self.service_tickets.get(settings, dc)
            try:
                ticket = {'ticket': await request_u2u_ticket(client, service, settings.realm, settings.service_user)}
            except KerberosError as error:
                self.service_tickets.forget(settings)  # TGT da conta de serviço já não serve (ex.: expirado)
                name = getattr(error.errorcode, 'name', error.errorcode)
                logger.error('O AD recusou o pedido U2U para %r: %s', username, name)
                raise auth.AuthUnavailableError('pedido U2U recusado pelo AD') from None
            keys = {int(service.session_key.enctype): service.session_key}
        if not verify_service_ticket(ticket['ticket'], keys, username, settings.realm):
            self.service_tickets.forget(settings)
            logger.error(
                'Bilhete de verificação inválido para %r: KDC falso ou chave da conta de serviço errada', username
            )
            raise InvalidCredentialsError

    def _translate(self, error: KerberosError, username: str) -> Exception:
        code = error.errorcode
        if code == KerberosErrorCode.KDC_ERR_KEY_EXPIRED:
            return auth.PasswordExpiredError()
        if code in INVALID_CODES:
            logger.info('Kerberos recusou %r: %s', username, getattr(code, 'name', code))
            return InvalidCredentialsError()
        if code == KerberosErrorCode.KDC_ERR_S_PRINCIPAL_UNKNOWN:
            logger.error('O SPN %r não existe no AD (setspn na conta de serviço)', self.settings.service_principal)
            return auth.AuthUnavailableError('SPN da NORDICA-LIB em falta no AD')
        logger.error('Erro Kerberos inesperado para %r: %s', username, getattr(code, 'name', code))
        return InvalidCredentialsError()

    async def _read_account(self, dc: DomainController, username: str, password: str) -> Account:
        """Nome e empresa por LDAP cifrado; sem LDAP, os valores por omissão."""
        settings = self.settings
        url = (
            f'ldap+kerberos-password://{quote(settings.realm.upper(), safe="")}\\{quote(username, safe="")}'
            f':{quote(password, safe="")}@{dc.hostname}/?dc={dc.ip}&serverip={dc.ip}&timeout={settings.timeout}'
        )
        client = LDAPConnectionFactory.from_url(url).get_client()
        account = Account(username, username, auth.DEFAULT_COMPANY)
        try:
            account = await self._search(client, username) or account
        except Exception:  # noqa: BLE001 — as credenciais já foram validadas; só faltam o nome e a empresa
            logger.exception('Não foi possível ler a conta %r no LDAP: fica com os valores por omissão', username)
        finally:
            with contextlib.suppress(Exception):
                await client.disconnect()
        return account

    @staticmethod
    async def _search(client: Any, username: str) -> Account | None:
        """Liga (bind Kerberos cifrado) e lê nome e empresa da conta."""
        _, err = await client.connect()
        if err is not None:
            raise err
        query = f'(&(objectCategory=person)(objectClass=user)(sAMAccountName={ldap_escape(username)}))'
        async for entry, err in client.pagedsearch(query, ['sAMAccountName', 'displayName', 'company']):
            if err is not None:
                raise err
            attributes = entry.get('attributes') or {}
            return Account(
                _first(attributes.get('sAMAccountName')) or username,
                _first(attributes.get('displayName')) or username,
                company_from(_first(attributes.get('company'))),
            )
        return None


@dataclass
class KerberosAuthenticator:
    """Valida credenciais no Active Directory por Kerberos (ver o início do módulo)."""

    settings: KerberosSettings
    directory: Any = None
    run: Callable[[Awaitable[Any]], Any] = asyncio.run

    def __post_init__(self) -> None:
        if self.directory is None:
            self.directory = KerberosDirectory(self.settings)
        if not self.settings.verify_kdc:
            logger.warning('KERBEROS_VERIFY_KDC=False: sem prova de que o KDC é verdadeiro. Só para testes.')

    def authenticate(self, username: str, password: str) -> auth.User | None:
        """Devolve o utilizador se o AD aceitar as credenciais, senão `None`.

        Raises:
            auth.PasswordExpiredError: Palavra-passe certa mas expirada.
            auth.AuthUnavailableError: Configuração em falta ou nenhum controlador responde.
        """
        problems = self.settings.problems()
        if problems:
            logger.error('Login AD sem configuração: %s', ', '.join(problems))
            raise auth.AuthUnavailableError('configuração em falta')
        account = parse_account(username, self.settings.realm)
        if account is None or not password:
            return None  # sem palavra-passe o AD aceitaria um acesso anónimo: nunca chega a perguntar
        try:
            found = self.run(self._login(account, password))
        except InvalidCredentialsError:
            return None
        return auth.User(found.username, found.full_name, found.company, found.file_ticket)

    async def _login(self, username: str, password: str) -> Account:
        last_error = None
        for dc in self.settings.domain_controllers:
            try:
                return await asyncio.wait_for(
                    self.directory.login(dc, username, password), timeout=self.settings.timeout * 3
                )
            except (DomainControllerUnreachableError, TimeoutError) as error:
                logger.warning('Controlador %s (%s) não respondeu: %s', dc.hostname, dc.ip, error)
                last_error = error
        raise auth.AuthUnavailableError('nenhum controlador de domínio respondeu') from last_error
