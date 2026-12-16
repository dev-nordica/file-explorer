"""Pré-visualização (`app.preview`): miniaturas e abertura no browser."""

import io
import os
import time
from http import HTTPStatus
from pathlib import Path

import pytest
from PIL import Image

from app import preview
from app.main import app
from tests.test_content import make_pdf

JPEG = b'\xff\xd8'


def _settings(tmp_path: Path, **changes) -> preview.PreviewSettings:
    values = {'cache_dir': tmp_path / 'thumbs', 'max_bytes': 10_000_000, 'timeout': 20.0, 'max_cached': 100}
    return preview.PreviewSettings(**(values | changes))


def _image(path: Path, size=(1200, 800), mode='RGB', fmt='PNG') -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new(mode, size, {'RGBA': (200, 30, 30, 128), 'RGB': (200, 30, 30)}.get(mode, 0)).save(path, fmt)
    return path


def _size(data: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(data)) as image:
        assert image.format == 'JPEG'
        return image.size


@pytest.fixture
def files(tree: Path) -> Path:
    make_pdf(tree / 'Docs' / 'contrato.pdf', 'Contrato de fornecimento')
    (tree / 'Docs' / 'danificado.pdf').write_bytes(b'isto nao e um pdf')
    _image(tree / 'Docs' / 'foto.png', mode='RGBA')
    _image(tree / 'Docs' / 'foto.jpg', fmt='JPEG')
    (tree / 'Docs' / 'pagina.html').write_text('<script>alert(1)</script>', encoding='utf-8')
    (tree / 'Docs' / 'desenho.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding='utf-8')
    return tree


@pytest.fixture
def thumbnailer(tmp_path: Path):
    """Gerador de miniaturas com cache numa pasta temporária, também usado pela aplicação."""
    generator = preview.Thumbnailer(_settings(tmp_path))
    app.state.thumbnailer = generator
    yield generator
    generator.close()
    app.state.thumbnailer = None


# --- geração (sem processo filho) ----------------------------------------------------------


def _two_page_pdf(path: Path) -> Path:
    """PDF de duas páginas (a primeira ao alto, a segunda ao baixo), feito com o pypdfium2."""
    import pypdfium2 as pdfium  # noqa: PLC0415

    pdf = pdfium.PdfDocument.new()
    pdf.new_page(612, 792)
    pdf.new_page(792, 612)
    pdf.save(str(path))
    pdf.close()
    return path


def test_render_pdf_second_page(files):
    path = _two_page_pdf(files / 'Docs' / 'duas.pdf')
    width, height = _size(preview.render_pdf(str(path), 2))
    assert width > height
    with pytest.raises(preview.PageNotFoundError):
        preview.render_pdf(str(path), 3)


def test_render_image_has_only_one_page(files):
    with pytest.raises(preview.PageNotFoundError):
        preview.render(str(files / 'Docs' / 'foto.png'), 'png', 2)


def test_render_pdf_first_page(files):
    width, height = _size(preview.render_pdf(str(files / 'Docs' / 'contrato.pdf')))
    assert max(width, height) == preview.THUMB_SIZE
    assert height > width  # página A4/carta ao alto


def test_render_image_keeps_aspect_and_flattens_transparency(files):
    assert _size(preview.render_image(str(files / 'Docs' / 'foto.png'))) == (760, 507)


def test_render_image_refuses_huge_images(tmp_path):
    path = _image(tmp_path / 'enorme.png', size=(9000, 8000), mode='L')
    with pytest.raises(preview.PreviewError, match='grande demais'):
        preview.render_image(str(path))


# --- Thumbnailer (processo filho e cache) --------------------------------------------------


def test_thumbnail_is_cached_until_file_changes(files, thumbnailer, monkeypatch):
    target = files / 'Docs' / 'foto.jpg'
    first = thumbnailer.thumbnail(target, 'jpg')
    assert first.startswith(JPEG)
    calls = []
    monkeypatch.setattr(thumbnailer, '_render', lambda *a: calls.append(a) or (True, b'novo'))
    assert thumbnailer.thumbnail(target, 'jpg') == first
    assert calls == []
    later = time.time() + 60
    os.utime(target, (later, later))
    assert thumbnailer.thumbnail(target, 'jpg') == b'novo'


def test_thumbnail_pages_are_cached_apart_and_missing_page_is_not_a_failure(files, thumbnailer):
    target = files / 'Docs' / 'contrato.pdf'  # uma página só
    first = thumbnailer.thumbnail(target, 'pdf', 1)
    for _ in range(2):  # a página que falta nunca fica registada como falha do ficheiro
        with pytest.raises(preview.PageNotFoundError):
            thumbnailer.thumbnail(target, 'pdf', 2)
    assert thumbnailer.thumbnail(target, 'pdf', 1) == first
    assert not list((thumbnailer.settings.cache_dir).glob('*/*.err'))
    with pytest.raises(preview.PageNotFoundError):
        thumbnailer.thumbnail(target, 'pdf', preview.MAX_PAGES + 1)


def test_thumbnail_failure_is_remembered(files, thumbnailer, monkeypatch):
    target = files / 'Docs' / 'danificado.pdf'
    with pytest.raises(preview.PreviewError):
        thumbnailer.thumbnail(target, 'pdf')
    monkeypatch.setattr(thumbnailer, '_render', lambda *a: pytest.fail('não devia voltar a tentar'))
    with pytest.raises(preview.PreviewError, match='falhou antes'):
        thumbnailer.thumbnail(target, 'pdf')


def test_thumbnail_limits(files, tmp_path):
    small = preview.Thumbnailer(_settings(tmp_path, max_bytes=10))
    with pytest.raises(preview.PreviewError, match='grande demais'):
        small.thumbnail(files / 'Docs' / 'contrato.pdf', 'pdf')
    with pytest.raises(preview.PreviewError, match='tipo sem miniatura'):
        small.thumbnail(files / 'raiz.txt', 'txt')


def test_thumbnail_stuck_worker_is_killed_and_restarted(files, tmp_path):
    """Um FIFO sem escritor deixa a leitura parada para sempre: o processo filho tem de ser morto."""
    stuck = tmp_path / 'trava.png'
    os.mkfifo(stuck)
    generator = preview.Thumbnailer(_settings(tmp_path, timeout=3))
    try:
        ok, message = generator._render(str(stuck), 'png')  # noqa: SLF001
        assert not ok
        assert 'demorou' in message
        assert generator.thumbnail(files / 'Docs' / 'foto.jpg', 'jpg').startswith(JPEG)  # processo novo
    finally:
        generator.close()


def test_prune_removes_oldest(tmp_path):
    generator = preview.Thumbnailer(_settings(tmp_path, max_cached=2))
    folder = tmp_path / 'thumbs' / 'ab'
    folder.mkdir(parents=True)
    for n in range(4):
        path = folder / f'{n}.jpg'
        path.write_bytes(b'x')
        os.utime(path, (1000 + n, 1000 + n))
    assert generator.prune() == 2  # noqa: PLR2004
    assert sorted(p.name for p in folder.iterdir()) == ['2.jpg', '3.jpg']


# --- rotas ---------------------------------------------------------------------------------


def test_thumbnail_route(client, files, thumbnailer):
    response = client.get('/api/thumbnail', params={'path': 'Docs/contrato.pdf'})
    assert response.status_code == HTTPStatus.OK
    assert response.headers['content-type'] == 'image/jpeg'
    assert response.content.startswith(JPEG)


@pytest.mark.parametrize(
    ('path', 'expected'),
    [
        ('Docs/danificado.pdf', HTTPStatus.UNPROCESSABLE_CONTENT),
        ('raiz.txt', HTTPStatus.UNSUPPORTED_MEDIA_TYPE),
        ('Docs/nao_existe.pdf', HTTPStatus.NOT_FOUND),
        ('../fora/segredo.pdf', HTTPStatus.NOT_FOUND),
        ('Docs', HTTPStatus.BAD_REQUEST),
    ],
)
def test_thumbnail_route_errors(client, files, thumbnailer, path, expected):
    assert client.get('/api/thumbnail', params={'path': path}).status_code == expected


def test_thumbnail_route_pages(client, files, thumbnailer):
    _two_page_pdf(files / 'Docs' / 'duas.pdf')
    response = client.get('/api/thumbnail', params={'path': 'Docs/duas.pdf', 'page': 2})
    assert response.status_code == HTTPStatus.OK
    assert response.content.startswith(JPEG)
    one_page = client.get('/api/thumbnail', params={'path': 'Docs/contrato.pdf', 'page': 2})
    assert one_page.status_code == HTTPStatus.NOT_FOUND
    too_far = client.get('/api/thumbnail', params={'path': 'Docs/duas.pdf', 'page': preview.MAX_PAGES + 1})
    assert too_far.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


def test_thumbnail_busy_is_503(client, files, thumbnailer, monkeypatch):
    def busy(*args):
        raise preview.PreviewBusyError('ocupado')

    monkeypatch.setattr(thumbnailer, '_render', busy)
    response = client.get('/api/thumbnail', params={'path': 'Docs/foto.jpg'})
    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE


def test_view_pdf_inline_without_sandbox(client, files):
    response = client.get('/api/view', params={'path': 'Docs/contrato.pdf'})
    assert response.status_code == HTTPStatus.OK
    assert response.headers['content-type'] == 'application/pdf'
    assert response.headers['content-disposition'].startswith('inline')
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert 'content-security-policy' not in response.headers  # o leitor de PDF do Chrome não funciona isolado


@pytest.mark.parametrize(('path', 'media'), [('raiz.txt', 'text/plain; charset=utf-8'), ('Docs/foto.png', 'image/png')])
def test_view_text_and_images_are_sandboxed(client, files, path, media):
    response = client.get('/api/view', params={'path': path})
    assert response.status_code == HTTPStatus.OK
    assert response.headers['content-type'] == media
    assert response.headers['content-security-policy'].startswith('sandbox')
    assert response.headers['x-content-type-options'] == 'nosniff'


@pytest.mark.parametrize('path', ['Docs/pagina.html', 'Docs/desenho.svg', 'Faturas/resumo.xlsx'])
def test_view_refuses_active_or_office_types(client, files, path):
    assert client.get('/api/view', params={'path': path}).status_code == HTTPStatus.UNSUPPORTED_MEDIA_TYPE


def test_view_head_and_errors(client, files):
    response = client.head('/api/view', params={'path': 'Docs/contrato.pdf'})
    assert response.status_code == HTTPStatus.OK
    assert not response.content
    assert client.get('/api/view', params={'path': '../fora/segredo.pdf'}).status_code == HTTPStatus.NOT_FOUND
    assert client.get('/api/view', params={'path': 'Docs'}).status_code == HTTPStatus.BAD_REQUEST


def test_preview_routes_require_login(anon_client, files):
    for route in ('/api/view', '/api/thumbnail'):
        assert anon_client.get(route, params={'path': 'Docs/contrato.pdf'}).status_code == HTTPStatus.UNAUTHORIZED


def test_preview_types(client):
    types = client.get('/api/preview-types').json()
    assert 'pdf' in types['inline']
    assert 'svg' not in types['inline']
    assert 'html' not in types['inline']
    assert {'pdf', 'jpg'} <= set(types['thumbnail'])
