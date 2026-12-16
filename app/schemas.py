"""Modelos Pydantic de resposta da API."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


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
        snippet: Nos resultados encontrados pelo conteúdo, o excerto onde o texto aparece (palavras encontradas
            entre os caracteres `\x02` e `\x03`); `None` nos outros.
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
    snippet: str | None = None


class FileTypeOption(BaseModel):
    """Opção do filtro "Tipo" (configurada em `FILE_TYPES`).

    Attributes:
        label: Nome mostrado no menu.
        extensions: Extensões, sem ponto.
    """

    label: str
    extensions: list[str]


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


class IndexStatus(BaseModel):
    """Estado do índice.

    Attributes:
        available: Há um índice pronto a usar.
        built_at: Fim da última indexação (fuso `TIMEZONE`).
        age_minutes: Minutos desde a última indexação.
        duration: Duração da última indexação, em segundos.
        files: Ficheiros no índice.
        folders: Pastas no índice.
        skipped: Pastas que não foi possível ler na última indexação.
        interval_minutes: Intervalo entre indexações (`REINDEX_MINUTES`).
        enabled: O indexador em segundo plano está ativo neste processo.
        running: Está a indexar agora.
        next_run: Próxima indexação prevista.
        last_error: Erro da última indexação, se falhou.
        content_types: Extensões pesquisadas no conteúdo (`CONTENT_TYPES` com extrator).
        content_files: Ficheiros com texto no índice de conteúdo.
        content_without_text: Ficheiros sem texto (digitalizações, que só com OCR).
        content_unreadable: Ficheiros que não foi possível ler (sem permissão, danificados ou grandes demais).
        content_pending: Ficheiros por ler na passagem em curso (0 se não estiver a correr).
        content_running: Está a ler conteúdo agora.
    """

    available: bool
    built_at: datetime | None
    age_minutes: float | None
    duration: float | None
    files: int | None
    folders: int | None
    skipped: int | None
    interval_minutes: int
    enabled: bool
    running: bool
    next_run: datetime | None
    last_error: str | None
    content_types: list[str] = []
    content_files: int = 0
    content_without_text: int = 0
    content_unreadable: int = 0
    content_pending: int = 0
    content_running: bool = False


class LoginRequest(BaseModel):
    """Credenciais de login (mesmos limites do login da API)."""

    username: str = Field(min_length=2, max_length=50, description='Utilizador')
    password: str = Field(min_length=3, max_length=200, description='Palavra-passe')


class UserInfo(BaseModel):
    """Utilizador autenticado."""

    username: str
    full_name: str
    company: str = Field(description='Empresa (ica ou nordigal); define a identidade visual')


class PreviewTypes(BaseModel):
    """Extensões com pré-visualização.

    Attributes:
        inline: Abrem no browser (`/api/view`); as outras descarregam-se.
        thumbnail: Têm miniatura (`/api/thumbnail`).
    """

    inline: list[str]
    thumbnail: list[str]
