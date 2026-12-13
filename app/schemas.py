"""Modelos Pydantic de resposta da API."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class Entry(BaseModel):
    """Uma pasta ou um ficheiro dentro de `ROOT_DIR`.

    Attributes:
        name: Nome da pasta ou do ficheiro.
        path: Caminho relativo a `ROOT_DIR`, com `/` (vazio para a raiz).
        parent: Caminho relativo da pasta que o contém.
        is_dir: `True` se for uma pasta.
        ext: Extensão em minúsculas, sem ponto (vazia nas pastas).
        size: Tamanho em bytes (`None` nas pastas).
        mtime: Data de modificação, no fuso `TIMEZONE`.
        unc: Caminho para o Windows (`\\\\servidor\\partilha\\...`), se `UNC_PREFIX` estiver definido.
    """

    model_config = ConfigDict(frozen=True)

    name: str
    path: str
    parent: str
    is_dir: bool
    ext: str
    size: int | None
    mtime: datetime | None
    unc: str | None


class FolderContent(BaseModel):
    """Conteúdo de uma pasta.

    Attributes:
        path: Caminho relativo da pasta.
        unc: Caminho da pasta para o Windows.
        entries: Pastas primeiro e depois ficheiros, por nome.
        skipped: Entradas que não foi possível ler.
    """

    path: str
    unc: str | None
    entries: list[Entry]
    skipped: int = 0
