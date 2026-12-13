"""Autenticação: quem pode entrar, sessão em cookie assinado e limite de tentativas.

A validação da palavra-passe fica atrás de um `Authenticator`, para se poder trocar sem mexer no resto:

- `MockAuthenticator` (agora): um só utilizador de teste, definido no `.env`.
- Mais tarde: validar no login da API (`POST /api/v1/auth/login`), que devolve os dados do utilizador.

Em qualquer caso, o browser só recebe um cookie de sessão do Explorer (`HttpOnly`, assinado com HMAC e com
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
from dataclasses import dataclass
from typing import Protocol

logger = logging.getLogger(__name__)

COOKIE_NAME = 'explorer_session'


@dataclass(frozen=True)
class User:
    """Utilizador autenticado.

    Attributes:
        username: Identificador de login.
        full_name: Nome para mostrar.
    """

    username: str
    full_name: str = ''


class Authenticator(Protocol):
    """Valida credenciais."""

    def authenticate(self, username: str, password: str) -> User | None:
        """Devolve o utilizador se as credenciais forem válidas, senão `None`."""
        ...


@dataclass(frozen=True)
class MockAuthenticator:
    """Um só utilizador de teste. Sem utilizador ou palavra-passe configurados, ninguém entra."""

    username: str
    password: str
    full_name: str = 'Utilizador de teste'

    def authenticate(self, username: str, password: str) -> User | None:
        """Compara com o utilizador de teste (sem distinguir maiúsculas no nome; em tempo constante)."""
        if not (self.username and self.password):
            return None
        same_user = hmac.compare_digest(username.strip().casefold().encode(), self.username.casefold().encode())
        same_password = hmac.compare_digest(password.encode(), self.password.encode())
        return User(self.username, self.full_name) if same_user and same_password else None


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
    payload = _b64(json.dumps({'u': user.username, 'n': user.full_name, 'exp': expires}).encode())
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
    return User(username, full_name)


# ---------------------------------------------------------------------------
# Limite de tentativas
# ---------------------------------------------------------------------------


class LoginLimiter:
    """Bloqueia o login de um utilizador num endereço depois de várias falhas seguidas.

    Guarda as falhas em memória (perdem-se ao reiniciar; chega para travar tentativas em série).

    Args:
        max_failures: Falhas permitidas dentro da janela.
        window: Janela em segundos.
        clock: Relógio (para testes).
    """

    def __init__(self, max_failures: int = 5, window: float = 900.0, clock: Callable[[], float] = time.monotonic):
        self.max_failures = max_failures
        self.window = window
        self.clock = clock
        self._failures: dict[tuple[str, str], list[float]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(address: str, username: str) -> tuple[str, str]:
        return address, username.strip().casefold()

    def _recent(self, key: tuple[str, str]) -> list[float]:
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
