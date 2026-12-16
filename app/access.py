"""Permissões de cada utilizador nos ficheiros (modelo híbrido).

A conta da partilha (`adsearch`) lê tudo, para o índice e a pesquisa: todos veem os **nomes**. Antes de mostrar o
**conteúdo** de um ficheiro (abrir, pré-visualizar, descarregar, excertos e resultados encontrados pelo texto), a
aplicação pergunta ao próprio servidor de ficheiros se o utilizador o pode ler, com a identidade dele:

1. No login (`ad.KerberosDirectory`), com o TGT do utilizador, pede-se um bilhete só para o servidor de ficheiros
   (`cifs/<FILE_SERVER>`), guardado num ccache.
2. O ccache vai cifrado (AES-GCM, chave derivada da `SECRET_KEY`, ligado ao utilizador e à validade) num cookie
   `HttpOnly` próprio (`seal_ticket`), partido em vários se passar do limite de um cookie. Sobrevive a reinícios;
   a palavra-passe nunca é guardada, e o bilhete só serve para o servidor de ficheiros.
3. `AccessChecker` liga-se ao servidor por SMB com esse bilhete (`aiosmb`) e tenta abrir o ficheiro para leitura.
   Quem decide é o Windows, com as permissões NTFS e da partilha: `ACCESS_DENIED` = sem permissão. As respostas
   ficam em memória alguns minutos (`CACHE_SECONDS`).

Sem bilhete válido (sessão antiga, cookie apagado, bilhete expirado) a resposta é "entre de novo" (401): nunca se
mostra conteúdo sem confirmar.
"""

import asyncio
import base64
import hashlib
import logging
import os
import threading
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

logger = logging.getLogger(__name__)

COOKIE_PREFIX = 'explorer_files'
COOKIE_CHUNK = 3800  # carateres por cookie (o limite dos browsers é ~4096 bytes com o nome e os atributos)
MAX_CHUNKS = 4
NONCE_BYTES = 12
CACHE_SECONDS = 300.0
CACHE_MAX = 20_000
CONCURRENCY = 8  # aberturas em simultâneo na mesma ligação SMB
DENIED = frozenset({'ACCESS_DENIED', 'NETWORK_ACCESS_DENIED', 'PRIVILEGE_NOT_HELD'})
MISSING = frozenset({'OBJECT_NAME_NOT_FOUND', 'OBJECT_PATH_NOT_FOUND', 'NO_SUCH_FILE', 'BAD_NETWORK_NAME'})
ALLOWED_ANYWAY = frozenset({'SHARING_VIOLATION'})  # aberto noutro programa: a permissão foi confirmada antes


class Access(Enum):
    """Resposta do servidor de ficheiros para um utilizador e um ficheiro."""

    ALLOWED = 'allowed'
    DENIED = 'denied'
    MISSING = 'missing'


class TicketRejectedError(Exception):
    """O bilhete do utilizador já não serve (expirado ou inválido): é preciso entrar de novo."""


class AccessUnavailableError(Exception):
    """O servidor de ficheiros não respondeu: não é possível confirmar a permissão agora."""


# ---------------------------------------------------------------------------
# Cookie com o bilhete
# ---------------------------------------------------------------------------


def _key(secret: str) -> bytes:
    return hashlib.sha256(b'nordica-lib/bilhete-ficheiros\0' + secret.encode()).digest()


def _aad(username: str, expires: int) -> bytes:
    return f'{username.casefold()}\0{expires}'.encode()


def seal_ticket(ticket: bytes, username: str, secret: str, max_age: int, now: float | None = None) -> str:
    """Cifra o bilhete para o cookie: `validade.base64(nonce + cifra)`, ligado ao utilizador e à validade."""
    expires = int((now if now is not None else time.time()) + max_age)
    nonce = os.urandom(NONCE_BYTES)
    sealed = AESGCM(_key(secret)).encrypt(nonce, ticket, _aad(username, expires))
    return f'{expires}.{base64.urlsafe_b64encode(nonce + sealed).decode().rstrip("=")}'


def open_ticket(token: str | None, username: str, secret: str, now: float | None = None) -> bytes | None:
    """Decifra o bilhete do cookie; `None` se faltar, estiver adulterado, for de outro utilizador ou tiver expirado."""
    if not token or not secret or token.count('.') != 1:
        return None
    stamp, data = token.split('.')
    try:
        expires = int(stamp)
        raw = base64.urlsafe_b64decode(data + '=' * (-len(data) % 4))
        ticket = AESGCM(_key(secret)).decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:], _aad(username, expires))
    except ValueError, InvalidTag:
        return None
    if expires < (now if now is not None else time.time()):
        return None
    return ticket


def cookie_names() -> list[str]:
    """Nomes de todos os cookies possíveis do bilhete (para os apagar)."""
    return [f'{COOKIE_PREFIX}{i}' for i in range(MAX_CHUNKS)]


def split_cookie(value: str) -> dict[str, str]:
    """Parte o valor pelos cookies do bilhete. Raises ValueError se não couber em `MAX_CHUNKS`."""
    chunks = [value[i : i + COOKIE_CHUNK] for i in range(0, len(value), COOKIE_CHUNK)]
    if len(chunks) > MAX_CHUNKS:
        msg = f'bilhete grande demais para os cookies ({len(value)} carateres)'
        raise ValueError(msg)
    return {f'{COOKIE_PREFIX}{i}': chunk for i, chunk in enumerate(chunks)}


def join_cookie(cookies: Mapping[str, str]) -> str | None:
    """Junta o valor partido por `split_cookie` (pela ordem, até ao primeiro que falte)."""
    parts = []
    for name in cookie_names():
        part = cookies.get(name)
        if not part:
            break
        parts.append(part)
    return ''.join(parts) or None


# ---------------------------------------------------------------------------
# Verificação no servidor de ficheiros
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FileServer:
    """Servidor de ficheiros: nome (para o bilhete `cifs/<nome>`) e IP (o container não resolve `psm.local`)."""

    name: str
    ip: str


def parse_file_server(text: str) -> FileServer | None:
    """Lê `FILE_SERVER` (`nome=ip`, ex.: `ndgfs01.psm.local=10.250.30.11`); `None` se estiver vazio ou mal escrito."""
    name, sep, ip = text.strip().partition('=')
    if not sep or not name.strip() or not ip.strip():
        return None
    return FileServer(name.strip().casefold(), ip.strip())


def unc_parts(unc: str) -> tuple[str, str]:
    """Partilha e caminho de um UNC: `\\\\servidor\\DATA$\\a\\b.pdf` → `('DATA$', 'a\\b.pdf')`."""
    parts = unc.replace('/', '\\').lstrip('\\').split('\\', 2)
    if len(parts) < 3 or not parts[1] or not parts[2]:  # noqa: PLR2004 — servidor, partilha e caminho
        msg = f'caminho UNC sem partilha ou sem ficheiro: {unc!r}'
        raise ValueError(msg)
    return parts[1], parts[2]


def _status_name(error: object) -> str:
    status = getattr(error, 'ntstatus', None)
    return getattr(status, 'name', '') or str(error)


class AccessChecker:
    """Pergunta ao servidor de ficheiros, com o bilhete de cada utilizador, se ele pode ler um ficheiro."""

    def __init__(self, server: FileServer, realm: str, dc_ip: str, timeout: int = 10) -> None:
        self.server = server
        self.realm = realm.upper()
        self.dc_ip = dc_ip
        self.timeout = timeout
        self._cache: dict[tuple[str, str], tuple[float, Access]] = {}
        self._lock = threading.Lock()

    def check(self, ticket: bytes, username: str, unc: str) -> Access:
        """Permissão de leitura de um ficheiro (ver `check_many`)."""
        return self.check_many(ticket, username, [unc])[unc]

    def check_many(self, ticket: bytes, username: str, uncs: Iterable[str]) -> dict[str, Access]:
        """Permissão de leitura de vários ficheiros, numa só ligação SMB (com as respostas recentes em cache).

        Raises:
            TicketRejectedError: O servidor recusou o bilhete (expirado ou inválido).
            AccessUnavailableError: O servidor não respondeu.
        """
        now = time.monotonic()
        user = username.casefold()
        result: dict[str, Access] = {}
        pending = []
        with self._lock:
            for unc in dict.fromkeys(uncs):
                cached = self._cache.get((user, unc))
                if cached and now - cached[0] < CACHE_SECONDS:
                    result[unc] = cached[1]
                else:
                    pending.append(unc)
        if pending:
            fresh = asyncio.run(self._check_smb(ticket, username, pending))
            with self._lock:
                if len(self._cache) > CACHE_MAX:
                    self._cache.clear()
                for unc, access in fresh.items():
                    self._cache[user, unc] = (now, access)
            result.update(fresh)
        return result

    def forget(self, username: str) -> None:
        """Esquece as respostas guardadas de um utilizador (ex.: no logout)."""
        user = username.casefold()
        with self._lock:
            for key in [k for k in self._cache if k[0] == user]:
                del self._cache[key]

    async def _check_smb(self, ticket: bytes, username: str, uncs: list[str]) -> dict[str, Access]:
        from aiosmb.commons.connection.factory import SMBConnectionFactory  # noqa: PLC0415 — carregamento lento
        from aiosmb.commons.connection.target import SMBTarget  # noqa: PLC0415
        from asyauth.common.constants import asyauthSecret  # noqa: PLC0415
        from asyauth.common.credentials.kerberos import KerberosCredential  # noqa: PLC0415
        from asysocks.unicomm.common.target import UniProto, UniTarget  # noqa: PLC0415

        credential = KerberosCredential(
            base64.b64encode(ticket).decode(),
            username,
            self.realm,
            asyauthSecret.CCACHEB64,
            target=UniTarget(
                self.dc_ip, 88, UniProto.CLIENT_TCP, timeout=self.timeout, dc_ip=self.dc_ip, domain=self.realm
            ),
        )
        target = SMBTarget(
            self.server.ip, hostname=self.server.name, domain=self.realm, dc_ip=self.dc_ip, timeout=self.timeout
        )
        try:
            async with asyncio.timeout(self.timeout * 3):
                return await self._session(SMBConnectionFactory(credential, target), username, uncs)
        except (OSError, TimeoutError) as error:
            logger.warning('Servidor de ficheiros sem resposta (%s): %s', self.server.ip, error)
            raise AccessUnavailableError(str(error)) from None

    async def _session(self, factory: object, username: str, uncs: list[str]) -> dict[str, Access]:
        async with factory.get_connection() as connection:
            _, error = await connection.login()
            if error is not None:
                if isinstance(error, OSError | TimeoutError):
                    raise AccessUnavailableError(str(error))
                logger.info('Servidor de ficheiros recusou o bilhete de %r: %s', username, _status_name(error))
                raise TicketRejectedError(_status_name(error))
            limit = asyncio.Semaphore(CONCURRENCY)

            async def one(unc: str) -> tuple[str, Access]:
                async with limit:
                    return unc, await self._open(connection, unc)

            return dict(await asyncio.gather(*(one(unc) for unc in uncs)))

    async def _open(self, connection: object, unc: str) -> Access:
        from aiosmb.commons.interfaces.file import SMBFile  # noqa: PLC0415

        share, path = unc_parts(unc)
        smb_file = SMBFile.from_uncpath(f'\\\\{self.server.ip}\\{share}\\{path}')
        _, error = await smb_file.open(connection, 'r')
        if error is None:
            await smb_file.close()
            return Access.ALLOWED
        name = _status_name(error)
        if name in DENIED:
            return Access.DENIED
        if name in MISSING:
            return Access.MISSING
        if name in ALLOWED_ANYWAY:
            return Access.ALLOWED
        if isinstance(error, OSError | TimeoutError):
            raise AccessUnavailableError(str(error))
        logger.warning('Resposta inesperada do servidor de ficheiros para %r: %s', unc, name)
        return Access.DENIED  # na dúvida, não mostrar
