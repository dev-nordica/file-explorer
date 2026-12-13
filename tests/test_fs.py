"""Testes de `app.fs`: caminhos, listagem e pesquisa direta."""

from datetime import date

import pytest

from app import fs

NO_TIMEOUT = 60.0
MANY = 1000
TWO = 2


def _search(builder, path='', **kwargs):
    stats = fs.SearchStats()
    max_results = kwargs.pop('max_results', MANY)
    criteria = fs.SearchCriteria(tz=builder.tz, **kwargs)
    found = list(fs.search(builder, path, criteria, fs.SearchLimits(max_results, NO_TIMEOUT), stats))
    return sorted(e.path for e in found), stats


# --- caminhos ---------------------------------------------------------------


@pytest.mark.parametrize(
    ('raw', 'expected'),
    [
        (None, ''),
        ('', ''),
        ('/', ''),
        ('Faturas', 'Faturas'),
        ('\\Faturas\\', 'Faturas'),
        ('Relatórios\\sub', 'Relatórios/sub'),
        ('./Faturas//x', 'Faturas/x'),
    ],
)
def test_clean_relative(raw, expected):
    assert fs.clean_relative(raw) == expected


@pytest.mark.parametrize(
    'bad', ['..', '../fora', 'Faturas/../../fora', '/../fora', '..\\fora', 'atalho', 'atalho/segredo.pdf']
)
def test_resolve_path_rejects_outside_root(tree, bad):
    with pytest.raises(fs.PathNotFoundError):
        fs.resolve_path(tree, bad)


def test_resolve_path_missing(tree):
    with pytest.raises(fs.PathNotFoundError):
        fs.resolve_path(tree, 'nao_existe')


def test_resolve_path_ok(tree):
    assert fs.resolve_path(tree, 'Faturas\\Fatura_2026_03.pdf') == tree / 'Faturas' / 'Fatura_2026_03.pdf'


def test_to_unc():
    assert fs.to_unc('\\\\srv\\DATA$\\', 'a/b.pdf') == '\\\\srv\\DATA$\\a\\b.pdf'
    assert fs.to_unc('\\\\srv\\DATA$', '') == '\\\\srv\\DATA$'
    assert fs.to_unc('', 'a') is None


# --- listagem ---------------------------------------------------------------


def test_list_root(builder):
    content = fs.list_folder(builder, '')
    names = [e.name for e in content.entries]
    # pastas primeiro, por nome sem acentos; o symlink não aparece
    assert names == ['Faturas', 'Relatórios', 'sem_acesso', 'raiz.txt']
    assert content.unc == '\\\\ndgfs01\\DATA$'


def test_list_folder_entries(builder):
    content = fs.list_folder(builder, 'Faturas')
    pdf = next(e for e in content.entries if e.name == 'Fatura_2026_03.pdf')
    assert pdf.path == 'Faturas/Fatura_2026_03.pdf'
    assert pdf.parent == 'Faturas'
    assert pdf.ext == 'pdf'
    assert pdf.size == len('pdf')
    assert pdf.mtime.date() == date(2026, 3, 15)
    assert pdf.unc == '\\\\ndgfs01\\DATA$\\Faturas\\Fatura_2026_03.pdf'
    antiga = next(e for e in content.entries if e.name == 'fatura_antiga.PDF')
    assert antiga.ext == 'pdf'


def test_tree_dirs_only(builder):
    content = fs.list_folder(builder, 'Relatórios', dirs_only=True)
    assert [e.name for e in content.entries] == ['sub']
    assert content.entries[0].is_dir
    assert content.entries[0].size is None


def test_list_file_is_not_dir(builder):
    with pytest.raises(fs.NotADirectoryPathError):
        fs.list_folder(builder, 'raiz.txt')


def test_list_without_permission(builder, is_root):
    if is_root:
        pytest.skip('como root as permissões não se aplicam')
    with pytest.raises(PermissionError):
        fs.list_folder(builder, 'sem_acesso')


def test_open_file(tree):
    assert fs.open_file(tree, 'raiz.txt').name == 'raiz.txt'
    with pytest.raises(fs.NotAFilePathError):
        fs.open_file(tree, 'Faturas')


# --- pesquisa ---------------------------------------------------------------


def test_normalize():
    assert fs.normalize('Relatório ÁGUA') == 'relatorio agua'


@pytest.mark.parametrize(
    ('values', 'expected'),
    [(None, set()), (['PDF'], {'pdf'}), (['.pdf', '*.XLSX'], {'pdf', 'xlsx'}), (['pdf, docx'], {'pdf', 'docx'})],
)
def test_parse_extensions(values, expected):
    assert fs.parse_extensions(values) == expected


def test_search_part_of_name_ignores_case_and_accents(builder):
    found, _ = _search(builder, query='RELATORIO')
    assert found == [
        'Relatórios',
        'Relatórios/relatório anual 2026.docx',
        'Relatórios/sub/relatorio_2026_final.pdf',
    ]


def test_search_wildcards(builder):
    found, _ = _search(builder, query='relat*2026*.pdf')
    assert found == ['Relatórios/sub/relatorio_2026_final.pdf']
    found, _ = _search(builder, query='*.pdf')
    assert 'Faturas/fatura_antiga.PDF' in found


def test_search_extension(builder):
    found, _ = _search(builder, extensions=frozenset({'pdf'}))
    assert found == [
        'Faturas/Fatura_2026_03.pdf',
        'Faturas/fatura_antiga.PDF',
        'Relatórios/sub/relatorio_2026_final.pdf',
    ]


def test_search_dates_inclusive_in_local_time(builder):
    found, _ = _search(builder, path='Faturas', date_from=date(2026, 3, 1), date_to=date(2026, 3, 31))
    # resumo.xlsx: 31/03 às 23:30 em Lisboa conta como 31/03, embora em UTC já seja outra hora
    assert found == ['Faturas/Fatura_2026_03.pdf', 'Faturas/resumo.xlsx']
    found, _ = _search(builder, path='Faturas', date_to=date(2025, 12, 31))
    assert found == ['Faturas/fatura_antiga.PDF']


def test_search_starts_in_subfolder(builder):
    found, _ = _search(builder, path='Relatórios/sub', query='relat')
    assert found == ['Relatórios/sub/relatorio_2026_final.pdf']


def test_search_does_not_follow_symlinks(builder):
    found, _ = _search(builder, query='segredo')
    assert found == []


def test_search_skips_folders_without_permission(builder, is_root):
    if is_root:
        pytest.skip('como root as permissões não se aplicam')
    found, stats = _search(builder, query='secreto')
    assert found == []
    assert stats.skipped == 1


def test_search_max_results(builder):
    found, stats = _search(builder, extensions=frozenset({'pdf'}), max_results=TWO)
    assert len(found) == TWO
    assert stats.truncated
    assert stats.count == TWO


def test_search_limit_exact_is_not_truncated(builder):
    _, stats = _search(builder, extensions=frozenset({'xlsx'}), max_results=1)
    assert stats.count == 1
    assert not stats.truncated


def test_search_timeout(builder):
    criteria = fs.SearchCriteria(query='pdf', tz=builder.tz)
    stats = fs.SearchStats()
    assert list(fs.search(builder, '', criteria, fs.SearchLimits(MANY, -1), stats)) == []
    assert stats.timed_out


def test_search_stops_when_consumer_stops(builder):
    criteria = fs.SearchCriteria(extensions=frozenset({'pdf'}), tz=builder.tz)
    stats = fs.SearchStats()
    gen = fs.search(builder, '', criteria, fs.SearchLimits(MANY, NO_TIMEOUT), stats)
    next(gen)
    gen.close()
    assert stats.count == 1
    assert stats.elapsed >= 0


def test_criteria_is_empty():
    assert fs.SearchCriteria().is_empty
    assert fs.SearchCriteria(query='  ').is_empty
    assert not fs.SearchCriteria(date_from=date(2026, 1, 1)).is_empty


def test_search_includes_folders_without_extension_filter(builder):
    stats = fs.SearchStats()
    criteria = fs.SearchCriteria(query='fatur', tz=builder.tz)
    found = list(fs.search(builder, '', criteria, fs.SearchLimits(MANY, NO_TIMEOUT), stats))
    folders = [e.path for e in found if e.is_dir]
    assert folders == ['Faturas']
    assert all(e.size is None for e in found if e.is_dir)


def test_search_extension_filter_excludes_folders(builder):
    found, _ = _search(builder, query='fatur', extensions=frozenset({'pdf'}))
    assert 'Faturas' not in found


def test_search_does_not_include_start_folder(builder):
    found, _ = _search(builder, path='Faturas', query='fatur')
    assert 'Faturas' not in found
