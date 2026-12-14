// Explorer — interface web. Sem framework nem build: fala com a API em /api.
//
// Estado de navegação no endereço (#path=...&q=...), para o "Anterior"/"Seguinte" do browser e para se poder
// partilhar ou recarregar uma pesquisa. Nomes de ficheiros entram sempre por textContent, nunca por innerHTML.

const $ = (id) => document.getElementById(id);

const el = {
  back: $('btn-back'), forward: $('btn-forward'), up: $('btn-up'), refresh: $('btn-refresh'),
  breadcrumb: $('breadcrumb'), form: $('search-form'), q: $('q'), stop: $('btn-stop'), searchBtn: $('btn-search'),
  type: $('type'), ext: $('ext'), from: $('from'), to: $('to'), live: $('live'), clear: $('btn-clear'),
  tree: $('tree'), banner: $('banner'), table: $('list'), tbody: document.querySelector('#list tbody'),
  empty: $('empty'), count: $('status-count'), actions: $('actions'), open: $('btn-open'),
  openFolder: $('btn-open-folder'), copy: $('btn-copy'), indexStatus: $('status-index'), toast: $('toast'),
  userName: $('user-name'), logout: $('btn-logout'), theme: $('btn-theme'),
};

// --- tipos e ícones -------------------------------------------------------------

const KINDS = [
  { exts: ['pdf'], label: 'Documento PDF', color: '#d93025' },
  { exts: ['doc', 'docx', 'odt', 'rtf'], label: 'Documento do Word', color: '#2b579a' },
  { exts: ['xls', 'xlsx', 'xlsm', 'csv', 'ods'], label: 'Folha de cálculo', color: '#217346' },
  { exts: ['ppt', 'pptx', 'odp'], label: 'Apresentação', color: '#d24726' },
  { exts: ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'tif', 'tiff', 'heic', 'webp', 'svg'], label: 'Imagem', color: '#8764b8' },
  { exts: ['msg', 'eml'], label: 'Mensagem de email', color: '#0078d4' },
  { exts: ['zip', 'rar', '7z', 'gz', 'tar'], label: 'Arquivo comprimido', color: '#b38f00' },
  { exts: ['txt', 'log'], label: 'Documento de texto', color: '#7a7a7a' },
];
const KIND_BY_EXT = new Map(KINDS.flatMap((k) => k.exts.map((e) => [e, k])));

const FOLDER_ICON = '<svg class="icon" viewBox="0 0 18 18" aria-hidden="true"><path d="M1.5 4A1.5 1.5 0 0 1 3 '
  + '2.5h4l1.7 1.7H15A1.5 1.5 0 0 1 16.5 5.7V14a1.5 1.5 0 0 1-1.5 1.5H3A1.5 1.5 0 0 1 1.5 14z" class="folder"/></svg>';

function fileIcon(color) {
  return '<svg class="icon" viewBox="0 0 18 18" aria-hidden="true"><path d="M4 1.5h6.5l4 4V16a.5.5 0 0 1-.5.5H4a.5.5 '
    + `0 0 1-.5-.5V2a.5.5 0 0 1 .5-.5z" class="page"/><path d="M10.5 1.5v4h4" class="fold"/>`
    + `<rect x="2" y="9" width="9" height="5.5" rx="1" fill="${color}"/></svg>`;
}

function iconFor(entry) {
  return entry.is_dir ? FOLDER_ICON : fileIcon(KIND_BY_EXT.get(entry.ext)?.color ?? '#9e9e9e');
}

function typeLabel(entry) {
  if (entry.is_dir) return 'Pasta de ficheiros';
  return KIND_BY_EXT.get(entry.ext)?.label ?? (entry.ext ? `Ficheiro ${entry.ext.toUpperCase()}` : 'Ficheiro');
}

// --- formatação -------------------------------------------------------------------

const numberFmt = new Intl.NumberFormat('pt-PT');

function formatSize(size) {
  return size == null ? '' : `${numberFmt.format(Math.ceil(size / 1024))} KB`;
}

// A API devolve a data já no fuso da empresa (ex. 2026-03-15T10:00:00+00:00): mostra-se tal como vem,
// sem a converter para o fuso do browser.
function formatDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso ?? '');
  return m ? `${m[3]}/${m[2]}/${m[1]} ${m[4]}:${m[5]}` : '';
}

function formatAge(minutes) {
  if (minutes < 1) return 'há menos de 1 min';
  if (minutes < 60) return `há ${Math.floor(minutes)} min`;
  const h = Math.floor(minutes / 60);
  return `há ${h} h ${Math.floor(minutes % 60)} min`;
}

function plural(n, one, many) {
  return `${numberFmt.format(n)} ${n === 1 ? one : many}`;
}

const toBackslash = (path) => path.replaceAll('/', '\\');
const parentOf = (path) => (path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '');
const baseName = (path) => path.slice(path.lastIndexOf('/') + 1);

// --- API ----------------------------------------------------------------------------

class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function errorFrom(response) {
  let message = `Erro ${response.status}`;
  try {
    const body = await response.json();
    if (typeof body.detail === 'string') message = body.detail;
    else if (Array.isArray(body.detail)) message = 'Pedido inválido: verifique os filtros.';
  } catch {
    // resposta sem JSON: fica a mensagem genérica
  }
  return new ApiError(response.status, message);
}

// Todos os pedidos à API passam por aqui: sem sessão (401), volta ao login mantendo a pasta/pesquisa no endereço.
async function apiFetch(url, options = {}) {
  const response = await fetch(url, options);
  if (response.status === 401) {
    location.replace(`/login${location.hash}`);
    throw new ApiError(401, 'Sessão terminada.');
  }
  return response;
}

async function getJson(url, signal) {
  const response = await apiFetch(url, { signal });
  if (!response.ok) throw await errorFrom(response);
  return response.json();
}

const apiUrl = (path, params) => `${path}?${new URLSearchParams(params)}`;

// --- avisos -------------------------------------------------------------------------

let toastTimer;
function toast(message, isError = false) {
  el.toast.textContent = message;
  el.toast.classList.toggle('error', isError);
  el.toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.toast.hidden = true; }, isError ? 6000 : 2500);
}

function showBanner(message, isError = false) {
  el.banner.textContent = message;
  el.banner.classList.toggle('error', isError);
  el.banner.hidden = !message;
}

// --- estado e histórico ----------------------------------------------------------------

const SEARCH_KEYS = ['q', 'ext', 'from', 'to'];

// Com um só tipo em FILE_TYPES, as pesquisas usam sempre essas extensões (o menu Tipo fica fixo); vazio se houver vários.
let fixedExt = '';
// A pesquisa em tempo real está escondida (pouco usada); para a mostrar, tirar `hidden` da label em index.html.
const liveEnabled = () => !el.live.closest('label').hidden;

function stateFromHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  return {
    path: p.get('path') ?? '',
    q: p.get('q') ?? '',
    ext: p.get('ext') ?? '',
    from: p.get('from') ?? '',
    to: p.get('to') ?? '',
    live: liveEnabled() && p.get('live') === '1',
  };
}

function hashFromState(state) {
  const p = new URLSearchParams();
  if (state.path) p.set('path', state.path);
  for (const key of SEARCH_KEYS) if (state[key]) p.set(key, state[key]);
  if (state.live && isSearch(state)) p.set('live', '1');
  return `#${p}`;
}

const isSearch = (state) => SEARCH_KEYS.some((key) => state[key]);

let histPos = history.state?.pos ?? 0;
let histMax = Math.max(Number(sessionStorage.getItem('explorer.histMax') ?? 0), histPos);

function saveHistMax() {
  sessionStorage.setItem('explorer.histMax', String(histMax));
}

// opts.replace: substitui a entrada atual do histórico (pesquisa enquanto se escreve, para o Anterior não
// passar por cada letra). opts.preview: pesquisa com poucos resultados (enquanto se escreve).
function go(state, select = null, opts = {}) {
  const hash = hashFromState(state);
  if (opts.replace) {
    history.replaceState({ pos: histPos }, '', hash);
  } else if (hash !== (location.hash || '#')) {
    histPos += 1;
    histMax = histPos;
    saveHistMax();
    history.pushState({ pos: histPos }, '', hash);
  }
  show(state, select, opts.preview);
}

window.addEventListener('popstate', (event) => {
  histPos = event.state?.pos ?? 0;
  show(stateFromHash());
});

// --- vista atual ----------------------------------------------------------------------

const view = {
  state: stateFromHash(),
  mode: 'folder', // 'folder' | 'search'
  entries: [], // pela ordem de chegada
  rows: [], // pela ordem mostrada
  sort: { key: 'name', desc: false },
  selected: -1,
  searchCtrl: null,
  loadToken: 0,
  info: '', // texto da barra de estado quando nada está selecionado
};

let rootUnc = '';
const uncOf = (path) => (path ? `${rootUnc}\\${toBackslash(path)}` : rootUnc);

function show(state, select = null, preview = false) {
  clearTimeout(autoTimer);
  view.state = state;
  if (!preview) syncFilters(state); // enquanto se escreve, não mexer na caixa de pesquisa
  updateNavButtons();
  renderBreadcrumb();
  revealInTree(state.path);
  if (isSearch(state)) runSearch(state, preview);
  else loadFolder(state.path, select);
}

function updateNavButtons() {
  el.back.disabled = histPos <= 0;
  el.forward.disabled = histPos >= histMax;
  el.up.disabled = !view.state.path && !isSearch(view.state);
}

function syncFilters(state) {
  el.q.value = state.q;
  el.from.value = state.from;
  el.to.value = state.to;
  el.live.checked = state.live;
  const option = [...el.type.options].find((o) => o.value === (fixedExt ? '' : state.ext));
  el.type.value = option ? option.value : 'other';
  el.ext.hidden = el.type.value !== 'other';
  el.ext.value = option ? '' : state.ext;
  const folder = state.path ? baseName(state.path) : rootLabel();
  el.q.placeholder = `Pesquisar em ${folder}`;
}

function rootLabel() {
  return rootUnc ? rootUnc.slice(rootUnc.lastIndexOf('\\') + 1) : 'Raiz';
}

function renderBreadcrumb() {
  el.breadcrumb.replaceChildren();
  const parts = view.state.path ? view.state.path.split('/') : [];
  const crumbs = [{ label: rootLabel(), path: '' }];
  parts.forEach((name, i) => crumbs.push({ label: name, path: parts.slice(0, i + 1).join('/') }));
  crumbs.forEach((crumb, i) => {
    if (i > 0) el.breadcrumb.append(sep());
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = crumb.label;
    button.title = uncOf(crumb.path);
    button.addEventListener('click', () => go({ ...emptyState(), path: crumb.path }));
    el.breadcrumb.append(button);
  });
  if (isSearch(view.state)) {
    el.breadcrumb.append(sep());
    const label = document.createElement('span');
    label.textContent = 'Resultados da pesquisa';
    el.breadcrumb.append(label);
  }
  el.breadcrumb.scrollLeft = el.breadcrumb.scrollWidth; // caminho comprido: mostra o fim, como o Windows
  document.title = `${parts.at(-1) ?? rootLabel()} — Explorer`;
}

function sep() {
  const span = document.createElement('span');
  span.className = 'sep';
  span.textContent = '›';
  return span;
}

const emptyState = () => ({ path: '', q: '', ext: '', from: '', to: '', live: false });

// --- pasta ---------------------------------------------------------------------------

async function loadFolder(path, select = null) {
  stopSearch();
  const token = ++view.loadToken;
  setMode('folder');
  showBanner('');
  setStatus('A carregar…');
  try {
    const content = await getJson(apiUrl('/api/list', { path }));
    if (token !== view.loadToken) return;
    view.entries = content.entries;
    view.info = plural(content.entries.length, 'item', 'itens');
    if (content.skipped) {
      view.info += ` · ${plural(content.skipped, 'item ilegível', 'itens ilegíveis')}`;
    }
    renderRows(content.entries.length ? '' : 'Esta pasta está vazia.');
    if (select) selectByPath(select);
  } catch (error) {
    if (token !== view.loadToken) return;
    view.entries = [];
    view.info = '';
    renderRows('');
    showBanner(error.status === 404 ? 'A pasta não existe (ou foi apagada ou mudou de nome).' : error.message, true);
  }
}

// --- pesquisa -------------------------------------------------------------------------

function stopSearch() {
  if (view.searchCtrl) {
    view.searchCtrl.abort();
    view.searchCtrl = null;
  }
  setSearching(false);
}

function setSearching(on) {
  el.stop.hidden = !on;
  el.searchBtn.hidden = on;
}

async function runSearch(state, preview = false) {
  stopSearch();
  const token = ++view.loadToken;
  const ctrl = new AbortController();
  view.searchCtrl = ctrl;
  setMode('search');
  view.entries = [];
  view.info = '';
  renderRows('');
  showBanner('');
  setSearching(true);
  setStatus(state.live ? 'A percorrer as pastas…' : 'A pesquisar…');

  const params = { path: state.path };
  for (const key of SEARCH_KEYS) if (state[key]) params[key] = state[key];
  if (fixedExt) params.ext = fixedExt;
  if (state.live) params.live = 'true';
  if (preview) params.limit = String(PREVIEW_LIMIT);

  let end = null;
  let pending = [];
  let frame = 0;
  const flush = () => {
    frame = 0;
    if (!pending.length) return;
    appendRows(pending);
    pending = [];
    setStatus(`A pesquisar… ${plural(view.entries.length, 'resultado', 'resultados')}`);
  };

  try {
    const response = await apiFetch(apiUrl('/api/search', params), { signal: ctrl.signal });
    if (!response.ok) throw await errorFrom(response);
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      let newline;
      while ((newline = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, newline).trim();
        buffer = buffer.slice(newline + 1);
        if (!line) continue;
        const message = JSON.parse(line);
        if (message.type === 'item') pending.push(message);
        else if (message.type === 'end') end = message;
      }
      if (pending.length && !frame) frame = requestAnimationFrame(flush);
    }
  } catch (error) {
    if (error.name !== 'AbortError') {
      showBanner(error.message, true);
    }
  } finally {
    cancelAnimationFrame(frame);
    if (token === view.loadToken) { // não foi substituída por outra pesquisa nem por abrir uma pasta
      flush();
      finishSearch(end, ctrl.signal.aborted, preview);
    }
  }
}

function finishSearch(end, aborted, preview = false) {
  view.searchCtrl = null;
  setSearching(false);
  const count = view.entries.length;
  if (!end) {
    view.info = aborted ? `Pesquisa interrompida: ${plural(count, 'resultado', 'resultados')}` : '';
    if (!count && !aborted) renderRows('');
    setStatus(view.info);
    return;
  }
  const parts = [plural(count, 'resultado', 'resultados')];
  const byContent = view.entries.filter((e) => e.snippet).length;
  if (byContent) parts.push(`${numberFmt.format(byContent)} pelo texto do ficheiro`);
  if (end.source === 'index') {
    parts.push(`índice ${formatAge((Date.now() - Date.parse(end.index_built_at)) / 60000)}`);
  } else {
    parts.push(`tempo real, ${plural(end.folders, 'pasta percorrida', 'pastas percorridas')}`);
    if (end.skipped) parts.push(plural(end.skipped, 'pasta sem acesso', 'pastas sem acesso'));
    parts.push(`${end.elapsed.toLocaleString('pt-PT')} s`);
  }
  view.info = parts.join(' · ');

  const notes = [];
  if (end.reason) notes.push(`Pesquisa em tempo real: ${end.reason}.`);
  if (end.truncated && preview) {
    notes.push(`Mostrados os primeiros ${numberFmt.format(count)} resultados. Carregue em Enter para ver mais, ou continue a escrever.`);
  } else if (end.truncated) {
    notes.push(`Mostrados apenas os primeiros ${numberFmt.format(count)} resultados: refine a pesquisa.`);
  }
  if (end.timed_out) notes.push('A pesquisa demorou demasiado e foi interrompida: pesquise numa pasta mais pequena.');
  showBanner(notes.join(' '));
  if (!count) renderRows('Nenhum resultado. Experimente outro nome ou menos filtros.');
  setStatus(view.info);
}

function criteriaFromForm() {
  const ext = el.type.value === 'other' ? el.ext.value.trim() : el.type.value;
  return { q: el.q.value.trim(), ext, from: el.from.value, to: el.to.value, live: el.live.checked };
}

el.form.addEventListener('submit', (event) => {
  event.preventDefault();
  const criteria = criteriaFromForm();
  if (!isSearch(criteria)) {
    toast('Escreva parte do nome, ou escolha um tipo ou uma data.');
    el.q.focus();
    return;
  }
  if (criteria.from && criteria.to && criteria.from > criteria.to) {
    toast('A data "de" é posterior à data "até".', true);
    return;
  }
  go({ ...criteria, path: view.state.path });
});

el.stop.addEventListener('click', stopSearch);

// --- pesquisa enquanto se escreve e filtros aplicados logo -----------------------------------
// A partir de AUTO_MIN letras, e AUTO_DELAY ms depois da última tecla, pesquisa no índice e mostra os primeiros
// PREVIEW_LIMIT resultados; Enter faz a pesquisa completa. Mudar um filtro (tipo, datas, limpar) aplica-o logo,
// também sem texto na caixa (ex.: todos os PDF desta pasta). Ligar a pesquisa em tempo real (lenta) faz logo a
// pesquisa completa; com ela ligada, escrever na caixa só pesquisa com Enter.

const AUTO_MIN = 3;
const AUTO_DELAY = 300;
const PREVIEW_LIMIT = 200;
let autoTimer;

function scheduleAutoSearch() {
  clearTimeout(autoTimer);
  autoTimer = setTimeout(autoSearch, AUTO_DELAY);
}

function autoSearch() {
  const criteria = criteriaFromForm();
  if (criteria.live) return;
  const searching = isSearch(view.state);
  const folder = { ...emptyState(), path: view.state.path };
  if (criteria.q.length >= AUTO_MIN || (!criteria.q && isSearch(criteria))) {
    if (criteria.from && criteria.to && criteria.from > criteria.to) {
      toast('A data "de" é posterior à data "até".', true);
      return;
    }
    go({ ...criteria, path: view.state.path }, null, { replace: searching, preview: true });
  } else if (searching && !isSearch(criteria)) {
    go(folder, null, { replace: true }); // caixa e filtros vazios: volta à pasta
  }
}

el.q.addEventListener('input', scheduleAutoSearch);

function onFilterChange() {
  if (el.live.checked) {
    applyLive();
    return;
  }
  scheduleAutoSearch();
}

/** Pesquisa em tempo real: completa e de uma vez (sem pré-visualização), só se houver o que pesquisar. */
function applyLive() {
  clearTimeout(autoTimer);
  const criteria = criteriaFromForm();
  if (!isSearch(criteria) || (criteria.q && criteria.q.length < AUTO_MIN)) return;
  if (criteria.from && criteria.to && criteria.from > criteria.to) return;
  go({ ...criteria, path: view.state.path }, null, { replace: isSearch(view.state) });
}

el.type.addEventListener('change', () => {
  el.ext.hidden = el.type.value !== 'other';
  if (!el.ext.hidden) el.ext.focus();
  else onFilterChange();
});
el.ext.addEventListener('input', onFilterChange);
el.from.addEventListener('change', onFilterChange);
el.to.addEventListener('change', onFilterChange);
el.live.addEventListener('change', onFilterChange);

el.clear.addEventListener('click', () => {
  el.type.value = '';
  el.ext.value = '';
  el.ext.hidden = true;
  el.from.value = '';
  el.to.value = '';
  el.live.checked = false;
  scheduleAutoSearch(); // sem texto, volta à pasta; com texto, pesquisa outra vez sem os filtros
});

// --- tabela ----------------------------------------------------------------------------

function setMode(mode) {
  view.mode = mode;
  el.table.classList.toggle('searching', mode === 'search');
  // Na pesquisa mantém-se a ordem da API (índice: pastas e depois nome) até o utilizador ordenar.
  view.sort = mode === 'search' ? null : { key: 'name', desc: false };
  updateSortHeaders();
}

const collator = new Intl.Collator('pt-PT', { numeric: true, sensitivity: 'base' });

const SORT_VALUE = {
  name: (e) => e.name,
  parent: (e) => e.parent,
  mtime: (e) => e.mtime ?? '',
  type: (e) => typeLabel(e),
  size: (e) => e.size ?? -1,
};

function sorted(entries) {
  if (!view.sort) return [...entries];
  const { key, desc } = view.sort;
  const value = SORT_VALUE[key];
  const dir = desc ? -1 : 1;
  return [...entries].sort((a, b) => {
    if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1; // pastas sempre primeiro, como no Windows
    const va = value(a);
    const vb = value(b);
    const cmp = typeof va === 'number' ? va - vb : collator.compare(va, vb);
    return cmp * dir || collator.compare(a.name, b.name);
  });
}

function rowFor(entry, index) {
  const tr = document.createElement('tr');
  tr.dataset.i = String(index);
  tr.title = entry.unc;

  const name = document.createElement('td');
  const wrap = document.createElement('div');
  wrap.className = 'name';
  wrap.innerHTML = iconFor(entry); // SVG fixo, sem dados do utilizador
  const label = document.createElement('span');
  label.textContent = entry.name;
  wrap.append(label);
  name.append(wrap);
  if (entry.snippet) name.append(snippetFor(entry.snippet));

  const folder = document.createElement('td');
  folder.className = 'folder muted';
  folder.textContent = entry.parent ? toBackslash(entry.parent) : rootLabel();

  const date = document.createElement('td');
  date.className = 'muted';
  date.textContent = formatDate(entry.mtime);

  const type = document.createElement('td');
  type.className = 'type muted';
  type.textContent = typeLabel(entry);

  const size = document.createElement('td');
  size.className = 'size';
  size.textContent = entry.is_dir ? '' : formatSize(entry.size);

  tr.append(name, folder, date, type, size);
  return tr;
}

/** Excerto do texto onde a pesquisa foi encontrada, com as palavras realçadas (marcadas pela API com \x02…\x03). */
function snippetFor(text) {
  const div = document.createElement('div');
  div.className = 'snippet';
  div.title = 'Encontrado no texto do ficheiro';
  text.split('\x02').forEach((part, i) => {
    const [found, rest] = i === 0 ? ['', part] : part.split('\x03');
    if (found) {
      const mark = document.createElement('mark');
      mark.textContent = found;
      div.append(mark);
    }
    if (rest) div.append(rest);
  });
  return div;
}

function renderRows(emptyMessage) {
  view.rows = sorted(view.entries);
  view.selected = -1;
  const fragment = document.createDocumentFragment();
  view.rows.forEach((entry, i) => fragment.append(rowFor(entry, i)));
  el.tbody.replaceChildren(fragment);
  el.empty.textContent = emptyMessage;
  el.empty.hidden = !emptyMessage || view.rows.length > 0;
  updateSelection();
}

function appendRows(entries) {
  view.entries.push(...entries);
  if (view.sort) {
    const selected = view.rows[view.selected];
    renderRows('');
    if (selected) select(view.rows.indexOf(selected));
    return;
  }
  const fragment = document.createDocumentFragment();
  for (const entry of entries) {
    fragment.append(rowFor(entry, view.rows.length));
    view.rows.push(entry);
  }
  el.tbody.append(fragment);
  el.empty.hidden = true;
}

function updateSortHeaders() {
  for (const th of el.table.querySelectorAll('th[data-sort]')) {
    const active = view.sort?.key === th.dataset.sort;
    th.classList.toggle('sorted', active);
    th.classList.toggle('desc', active && view.sort.desc);
  }
}

el.table.querySelector('thead').addEventListener('click', (event) => {
  const th = event.target.closest('th[data-sort]');
  if (!th) return;
  const key = th.dataset.sort;
  view.sort = { key, desc: view.sort?.key === key ? !view.sort.desc : key === 'mtime' || key === 'size' };
  updateSortHeaders();
  const selected = view.rows[view.selected];
  renderRows(el.empty.hidden ? '' : el.empty.textContent);
  if (selected) select(view.rows.indexOf(selected));
});

// --- seleção e ações -----------------------------------------------------------------------

function select(index) {
  const previous = el.tbody.children[view.selected];
  previous?.classList.remove('selected');
  view.selected = index;
  const row = el.tbody.children[index];
  if (row) {
    row.classList.add('selected');
    row.scrollIntoView({ block: 'nearest' });
  }
  updateSelection();
}

function selectByPath(path) {
  const index = view.rows.findIndex((e) => e.path === path);
  if (index >= 0) select(index);
}

function updateSelection() {
  const entry = view.rows[view.selected];
  el.actions.hidden = !entry;
  if (!entry) {
    setStatus(view.info);
    return;
  }
  el.open.textContent = entry.is_dir ? 'Abrir' : 'Descarregar';
  el.openFolder.hidden = view.mode !== 'search';
  const size = entry.is_dir ? '' : ` · ${formatSize(entry.size)}`;
  setStatus(`${view.info} · 1 item selecionado${size}`);
}

function setStatus(text) {
  el.count.textContent = text;
}

el.tbody.addEventListener('click', (event) => {
  const row = event.target.closest('tr');
  if (row) select(Number(row.dataset.i));
});

el.tbody.addEventListener('dblclick', (event) => {
  const row = event.target.closest('tr');
  if (row) openEntry(view.rows[Number(row.dataset.i)]);
});

function openEntry(entry) {
  if (!entry) return;
  if (entry.is_dir) go({ ...emptyState(), path: entry.path });
  else download(entry);
}

async function download(entry) {
  const url = apiUrl('/api/download', { path: entry.path });
  // Confirma primeiro que o ficheiro ainda existe: um resultado do índice pode ter até 30 min.
  const check = await apiFetch(url, { method: 'HEAD' });
  if (check.status === 404) {
    toast('O ficheiro já não existe: foi apagado, movido ou mudou de nome depois da última atualização do índice.', true);
    return;
  }
  if (check.status === 403) {
    toast('Sem permissão para ler este ficheiro.', true);
    return;
  }
  if (!check.ok) {
    toast(`Não foi possível descarregar (erro ${check.status}).`, true);
    return;
  }
  const link = document.createElement('a');
  link.href = url;
  link.download = entry.name;
  document.body.append(link);
  link.click();
  link.remove();
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // Sem HTTPS o browser não dá acesso à área de transferência: usa o método antigo.
    const area = document.createElement('textarea');
    area.value = text;
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.append(area);
    area.select();
    document.execCommand('copy');
    area.remove();
  }
  toast(`Copiado: ${text}`);
}

el.open.addEventListener('click', () => openEntry(view.rows[view.selected]));
el.openFolder.addEventListener('click', () => {
  const entry = view.rows[view.selected];
  if (entry) go({ ...emptyState(), path: entry.parent }, entry.path);
});
el.copy.addEventListener('click', () => {
  const entry = view.rows[view.selected];
  if (entry) copyText(entry.unc);
});

// --- navegação ------------------------------------------------------------------------------

function goUp() {
  if (isSearch(view.state)) go({ ...emptyState(), path: view.state.path });
  else if (view.state.path) go({ ...emptyState(), path: parentOf(view.state.path) }, view.state.path);
}

el.back.addEventListener('click', () => history.back());
el.forward.addEventListener('click', () => history.forward());
el.up.addEventListener('click', goUp);
el.refresh.addEventListener('click', () => show(view.state));

function typing(target) {
  return target.closest('input, select, textarea');
}

document.addEventListener('keydown', (event) => {
  if (event.altKey && event.key === 'ArrowLeft') { event.preventDefault(); history.back(); return; }
  if (event.altKey && event.key === 'ArrowRight') { event.preventDefault(); history.forward(); return; }
  if (event.altKey && event.key === 'ArrowUp') { event.preventDefault(); goUp(); return; }
  if (event.key === 'F5') { event.preventDefault(); show(view.state); return; }
  if ((event.ctrlKey && event.key === 'f') || event.key === 'F3') {
    event.preventDefault();
    el.q.focus();
    el.q.select();
    return;
  }
  if (event.key === 'Escape' && view.searchCtrl) { stopSearch(); return; }
  if (event.target === el.q && event.key === 'ArrowDown' && view.rows.length) {
    event.preventDefault();
    el.q.blur();
    select(Math.max(view.selected, 0));
    return;
  }
  if (typing(event.target)) return;

  const last = view.rows.length - 1;
  switch (event.key) {
    case 'ArrowDown': event.preventDefault(); select(Math.min(view.selected + 1, last)); break;
    case 'ArrowUp': event.preventDefault(); select(Math.max(view.selected - 1, 0)); break;
    case 'Home': event.preventDefault(); select(0); break;
    case 'End': event.preventDefault(); select(last); break;
    case 'Enter': openEntry(view.rows[view.selected]); break;
    case 'Backspace': event.preventDefault(); goUp(); break;
    case 'c':
      if ((event.ctrlKey || event.metaKey) && view.rows[view.selected] && !String(getSelection())) {
        event.preventDefault();
        copyText(view.rows[view.selected].unc);
      }
      break;
    default:
  }
});

// --- árvore ---------------------------------------------------------------------------------

const treeNodes = new Map(); // caminho -> <li>

function treeNode(path, label) {
  const li = document.createElement('li');
  li.setAttribute('role', 'treeitem');
  li.setAttribute('aria-expanded', 'false');
  const node = document.createElement('div');
  node.className = 'node';
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'toggle';
  toggle.tabIndex = -1;
  toggle.setAttribute('aria-label', 'Expandir');
  const icon = document.createElement('span');
  icon.innerHTML = FOLDER_ICON;
  icon.style.display = 'contents';
  const text = document.createElement('span');
  text.className = 'label';
  text.textContent = label;
  node.append(toggle, icon, text);
  node.title = uncOf(path);
  const children = document.createElement('ul');
  children.setAttribute('role', 'group');
  children.hidden = true;
  li.append(node, children);
  li.dataset.path = path;

  toggle.addEventListener('click', (event) => {
    event.stopPropagation();
    if (li.classList.contains('expanded')) collapse(li);
    else expand(li);
  });
  node.addEventListener('click', () => go({ ...emptyState(), path }));
  treeNodes.set(path, li);
  return li;
}

async function expand(li) {
  const children = li.querySelector(':scope > ul');
  if (!li.dataset.loaded) {
    li.dataset.loaded = 'loading';
    try {
      const content = await getJson(apiUrl('/api/tree', { path: li.dataset.path }));
      children.replaceChildren(...content.entries.map((e) => treeNode(e.path, e.name)));
      li.dataset.loaded = 'yes';
      if (!content.entries.length) li.classList.add('leaf');
    } catch (error) {
      delete li.dataset.loaded;
      li.classList.add('leaf');
      li.querySelector(':scope > .node').title = error.status === 403 ? 'Sem permissão' : error.message;
      return;
    }
  }
  if (li.dataset.loaded === 'loading') return;
  children.hidden = false;
  li.classList.add('expanded');
  li.setAttribute('aria-expanded', 'true');
}

function collapse(li) {
  li.querySelector(':scope > ul').hidden = true;
  li.classList.remove('expanded');
  li.setAttribute('aria-expanded', 'false');
}

let revealToken = 0;
async function revealInTree(path) {
  const token = ++revealToken;
  const parts = path ? path.split('/') : [];
  for (let i = 0; i < parts.length; i += 1) {
    const ancestor = treeNodes.get(parts.slice(0, i).join('/'));
    if (!ancestor) break;
    if (!ancestor.classList.contains('expanded')) await expand(ancestor);
    if (token !== revealToken) return;
  }
  for (const current of el.tree.querySelectorAll('.node.current')) current.classList.remove('current');
  const node = treeNodes.get(path)?.querySelector(':scope > .node');
  if (node) {
    node.classList.add('current');
    node.scrollIntoView({ block: 'nearest' });
  }
}

// --- estado do índice -------------------------------------------------------------------------

function contentSummary(status) {
  if (!status.content_types.length) return '';
  const types = status.content_types.map((t) => t.toUpperCase()).join(', ');
  let text = `\nPesquisa no texto (${types}): ${numberFmt.format(status.content_files)} ficheiros com texto`;
  if (status.content_without_text) text += `, ${numberFmt.format(status.content_without_text)} sem texto (digitalizados)`;
  if (status.content_unreadable) text += `, ${numberFmt.format(status.content_unreadable)} ilegíveis`;
  return `${text}.`;
}

async function refreshIndexStatus() {
  try {
    const status = await getJson('/api/index/status');
    let text;
    if (status.available) text = `Índice atualizado ${formatAge(status.age_minutes)}`;
    else if (status.running) text = 'A construir o índice… (a pesquisa usa o tempo real)';
    else text = 'Índice indisponível: a pesquisa usa o tempo real';
    if (status.available && status.running) text += ' · a atualizar…';
    if (status.content_running && status.content_pending) {
      text += ` · a ler texto: faltam ${numberFmt.format(status.content_pending)}`;
    }
    el.indexStatus.textContent = text;
    el.indexStatus.classList.toggle('warning', Boolean(status.last_error));
    el.indexStatus.title = status.last_error
      ? `Última indexação falhou: ${status.last_error}`
      : status.available
        ? `${numberFmt.format(status.files)} ficheiros e ${numberFmt.format(status.folders)} pastas. `
          + `Atualizado a cada ${status.interval_minutes} min.${contentSummary(status)}`
        : '';
  } catch {
    el.indexStatus.textContent = '';
  }
}

// --- arranque -------------------------------------------------------------------------------

const COMPANY_NAMES = { ica: 'ICA', nordigal: 'Nordigal' };

async function showUser() {
  try {
    const user = await getJson('/api/auth/me');
    el.userName.textContent = user.full_name || user.username;
    el.userName.title = `${user.username} · ${COMPANY_NAMES[user.company] ?? user.company}`;
  } catch {
    // sem sessão: apiFetch já levou para o login
  }
}

// --- tema claro / escuro (theme.js aplica a escolha guardada ao abrir a página) ---

el.theme.addEventListener('click', () => {
  const root = document.documentElement;
  const current = root.dataset.theme
    ?? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  const next = current === 'dark' ? 'light' : 'dark';
  root.dataset.theme = next;
  try {
    localStorage.setItem('explorer-theme', next);
  } catch {
    // sem localStorage: vale só até fechar a página
  }
});

el.logout.addEventListener('click', async () => {
  stopSearch();
  try {
    await fetch('/api/auth/logout', { method: 'POST' });
  } finally {
    location.replace('/login');
  }
});

/**
 * Preenche o filtro "Tipo" com as opções configuradas (`FILE_TYPES`), entre "Todos" e "Outro…". Com um só tipo, o
 * menu mostra só esse e fica fixo: as pesquisas usam sempre as suas extensões (`fixedExt`), mas abrir uma pasta
 * continua a mostrar tudo.
 */
async function loadFileTypes() {
  try {
    const types = await getJson('/api/file-types');
    if (types.length === 1) {
      fixedExt = types[0].extensions.join(',');
      el.type.replaceChildren(new Option(types[0].label, ''));
      el.type.disabled = true;
      el.type.title = 'A pesquisa procura só este tipo de ficheiro';
      return;
    }
    const options = types.map((t) => new Option(t.label, t.extensions.join(',')));
    el.type.querySelector('option[value="other"]').before(...options);
  } catch {
    // sem a lista: ficam "Todos" e "Outro…" (extensões escritas à mão)
  }
}

async function start() {
  history.replaceState({ pos: histPos }, '', location.hash || '#');
  await loadFileTypes();
  try {
    const root = await getJson(apiUrl('/api/tree', { path: '' }));
    rootUnc = root.unc;
    const li = treeNode('', rootLabel());
    el.tree.replaceChildren(li);
    li.querySelector(':scope > ul').replaceChildren(...root.entries.map((e) => treeNode(e.path, e.name)));
    li.dataset.loaded = 'yes';
    li.classList.add('expanded');
    li.setAttribute('aria-expanded', 'true');
    li.querySelector(':scope > ul').hidden = false;
  } catch (error) {
    if (error.status === 401) return;
    showBanner(`Não foi possível ler a partilha: ${error.message}`, true);
  }
  show(stateFromHash());
  showUser();
  refreshIndexStatus();
  setInterval(refreshIndexStatus, 60_000);
}

start();
