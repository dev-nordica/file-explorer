"""Login no Active Directory por Kerberos (os controladores de domínio não têm LDAPS).

Passos de um login (`KerberosAuthenticator`):

1. **Bilhete do utilizador (TGT)**: pedido ao KDC com a palavra-passe. A palavra-passe nunca passa na rede
   (só um valor cifrado com uma chave derivada dela). O KDC recusa palavras-passe erradas, contas
   desativadas e bloqueadas, e avisa quando a palavra-passe expirou.
2. **O KDC é verdadeiro?** Sem este passo, alguém na rede podia fazer-se passar pelo KDC e aceitar qualquer
   palavra-passe. Pede-se um bilhete para o serviço do Explorer (`KERBEROS_SERVICE_PRINCIPAL`, um SPN da
   conta de serviço) e decifra-se com a chave dessa conta: só o KDC verdadeiro a conhece.
3. **Dados da conta** por LDAP (porta 389) autenticado por Kerberos e cifrado por ele (*sealing*): nome e
   empresa (atributo `company`). Se o LDAP falhar, o login segue com o nome de utilizador e a empresa por
   omissão (as credenciais já foram validadas).

Os controladores são tentados por ordem; passa-se ao seguinte só quando um não responde.
"""

import asyncio
import contextlib
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from minikerberos.aioclient import AIOKerberosClient
from minikerberos.common.creds import KerberosCredential
from minikerberos.common.spn import KerberosSPN
from minikerberos.common.target import KerberosTarget
from minikerberos.protocol.asn1_structs import EncTicketPart
from minikerberos.protocol.encryption import Enctype, decrypt, string_to_key
from minikerberos.protocol.errors import KerberosError, KerberosErrorCode
from msldap.commons.factory import LDAPConnectionFactory

from app import auth

logger = logging.getLogger(__name__)

# As bibliotecas registam pedidos em DEBUG; nunca deixar que isso chegue aos logs da aplicação.
for _name in ('minikerberos', 'msldap', 'asyauth', 'asysocks', 'unicrypto'):
    logging.getLogger(_name).setLevel(logging.WARNING)

TICKET_KEY_USAGE = 2  # RFC 4120: a parte cifrada de um bilhete usa a chave do serviço com o uso 2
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
                    ('KERBEROS_SERVICE_PRINCIPAL', self.service_principal),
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
class Account:
    """Dados de uma conta do AD."""

    username: str
    full_name: str
    company: str


def _first(value: object) -> str:
    """Primeiro valor de um atributo LDAP (que pode vir como lista)."""
    if isinstance(value, list | tuple):
        value = value[0] if value else ''
    if isinstance(value, bytes):
        value = value.decode(errors='replace')
    return str(value or '').strip()


class KerberosDirectory:
    """Fala com o AD: bilhete Kerberos, verificação do KDC e leitura da conta por LDAP."""

    def __init__(self, settings: KerberosSettings):
        self.settings = settings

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
            await self._verified_tgt(client, username)
        except KerberosError as error:
            raise self._translate(error, username) from None
        except (OSError, TimeoutError) as error:
            raise DomainControllerUnreachableError(str(error)) from error
        return await self._read_account(dc, username, password)

    async def _verified_tgt(self, client: AIOKerberosClient, username: str) -> None:
        """Pede o TGT e, se configurado, prova que o KDC é verdadeiro com o bilhete de serviço."""
        settings = self.settings
        await client.get_TGT()
        if not settings.verify_kdc:
            return
        spn = KerberosSPN.from_spn(f'{settings.service_principal}@{settings.realm.upper()}')
        ticket, _, _ = await client.get_TGS(spn)
        if not verify_service_ticket(ticket['ticket'], service_keys(settings), username, settings.realm):
            logger.error('Bilhete de serviço inválido para %r: KDC falso ou chave da conta de serviço errada', username)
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
            return auth.AuthUnavailableError('SPN do Explorer em falta no AD')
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
        return auth.User(found.username, found.full_name, found.company)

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
