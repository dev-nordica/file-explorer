"""Pastas proibidas: lista lida de um ficheiro JSON (`BLOCKED_FOLDERS_FILE`).

Formato:

```json
{
  "_comentario": "chaves começadas por _ são ignoradas",
  "global": ["RH", "*confidencial*", "CORREIO/NORDIGAL/ADMINISTRACAO"]
}
```

Cada entrada de `global` é:

- um **nome** de pasta (sem `/`): bloqueia todas as pastas com esse nome, em qualquer nível; aceita `*` e `?`;
- um **caminho** relativo a `ROOT_DIR` (com `/` ou `\\`): bloqueia só essa pasta.

A comparação ignora maiúsculas e acentos. Uma pasta bloqueada esconde tudo o que tem dentro. Sem ficheiro,
ou com o ficheiro vazio, nada é bloqueado. Um ficheiro inválido **não** é ignorado (`BlocklistError`): a
aplicação recusa responder até ser corrigido, para não mostrar por engano o que se queria esconder.

O ficheiro é relido quando muda (data ou tamanho), sem reiniciar a aplicação.
"""

import fnmatch
import functools
import json
import logging
from dataclasses import dataclass
from pathlib import Path

from app import fs

logger = logging.getLogger(__name__)


class BlocklistError(Exception):
    """O ficheiro de pastas proibidas existe mas não é válido."""


@dataclass(frozen=True)
class Blocklist:
    """Pastas proibidas, já normalizadas (sem acentos, minúsculas).

    Attributes:
        names: Nomes ou padrões (`*`, `?`) aplicados a qualquer pasta.
        paths: Caminhos relativos à raiz, com `/`.
    """

    names: frozenset[str] = frozenset()
    paths: frozenset[str] = frozenset()

    def __bool__(self) -> bool:
        return bool(self.names or self.paths)

    @property
    def signature(self) -> str:
        """Texto que identifica a lista (vazio se não bloquear nada); guardado no índice."""
        if not self:
            return ''
        return json.dumps({'names': sorted(self.names), 'paths': sorted(self.paths)}, ensure_ascii=False)

    def _name_blocked(self, name: str) -> bool:
        return any(fnmatch.fnmatchcase(name, pattern) for pattern in self.names)

    def blocks(self, rel_path: str, *, is_dir: bool) -> bool:
        """Indica se o caminho está numa pasta proibida (ou é uma).

        Args:
            rel_path: Caminho relativo à raiz, com `/`.
            is_dir: Se o próprio caminho é uma pasta (um ficheiro só é bloqueado pelas pastas onde está).

        Returns:
            `True` se estiver bloqueado.
        """
        if not self or not rel_path:
            return False
        parts = fs.normalize(rel_path).split('/')
        folders = parts if is_dir else parts[:-1]
        for i, name in enumerate(folders):
            if self._name_blocked(name) or '/'.join(parts[: i + 1]) in self.paths:
                return True
        return False


EMPTY = Blocklist()


def parse(data: object) -> Blocklist:
    """Converte o conteúdo do JSON numa `Blocklist`.

    Raises:
        BlocklistError: Se a estrutura não for a esperada.
    """
    if not isinstance(data, dict):
        raise BlocklistError('o ficheiro tem de ser um objeto JSON, ex. {"global": ["RH"]}')
    entries = data.get('global', [])
    if not isinstance(entries, list) or not all(isinstance(e, str) for e in entries):
        raise BlocklistError('"global" tem de ser uma lista de textos')
    names: set[str] = set()
    paths: set[str] = set()
    for entry in entries:
        cleaned = fs.normalize(fs.clean_relative(entry.strip()))
        if not cleaned:
            continue
        (paths if '/' in cleaned else names).add(cleaned)
    return Blocklist(names=frozenset(names), paths=frozenset(paths))


@functools.lru_cache(maxsize=4)
def _load(path: str, _mtime_ns: int, _size: int) -> Blocklist:
    text = Path(path).read_text(encoding='utf-8-sig')
    if not text.strip():
        return EMPTY
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise BlocklistError(f'JSON inválido na linha {exc.lineno}, coluna {exc.colno}: {exc.msg}') from None
    blocklist = parse(data)
    logger.info('Pastas proibidas: %d nomes, %d caminhos (%s)', len(blocklist.names), len(blocklist.paths), path)
    return blocklist


def load(path: Path) -> Blocklist:
    """Lê a lista de pastas proibidas (com cache enquanto o ficheiro não mudar).

    Args:
        path: Ficheiro JSON.

    Returns:
        A lista; vazia se o ficheiro não existir ou estiver vazio.

    Raises:
        BlocklistError: Se o ficheiro for inválido.
    """
    try:
        st = path.stat()
    except FileNotFoundError:
        return EMPTY
    try:
        return _load(str(path), st.st_mtime_ns, st.st_size)
    except BlocklistError as exc:
        logger.error('Ficheiro de pastas proibidas inválido (%s): %s', path, exc)
        raise
