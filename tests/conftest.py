"""Fixtures partilhadas dos testes."""

import os
from datetime import datetime
from http import HTTPStatus
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app import config, fs, main
from app.main import app

TZ = ZoneInfo('Europe/Lisbon')
UNC = '\\\\ndgfs01\\DATA$'
TEST_USER = 'teste'  # empresa ICA
TEST_USER_NORDIGAL = 'teste.nordigal'
TEST_PASSWORD = 'palavra-passe-de-teste'  # só para os testes


def _touch(path: Path, content: str = 'x', when: datetime | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8')
    if when:
        ts = when.replace(tzinfo=TZ).timestamp()
        os.utime(path, (ts, ts))


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """Árvore de teste.

    ```text
    root/
    ├── raiz.txt
    ├── Faturas/
    │   ├── Fatura_2026_03.pdf      (2026-03-15)
    │   ├── fatura_antiga.PDF       (2020-01-01)
    │   └── resumo.xlsx             (2026-03-31 23:30, hora de Lisboa)
    ├── Relatórios/
    │   ├── relatório anual 2026.docx
    │   └── sub/relatorio_2026_final.pdf
    ├── sem_acesso/secreto.pdf      (pasta sem permissões)
    └── atalho -> ../fora           (symlink para fora da raiz)
    fora/segredo.pdf
    ```
    """
    root = tmp_path / 'root'
    _touch(root / 'raiz.txt', 'olá')
    _touch(root / 'Faturas' / 'Fatura_2026_03.pdf', 'pdf', datetime(2026, 3, 15, 10))
    _touch(root / 'Faturas' / 'fatura_antiga.PDF', 'pdf', datetime(2020, 1, 1, 10))
    _touch(root / 'Faturas' / 'resumo.xlsx', 'xlsx', datetime(2026, 3, 31, 23, 30))
    _touch(root / 'Relatórios' / 'relatório anual 2026.docx')
    _touch(root / 'Relatórios' / 'sub' / 'relatorio_2026_final.pdf')
    _touch(root / 'sem_acesso' / 'secreto.pdf')
    _touch(tmp_path / 'fora' / 'segredo.pdf')
    (root / 'atalho').symlink_to(tmp_path / 'fora', target_is_directory=True)

    (root / 'sem_acesso').chmod(0)
    yield root
    (root / 'sem_acesso').chmod(0o755)


@pytest.fixture
def builder(tree: Path) -> fs.EntryBuilder:
    """Construtor de entradas sobre a árvore de teste."""
    return fs.EntryBuilder(root=tree, unc_prefix=UNC, tz=TZ)


@pytest.fixture
def anon_client(tree: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Cliente HTTP **sem sessão** sobre a árvore de teste.

    Índice numa pasta temporária, sem indexador, sem pastas proibidas (para bloquear, escrever
    `tree.parent / 'blocked.json'`), e os utilizadores de teste
    `TEST_USER` (ICA) e `TEST_USER_NORDIGAL`, com `TEST_PASSWORD`.
    """
    monkeypatch.setattr(config, 'ROOT_DIR', tree)
    monkeypatch.setattr(config, 'UNC_PREFIX', UNC)
    monkeypatch.setattr(config, 'TIMEZONE', TZ)
    monkeypatch.setattr(config, 'INDEX_PATH', tree.parent / 'var' / 'index.db')
    monkeypatch.setattr(config, 'INDEX_ENABLED', False)
    monkeypatch.setattr(config, 'CONTENT_INDEX_PATH', tree.parent / 'var' / 'content.db')
    monkeypatch.setattr(config, 'BLOCKED_FOLDERS_FILE', tree.parent / 'blocked.json')
    monkeypatch.setattr(config, 'SECRET_KEY', 'chave-de-teste')
    monkeypatch.setattr(config, 'COOKIE_SECURE', False)  # o TestClient usa http://
    monkeypatch.setattr(config, 'AUTH_BACKEND', 'mock')
    monkeypatch.setattr(config, 'FILE_ACCESS_CHECK', False)  # testes próprios em test_access.py
    monkeypatch.setattr(
        config, 'AUTH_MOCK_USERS', f'{TEST_USER}:ica:{TEST_PASSWORD};{TEST_USER_NORDIGAL}:nordigal:{TEST_PASSWORD}'
    )
    main.login_limiter.reset()
    return TestClient(app)


@pytest.fixture
def client(anon_client: TestClient) -> TestClient:
    """Como `anon_client`, mas já com sessão iniciada pelo utilizador de teste."""
    response = anon_client.post('/api/auth/login', json={'username': TEST_USER, 'password': TEST_PASSWORD})
    assert response.status_code == HTTPStatus.OK, response.text
    return anon_client


@pytest.fixture
def is_root() -> bool:
    """`True` se os testes correm como root (as permissões não se aplicam)."""
    return os.geteuid() == 0
