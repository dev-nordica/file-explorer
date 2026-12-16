"""Pré-visualização dos ficheiros: miniaturas e abertura no browser.

- **Miniaturas** (`Thumbnailer`): as primeiras páginas de um PDF (`MAX_PAGES`) ou a própria imagem, reduzidas e em
  JPEG. Geradas
  num processo filho (`spawn`, prioridade baixa, tempo máximo), como a extração de texto em `content.py`: um
  ficheiro que rebente ou encrave a biblioteca só mata esse processo. Ficam em cache em disco
  (`PREVIEW_CACHE_DIR`), com o tamanho e a data do ficheiro na chave: um ficheiro alterado gera outra. As falhas
  também ficam registadas, para não repetir o trabalho a cada clique.
- **Abrir no browser** (`INLINE_TYPES`): só tipos que o browser mostra sem correr código da partilha (PDF,
  imagens rasterizadas, texto). SVG e HTML ficam de fora: correriam com a origem da aplicação. O tipo MIME é
  sempre o desta tabela, nunca adivinhado (`nosniff`).
"""

import hashlib
import io
import logging
import multiprocessing
import os
import threading
from contextlib import suppress
from dataclasses import dataclass
from multiprocessing.connection import Connection
from pathlib import Path

logger = logging.getLogger(__name__)

CACHE_VERSION = '2'  # mudar quando mudar o formato das miniaturas
THUMB_SIZE = 760  # lado maior, em píxeis (A4 ao alto: ~540 de largura, legível no cartão)
MAX_PAGES = 2  # páginas de um PDF com miniatura
JPEG_QUALITY = 80
PDF_RENDER_WIDTH = 2 * THUMB_SIZE  # desenha a página com o dobro e reduz: fica mais nítida
MAX_IMAGE_PIXELS = 60_000_000  # imagens maiores são recusadas (proteção contra "bombas" de descompressão)
PRUNE_EVERY = 100  # miniaturas novas entre limpezas da cache

# Tipos que abrem no browser, com o tipo MIME enviado. `sandbox`: pode ir isolado (sem scripts, origem própria);
# o PDF não, porque o leitor de PDF do Chrome deixa de funcionar dentro do isolamento.
INLINE_TYPES: dict[str, tuple[str, bool]] = {
    'pdf': ('application/pdf', False),
    'png': ('image/png', True),
    'jpg': ('image/jpeg', True),
    'jpeg': ('image/jpeg', True),
    'gif': ('image/gif', True),
    'webp': ('image/webp', True),
    'txt': ('text/plain; charset=utf-8', True),
    'log': ('text/plain; charset=utf-8', True),
}
IMAGE_TYPES = frozenset({'png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'tif', 'tiff'})
THUMBNAIL_TYPES = frozenset({'pdf'} | IMAGE_TYPES)


class PreviewError(Exception):
    """Não foi possível gerar a miniatura (ficheiro danificado, protegido, grande demais ou demorado)."""


class PageNotFoundError(PreviewError):
    """A página pedida não existe (o PDF tem menos páginas, ou é uma imagem)."""


class PreviewBusyError(PreviewError):
    """O gerador de miniaturas está ocupado há demasiado tempo."""


# ---------------------------------------------------------------------------
# Geração (corre no processo filho)
# ---------------------------------------------------------------------------


def _to_jpeg(image) -> bytes:  # noqa: ANN001 — PIL.Image, importado só no processo filho
    from PIL import Image  # noqa: PLC0415

    image.thumbnail((THUMB_SIZE, THUMB_SIZE))
    if image.mode != 'RGB':
        rgba = image.convert('RGBA')
        image = Image.new('RGB', rgba.size, 'white')  # transparência sobre branco, como numa folha
        image.paste(rgba, mask=rgba.getchannel('A'))
    out = io.BytesIO()
    image.save(out, 'JPEG', quality=JPEG_QUALITY, optimize=True)
    return out.getvalue()


def render_pdf(path: str, page_number: int = 1) -> bytes:
    """Miniatura de uma página de um PDF (a contar de 1)."""
    import pypdfium2 as pdfium  # noqa: PLC0415

    pdf = pdfium.PdfDocument(path)
    try:
        if page_number > len(pdf):
            raise PageNotFoundError(f'o PDF tem {len(pdf)} página(s)')
        page = pdf[page_number - 1]
        try:
            width = page.get_width() or 1
            bitmap = page.render(scale=min(PDF_RENDER_WIDTH / width, 4))
            return _to_jpeg(bitmap.to_pil())
        finally:
            page.close()
    finally:
        pdf.close()


def render_image(path: str) -> bytes:
    """Miniatura de uma imagem (a primeira imagem, num GIF ou TIFF com várias)."""
    from PIL import Image, ImageOps  # noqa: PLC0415

    Image.MAX_IMAGE_PIXELS = 2 * MAX_IMAGE_PIXELS  # a biblioteca só avisa acima disto; o limite é o de baixo
    with Image.open(path) as image:  # só lê o cabeçalho: o tamanho confere-se antes de descodificar
        if image.width * image.height > MAX_IMAGE_PIXELS:
            raise PreviewError(f'imagem grande demais ({image.width}x{image.height})')
        image.draft('RGB', (THUMB_SIZE, THUMB_SIZE))  # JPEG: descodifica já reduzido (muito mais rápido)
        return _to_jpeg(ImageOps.exif_transpose(image))


def render(path: str, ext: str, page: int = 1) -> bytes:
    """Gera a miniatura de uma página de um ficheiro, pela extensão (uma imagem só tem a página 1)."""
    if ext == 'pdf':
        return render_pdf(path, page)
    if page != 1:
        raise PageNotFoundError('uma imagem só tem uma página')
    return render_image(path)


def _worker(conn: Connection) -> None:
    """Ciclo do processo filho: recebe `(caminho, extensão, página)` e devolve `(True, jpeg)` ou `(False, erro)`.

    Uma página inexistente devolve `(None, mensagem)`, para não ficar registada como falha do ficheiro.
    """
    with suppress(OSError):
        os.nice(10)
    while True:
        try:
            request = conn.recv()
        except EOFError:
            return
        if request is None:
            return
        try:
            result = (True, render(*request))
        except PageNotFoundError as exc:
            result = (None, str(exc))
        except Exception as exc:  # noqa: BLE001 — qualquer falha de um ficheiro é só "sem miniatura"
            result = (False, f'{type(exc).__name__}: {exc}'[:200])
        conn.send(result)


# ---------------------------------------------------------------------------
# Processo filho e cache
# ---------------------------------------------------------------------------


def cache_key(target: Path, size: int, mtime_ns: int, page: int = 1) -> str:
    """Chave da cache: muda quando o ficheiro muda (tamanho ou data) e é uma por página."""
    raw = f'{CACHE_VERSION}\0{target}\0{size}\0{mtime_ns}\0{page}'
    return hashlib.sha256(raw.encode('utf-8', 'surrogateescape')).hexdigest()


@dataclass(frozen=True)
class PreviewSettings:
    """Configuração das miniaturas (ver `config.py`)."""

    cache_dir: Path
    max_bytes: int  # ficheiros maiores não geram miniatura
    timeout: float  # por ficheiro
    max_cached: int  # miniaturas guardadas; acima disto apagam-se as mais antigas


class Thumbnailer:
    """Gera miniaturas num processo filho, uma de cada vez, com cache em disco."""

    def __init__(self, settings: PreviewSettings) -> None:
        self.settings = settings
        self._ctx = multiprocessing.get_context('spawn')
        self._lock = threading.Lock()
        self._process: multiprocessing.process.BaseProcess | None = None
        self._conn: Connection | None = None
        self._written = 0

    def thumbnail(self, target: Path, ext: str, page: int = 1) -> bytes:
        """Miniatura de uma página de um ficheiro (da cache, se existir).

        Raises:
            PageNotFoundError: A página não existe (não fica registada como falha).
            PreviewError: Tipo sem miniatura, ficheiro grande demais ou falha ao gerar (também se falhou antes).
            PreviewBusyError: Outra miniatura demorou demais e esta não chegou a ser feita.
        """
        if ext not in THUMBNAIL_TYPES:
            raise PreviewError(f'tipo sem miniatura: {ext}')
        if not 1 <= page <= MAX_PAGES:
            raise PageNotFoundError(f'só há miniaturas das primeiras {MAX_PAGES} páginas')
        stat = target.stat()
        if stat.st_size > self.settings.max_bytes:
            raise PreviewError('ficheiro grande demais')
        key = cache_key(target, stat.st_size, stat.st_mtime_ns, page)
        folder = self.settings.cache_dir / key[:2]
        done, failed = folder / f'{key}.jpg', folder / f'{key}.err'
        with suppress(FileNotFoundError):
            return done.read_bytes()
        if failed.exists():
            raise PreviewError('falhou antes')
        ok, data = self._render(str(target), ext, page)
        if ok is None:
            raise PageNotFoundError(data)
        folder.mkdir(parents=True, exist_ok=True)
        if not ok:
            logger.info('Sem miniatura para %s: %s', target, data)
            failed.write_text(data, encoding='utf-8')
            raise PreviewError(data)
        temp = done.with_suffix('.tmp')
        temp.write_bytes(data)
        temp.replace(done)
        self._written += 1
        if self._written % PRUNE_EVERY == 0:
            self.prune()
        return data

    def _render(self, path: str, ext: str, page: int = 1) -> tuple[bool | None, bytes | str]:
        # Uma de cada vez; quem espera mais do que o tempo máximo desiste (503) em vez de ficar pendurado.
        if not self._lock.acquire(timeout=self.settings.timeout):
            raise PreviewBusyError('gerador de miniaturas ocupado')
        try:
            if self._process is None or not self._process.is_alive():
                self._kill()
                self._start()
            try:
                self._conn.send((path, ext, page))
                if self._conn.poll(self.settings.timeout):
                    return self._conn.recv()
                message = f'demorou mais de {self.settings.timeout:.0f} s'
            except (EOFError, OSError) as exc:
                message = f'o processo das miniaturas falhou ({type(exc).__name__})'
            self._kill()  # encravado ou morto: o próximo pedido arranca um processo novo
            return False, message
        finally:
            self._lock.release()

    def _start(self) -> None:
        parent, child = self._ctx.Pipe()
        self._process = self._ctx.Process(target=_worker, args=(child,), daemon=True, name='explorer-thumbnails')
        self._process.start()
        child.close()
        self._conn = parent

    def _kill(self) -> None:
        if self._process is not None:
            self._process.kill()
            self._process.join(5)
        if self._conn is not None:
            self._conn.close()
        self._process = self._conn = None

    def prune(self) -> int:
        """Apaga as entradas mais antigas da cache acima de `max_cached`. Devolve quantas apagou."""
        files = [p for p in self.settings.cache_dir.glob('*/*') if p.suffix in {'.jpg', '.err'}]
        excess = len(files) - self.settings.max_cached
        if excess <= 0:
            return 0
        files.sort(key=lambda p: p.stat().st_mtime)
        for path in files[:excess]:
            path.unlink(missing_ok=True)
        return excess

    def close(self) -> None:
        """Termina o processo filho."""
        with self._lock:
            if self._conn is not None:
                with suppress(OSError):
                    self._conn.send(None)
            if self._process is not None:
                self._process.join(5)
            self._kill()
