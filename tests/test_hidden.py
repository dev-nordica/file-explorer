"""Ficheiros e pastas com o atributo oculto do Windows: nunca aparecem nem se abrem.

Na partilha, o atributo chega pela montagem CIFS em `user.cifs.dosattrib`; aqui é escrito à mão nos
ficheiros temporários, com o mesmo formato (4 bytes, little-endian).
"""

import os
from http import HTTPStatus
from pathlib import Path

import pytest

from app import fs, index

NORMAL = 0x20  # arquivo
HIDDEN = 0x22  # oculto + arquivo (como o STDFunctions.xlsm na partilha)
MANY = 1000


def _set_attributes(path: Path, value: int) -> None:
    os.setxattr(path, fs.DOS_ATTRIBUTES_XATTR, value.to_bytes(4, 'little'), follow_symlinks=False)


@pytest.fixture
def hidden_tree(tree: Path) -> Path:
    """Árvore de teste com `Faturas/resumo.xlsx` oculto e a pasta `Relatórios/sub` oculta."""
    try:
        _set_attributes(tree / 'Faturas' / 'resumo.xlsx', HIDDEN)
    except OSError:
        pytest.skip('o sistema de ficheiros dos testes não aceita atributos estendidos')
    _set_attributes(tree / 'Faturas' / 'Fatura_2026_03.pdf', NORMAL)
    _set_attributes(tree / 'Relatórios' / 'sub', HIDDEN)
    return tree


@pytest.mark.parametrize(
    ('value', 'expected'),
    [(HIDDEN, True), (NORMAL, False), (0x10, False), (0x2026, True), (0x2, True)],
)
def test_is_hidden(tmp_path, value, expected):
    target = tmp_path / 'f'
    target.write_text('x')
    _set_attributes(target, value)
    assert fs.is_hidden(target) is expected


def test_without_attribute_is_not_hidden(tmp_path):
    target = tmp_path / 'f'
    target.write_text('x')
    assert fs.is_hidden(target) is False
    assert fs.is_hidden(tmp_path / 'nao-existe') is False


def test_short_attribute_is_ignored(tmp_path):
    target = tmp_path / 'f'
    target.write_text('x')
    os.setxattr(target, fs.DOS_ATTRIBUTES_XATTR, b'\x22')
    assert fs.is_hidden(target) is False


def test_list_and_tree_hide_hidden_entries(builder, hidden_tree):
    names = [e.name for e in fs.list_folder(builder, 'Faturas').entries]
    assert names == ['Fatura_2026_03.pdf', 'fatura_antiga.PDF']
    assert fs.list_folder(builder, 'Relatórios', dirs_only=True).entries == []


@pytest.mark.parametrize('path', ['Faturas/resumo.xlsx', 'Relatórios/sub', 'Relatórios/sub/relatorio_2026_final.pdf'])
def test_hidden_paths_are_not_found(builder, hidden_tree, path):
    with pytest.raises(fs.PathNotFoundError):
        fs.resolve_path(hidden_tree, path)


def test_live_search_skips_hidden_entries_and_their_content(builder, hidden_tree):
    criteria = fs.SearchCriteria(tz=builder.tz)
    found = {e.path for e in fs.search(builder, '', criteria, fs.SearchLimits(MANY, 60.0))}
    assert 'Faturas/resumo.xlsx' not in found
    assert not any(p.startswith('Relatórios/sub') for p in found)
    assert 'Faturas/Fatura_2026_03.pdf' in found


def test_index_excludes_hidden_entries(builder, hidden_tree, tmp_path):
    index_path = tmp_path / 'var' / 'index.db'
    index.build_index(hidden_tree, index_path)
    criteria = fs.SearchCriteria(tz=builder.tz)
    entries, _ = index.search_index(builder, index_path, '', criteria, MANY)
    found = {e.path for e in entries}
    assert 'Faturas/resumo.xlsx' not in found
    assert not any(p.startswith('Relatórios/sub') for p in found)
    assert 'Faturas/Fatura_2026_03.pdf' in found


def test_api_hides_hidden_entries(client, hidden_tree):
    names = [e['name'] for e in client.get('/api/list', params={'path': 'Faturas'}).json()['entries']]
    assert 'resumo.xlsx' not in names
    assert client.get('/api/list', params={'path': 'Relatórios/sub'}).status_code == HTTPStatus.NOT_FOUND
    download = client.get('/api/download', params={'path': 'Faturas/resumo.xlsx'})
    assert download.status_code == HTTPStatus.NOT_FOUND
