"""Autenticação: quem pode entrar, sessão em cookie assinado e limite de tentativas.

A validação da palavra-passe fica atrás de um `Authenticator`, para se poder trocar sem mexer no resto:

- `MockAuthenticator`: utilizadores de teste definidos no `.env` (`AUTH_MOCK_USERS`), um por empresa.
- `ad.KerberosAuthenticator`: contas do Active Directory, por Kerberos (`AUTH_BACKEND=kerberos`).

Em qualquer caso, o browser só recebe um cookie de sessão da NORDICA-LIB (`HttpOnly`, assinado com HMAC e com
validade); nunca vê tokens de outros sistemas.
"""

import base64
import hashlib
import hmac
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

logger = logging.getLogger(__name__)

COOKIE_NAME = 'explorer_session'

# Empresas com identidade visual própria (pastas `static/brand/<empresa>/` e regras em `app.css`).
COMPANIES = ('ica', 'nordigal')
DEFAULT_COMPANY = 'ica'
COMPANY_NAMES = {'ica': 'ICA', 'nordigal': 'Nordigal'}


def normalize_company(value: object) -> str:
    """Devolve a empresa se for conhecida; senão a empresa por omissão."""
    company = str(value or '').strip().casefold()
    return company if company in COMPANIES else DEFAULT_COMPANY


class PasswordExpiredError(Exception):
    """Credenciais certas, mas a palavra-passe expirou (tem de ser mudada no Windows)."""


class AuthUnavailableError(Exception):
    """Não é possível validar credenciais agora (configuração em falta ou servidor de autenticação em baixo)."""


def account_key(username: str) -> str:
    """Identifica a conta, seja qual for a forma como se escreveu (`nome`, `PSM\\nome`, `nome@psm.local`)."""
    value = username.strip()
    if '\\' in value:
        value = value.partition('\\')[2]
    elif '@' in value:
        value = value.rpartition('@')[0]
    return value.strip().casefold()


@dataclass(frozen=True)
class User:
    """Utilizador autenticado.

    Attributes:
        username: Identificador de login.
        full_name: Nome para mostrar.
        company: Empresa (`COMPANIES`); define a identidade visual da interface.
        file_ticket: No login AD, o bilhete do utilizador para o servidor de ficheiros (ccache), que vai cifrado
            num cookie próprio (ver `access.py`); nunca entra no cookie de sessão.
    """

    username: str
    full_name: str = ''
    company: str = DEFAULT_COMPANY
    file_ticket: bytes | None = field(default=None, repr=False, compare=False)


class Authenticator(Protocol):
    """Valida credenciais."""

    def authenticate(self, username: str, password: str) -> User | None:
        """Devolve o utilizador se as credenciais forem válidas, senão `None`."""
        ...


@dataclass(frozen=True)
class MockUser:
    """Utilizador de teste (`AUTH_MOCK_USERS`)."""

    username: str
    password: str
    company: str = DEFAULT_COMPANY

    @property
    def full_name(self) -> str:
        """Nome para mostrar, com a empresa (ex.: `Teste Nordigal`)."""
        return f'Teste {COMPANY_NAMES[self.company]}'


def parse_mock_users(text: str) -> tuple[MockUser, ...]:
    """Lê `AUTH_MOCK_USERS`: entradas `utilizador:empresa:palavra-passe` separadas por `;`.

    A palavra-passe pode ter `:` mas não `;`. Entradas sem utilizador ou sem palavra-passe são ignoradas;
    uma empresa desconhecida passa à empresa por omissão.

    Args:
        text: Valor da variável.

    Returns:
        Os utilizadores de teste.
    """
    users: list[MockUser] = []
    for raw in text.split(';'):
        item = raw.strip()
        if not item:
            continue
        username, _, rest = item.partition(':')
        company, _, password = rest.partition(':')
        if not (username.strip() and password):
            logger.warning('Entrada de AUTH_MOCK_USERS ignorada: o formato é utilizador:empresa:palavra-passe')
            continue
        users.append(MockUser(username.strip(), password, normalize_company(company)))
    return tuple(users)


@dataclass(frozen=True)
class MockAuthenticator:
    """Utilizadores de teste (um por empresa, para testar e demonstrar). Sem nenhum, ninguém entra."""

    users: tuple[MockUser, ...]

    def authenticate(self, username: str, password: str) -> User | None:
        """Compara com cada utilizador de teste (sem distinguir maiúsculas no nome; em tempo constante)."""
        given_user, given_password = username.strip().casefold().encode(), password.encode()
        found = None
        for user in self.users:
            same_user = hmac.compare_digest(given_user, user.username.casefold().encode())
            same_password = hmac.compare_digest(given_password, user.password.encode())
            if same_user and same_password:
                found = user
        if found is None:
            return None
        return User(found.username, found.full_name, found.company)


# ---------------------------------------------------------------------------
# Sessão
# ---------------------------------------------------------------------------


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def _sign(payload: str, secret: str) -> str:
    return _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())


def create_session(user: User, secret: str, max_age: int, now: float | None = None) -> str:
    """Cria o valor do cookie de sessão: `dados.assinatura`, com o fim da validade nos dados.

    Args:
        user: Utilizador autenticado.
        secret: Chave de assinatura (`SECRET_KEY`).
        max_age: Validade em segundos.
        now: Instante atual (para testes).

    Returns:
        Valor do cookie.
    """
    expires = int((now if now is not None else time.time()) + max_age)
    payload = _b64(json.dumps({'u': user.username, 'n': user.full_name, 'c': user.company, 'exp': expires}).encode())
    return f'{payload}.{_sign(payload, secret)}'


def read_session(token: str | None, secret: str, now: float | None = None) -> User | None:
    """Valida o cookie de sessão.

    Returns:
        O utilizador, ou `None` se faltar, a assinatura não bater certo ou tiver expirado.
    """
    if not token or not secret or token.count('.') != 1:
        return None
    payload, signature = token.split('.')
    if not hmac.compare_digest(signature, _sign(payload, secret)):
        return None
    try:
        data = json.loads(_unb64(payload))
        expires, username, full_name = int(data['exp']), str(data['u']), str(data['n'])
    except ValueError, KeyError, TypeError:
        return None
    if expires < (now if now is not None else time.time()):
        return None
    return User(username, full_name, normalize_company(data.get('c')))


# ---------------------------------------------------------------------------
# Limite de tentativas
# ---------------------------------------------------------------------------


class LoginLimiter:
    """Bloqueia o login de uma conta depois de várias falhas seguidas, venham de onde vierem.

    Conta por conta (e não por endereço) para proteger a conta no AD: o AD bloqueia-a ao fim de 5 falhas em
    30 minutos, por isso a NORDICA-LIB para antes (3 falhas em 30 minutos, ver `config.py`). O endereço fica só
    nos logs. Guarda as falhas em memória (perdem-se ao reiniciar).

    Args:
        max_failures: Falhas permitidas dentro da janela.
        window: Janela em segundos.
        clock: Relógio (para testes).
    """

    def __init__(self, max_failures: int = 3, window: float = 1800.0, clock: Callable[[], float] = time.monotonic):
        self.max_failures = max_failures
        self.window = window
        self.clock = clock
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(address: str, username: str) -> str:  # noqa: ARG004 — o endereço não conta (ver a classe)
        return account_key(username)

    def _recent(self, key: str) -> list[float]:
        cutoff = self.clock() - self.window
        recent = [t for t in self._failures.get(key, []) if t > cutoff]
        if recent:
            self._failures[key] = recent
        else:
            self._failures.pop(key, None)
        return recent

    def retry_after(self, address: str, username: str) -> int:
        """Segundos até poder tentar de novo (0 se pode tentar já)."""
        with self._lock:
            recent = self._recent(self._key(address, username))
            if len(recent) < self.max_failures:
                return 0
            return max(1, int(recent[0] + self.window - self.clock()) + 1)

    def failure(self, address: str, username: str) -> None:
        """Regista uma falha."""
        with self._lock:
            key = self._key(address, username)
            self._failures[key] = [*self._recent(key), self.clock()]

    def success(self, address: str, username: str) -> None:
        """Esquece as falhas depois de um login certo."""
        with self._lock:
            self._failures.pop(self._key(address, username), None)

    def reset(self) -> None:
        """Esquece tudo (testes)."""
        with self._lock:
            self._failures.clear()
