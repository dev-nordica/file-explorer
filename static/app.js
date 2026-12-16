// NORDICA-LIB — interface web. Sem framework nem build: fala com a API em /api.
//
// Estado de navegação no endereço (#path=...&q=...), para o "Anterior"/"Seguinte" do browser e para se poder
// partilhar ou recarregar uma pesquisa. Nomes de ficheiros entram sempre por textContent, nunca por innerHTML.

const $ = (id) => document.getElementById(id);

const el = {
  back: $('btn-back'), forward: $('btn-forward'), up: $('btn-up'), refresh: $('btn-refresh'),
  breadcrumb: $('breadcrumb'), form: $('search-form'), q: $('q'), stop: $('btn-stop'), searchBtn: $('btn-search'),
  type: $('type'), ext: $('ext'), from: $('from'), to: $('to'), live: $('live'), clear: $('btn-clear'),
  tree: $('tree'), banner: $('banner'), table: $('list'), tbody: document.querySelector('#list tbody'),
  empty: $('empty'), toast: $('toast'),
  userName: $('user-name'), logout: $('btn-logout'), theme: $('btn-theme'),
  preview: $('preview'),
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
  document.title = `${parts.at(-1) ?? rootLabel()} — NORDICA-LIB`;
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
  try {
    const content = await getJson(apiUrl('/api/list', { path }));
    if (token !== view.loadToken) return;
    view.entries = content.entries;
    renderRows(content.entries.length ? '' : 'Esta pasta está vazia.');
    if (select) selectByPath(select);
  } catch (error) {
    if (token !== view.loadToken) return;
    view.entries = [];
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
  renderRows('');
  showBanner('');
  setSearching(true);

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
    if (aborted) showBanner(`Pesquisa interrompida: ${plural(count, 'resultado', 'resultados')}.`);
    else if (!count) renderRows('');
    return;
  }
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

const EYE_ICON = '<svg viewBox="0 0 18 18" aria-hidden="true"><path d="M1.5 9S4.5 3.8 9 3.8 16.5 9 16.5 9 '
  + '13.5 14.2 9 14.2 1.5 9 1.5 9z" fill="none" stroke="currentColor" stroke-width="1.4"/>'
  + '<circle cx="9" cy="9" r="2.4" fill="currentColor"/></svg>';

const OPEN_ICON = '<svg viewBox="0 0 18 18" aria-hidden="true"><path d="M4.5 1.5h6l3.5 3.5v11a.5.5 0 0 1-.5.5h-9'
  + 'a.5.5 0 0 1-.5-.5V2a.5.5 0 0 1 .5-.5z M10.5 1.5V5H14 M6.5 9h5 M6.5 11.5h5 M6.5 14h3" fill="none" '
  + 'stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/></svg>';
const DOWNLOAD_ICON = '<svg viewBox="0 0 18 18" aria-hidden="true"><path d="M9 2v9.5 M5 7.5l4 4 4-4 M3 13.5v2h12v-2" '
  + 'fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';

/** Botão só com ícone (SVG fixo, sem dados do utilizador), para a coluna de ações. */
function iconButton(className, svg, title) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = `icon-action ${className}`;
  button.title = title;
  button.setAttribute('aria-label', title);
  button.innerHTML = svg;
  return button;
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

  const actions = document.createElement('td');
  actions.className = 'row-actions';
  const viewable = canView(entry);
  const openTitle = entry.is_dir ? 'Abrir a pasta' : viewable ? 'Abrir no browser (Enter)' : 'Descarregar (o browser não abre este tipo)';
  actions.append(iconButton('row-open', entry.is_dir || viewable ? OPEN_ICON : DOWNLOAD_ICON, openTitle));
  if (!entry.is_dir) actions.append(iconButton('row-preview', EYE_ICON, 'Pré-visualização: passe o rato (ou Espaço); clique para abrir'));

  const date = document.createElement('td');
  date.className = 'muted';
  date.textContent = formatDate(entry.mtime);

  const type = document.createElement('td');
  type.className = 'type muted';
  type.textContent = typeLabel(entry);

  const size = document.createElement('td');
  size.className = 'size';
  size.textContent = entry.is_dir ? '' : formatSize(entry.size);

  tr.append(name, actions, date, type, size);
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
  hidePreview();
  view.rows = sorted(view.entries);
  view.selected = -1;
  const fragment = document.createDocumentFragment();
  view.rows.forEach((entry, i) => fragment.append(rowFor(entry, i)));
  el.tbody.replaceChildren(fragment);
  el.empty.textContent = emptyMessage;
  el.empty.hidden = !emptyMessage || view.rows.length > 0;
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
}

function selectByPath(path) {
  const index = view.rows.findIndex((e) => e.path === path);
  if (index >= 0) select(index);
}

el.tbody.addEventListener('click', (event) => {
  const row = event.target.closest('tr');
  if (!row) return;
  select(Number(row.dataset.i));
  if (event.target.closest('.icon-action')) { // os dois botões da linha abrem o ficheiro
    hidePreview();
    openEntry(view.rows[view.selected]);
  }
});

el.tbody.addEventListener('dblclick', (event) => {
  if (event.target.closest('.icon-action')) return; // os botões da linha já agiram no clique
  const row = event.target.closest('tr');
  if (row) openEntry(view.rows[Number(row.dataset.i)]);
});

// Extensões que abrem no browser e que têm miniatura (de /api/preview-types).
const previewTypes = { inline: new Set(), thumbnail: new Set() };
const canView = (entry) => !entry.is_dir && previewTypes.inline.has(entry.ext);

function openEntry(entry) {
  if (!entry) return;
  if (entry.is_dir) go({ ...emptyState(), path: entry.path });
  else if (canView(entry)) viewInBrowser(entry);
  else download(entry);
}

/** Confirma que o ficheiro ainda existe e se pode ler (um resultado do índice pode ter até 30 min). */
async function checkFile(url, verb) {
  const check = await apiFetch(url, { method: 'HEAD' });
  if (check.ok) return true;
  if (check.status === 404) {
    toast('O ficheiro já não existe: foi apagado, movido ou mudou de nome depois da última atualização do índice.', true);
  } else if (check.status === 403) {
    toast('Não tem permissão para abrir este ficheiro.', true);
  } else {
    toast(`Não foi possível ${verb} (erro ${check.status}).`, true);
  }
  return false;
}

async function download(entry) {
  const url = apiUrl('/api/download', { path: entry.path });
  if (!(await checkFile(url, 'descarregar'))) return;
  const link = document.createElement('a');
  link.href = url;
  link.download = entry.name;
  document.body.append(link);
  link.click();
  link.remove();
}

/**
 * Abre o ficheiro num separador novo, no browser (e não no programa do Windows). O separador abre-se já, ainda
 * dentro do clique (senão o browser bloqueia-o), e só recebe o endereço depois de confirmado o ficheiro.
 */
async function viewInBrowser(entry) {
  const url = apiUrl('/api/view', { path: entry.path });
  const tab = window.open('', '_blank');
  if (!tab) {
    toast('O browser bloqueou o separador novo: permita janelas de pop-up para esta aplicação.', true);
    return;
  }
  tab.opener = null;
  if (await checkFile(url, 'abrir')) tab.location.replace(url);
  else tab.close();
}

// --- pré-visualização ------------------------------------------------------------------------
//
// Passar o rato pelo olho mostra, ao lado, um cartão só com o documento: as primeiras páginas de um PDF (com
// rolagem) ou a imagem. O cartão fica aberto enquanto o rato estiver no olho ou nele. Espaço faz o mesmo para a
// linha selecionada; Esc fecha. Clicar no olho abre o ficheiro, como o botão Abrir.

const PREVIEW_PAGES = 2; // = preview.MAX_PAGES no servidor
const HOVER_DELAY = 250; // ms até abrir: passar o rato de passagem não abre nada
const HIDE_DELAY = 200; // ms para o rato chegar do olho ao cartão
let previewToken = 0;
let previewPath = null;
let hoverTimer;
let hideTimer;

function previewPage(entry, page, token) {
  const img = document.createElement('img');
  img.alt = page === 1 ? `Pré-visualização de ${entry.name}` : `Página ${page}`;
  img.hidden = true;
  img.onload = () => { if (token === previewToken) img.hidden = false; };
  img.onerror = async () => {
    if (token !== previewToken) return;
    img.remove();
    if (page !== 1) return;
    // A imagem não diz porquê: pedir de novo para ler o estado (401 leva ao login pelo apiFetch).
    const status = await apiFetch(img.src).then((r) => r.status, () => 0);
    if (token !== previewToken) return;
    previewNote(entry, status === 403 ? 'Não tem permissão para abrir este ficheiro'
      : 'Não foi possível mostrar a pré-visualização');
  };
  img.src = apiUrl('/api/thumbnail', { path: entry.path, page });
  return img;
}

function previewNote(entry, text) {
  const note = document.createElement('div');
  note.className = 'preview-note';
  note.innerHTML = iconFor(entry); // SVG fixo
  const label = document.createElement('span');
  label.textContent = text;
  note.append(label);
  el.preview.replaceChildren(note);
}

function showPreview(entry, anchor) {
  clearTimeout(hideTimer);
  if (!entry || entry.is_dir) return;
  if (previewPath !== entry.path || el.preview.hidden) {
    const token = ++previewToken;
    previewPath = entry.path;
    if (!previewTypes.thumbnail.has(entry.ext)) {
      previewNote(entry, 'Sem pré-visualização para este tipo de ficheiro');
    } else {
      const loading = document.createElement('div');
      loading.className = 'preview-loading';
      loading.textContent = 'A preparar a pré-visualização…';
      const pages = entry.ext === 'pdf' ? PREVIEW_PAGES : 1;
      const imgs = Array.from({ length: pages }, (_, n) => previewPage(entry, n + 1, token));
      imgs[0].addEventListener('load', () => loading.remove(), { once: true });
      el.preview.replaceChildren(loading, ...imgs);
    }
    el.preview.scrollTop = 0;
  }
  el.preview.hidden = false;
  placePreview(anchor);
}

/** Põe o cartão ao lado do olho (à direita se couber, senão à esquerda), sempre dentro da janela. */
function placePreview(anchor) {
  const box = anchor.getBoundingClientRect();
  const { offsetWidth: width, offsetHeight: height } = el.preview;
  const margin = 8;
  let left = box.right + margin;
  if (left + width > innerWidth - margin) left = Math.max(margin, box.left - margin - width);
  const top = Math.min(Math.max(margin, box.top - 40), innerHeight - height - margin);
  el.preview.style.left = `${left}px`;
  el.preview.style.top = `${Math.max(margin, top)}px`;
}

function hidePreview() {
  clearTimeout(hoverTimer);
  clearTimeout(hideTimer);
  el.preview.hidden = true;
  previewPath = null;
  ++previewToken;
}

function scheduleHide() {
  clearTimeout(hideTimer);
  hideTimer = setTimeout(hidePreview, HIDE_DELAY);
}

/** Espaço: mostra ou esconde a pré-visualização da linha selecionada. */
function togglePreview() {
  if (!el.preview.hidden) { hidePreview(); return; }
  const row = el.tbody.children[view.selected];
  const eye = row?.querySelector('.row-preview');
  if (eye) showPreview(view.rows[view.selected], eye);
}

el.tbody.addEventListener('mouseover', (event) => {
  const eye = event.target.closest('.row-preview');
  if (!eye || eye.contains(event.relatedTarget)) return;
  clearTimeout(hideTimer);
  clearTimeout(hoverTimer);
  const entry = view.rows[Number(eye.closest('tr').dataset.i)];
  hoverTimer = setTimeout(() => showPreview(entry, eye), el.preview.hidden ? HOVER_DELAY : 0);
});
el.tbody.addEventListener('mouseout', (event) => {
  const eye = event.target.closest('.row-preview');
  if (!eye || eye.contains(event.relatedTarget)) return;
  clearTimeout(hoverTimer);
  if (!el.preview.contains(event.relatedTarget)) scheduleHide();
});
el.preview.addEventListener('mouseenter', () => clearTimeout(hideTimer));
el.preview.addEventListener('mouseleave', scheduleHide);
document.querySelector('.table-wrap').addEventListener('scroll', hidePreview, { passive: true });
addEventListener('resize', hidePreview);

async function loadPreviewTypes() {
  try {
    const types = await getJson('/api/preview-types');
    previewTypes.inline = new Set(types.inline);
    previewTypes.thumbnail = new Set(types.thumbnail);
  } catch {
    // sem a lista: tudo se descarrega e o cartão mostra só o ícone
  }
}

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
  if (event.key === 'Escape' && !el.preview.hidden) { hidePreview(); return; }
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
    case ' ': event.preventDefault(); togglePreview(); break;
    case 'Backspace': event.preventDefault(); goUp(); break;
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
  await Promise.all([loadFileTypes(), loadPreviewTypes()]);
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
}

start();
