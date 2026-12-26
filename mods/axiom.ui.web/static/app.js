/**
 * Axiom AI - Single Page Application Core
 * Vanilla JS Client for Python backend API
 */

// Application State
const STATE = {
  // Localization dictionary
  tr: {},
  // Lists
  universes: [],
  selectedUniversePath: null,
  selectedSaveId: null,
  setupSaves: [],
  setupSort: 'last_updated',
  setupSelectedSaveId: null,
  activeSession: null, // { db_path, save_id, difficulty, turn_id }
  
  // Settings
  config: null,
  models: [],
  personas: [], // { persona_id, name, description } -- Settings "Personas" tab + Setup picker

  // Creator Studio Data
  creatorData: null, // metadata, entities, rules, lore, setup questions, map, events, items
  creatorModified: false,
  creatorActiveEntityId: null,
  creatorActiveRuleId: null,
  creatorEditingStatId: null,
  
  // Timeline State
  checkpoints: [],
  maxTurnId: 0,

  // Map graphics view state
  mapNodes: [], // { id, name, scale, x, y }
  mapEdges: [], // { source, target, distance }
  selectedMapNodeId: null,
  selectedMapEdge: null,
  mapDragNode: null,
  mapCanvasOffset: { x: 0, y: 0 },
  mapConnectingSource: null,

  isGenerating: false,
  streamAbort: null,       // AbortController for SSE turn
  pendingCheckpointTurn: null,
  canonPreview: null,
  cloudProvider: 'gemini',

  // Memory editor (facts / beliefs / mental models)
  memoryData: null,
  memoryTab: 'models',
  memorySelectedId: null,

  // Ambiance audio (crossfade, mirrors ui/ambiance_manager.py)
  ambianceTag: null,
  ambianceVolume: 0.5,
  ambianceFadeTimer: null,

  // Mods Manager state (server-truth runtime + priority order)
  modsOverview: null,
  modsById: {},
  modsFilterMode: 'all',
  selectedModId: null,
  generatedModStagedDir: null,
  modToChange: null,  // the installed mod the AI is asked to change; null: a new mod
};

// ── Application Initialization ──
// The server has one open game: every request about it names the game this page shows, so
// that a game opened in another tab is never touched by mistake (409).
const _plainFetch = window.fetch.bind(window);
window.fetch = async (url, options = {}) => {
  const shown = STATE.activeSession && STATE.activeSession.save_id;
  if (shown && typeof url === 'string' && url.startsWith('/api/session/') && url !== '/api/session/start') {
    options = Object.assign({}, options, {
      headers: Object.assign({}, options.headers, { 'X-Axiom-Save': shown })
    });
  }
  let res;
  try {
    res = await _plainFetch(url, options);
  } catch (err) {
    if (err.name !== 'AbortError') showLinkBanner('offline');
    throw err;
  }
  if (STATE.linkProblem === 'offline') {
    showLinkBanner(null);
    reopenAfterRestart();
  }
  if (res.status === 409 && shown) {
    const data = await res.clone().json().catch(() => ({}));
    if (String(data.error || '').startsWith('Another game')) showLinkBanner('other_tab');
  }
  return res;
};

// The two things that stop a page from playing: Axiom was closed, or the game was opened
// in another tab. The banner says which, and how to go on.
function showLinkBanner(problem) {
  STATE.linkProblem = problem;
  document.getElementById('link-banner').hidden = !problem;
  clearTimeout(STATE.linkTimer);
  if (!problem) return;
  document.getElementById('link-banner-text').textContent = tr(problem === 'offline' ? 'web_offline' : 'web_other_tab');
  const btn = document.getElementById('link-banner-btn');
  btn.textContent = tr(problem === 'offline' ? 'web_retry' : 'web_play_here');
  const ping = () => fetch('/api/settings').catch(() => {});
  btn.onclick = problem === 'offline' ? ping : async () => {
    showLinkBanner(null);
    const g = STATE.activeSession;
    STATE.activeSession = null;
    if (g) await startSession(g.universe_path, g.save_id, g.difficulty);
  };
  if (problem === 'offline') STATE.linkTimer = setTimeout(ping, 4000);
}

document.addEventListener('DOMContentLoaded', async () => {
  await loadTranslations();
  await loadConfig();
  await refreshModsOverview();
  await loadPersonas();
  await loadHelp();
  setupUIEventListeners();
  setupModalHandlers();
  setupTabHandlers();
  setupCanvasMapHandlers();
  setupSidebarMiniTabs();
  setupSetupLobby();
  await refreshHub();
  if (STATE.modsOverview && STATE.modsOverview.first_choice) {
    await proposeBrowserLanguage();
    openModal('modal-first-mods');
    return;
  }
  // F5 in the middle of a game comes back to that game.
  const last = readSession('axiom_game');
  const uni = last && STATE.universes.find(u => u.path === last.universe);
  const save = uni && (uni.saves || []).find(x => x.save_id === last.save);
  if (save) await startSession(uni.path, save.save_id, save.difficulty);
});

function readSession(key) {
  try { return JSON.parse(sessionStorage.getItem(key)); } catch (e) { return null; }
}

function writeSession(key, value) {
  try {
    if (value == null) sessionStorage.removeItem(key);
    else sessionStorage.setItem(key, JSON.stringify(value));
  } catch (e) { /* private browsing: nothing to come back to */ }
}

// Very first launch: the game speaks the language of the browser, when it knows it.
async function proposeBrowserLanguage() {
  const wanted = (navigator.languages || [navigator.language || 'en'])
    .map(l => String(l).slice(0, 2).toLowerCase()).find(l => LANGUAGES[l]);
  if (wanted && STATE.config && wanted !== STATE.config.language) await changeLanguage(wanted);
}

// Axiom was closed and started again: it has forgotten which game was open.
async function reopenAfterRestart() {
  const g = STATE.activeSession;
  if (!g || !document.getElementById('view-tabletop').classList.contains('active')) return;
  const res = await fetch('/api/session/checkpoints').catch(() => null);
  if (res && res.status === 400) await startSession(g.universe_path, g.save_id, g.difficulty);
}

async function changeLanguage(code) {
  STATE.config.language = code;  // saved with the choice of mods (chooseFirstMods)
  await loadTranslations(code);
  document.getElementById('first-language').value = code;
  await refreshHub();
}

// First launch: which mods to use ('all', 'minimal', or 'choose' = the manager, all on).
async function chooseFirstMods(choice) {
  closeAllModals();
  try {
    const res = await fetch('/api/mods/first-choice', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ choice: choice === 'minimal' ? 'minimal' : 'all', language: STATE.config.language })
    });
    if (!res.ok) await failed(await res.json().catch(() => ({})));
  } catch (err) {
    console.error(err);
  }
  await loadConfig();
  await refreshModsOverview();
  applyWebModVisibility();
  await refreshAiStatus();
  await loadHelp();
  if (choice === 'choose') await openModsManager();
  else if (isModUsable('axiom.help_system')) openTutorials();
  else if (STATE.ai && !STATE.ai.ready) await openSettings('settings-panel-llm');
}

// ── i18n & Translation ──
async function loadTranslations(lang = '') {
  try {
    const res = await fetch('/api/translations' + (lang ? `?lang=${lang}` : ''));
    STATE.tr = await res.json();
    localizeDocument();
  } catch (err) {
    console.error('Failed to load translations:', err);
  }
}

function tr(key, kwargs = {}) {
  // Strip Qt mnemonics (e.g. "&Settings" -> "Settings", "Quick &Tour" -> "Quick Tour")
  // but preserve standard conjunction ampersands like "Session, Turn & Clock".
  let text = (STATE.tr[key] || key).replace(/ ?\(&\w\)/g, '').replace(/&(\p{L})/gu, '$1');
  for (const [k, v] of Object.entries(kwargs)) {
    text = text.split(`{${k}}`).join(v);
  }
  return text;
}

function localizeDocument() {
  document.documentElement.lang = (STATE.config && STATE.config.language) || 'en';
  document.querySelectorAll('[data-tr]').forEach(el => { el.textContent = tr(el.getAttribute('data-tr')); });
  document.querySelectorAll('[data-tr-placeholder]').forEach(el => { el.placeholder = tr(el.getAttribute('data-tr-placeholder')); });
  document.querySelectorAll('[data-tr-title]').forEach(el => {
    el.title = tr(el.getAttribute('data-tr-title'));
    el.setAttribute('aria-label', el.title);
  });
  document.querySelectorAll('[data-tr-label]').forEach(el => {
    el.setAttribute(el.tagName === 'OPTGROUP' ? 'label' : 'aria-label', tr(el.getAttribute('data-tr-label')));
  });
}

// ── Talking to the player: questions, failures, short news ──

// One question at a time, above whatever is open. Resolves to null when cancelled,
// otherwise to the text (value / options given) or true.
function uiAsk(text, opts = {}) {
  const overlay = document.getElementById('modal-ask');
  const fields = { input: document.getElementById('ask-input'), area: document.getElementById('ask-area'), select: document.getElementById('ask-select') };
  const kind = opts.options ? 'select' : (opts.area ? 'area' : ('value' in opts ? 'input' : null));
  if (STATE.closeAsk) STATE.closeAsk(null);
  document.getElementById('ask-text').textContent = text;
  Object.entries(fields).forEach(([k, el]) => el.classList.toggle('hidden', k !== kind));
  const field = kind && fields[kind];
  if (opts.options) field.innerHTML = opts.options.map(([v, label]) => `<option value="${escapeHtml(v)}">${escapeHtml(label)}</option>`).join('');
  else if (field) field.value = opts.value || '';
  if (field) field.setAttribute('aria-labelledby', 'ask-text');
  const ok = document.getElementById('ask-ok');
  const cancel = document.getElementById('ask-cancel');
  ok.textContent = opts.ok || 'OK';
  ok.className = opts.danger ? 'btn-danger' : 'btn-primary';
  cancel.classList.toggle('hidden', !!opts.alert);
  const before = document.activeElement;
  overlay.classList.add('show');
  (field || ok).focus();
  if (kind === 'input') field.select();
  return new Promise(resolve => {
    STATE.closeAsk = (answer) => {
      STATE.closeAsk = null;
      overlay.classList.remove('show');
      if (before && before.focus) before.focus();
      resolve(answer);
    };
    document.getElementById('ask-form').onsubmit = (e) => {
      e.preventDefault();
      if (field && !opts.empty && !field.value.trim()) return field.focus();
      STATE.closeAsk(field ? field.value.trim() : true);
    };
    cancel.onclick = () => STATE.closeAsk(null);
  });
}

const uiAlert = (text) => uiAsk(text, { alert: true });
const uiConfirm = (text, ok, danger = true) => uiAsk(text, { ok, danger });
const uiPrompt = (text, value = '', opts = {}) => uiAsk(text, Object.assign({ value }, opts));

// `problem`: the answer of the server ({error}), an Error, or a text.
function failed(problem) {
  const raw = typeof problem === 'string' ? problem : (problem && (problem.error || problem.message)) || '';
  showStatus(tr('ready'));
  if (/Failed to fetch|NetworkError|Load failed/i.test(raw)) return Promise.resolve();  // the banner says it
  const known = explainError(raw);
  return uiAlert(known.key ? known.text : [tr('web_failed'), raw].filter(Boolean).join('\n\n'));
}

function showToast(msg, delay = 4000) {
  showStatus(msg);
  const box = document.createElement('div');
  box.className = 'toast';
  box.textContent = msg;
  document.getElementById('toasts').appendChild(box);
  setTimeout(() => box.remove(), delay);
}

// The errors of the AI services, in the words of the player. {key: ''} = not one we know.
function explainError(raw) {
  const text = String(raw || '');
  // The AI services: the server already says it in the player's language, "what to do\n\n(technical detail)".
  const [said, ...detail] = text.split('\n\n(');
  const known = Object.keys(STATE.tr || {}).find(k => k.startsWith('ai_') && said.startsWith(STATE.tr[k].split('{')[0]));
  if (known || detail.length) return { key: known || 'ai_', text: said, raw: detail.join('\n\n(').replace(/\)$/, '') };
  const rules = [
    ['web_err_no_provider', /No AI provider available/i],
    ['web_err_busy_turn', /turn is (already )?in progress/i],
    ['web_err_cut', /connection was cut/i],
  ];
  if (/^travel_\w+$/.test(text)) return { key: text, text: tr(text), raw: '' };
  const hit = rules.find(([, re]) => re.test(text));
  return { key: hit ? hit[0] : '', text: hit ? tr(hit[0]) : tr('web_err_other'), raw: text };
}

// 85.00074405 -> 85 ; 12.3456 -> 12.3 ; 0.256 -> 0.26 ; anything that is not a number stays as is.
function fmtNum(value) {
  const text = String(value == null ? '' : value).trim();
  if (!/^[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?$/i.test(text)) return text;
  const n = Number(text);
  if (!text.includes('.') && !/e/i.test(text)) return text;
  const digits = Math.abs(n) < 1 ? 2 : 1;
  const shown = String(Number(n.toFixed(digits)));
  return shown === '-0' ? '0' : shown;
}

// ── Config & Settings ──
const LANGUAGES = {
  en: 'English', fr: 'Français', es: 'Español', de: 'Deutsch', it: 'Italiano', pt: 'Português',
  ru: 'Русский', zh: '简体中文', ja: '日本語', ko: '한국어'
};

// Where to get the key of each online service.
const KEY_PAGES = {
  gemini: 'https://aistudio.google.com/apikey',
  openrouter: 'https://openrouter.ai/settings/keys',
  venice: 'https://venice.ai/settings/api',
  openai: 'https://platform.openai.com/api-keys',
  claude: 'https://platform.claude.com/settings/keys',
  fireworks: 'https://app.fireworks.ai/settings/users/api-keys',
};

const isLocalAi = (backend) => !CLOUD_FIELDS[backend];

// Only the fields the chosen AI needs. Each online service keeps its own key and model.
function showAiFields() {
  const backend = document.getElementById('setting-llm-backend').value;
  const fields = CLOUD_FIELDS[backend];
  STATE.shownBackend = backend;
  document.getElementById('ai-cloud-fields').classList.toggle('hidden', !fields);
  document.getElementById('ai-local-fields').classList.toggle('hidden', !!fields);
  document.getElementById('ai-gemini-fallback-row').classList.toggle('hidden', backend !== 'gemini');
  document.getElementById('ai-context-row').classList.toggle('hidden', !isLocalAi(backend));
  document.getElementById('ai-gemini-rpm-row').classList.toggle('hidden', backend !== 'gemini');
  setTestStatus('', '');
  if (!fields || !STATE.config) return;
  document.getElementById('setting-cloud-key').value = STATE.config[fields.key] || '';
  document.getElementById('setting-cloud-model').value = STATE.config[fields.model] || '';
  document.getElementById('ai-provider-hint').textContent = tr(backend === 'gemini' ? 'web_ai_hint_free' : 'web_ai_hint_paid');
  document.getElementById('ai-key-link').href = KEY_PAGES[backend] || '#';
}

function stashAiFields() {
  if (!STATE.config) return;
  const fields = CLOUD_FIELDS[STATE.shownBackend];
  if (fields) {
    STATE.config[fields.key] = document.getElementById('setting-cloud-key').value.trim();
    STATE.config[fields.model] = document.getElementById('setting-cloud-model').value.trim();
  }
  STATE.config.llm_backend = document.getElementById('setting-llm-backend').value;
  STATE.config.universal_base_url = document.getElementById('setting-universal-url').value.trim();
  STATE.config.universal_api_key = document.getElementById('setting-universal-key').value.trim();
  STATE.config.universal_model = document.getElementById('setting-universal-model').value.trim();
}

function setTestStatus(kind, text) {
  const el = document.getElementById('settings-test-status');
  el.className = `status-msg ${kind}`;
  el.textContent = text;
}

// Asks the AI typed in the form for one word, saved or not.
async function testAi() {
  const btn = document.getElementById('settings-test-btn');
  stashAiFields();
  btn.disabled = true;
  setTestStatus('', tr('web_ai_testing'));
  try {
    const res = await fetch('/api/settings/test-connection', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config: STATE.config })
    });
    const data = await res.json();
    if (data.ok) {
      setTestStatus('ok', tr('web_ai_ok'));
    } else {
      const known = explainError(data.error);
      setTestStatus('bad', known.key ? known.text : `${known.text} ${data.error || ''}`);
    }
  } catch (err) {
    setTestStatus('bad', tr('web_offline'));
  } finally {
    btn.disabled = false;
  }
}

// Is there an AI to play with? The home page says so before the player finds out.
async function refreshAiStatus() {
  try {
    const res = await fetch('/api/ai/status');
    STATE.ai = res.ok ? await res.json() : null;
  } catch (err) {
    STATE.ai = null;
  }
  const bad = !!(STATE.ai && !STATE.ai.ready);
  document.getElementById('hub-ai-notice').hidden = !bad;
  const badge = document.getElementById('ai-badge');
  badge.hidden = !bad;
  badge.textContent = tr('web_ai_none');
  if (bad) {
    document.getElementById('hub-ai-notice-text').textContent = tr(
      STATE.ai.error === 'unreachable' ? 'web_ai_needed_local' : 'web_ai_needed');
  }
}

async function openSettings(panel) {
  await loadConfig();  // before it opens: a late answer would erase what is typed
  await Promise.all([loadModSettingsTabs(), loadOptions()]);
  applyWebModVisibility();
  openModal('modal-settings');
  const btn = document.querySelector(`#modal-settings .settings-tab-btn[data-target="${panel || 'settings-panel-general'}"]`);
  if (btn && btn.style.display !== 'none') {
    btn.click();
    btn.scrollIntoView({ inline: 'nearest', block: 'nearest' });
  }
}

function applyWallpaper(path) {
  if (path) {
    const url = path.startsWith('data:') || path.startsWith('http') || path.startsWith('blob:') || path.startsWith('/')
      ? path
      : `file://${path}`;
    document.body.style.backgroundImage = `linear-gradient(rgba(17,17,27,0.82), rgba(17,17,27,0.88)), url("${url.replace(/"/g, '\\"')}")`;
    document.body.style.backgroundSize = 'cover';
    document.body.style.backgroundPosition = 'center';
    document.body.style.backgroundAttachment = 'fixed';
  } else {
    document.body.style.backgroundImage = '';
  }
}

async function loadConfig() {
  try {
    const res = await fetch('/api/settings');
    STATE.config = await res.json();
    ['setting-language', 'first-language'].forEach(id => {
      const select = document.getElementById(id);
      select.innerHTML = Object.entries(LANGUAGES).map(([code, name]) => `<option value="${code}">${name}</option>`).join('');
      select.value = STATE.config.language || 'en';
    });
    document.getElementById('setting-font-size').value = STATE.config.ui_font_size || 14;
    document.getElementById('setting-rag-chunks').value = STATE.config.rag_chunk_count || 5;
    document.getElementById('setting-audio-enabled').checked = STATE.config.enable_audio;

    const chronicler = document.getElementById('setting-chronicler');
    if (chronicler) chronicler.value = STATE.config.chronicler_minutes_interval || 720;
    const docTips = document.getElementById('setting-doc-tooltips');
    if (docTips) docTips.checked = STATE.config.doc_tooltips_enabled !== false;
    const trim = document.getElementById('setting-trim-sentences');
    if (trim) trim.checked = STATE.config.trim_sentences !== false;
    const wallpaper = document.getElementById('setting-wallpaper');
    if (wallpaper) wallpaper.value = STATE.config.custom_wallpaper || '';
    const basic = document.getElementById('setting-basic-prompt');
    if (basic) basic.value = STATE.config.basic_prompt || '';
    const negative = document.getElementById('setting-negative-prompt');
    if (negative) negative.value = STATE.config.negative_prompt || '';

    const backendSel = document.getElementById('setting-llm-backend');
    const backend = STATE.config.llm_backend || 'universal';
    if (![...backendSel.options].some(o => o.value === backend)) {
      backendSel.add(new Option(backend, backend));  // an AI brought by a mod
    }
    backendSel.value = backend;
    document.getElementById('setting-universal-url').value = STATE.config.universal_base_url || '';
    const univKey = document.getElementById('setting-universal-key');
    if (univKey) univKey.value = STATE.config.universal_api_key || '';
    const univModel = document.getElementById('setting-universal-model');
    if (univModel) univModel.value = STATE.config.universal_model || '';
    document.getElementById('setting-default-verbosity').value = STATE.config.default_verbosity || 'balanced';
    document.getElementById('setting-challenge').value = STATE.config.challenge || 'normal';
    document.getElementById('setting-fallback-model').value = STATE.config.gemini_fallback_model || '';
    document.getElementById('setting-requests-limit').value = STATE.config.llm_requests_per_minute || 0;
    document.getElementById('setting-extraction-model').value = STATE.config.extraction_model || '';
    document.getElementById('setting-time-model').value = STATE.config.time_model || '';
    document.getElementById('setting-context-size').value = STATE.config.local_context_size || '';
    document.getElementById('setting-timekeeper-enabled').checked = STATE.config.timekeeper_enabled;

    showAiFields();

    document.getElementById('setting-image-enabled').checked = STATE.config.image_generation_enabled;
    document.getElementById('setting-image-backend').value = STATE.config.image_backend || 'gemini';
    document.getElementById('setting-image-url').value = STATE.config.image_api_url || '';
    document.getElementById('setting-image-width').value = STATE.config.image_width || 512;
    document.getElementById('setting-image-height').value = STATE.config.image_height || 512;
    document.getElementById('setting-image-steps').value = STATE.config.image_steps || 20;
    document.getElementById('setting-image-cfg').value = STATE.config.image_cfg_scale || 7.0;
    document.getElementById('setting-image-workflow').value = STATE.config.image_comfyui_workflow || '';
    const imgModel = document.getElementById('setting-image-gemini-model');
    if (imgModel) imgModel.value = STATE.config.image_gemini_model || '';
    const imgTimeout = document.getElementById('setting-image-timeout');
    if (imgTimeout) imgTimeout.value = STATE.config.image_timeout || 180;

    const memMode = document.getElementById('setting-memory-mode');
    if (memMode) {
      memMode.value = STATE.config.memory_mode || 'auto';
      document.getElementById('setting-memory-interval').value =
        STATE.config.memory_fact_interval != null ? STATE.config.memory_fact_interval : 5;
      document.getElementById('setting-memory-model').value = STATE.config.memory_fact_model || '';
      document.getElementById('setting-memory-beliefs').checked = !!STATE.config.memory_beliefs_enabled;
      document.getElementById('setting-memory-mental-models').checked = !!STATE.config.memory_mental_models_enabled;
      document.getElementById('setting-memory-reranker').checked = !!STATE.config.memory_reranker_enabled;
      const cache = document.getElementById('setting-memory-prompt-cache');
      if (cache) cache.checked = !!STATE.config.memory_prompt_cache_enabled;
      refreshMemorySettingsEnabled();
      memMode.onchange = refreshMemorySettingsEnabled;
      document.getElementById('setting-memory-beliefs').onchange = refreshMemorySettingsEnabled;
    }

    document.body.style.fontSize = `${STATE.config.ui_font_size}px`;
    applyWallpaper(STATE.config.custom_wallpaper || '');
    await refreshUniverseParamsPanel();
  } catch (err) {
    console.error('Failed to load settings:', err);
  }
}

function refreshMemorySettingsEnabled() {
  const living = (document.getElementById('setting-memory-mode') || {}).value !== 'lite';
  const beliefs = document.getElementById('setting-memory-beliefs');
  const models = document.getElementById('setting-memory-mental-models');
  const interval = document.getElementById('setting-memory-interval');
  const model = document.getElementById('setting-memory-model');
  if (interval) interval.disabled = !living;
  if (model) model.disabled = !living;
  if (beliefs) beliefs.disabled = !living;
  if (models) {
    models.disabled = !living || !(beliefs && beliefs.checked);
  }
}

async function saveConfig() {
  if (!STATE.config) return;
  STATE.config.language = document.getElementById('setting-language').value;
  STATE.config.ui_font_size = parseInt(document.getElementById('setting-font-size').value) || 14;
  STATE.config.rag_chunk_count = parseInt(document.getElementById('setting-rag-chunks').value) || 5;
  STATE.config.enable_audio = document.getElementById('setting-audio-enabled').checked;
  const chronicler = document.getElementById('setting-chronicler');
  if (chronicler) STATE.config.chronicler_minutes_interval = parseInt(chronicler.value, 10) || 720;
  const docTips = document.getElementById('setting-doc-tooltips');
  if (docTips) STATE.config.doc_tooltips_enabled = docTips.checked;
  const trim = document.getElementById('setting-trim-sentences');
  if (trim) STATE.config.trim_sentences = trim.checked;
  const wallpaper = document.getElementById('setting-wallpaper');
  if (wallpaper) STATE.config.custom_wallpaper = wallpaper.value || '';
  const basic = document.getElementById('setting-basic-prompt');
  if (basic) STATE.config.basic_prompt = basic.value || '';
  const negative = document.getElementById('setting-negative-prompt');
  if (negative) STATE.config.negative_prompt = negative.value || '';

  stashAiFields();
  STATE.config.gemini_fallback_model = document.getElementById('setting-fallback-model').value;
  STATE.config.llm_requests_per_minute = parseInt(document.getElementById('setting-requests-limit').value) || 0;
  STATE.config.default_verbosity = document.getElementById('setting-default-verbosity').value || 'talkative';
  STATE.config.challenge = document.getElementById('setting-challenge').value || 'normal';

  STATE.config.extraction_model = document.getElementById('setting-extraction-model').value;
  STATE.config.time_model = document.getElementById('setting-time-model').value;
  STATE.config.local_context_size = parseInt(document.getElementById('setting-context-size').value, 10) || 0;
  STATE.config.timekeeper_enabled = document.getElementById('setting-timekeeper-enabled').checked;

  STATE.config.image_generation_enabled = document.getElementById('setting-image-enabled').checked;
  STATE.config.image_backend = document.getElementById('setting-image-backend').value;
  STATE.config.image_api_url = document.getElementById('setting-image-url').value;
  STATE.config.image_width = parseInt(document.getElementById('setting-image-width').value) || 512;
  STATE.config.image_height = parseInt(document.getElementById('setting-image-height').value) || 512;
  STATE.config.image_steps = parseInt(document.getElementById('setting-image-steps').value) || 20;
  STATE.config.image_cfg_scale = parseFloat(document.getElementById('setting-image-cfg').value) || 7.0;
  STATE.config.image_comfyui_workflow = document.getElementById('setting-image-workflow').value;
  const imgModel = document.getElementById('setting-image-gemini-model');
  if (imgModel) STATE.config.image_gemini_model = imgModel.value || '';
  const imgTimeout = document.getElementById('setting-image-timeout');
  if (imgTimeout) STATE.config.image_timeout = parseInt(imgTimeout.value, 10) || 180;

  if (document.getElementById('setting-memory-mode')) {
    STATE.config.memory_mode = document.getElementById('setting-memory-mode').value || 'auto';
    STATE.config.memory_fact_interval =
      parseInt(document.getElementById('setting-memory-interval').value, 10) || 0;
    STATE.config.memory_fact_model =
      (document.getElementById('setting-memory-model').value || '').trim();
    STATE.config.memory_beliefs_enabled =
      document.getElementById('setting-memory-beliefs').checked;
    STATE.config.memory_mental_models_enabled =
      document.getElementById('setting-memory-mental-models').checked;
    STATE.config.memory_reranker_enabled =
      document.getElementById('setting-memory-reranker').checked;
    const cache = document.getElementById('setting-memory-prompt-cache');
    if (cache) STATE.config.memory_prompt_cache_enabled = cache.checked;
  }

  try {
    const res = await fetch('/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(STATE.config)
    });
    if (res.ok) {
      await savePersonas(); // Settings "Save" persists personas too, like ui/settings_dialog.py
      await loadTranslations();
      await loadConfig();
      if (!isAudioEnabled()) stopAmbiance();
      closeAllModals();
      await refreshModsOverview();
      applyWebModVisibility();
      await refreshHub();
      if (STATE.activeSession) await refreshTabletopState();
      showToast(tr('web_saved'));
    } else {
      await failed(await res.json().catch(() => ({})));
    }
  } catch (err) {
    console.error(err);
  }
}

async function refreshUniverseParamsPanel() {
  const hint = document.getElementById('settings-params-hint');
  const saveBtn = document.getElementById('settings-params-save-btn');
  const tempEl = document.getElementById('setting-univ-temp');
  const topEl = document.getElementById('setting-univ-top-p');
  if (!tempEl) return;
  const uni = STATE.selectedUniversePath || (STATE.activeSession && STATE.activeSession.universe_path);
  const qs = uni ? `?universe=${encodeURIComponent(uni)}` : '';
  if (!uni) {
    if (hint) hint.textContent = tr('web_params_none');
    if (saveBtn) saveBtn.disabled = true;
    return;
  }
  try {
    const res = await fetch(`/api/universe/params${qs}`);
    if (!res.ok) {
      if (hint) hint.textContent = tr('web_params_none');
      if (saveBtn) saveBtn.disabled = true;
      return;
    }
    const data = await res.json();
    tempEl.value = data.llm_temperature;
    topEl.value = data.llm_top_p;
    if (hint) hint.textContent = tr('web_params_d');
    if (saveBtn) saveBtn.disabled = false;
  } catch (err) {
    if (saveBtn) saveBtn.disabled = true;
  }
}

// ── Global Personas (Settings tab + Setup wizard picker) ──
async function loadPersonas() {
  try {
    const res = await fetch('/api/personas');
    STATE.personas = await res.json();
    fillPersonasTable();
  } catch (err) {
    console.error('Failed to load personas:', err);
  }
}

function fillPersonasTable() {
  const table = document.getElementById('table-personas');
  if (!table) return;
  const tbody = table.querySelector('tbody');
  tbody.innerHTML = '';
  (STATE.personas || []).forEach((p, idx) => {
    const row = document.createElement('tr');
    row.innerHTML = `
      <td><input type="text" value="${escapeHtml(p.name || '')}" data-key="name" data-idx="${idx}"></td>
      <td><input type="text" value="${escapeHtml(p.description || '')}" data-key="description" data-idx="${idx}"></td>
      <td><button class="btn-table-del">&times;</button></td>
    `;
    row.querySelector('.btn-table-del').onclick = () => {
      STATE.personas.splice(idx, 1);
      fillPersonasTable();
    };
    row.querySelectorAll('input').forEach(el => {
      el.onchange = (e) => {
        const key = e.target.getAttribute('data-key');
        const i = parseInt(e.target.getAttribute('data-idx'));
        STATE.personas[i][key] = e.target.value;
      };
    });
    tbody.appendChild(row);
  });
}

async function savePersonas() {
  try {
    await fetch('/api/personas', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ personas: STATE.personas || [] })
    });
  } catch (err) {
    console.error('Failed to save personas:', err);
  }
}

function generatePersonaId() {
  return (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : `persona_${Date.now()}_${Math.random().toString(16).slice(2)}`;
}

async function populateSetupPersonaPicker() {
  const select = document.getElementById('setup-persona-picker');
  if (!select) return;
  try {
    const res = await fetch('/api/personas');
    const personas = await res.json();
    document.getElementById('setup-persona-row').hidden = !personas.length;
    select.innerHTML = `<option value="">${escapeHtml(tr('web_character_new'))}</option>`;
    personas.forEach(p => {
      const opt = document.createElement('option');
      opt.value = p.persona_id;
      opt.textContent = p.name;
      opt.dataset.description = p.description || '';
      select.appendChild(opt);
    });
    select.onchange = () => {
      const opt = select.selectedOptions[0];
      if (select.value && opt) {
        document.getElementById('setup-player-name').value = opt.textContent;
        document.getElementById('setup-player-persona').value = opt.dataset.description || '';
      }
    };
  } catch (err) {
    console.error('Failed to load personas for setup picker:', err);
  }
}

// ── Screen Navigation Router ──
function showScreen(screenId) {
  document.querySelectorAll('.screen-view').forEach(view => view.classList.toggle('active', view.id === screenId));
}

// The "Back" button of the browser closes what is open, then goes to the home page. One entry
// of the history stands for "somewhere else than on the bare home page".
function setupBackButton() {
  let ours = false;  // the next step back is made by the page itself
  const away = () => !!document.querySelector('.modal-overlay.show, .screen-view.active:not(#view-hub)');
  const sync = () => {
    const marked = !!(history.state && history.state.away);
    if (away() && !marked) history.pushState({ away: true }, '');
    else if (!away() && marked && !ours) { ours = true; history.back(); }
  };
  window.addEventListener('popstate', async () => {
    if (!ours) {
      if (STATE.closeAsk) STATE.closeAsk(null);
      else if (document.querySelector('.modal-overlay.show')) {
        if (!document.getElementById('modal-first-mods').classList.contains('show')) await leaveModal();
      } else if (away()) await goHome();
    }
    ours = false;
    sync();
  });
  const watch = new MutationObserver(sync);
  document.querySelectorAll('.modal-overlay, .screen-view').forEach(el => watch.observe(el, { attributeFilter: ['class'] }));
  sync();
}

// Every way back to the home page. A creator with unsaved work is asked first.
async function goHome() {
  if (!(await leaveCreator())) return;
  stopAmbiance();
  writeSession('axiom_game', null);
  showScreen('view-hub');
  showStatus(tr('ready'));
  await refreshHub();
}

// ── Hub & Save Library ──
async function refreshHub() {
  try {
    const res = await fetch('/api/universes');
    STATE.universes = await res.json();
    renderUniverseGrid();
  } catch (err) {
    console.error('Failed to load universes:', err);
  }
  await refreshModsOverview();
  applyWebModVisibility();
  refreshAiStatus();
}

const lastPlayed = (uni) => (uni.saves || []).reduce((max, s) => (s.last_updated > max ? s.last_updated : max), '');

function showDate(iso) {
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso || '') ? iso : `${String(iso || '').replace(' ', 'T')}Z`);
  if (isNaN(d)) return '';
  return d.toLocaleString((STATE.config && STATE.config.language) || undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

const MODE_KEYS = { Normal: 'normal', Companion: 'companion', Hardcore: 'hardcore', Multiplayer: 'multiplayer' };

function saveSummary(save) {
  const mode = save.difficulty && save.difficulty !== 'Normal' ? tr(MODE_KEYS[save.difficulty] || save.difficulty) : '';
  return [mode, tr('turn_fmt', { count: save.turn_id || 0 }), showDate(save.last_updated)].filter(Boolean).join(' · ');
}

function renderUniverseGrid() {
  const grid = document.getElementById('universe-grid');
  grid.innerHTML = '';
  if (!STATE.universes.length) {
    grid.innerHTML = `<p class="empty-state">${escapeHtml(tr('no_universes_placeholder'))}</p>`;
    return;
  }
  // The world played last comes first.
  const worlds = STATE.universes.slice().sort((a, b) =>
    lastPlayed(b).localeCompare(lastPlayed(a)) || a.name.localeCompare(b.name));

  worlds.forEach(uni => {
    const saves = (uni.saves || []).slice().sort((a, b) => String(b.last_updated).localeCompare(String(a.last_updated)));
    const card = document.createElement('div');
    card.className = 'universe-card';
    card.innerHTML = `
      <div class="card-head">
        <h2>${escapeHtml(uni.name)}</h2>
        <div class="dropdown dropdown-right">
          <button type="button" class="btn-secondary btn-sm menu-btn" aria-haspopup="true" aria-expanded="false">${escapeHtml(tr('web_more'))}</button>
          <div class="dropdown-content">
            <button type="button" class="edit-uni-btn" data-doc="hub.card_edit">${escapeHtml(tr('web_edit_world'))}</button>
            <button type="button" class="export-uni-btn" data-doc="hub.card_export">${escapeHtml(tr('web_share_world'))}</button>
            <hr>
            <button type="button" class="delete-uni-btn danger" data-doc="hub.card_delete">${escapeHtml(tr('web_delete_world'))}</button>
          </div>
        </div>
      </div>
      ${uni.description ? `<p class="desc">${escapeHtml(uni.description)}</p>` : ''}
      ${uni.error ? `<p class="card-error">${escapeHtml(tr('web_world_broken'))} ${escapeHtml(uni.error)}</p>` : ''}
      <div class="card-saves-list"></div>
      <div class="card-footer">
        <button type="button" class="play-new-btn" data-doc="hub.card_play">${escapeHtml(tr('web_new_game'))}</button>
      </div>
    `;
    card.title = '';
    const newBtn = card.querySelector('.play-new-btn');
    newBtn.classList.add(saves.length ? 'btn-secondary' : 'btn-primary');

    const savesList = card.querySelector('.card-saves-list');
    savesList.hidden = !saves.length;
    saves.slice(0, 3).forEach((save, i) => {
      const item = document.createElement('div');
      item.className = 'save-item';
      item.innerHTML = `
        <div class="save-text">
          <div class="save-name">${escapeHtml(save.player_name)}</div>
          <div class="save-meta">${escapeHtml(saveSummary(save))}</div>
        </div>
        <button type="button" class="${i === 0 ? 'btn-primary' : 'btn-secondary'} btn-sm play-save-btn">${escapeHtml(tr('web_continue_game'))}</button>
      `;
      item.querySelector('.play-save-btn').onclick = () => startSession(uni.path, save.save_id, save.difficulty);
      savesList.appendChild(item);
    });
    const all = document.createElement('button');
    all.type = 'button';
    all.className = 'btn-link all-saves-btn';
    all.textContent = saves.length > 3 ? tr('web_all_saves', { count: saves.length }) : tr('web_manage_saves');
    all.onclick = () => loadSetupView(uni.path, 'saves');
    if (saves.length) savesList.appendChild(all);

    newBtn.onclick = () => loadSetupView(uni.path, 'story');
    card.querySelector('.export-uni-btn').onclick = () => exportUniverse(uni.path, uni.name);
    card.querySelector('.edit-uni-btn').onclick = () => openCreatorStudio(uni.path);
    card.querySelector('.delete-uni-btn').onclick = () => deleteUniverse(uni.path, uni.name);
    grid.appendChild(card);
  });
}

async function deleteUniverse(path, name) {
  if (!(await uiConfirm(tr('web_delete_world_q', { name }), tr('delete')))) return;
  try {
    const res = await fetch('/api/universes/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path })
    });
    if (res.ok) {
      refreshHub();
    } else {
      await failed(await res.json().catch(() => ({})));
    }
  } catch (err) {
    console.error(err);
  }
}

async function deleteSave(universePath, saveId, name) {
  if (!(await uiConfirm(tr('web_delete_save_q', { name: name || '' }), tr('delete')))) return;
  try {
    const res = await fetch('/api/saves/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ universe_path: universePath, save_id: saveId })
    });
    if (res.ok) {
      refreshHub();
    } else {
      await failed(await res.json().catch(() => ({})));
    }
  } catch (err) {
    console.error(err);
  }
}

// ── Setup View (a new game / a saved one) ──
function showSetupTab(tab) {
  document.querySelectorAll('#setup-tabs .tab-btn').forEach(btn => {
    btn.classList.toggle('active', btn.getAttribute('data-setup-tab') === tab);
  });
  document.getElementById('setup-panel-saves').classList.toggle('hidden', tab !== 'saves');
  document.getElementById('setup-form').classList.toggle('hidden', tab !== 'story');
  if (tab === 'saves') refreshSetupSavesList();
}

// The choices of a question: a list, its JSON, or a text typed as "a, b, c".
function parseOptions(value) {
  if (typeof value === 'string') {
    try { value = JSON.parse(value); } catch (e) { value = value.split(/[,;\n]/); }
  }
  if (!Array.isArray(value)) return [];
  return value.map(v => String(v).trim()).filter(Boolean);
}

// Shown to the author as "a, b, c"; a choice that holds a comma keeps the list as JSON.
function optionsText(value) {
  const list = parseOptions(value);
  return list.some(o => /[,;\n]/.test(o)) ? JSON.stringify(list) : list.join(', ');
}

async function loadSetupView(universePath, tab = 'story') {
  document.getElementById('setup-challenge').value = (STATE.config || {}).challenge || 'normal';
  STATE.selectedUniversePath = universePath;
  STATE.setupSelectedSaveId = null;
  const uni = STATE.universes.find(u => u.path === universePath);
  document.getElementById('setup-title').textContent = uni ? uni.name : tr('web_new_game');
  try {
    const res = await fetch(`/api/setup/questions?universe=${encodeURIComponent(universePath)}`);
    const data = await res.json();

    const container = document.getElementById('setup-questions-container');
    container.innerHTML = '';

    await populateSetupPersonaPicker();
    if (!res.ok) throw new Error(data.error);
    const modes = document.getElementById('setup-difficulty');
    const offer = (value, yes) => {
      const option = modes.querySelector(`option[value="${value}"]`);
      if (option) option.hidden = option.disabled = !yes;
    };
    offer('Companion', data.companion && isModUsable('axiom.companion'));
    offer('Multiplayer', data.players > 1);
    if (modes.selectedOptions[0] && modes.selectedOptions[0].disabled) modes.value = 'Normal';
    document.getElementById('setup-story-title').hidden = !(data.questions || []).length;

    if (data.questions && data.questions.length > 0) {
      data.questions.forEach(q => {
        const box = document.createElement('div');
        box.className = 'setup-question-box';
        box.setAttribute('data-id', q.setup_id);

        const label = document.createElement('div');
        label.className = 'question';
        label.id = `setup-label-${q.setup_id}`;
        label.textContent = q.question;
        box.setAttribute('role', 'group');
        box.setAttribute('aria-labelledby', label.id);
        box.appendChild(label);

        if (q.type === 'choice' || q.type === 'single_choice' || q.type === 'multi_choice') {
          const selectType = q.type === 'multi_choice' ? 'checkbox' : 'radio';
          const choiceGrid = document.createElement('div');
          choiceGrid.className = 'choice-grid';

          const options = parseOptions(q.options);
          options.forEach((opt, oIdx) => {
            const optLabel = document.createElement('label');
            optLabel.className = 'choice-option';
            optLabel.innerHTML = `
              <input type="${selectType}" name="setup_q_${escapeHtml(q.setup_id)}" value="${escapeHtml(opt)}" ${oIdx === 0 ? 'checked' : ''}>
              <span>${escapeHtml(opt)}</span>
            `;
            choiceGrid.appendChild(optLabel);
          });
          const most = parseInt(q.max_selections, 10) || 0;
          if (selectType === 'checkbox') {
            const note = document.createElement('div');
            note.className = 'save-meta';
            note.textContent = most > 0 ? tr('web_choose_up_to', { count: most }) : tr('web_choose_several');
            box.appendChild(note);
          }
          if (selectType === 'checkbox' && most > 0) {
            choiceGrid.onchange = (e) => {
              if (choiceGrid.querySelectorAll('input:checked').length > most) e.target.checked = false;
            };
          }
          box.appendChild(choiceGrid);
        } else {
          const input = document.createElement('input');
          input.type = 'text';
          input.name = `setup_q_${q.setup_id}`;
          input.style.width = '100%';
          input.placeholder = tr('web_answer_ph');
          box.appendChild(input);
        }
        container.appendChild(box);
      });
    }

    showScreen('view-setup');
    showSetupTab(tab);
    await loadSetupSaves();
  } catch (err) {
    console.error(err);
    await failed(err);
  }
}

async function loadSetupSaves() {
  if (!STATE.selectedUniversePath) return;
  try {
    const res = await fetch('/api/universes');
    const all = await res.json();
    const uni = (all || []).find(u => u.path === STATE.selectedUniversePath);
    STATE.setupSaves = (uni && uni.saves) || [];
    refreshSetupSavesList();
  } catch (err) {
    console.error(err);
  }
}

function refreshSetupSavesList() {
  const list = document.getElementById('setup-saves-list');
  if (!list) return;
  const key = STATE.setupSort || 'last_updated';
  const saves = (STATE.setupSaves || []).slice().sort((a, b) => {
    const av = a[key] || '';
    const bv = b[key] || '';
    return String(bv).localeCompare(String(av));
  });
  list.innerHTML = '';
  if (!saves.length) {
    list.innerHTML = `<li class="empty-state">${escapeHtml(tr('web_no_saves'))}</li>`;
    document.getElementById('setup-saves-actions').hidden = true;
    return;
  }
  document.getElementById('setup-saves-actions').hidden = false;
  if (!saves.some(s => s.save_id === STATE.setupSelectedSaveId)) STATE.setupSelectedSaveId = saves[0].save_id;
  saves.forEach(save => {
    const li = document.createElement('li');
    li.className = 'checkpoint-item' + (save.save_id === STATE.setupSelectedSaveId ? ' selected' : '');
    li.innerHTML = `<div class="save-name">${escapeHtml(save.player_name)}</div><div class="save-meta">${escapeHtml(saveSummary(save))}</div>`;
    li.tabIndex = 0;
    li.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); li.click(); } };
    li.onclick = () => {
      STATE.setupSelectedSaveId = save.save_id;
      refreshSetupSavesList();
    };
    li.ondblclick = () => startSession(STATE.selectedUniversePath, save.save_id, save.difficulty);
    list.appendChild(li);
  });
}

function selectedSetupSave() {
  return (STATE.setupSaves || []).find(s => s.save_id === STATE.setupSelectedSaveId) || null;
}

function setupSetupLobby() {
  document.querySelectorAll('#setup-tabs .tab-btn').forEach(btn => {
    btn.onclick = () => showSetupTab(btn.getAttribute('data-setup-tab'));
  });
  const sortEl = document.getElementById('setup-saves-sort');
  if (sortEl) sortEl.onchange = () => {
    STATE.setupSort = sortEl.value;
    refreshSetupSavesList();
  };
  const launchFromSaves = () => {
    const save = selectedSetupSave();
    if (!save) return;
    startSession(STATE.selectedUniversePath, save.save_id, save.difficulty);
  };
  const launchBtn = document.getElementById('setup-launch-save-btn');
  if (launchBtn) launchBtn.onclick = launchFromSaves;
  document.getElementById('setup-export-save-btn').onclick = () => {
    const save = selectedSetupSave();
    if (!save) return;
    downloadFrom(`/api/saves/pack?universe=${encodeURIComponent(STATE.selectedUniversePath)}&save_id=${encodeURIComponent(save.save_id)}`, `${save.player_name || save.save_id.slice(0, 8)}.axiomsave`);
  };
  document.getElementById('setup-duplicate-save-btn').onclick = async () => {
    const save = selectedSetupSave();
    if (!save) return;
    const name = await uiPrompt(tr('duplicate_save_name_q'), `${save.player_name} (2)`);
    if (!name) return;
    const res = await fetch('/api/saves/duplicate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ universe_path: STATE.selectedUniversePath, save_id: save.save_id, name })
    });
    if (res.ok) { await loadSetupSaves(); await refreshHub(); showToast(tr('save_duplicated_msg', { name })); }
    else await failed(await res.json().catch(() => ({})));
  };
  document.getElementById('setup-rename-save-btn').onclick = async () => {
    const save = selectedSetupSave();
    if (!save) return;
    const name = await uiPrompt(tr('web_new_name'), save.player_name);
    if (!name) return;
    const res = await fetch('/api/saves/rename', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ universe_path: STATE.selectedUniversePath, save_id: save.save_id, name })
    });
    if (res.ok) { await loadSetupSaves(); await refreshHub(); showToast(tr('web_saved')); }
    else await failed(await res.json().catch(() => ({})));
  };
  document.getElementById('setup-fork-save-btn').onclick = () => {
    const save = selectedSetupSave();
    if (save) forkSave(save);
  };
  document.getElementById('setup-edit-save-btn').onclick = () => {
    const save = selectedSetupSave();
    if (!save) return;
    editSave(STATE.selectedUniversePath, save.save_id, save.db_path);
  };
  document.getElementById('setup-delete-save-btn').onclick = async () => {
    const save = selectedSetupSave();
    if (!save) return;
    await deleteSave(STATE.selectedUniversePath, save.save_id, save.player_name);
    STATE.setupSelectedSaveId = null;
    await loadSetupSaves();
  };
  const importBtn = document.getElementById('setup-import-save-btn');
  const importFile = document.getElementById('setup-import-save-file');
  if (importBtn && importFile) {
    importBtn.onclick = () => importFile.click();
    importFile.onchange = async () => {
      await unpackSaveUpload(importFile.files && importFile.files[0], false);
      importFile.value = '';  // the same file can be chosen again
    };
  }
  const createPersona = document.getElementById('setup-persona-create-btn');
  if (createPersona) createPersona.onclick = async () => {
    const name = document.getElementById('setup-player-name').value.trim();
    if (!name) return document.getElementById('setup-player-name').focus();
    const description = document.getElementById('setup-player-persona').value;
    STATE.personas = STATE.personas || [];
    const known = STATE.personas.find(p => p.name === name);
    if (known) known.description = description;
    else STATE.personas.push({ persona_id: generatePersonaId(), name, description });
    await savePersonas();
    fillPersonasTable();
    await populateSetupPersonaPicker();
    const picker = document.getElementById('setup-persona-picker');
    picker.value = (known || STATE.personas[STATE.personas.length - 1]).persona_id;
    showToast(tr('web_character_saved', { name }));
  };
}

// A second game from an earlier turn of this one: the first is not touched.
async function forkSave(save) {
  const turn = await uiAsk(tr('web_fork_q'), {
    options: Array.from({ length: (save.turn_id || 0) + 1 }, (_, i) => save.turn_id - i).map(t => [t, tr('turn_fmt', { count: t })])
  });
  if (turn === null) return;
  const name = await uiPrompt(tr('duplicate_save_name_q'), `${save.player_name} (2)`);
  if (!name) return;
  try {
    const res = await fetch('/api/saves/fork', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ universe_path: STATE.selectedUniversePath, save_id: save.save_id, turn_id: Number(turn), name })
    });
    if (!res.ok) return failed(await res.json().catch(() => ({})));
    await loadSetupSaves();
    await refreshHub();
    showToast(tr('save_duplicated_msg', { name }));
  } catch (err) {
    console.error(err);
  }
}

async function unpackSaveUpload(file, force) {
  if (!file || !STATE.selectedUniversePath) return;
  const fd = new FormData();
  fd.append('file', file);
  fd.append('universe_path', STATE.selectedUniversePath);
  if (force) fd.append('force', 'true');
  try {
    const res = await fetch('/api/saves/unpack', { method: 'POST', body: fd });
    const data = await res.json().catch(() => ({}));
    if (res.status === 409 && data.needs_force) {
      if (await uiConfirm(tr('save_import_force_q'), tr('import'), false)) return unpackSaveUpload(file, true);
      return;
    }
    if (!res.ok) {
      await failed(data);
      return;
    }
    await loadSetupSaves();
    await refreshHub();
    showToast(tr('web_imported'));
  } catch (err) {
    console.error(err);
    await failed(err);
  }
}

function exportUniverse(path, name) {
  return downloadFrom(`/api/universes/export?universe=${encodeURIComponent(path)}`, `${name || 'universe'}.axiom`);
}

// A file made by the server; an error stays in the page instead of replacing it.
async function downloadFrom(url, name) {
  try {
    const res = await fetch(url);
    if (!res.ok) return await failed(await res.json().catch(() => ({})));
    const link = document.createElement('a');
    link.href = URL.createObjectURL(await res.blob());
    link.download = String(name).replace(/[\\/:*?"<>|]/g, ' ').trim();
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  } catch (err) {
    console.error(err);
    await failed(err);
  }
}

async function uploadUniverseFile(url, file) {
  const fd = new FormData();
  fd.append('file', file);
  const res = await fetch(url, { method: 'POST', body: fd });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || '');
  return data;
}

// ── Game Session Logic (Tabletop) ──
async function startSession(universePath, saveId, difficulty) {
  if (STATE.startingSession) return;  // a double click opens the game once
  STATE.startingSession = true;
  showStatus(tr('web_loading'));
  try {
    const ask = () => fetch('/api/session/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ universe_path: universePath, save_id: saveId, difficulty })
    });
    let res = await ask();
    // The page was loaded again while the story was being written: it is saved, then shown.
    for (let tries = 0; res.status === 409 && tries < 60; tries++) {
      showStatus(tr('web_writing'));
      await new Promise(done => setTimeout(done, 2000));
      res = await ask();
    }
    if (res.ok) {
      STATE.selectedUniversePath = universePath;
      STATE.turnIllustrationUrls = {};
      STATE.activeSession = await res.json();
      STATE.activeSession.universe_path = universePath;
      document.getElementById('chat-save-title').textContent = `${STATE.activeSession.player_name} — ${STATE.activeSession.universe_name}`;
      const mode = STATE.activeSession.difficulty;
      const modeTag = document.getElementById('chat-mode-tag');
      modeTag.textContent = tr(MODE_KEYS[mode] || mode);
      modeTag.hidden = mode === 'Normal';
      const seen = readSession('axiom_changes');
      STATE.turnChanges = seen && seen.save === STATE.activeSession.save_id ? seen.turns : {};
      writeSession('axiom_game', { universe: universePath, save: saveId });
      showLinkBanner(null);
      showPane('story');
      updateAmbiance('exploration'); // default ambiance on session load, mirrors tabletop_view.py
      STATE.pendingIntents = {};
      updateMultiplayerLobby();

      await refreshTabletopState();
      const canonBox = document.getElementById('chat-canon-auto');
      if (canonBox && STATE.activeSession.auto_canonize !== undefined) {
        canonBox.checked = !!STATE.activeSession.auto_canonize;
      }
      showScreen('view-tabletop');
      showWays();  // the map takes the width of its column, now shown
      rebuildChatFromHistory();
      document.getElementById('chat-input').value = readSession(`axiom_draft_${saveId}`) || '';
      fitInput();
      const box = document.getElementById('chat-history');
      box.scrollTop = STATE.activeSession.turn_id ? box.scrollHeight : 0;  // a new story is read from its start
      if (window.innerWidth > 900) document.getElementById('chat-input').focus();
      showStatus(tr('ready'));
      if (STATE.activeSession.recommended_mods_warning) {
        await uiAlert(tr('recommended_mods_warning', { details: STATE.activeSession.recommended_mods_warning }));
      }
      if (STATE.activeSession.modpack_warning) {
        await uiAlert(tr('modpack_mismatch_warning', { details: STATE.activeSession.modpack_warning }));
      }
      checkSessionIntegrity();
      if (STATE.activeSession.hardcore_death) await handleHardcoreDeath();
    } else {
      await failed(await res.json().catch(() => ({})));
    }
  } catch (err) {
    console.error(err);
    await failed(err);
  } finally {
    STATE.startingSession = false;
  }
}

// Names of the places, characters and stats of this game ({} until loaded).
function placeName(id) {
  // A place the AI has just invented has no name in the world yet: "repos_du_chasseur".
  const words = String(id || '').replace(/_/g, ' ');
  return (STATE.names && STATE.names.places[id]) || words.charAt(0).toUpperCase() + words.slice(1);
}

// A name of the world (object, state, stat) in the player's language, when its author gave it.
const wordOf = (name) => ((STATE.names && STATE.names.words) || {})[name] || name;

function statInfo(key) {
  const stats = (STATE.names && STATE.names.stats) || {};
  const low = String(key).toLowerCase();
  return stats[key] || Object.values(stats).find(x => String(x.name).toLowerCase() === low) || {};
}

const isPlaceStat = (key) => String(key).toLowerCase() === 'location';

function visibleStats(stats) {
  return Object.keys(stats || {}).filter(k => !k.startsWith('__') && !isPlaceStat(k)).sort((a, b) => a.localeCompare(b));
}

function locationOf(ent) {
  const key = Object.keys(ent.stats || {}).find(isPlaceStat);
  return key ? ent.stats[key] : '';
}

function showMinutes(min) {
  const m = Math.round(Number(min) || 0);
  if (m < 60) return tr('web_minutes', { count: m });
  if (m < 2880) return tr('web_hours', { count: fmtNum(String((m / 60).toFixed(1))) });
  return tr('web_days', { count: Math.round(m / 1440) });
}

function sessionEntities() {
  const s = STATE.activeSession;
  const playerEid = s.player_entity_id || 'player';
  if (Array.isArray(s.entities) && s.entities.length) return s.entities;
  return Object.entries(s.current_stats || {}).map(([eid, stats]) => ({
    entity_id: eid,
    name: eid === playerEid ? (s.player_name || eid) : eid,
    entity_type: eid === playerEid ? 'player' : 'npc',
    stats,
  }));
}

function entityCard(ent) {
  const isPlayer = ent.entity_id === (STATE.activeSession.player_entity_id || 'player');
  const box = document.createElement('div');
  box.className = 'entity-box' + (isPlayer ? ' is-player' : '');
  const typeKey = `entity_${ent.entity_type || 'npc'}`;
  const type = isPlayer ? tr('web_you') : (tr(typeKey) === typeKey ? ent.entity_type : tr(typeKey));
  box.innerHTML = `
    <div class="entity-box-header">
      <span>${escapeHtml(isPlayer ? (STATE.activeSession.player_name || ent.name) : ent.name)}</span>
      <span class="type">${escapeHtml(type)}</span>
    </div>`;
  const mods = (STATE.activeSession.modifiers || []).filter(m => m.entity_id === ent.entity_id);
  const keys = visibleStats(ent.stats);
  if (!keys.length && !(ent.notes || []).length) box.insertAdjacentHTML('beforeend', `<div class="save-meta">${escapeHtml(tr('web_no_stats'))}</div>`);
  keys.forEach(k => {
    const info = statInfo(k);
    const value = ent.stats[k];
    const hint = mods
      .filter(m => String(m.stat_key || '').toLowerCase() === k.toLowerCase())
      .map(m => `${Number(m.delta) >= 0 ? '+' : ''}${fmtNum(m.delta)} · ${showMinutes(m.minutes_remaining)}`)
      .join(', ');
    const number = Number(value);
    const gauge = info.max != null && value !== '' && !isNaN(number) && Number(info.max) > Number(info.min || 0);
    const row = document.createElement('div');
    row.className = 'entity-stat-row';
    row.title = info.description || '';
    row.innerHTML = `<span>${escapeHtml(info.label || wordOf(k))}${hint ? ` <span class="stat-mod-hint">${escapeHtml(hint)}</span>` : ''}</span>
      <span class="val">${escapeHtml(wordOf(fmtNum(value)))}${gauge ? `<span class="val-max"> / ${escapeHtml(fmtNum(info.max))}</span>` : ''}</span>`;
    box.appendChild(row);
    if (gauge) {
      const low = Number(info.min || 0);
      const part = Math.max(0, Math.min(1, (number - low) / (Number(info.max) - low)));
      row.insertAdjacentHTML('beforeend', `<span class="gauge"><span style="width:${Math.round(part * 100)}%"></span></span>`);
    }
  });
  (ent.notes || []).forEach(n => {  // added by mods: what they think of the player...
    box.insertAdjacentHTML('beforeend', `
      <div class="entity-stat-row"><span>${escapeHtml(n.title)}</span><span class="val note-${n.tone === 'good' || n.tone === 'bad' ? n.tone : 'none'}">${escapeHtml(n.text)}</span></div>
      ${n.detail ? `<div class="save-meta note-detail">${escapeHtml(n.detail)}</div>` : ''}`);
  });
  return box;
}

async function refreshTabletopState() {
  if (!STATE.activeSession) return;
  refreshModExtensions();
  try {
    const res = await fetch('/api/session/names');
    if (res.ok) STATE.names = await res.json();
  } catch (err) {
    console.error(err);
  }
  const session = STATE.activeSession;
  const playerEid = session.player_entity_id || 'player';
  const here = session.current_location || '';

  // The player, then who is here; the rest of the world is one click away.
  const statsList = document.getElementById('tabletop-entities-list');
  const wasOpen = !!statsList.querySelector('details[open]');
  statsList.innerHTML = '';
  const everyone = sessionEntities();
  everyone.filter(e => e.entity_id === playerEid).forEach(e => statsList.appendChild(entityCard(e)));
  const others = everyone.filter(e => e.entity_id !== playerEid);
  const near = others.filter(e => here && locationOf(e) === here);
  const far = others.filter(e => !near.includes(e) && e.met !== false);  // nobody the story has not named yet
  if (near.length) {
    statsList.insertAdjacentHTML('beforeend', `<h3 class="group-title">${escapeHtml(tr('web_people_here'))}</h3>`);
    near.forEach(e => statsList.appendChild(entityCard(e)));
  }
  if (far.length) {
    const details = document.createElement('details');
    details.className = 'far-people';
    details.open = wasOpen;
    details.innerHTML = `<summary>${escapeHtml(tr(near.length || here ? 'web_people_elsewhere' : 'web_people_others', { count: far.length }))}</summary>`;
    far.forEach(e => {
      const card = entityCard(e);
      const place = placeName(locationOf(e));
      if (place) card.querySelector('.entity-box-header').insertAdjacentHTML('afterend', `<div class="save-meta">${escapeHtml(place)}</div>`);
      details.appendChild(card);
    });
    statsList.appendChild(details);
  }

  // Where one is, and the ways out
  const place = placeName(here);
  document.getElementById('chat-place-label').textContent = place;
  document.getElementById('tabletop-current-location').textContent = place || '—';
  try {
    const res = await fetch('/api/session/map');
    if (res.ok) STATE.map = await res.json();
  } catch (err) {
    console.error(err);
  }
  showWays();

  const clock = showClock(session.time_formatted || '');
  const turnId = session.turn_id || 0;
  document.getElementById('timeline-clock').textContent = clock;
  document.getElementById('chat-clock-label').textContent = clock;
  document.getElementById('chat-turn-label').textContent = tr('turn_fmt', { count: turnId });
  syncVerbositySlider(session.verbosity);
  refreshUndoButton();

  const slider = document.getElementById('timeline-slider');
  slider.max = turnId;
  slider.value = turnId;
  slider.disabled = !turnId;
  document.getElementById('timeline-turn-label').textContent = tr('turn_fmt', { count: turnId });
  document.getElementById('timeline-rewind-btn').disabled = true;

  refreshChroniclerTimeline();
  await refreshInventory();
  renderLoreHits(session.lore_hits);
}

// ── What a turn changed: compared before and after, shown under the text ──
function flatItems(nodes, holder, out) {
  (nodes || []).forEach(n => {
    const key = `${holder}|${wordOf(n.name || n.item_id)}`;
    out[key] = (out[key] || 0) + (Number(n.quantity) || 1);
    flatItems(n.contents, holder, out);
  });
  return out;
}

const isSmall = (c) => c.stat && Math.abs(Number(c.after) - Number(c.before)) < 0.5; // slow healing: not news

// One change in a few words, and its colour. `full`: for the list where it is corrected.
function changeText(c, full) {
  const playerEid = STATE.activeSession.player_entity_id || 'player';
  const whose = c.entity_name || (c.action === 'remove' ? c.from_name : c.to_name) || '';
  const who = !whose || (!full && [c.entity_id, c.holder_id].includes(playerEid)) ? '' : `${whose} · `;
  if (c.kind === 'stat') {
    if (isPlaceStat(c.stat)) return { kind: 'place', text: `${who}→ ${placeName(c.after)}` };
    const label = statInfo(c.stat).label || wordOf(c.stat);
    const a = wordOf(fmtNum(c.before)) || '—', b = wordOf(fmtNum(c.after)) || '—';
    const delta = Number(c.after) - Number(c.before);
    if (c.before === '' || c.after === '' || isNaN(delta)) return { kind: 'word', text: `${who}${label}: ${full ? `${a} → ` : ''}${b}` };
    const sign = `${delta > 0 ? '+' : '−'}${fmtNum(String(Math.abs(delta)))}`;
    return { kind: delta > 0 ? 'up' : 'down', text: full ? `${who}${label}: ${a} → ${b}` : `${who}${label} ${sign} (${b})` };
  }
  if (c.kind === 'item') {
    const item = wordOf(c.item_name || c.item_id || '') + (Number(c.quantity) > 1 ? ` ×${fmtNum(c.quantity)}` : '');
    if (c.action === 'move') return { kind: 'word', text: `${item}: ${c.from_name || '—'} → ${c.to_name || '—'}` };
    const lost = c.action === 'remove';
    return { kind: lost ? 'down' : 'up', text: `${who}${lost ? '−' : '+'} ${item}` };
  }
  return { kind: 'word', text: `${who}${c.text || c.kind}` };
}

function rememberChanges() {
  const s = STATE.activeSession;
  STATE.turnChanges = STATE.turnChanges || {};
  STATE.turnChanges[s.turn_id] = s.turn_changes || [];
  writeSession('axiom_changes', { save: s.save_id, turns: STATE.turnChanges });
  const bubble = document.querySelector(`#chat-history .chat-bubble.narrator[data-turn="${s.turn_id}"]`);
  if (bubble) addChanges(bubble, s.turn_id);
}

function addChanges(bubble, turnId) {
  bubble.querySelector('.turn-changes')?.remove();
  const last = Number(turnId) === Number(STATE.activeSession.turn_id);
  const list = (last ? STATE.activeSession.turn_changes : (STATE.turnChanges || {})[turnId]) || [];
  const shown = list.filter(c => 'counted' in c && !isSmall(c));
  if (!shown.length && !(last && list.length)) return;
  const box = document.createElement('div');
  box.className = 'turn-changes';
  box.setAttribute('aria-label', tr('web_changes'));
  shown.forEach(c => {
    const { kind, text } = changeText(c);
    const chip = document.createElement('span');
    chip.className = `change ${c.counted ? kind : 'undone'}`;
    chip.textContent = text;
    box.appendChild(chip);
  });
  if (last && list.some(c => c.can_change)) {
    const fix = document.createElement('button');
    fix.type = 'button';
    fix.className = 'btn-link';
    fix.textContent = tr('web_fix_changes');
    fix.onclick = openChanges;
    box.appendChild(fix);
  }
  bubble.insertBefore(box, bubble.querySelector('.bubble-controls'));
}

// The AI sometimes counts what did not happen: each change can be unticked, and ticked again.
function openChanges() {
  if (STATE.isGenerating) return;
  const list = document.getElementById('changes-list');
  list.innerHTML = '';
  (STATE.activeSession.turn_changes || []).filter(c => c.kind !== 'stat' || fmtNum(c.before) !== fmtNum(c.after)).forEach(c => {
    const row = document.createElement('label');
    row.className = 'chk' + (c.counted ? '' : ' undone');
    row.innerHTML = `<input type="checkbox" ${c.counted ? 'checked' : ''} ${c.can_change ? '' : 'disabled'}> <span>${escapeHtml(changeText(c, true).text)}</span>`;
    row.querySelector('input').onchange = (e) => countChange(c.id, e.target);
    list.appendChild(row);
  });
  openModal('modal-changes');
}

async function countChange(id, box) {
  const list = document.getElementById('changes-list');
  list.querySelectorAll('input').forEach(i => { i.disabled = true; });
  try {
    const res = await fetch('/api/session/changes', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id, counted: box.checked })
    });
    const data = await res.json();
    if (res.ok) {
      STATE.activeSession = Object.assign({}, STATE.activeSession, data);
      await refreshTabletopState();
      rememberChanges();
    } else {
      showToast(tr({ too_old: 'changes_too_old', moved_on: 'changes_moved_on' }[data.code] || 'changes_failed'));
    }
  } catch (err) {
    console.error(err);
    showToast(tr('changes_failed'));
  }
  const open = document.getElementById('modal-changes').classList.contains('show');
  if (open) openChanges();
}

// ── The map the player knows: places joined by paths ──
// The positions written by the author are a guide only: many places share the same point.
function mapAround(places, here) {
  const centre = places.find(p => p.id === here);
  if (!centre) return {};
  const others = places.filter(p => p !== centre);
  const step = 2 * Math.PI / Math.max(1, others.length);
  const turned = others.map((p, i) => ({
    id: p.id, a: p.x === centre.x && p.y === centre.y ? i * step : Math.atan2(p.y - centre.y, p.x - centre.x)
  })).sort((a, b) => a.a - b.a);
  const least = Math.min(70 * Math.PI / 180, step);
  for (let n = 0; n < 60 && turned.length > 1; n++) {  // near names would hide one another
    turned.forEach((t, i) => {
      const next = turned[(i + 1) % turned.length];
      const lack = least - (next.a - t.a + (i === turned.length - 1 ? 2 * Math.PI : 0));
      if (lack > 0) { t.a -= lack / 2; next.a += lack / 2; }
    });
  }
  const found = { [here]: { x: 0, y: 0 } };
  turned.forEach(t => { found[t.id] = { x: Math.cos(t.a), y: Math.sin(t.a) }; });
  return found;
}

function mapSpread(places, width, height) {
  const xs = places.map(p => p.x), ys = places.map(p => p.y);
  const left = Math.min(...xs), top = Math.min(...ys);
  const wide = (Math.max(...xs) - left) || 1, high = (Math.max(...ys) - top) || 1;
  const points = places.map((p, i) => ({
    x: (p.x - left) / wide * width + Math.cos(2.4 * i), y: (p.y - top) / high * height + Math.sin(2.4 * i)
  }));
  const roomX = Math.min(150, 0.95 * width / Math.sqrt(places.length)), roomY = Math.min(74, 0.8 * height / Math.sqrt(places.length));
  for (let n = 0, moved = true; n < 200 && moved; n++) {
    moved = false;
    for (let i = 0; i < points.length; i++) {
      for (let j = i + 1; j < points.length; j++) {
        const dx = (points[j].x - points[i].x) / roomX, dy = (points[j].y - points[i].y) / roomY;
        const far = Math.hypot(dx, dy);
        if (far >= 1) continue;
        const push = (1 - far) / 2 / (far || 1);
        const sx = (dx || 0.01) * push * roomX, sy = (dy || 0.01) * push * roomY;
        points[i].x -= sx; points[i].y -= sy; points[j].x += sx; points[j].y += sy;
        moved = true;
      }
    }
    points.forEach(p => { p.x = Math.min(Math.max(p.x, 0), width); p.y = Math.min(Math.max(p.y, 0), height); });
  }
  return Object.fromEntries(places.map((p, i) => [p.id, points[i]]));
}

function drawStoryMap(svg, { whole, chosen, onPick }) {
  const data = STATE.map;
  const width = svg.clientWidth || 280, height = svg.clientHeight || 160;
  const places = data.places.filter(p => whole || p.state === 'here' || p.distance_km !== null);
  const points = {};
  if (whole) {
    const many = Math.sqrt(places.length);  // a few places stay together in the middle
    const w = Math.min(width - 130, 230 * many), h = Math.min(height - 60, 130 * many);
    Object.entries(mapSpread(places, w, h)).forEach(([id, p]) => { points[id] = { x: p.x + (width - w) / 2, y: p.y + (height - h) / 2 - 6 }; });
  } else {
    Object.entries(mapAround(places, data.here)).forEach(([id, p]) => {
      points[id] = { x: width / 2 + p.x * (width - 130) / 2, y: height / 2 - 6 + p.y * (height - 60) / 2 };
    });
  }
  const make = (tag, attrs, parent = svg) => {
    const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
    return parent.appendChild(el);
  };
  svg.replaceChildren();
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  const heard = new Set(places.filter(p => p.state === 'heard').map(p => p.id));
  data.links.forEach(l => {
    const a = points[l.from], b = points[l.to];
    if (!a || !b || (!whole && l.from !== data.here && l.to !== data.here)) return;
    make('line', { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: 'map-path' + (heard.has(l.from) || heard.has(l.to) ? ' heard' : '') });
  });
  places.forEach(p => {
    const { x, y } = points[p.id];
    const here = p.state === 'here';
    const g = make('g', { class: `map-place ${p.state}${p.id === chosen ? ' chosen' : ''}` });
    make('title', {}, g).textContent = p.name;
    make('circle', { cx: x, cy: y, r: 18, class: 'map-reach' }, g);
    if (here || p.id === chosen) make('circle', { cx: x, cy: y, r: here ? 14 : 11, class: 'map-ring' }, g);
    make('circle', { cx: x, cy: y, r: here ? 9 : 6, class: 'map-dot' }, g);
    if (!here || whole) {
      const name = p.name.length > (whole ? 22 : 17) ? `${p.name.slice(0, whole ? 21 : 16)}…` : p.name;
      const half = Math.min(name.length * 3.2 + 4, width / 2);
      make('text', { x: Math.min(Math.max(x, half), width - half), y: y + (here ? 26 : 22) }, g).textContent = name;
    }
    g.addEventListener('click', () => onPick(p));
  });
}

const wayText = (p) => [
  Number(p.distance_km) > 0 ? `${fmtNum(p.distance_km)} km` : '', p.minutes ? showMinutes(p.minutes) : ''
].filter(Boolean).join(' · ');

function showWays() {
  const data = STATE.map || { here: '', places: [], links: [] };
  const known = data.places.some(p => p.state === 'here');
  const svg = document.getElementById('tabletop-map');
  svg.toggleAttribute('hidden', !known);
  document.getElementById('map-open-btn').hidden = !known;
  if (known) drawStoryMap(svg, { onPick: p => { if (p.state !== 'here') sendTravelIntent(p.id, p.name); } });
  const ways = document.getElementById('tabletop-travel-options');
  ways.innerHTML = '';
  data.places.filter(p => p.distance_km !== null).sort((a, b) => a.distance_km - b.distance_km).forEach(p => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn-secondary btn-sm w-100 way';
    btn.innerHTML = `<span>${escapeHtml(p.name)}</span><span class="save-meta">${escapeHtml(wayText(p))}</span>`;
    btn.onclick = () => sendTravelIntent(p.id, p.name);
    ways.appendChild(btn);
  });
  if (!ways.children.length) ways.innerHTML = `<span class="save-meta">${escapeHtml(tr('web_no_way'))}</span>`;
}

function openMap() {
  const list = document.getElementById('map-places');
  list.innerHTML = '';
  [...STATE.map.places].sort((a, b) => a.name.localeCompare(b.name)).forEach(p => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'map-place-btn';
    btn.dataset.place = p.id;
    btn.textContent = p.name;
    btn.onclick = () => chooseOnMap(p);
    list.appendChild(btn);
  });
  openModal('modal-map');
  chooseOnMap(STATE.map.places.find(p => p.state === 'here'));
}

function chooseOnMap(p) {
  drawStoryMap(document.getElementById('big-map'), { whole: true, chosen: p.id, onPick: chooseOnMap });
  document.getElementById('map-place-name').textContent = p.name;
  const state = tr({ here: 'map_here', visited: 'map_visited', heard: 'map_heard' }[p.state]);
  document.getElementById('map-place-about').textContent = [p.area, state, p.state === 'here' ? '' : wayText(p)].filter(Boolean).join(' · ');
  document.querySelectorAll('#map-places button').forEach(b => {
    b.classList.toggle('active', b.dataset.place === p.id);
    if (b.dataset.place === p.id) b.scrollIntoView({ block: 'nearest' });
  });
  const go = document.getElementById('map-go-btn');
  go.hidden = p.state === 'here';
  go.onclick = () => { closeAllModals(); sendTravelIntent(p.id, p.name); };
}

// ── Narrow screens: one column at a time ──
function showPane(name) {
  document.getElementById('tabletop-layout').dataset.pane = name;
  if (name === 'world' && STATE.map) showWays();  // it had no width while hidden
  document.querySelectorAll('#tabletop-pane-tabs .tab-btn').forEach(b => b.classList.toggle('active', b.dataset.pane === name));
}

function syncVerbositySlider(level) {
  const slider = document.getElementById('chat-verbosity');
  const label = document.getElementById('chat-verbosity-label');
  if (!slider) return;
  const idx = VERBOSITY_LEVELS.indexOf(level);
  slider.value = idx >= 0 ? idx : 2;
  if (label) label.textContent = tr(VERBOSITY_LEVELS[slider.value] || 'talkative');
}

// A month the author did not name is said in the player's language ("Month 3").
function monthWords(name) {
  const m = /^Month (\d+)$/.exec(name);
  return m ? tr('time_month_n', { n: m[1] }) : name;
}

// The engine writes the time in English, for the AI: "Year 1, Firstmelt 1, 08:14 (Morning)".
function showClock(text) {
  const m = /^Year (\d+), (.+) (\d+), (\d+):(\d+) \((\w+)\)$/.exec(text);
  return m ? tr('time_fmt', { year: m[1], month: monthWords(m[2]), day: m[3], hour: m[4], minute: m[5], phase: tr(m[6].toLowerCase()) }) : text;
}

async function refreshChroniclerTimeline() {
  const container = document.getElementById('tabletop-timeline-list');
  if (!container) return;
  try {
    const res = await fetch('/api/session/timeline');
    if (!res.ok) {
      container.innerHTML = `<p class="empty-state">${escapeHtml(tr('web_no_news'))}</p>`;
      return;
    }
    // A turn where only the time passed is not news.
    const events = (await res.json()).filter(ev => !/^Turn advanced by \d+ mins$/.test(ev.description));
    container.innerHTML = '';
    if (!events.length) {
      container.innerHTML = `<p class="empty-state">${escapeHtml(tr('web_no_news'))}</p>`;
      return;
    }
    events.forEach(ev => {
      const box = document.createElement('div');
      box.className = 'entity-box';
      box.innerHTML = `
        <div class="entity-box-header">
          <span>${escapeHtml(tr('turn_fmt', { count: ev.turn_id }))}</span>
        </div>
        <p>${escapeHtml(ev.description)}</p>
      `;
      container.appendChild(box);
    });
  } catch (err) {
    console.error(err);
  }
}

// ── Inventory (left sidebar tab) ──
const CLOUD_FIELDS = {
  gemini: { key: 'gemini_api_key', model: 'gemini_model' },
  claude: { key: 'anthropic_api_key', model: 'anthropic_model' },
  venice: { key: 'venice_api_key', model: 'venice_model' },
  fireworks: { key: 'fireworks_api_key', model: 'fireworks_model' },
  openai: { key: 'openai_api_key', model: 'openai_model' },
  openrouter: { key: 'openrouter_api_key', model: 'openrouter_model' },
};

const VERBOSITY_LEVELS = ['short', 'balanced', 'talkative'];

const RARITIES = ['rare', 'epic', 'legendary'];  // others are shown as common

function renderInvNodes(nodes, parent) {
  (nodes || []).forEach(n => {
    const rarity = String(n.rarity || '').toLowerCase();
    const row = document.createElement(n.instance_id ? 'button' : 'div');
    if (n.instance_id) row.type = 'button';
    row.className = 'inv-tree-item' + (RARITIES.includes(rarity) ? ` rarity-${rarity}` : '');
    row.innerHTML = `<span class="inv-name">${escapeHtml(wordOf(n.name || n.item_id))}</span>
      <span class="val">${n.quantity && n.quantity !== 1 ? `×${escapeHtml(fmtNum(n.quantity))}` : ''}</span>
      ${n.description ? `<span class="save-meta">${escapeHtml(n.description)}</span>` : ''}`;
    if (n.instance_id) {
      row.title = tr('web_move_item');
      row.onclick = () => moveItem(n);
    }
    parent.appendChild(row);
    if (n.contents && n.contents.length) {
      const nest = document.createElement('div');
      nest.className = 'inv-nested';
      parent.appendChild(nest);
      renderInvNodes(n.contents, nest);
    }
  });
}

function containersIn(nodes, skip, out) {
  (nodes || []).forEach(n => {
    if (n.instance_id === skip) return;  // an item does not go into itself
    if (n.is_container && n.instance_id) out.push([`instance:${n.instance_id}`, tr('web_in', { name: wordOf(n.name || n.item_id) })]);
    containersIn(n.contents, skip, out);
  });
  return out;
}

async function moveItem(item) {
  const s = STATE.activeSession;
  const here = s.current_location;
  const playerEid = s.player_entity_id || 'player';
  const people = sessionEntities();
  const near = people.filter(e => e.entity_id !== playerEid && here && locationOf(e) === here);
  const options = [[`entity:${playerEid}`, tr('web_on_me')]]
    .concat(here ? [[`location:${here}`, tr('web_left_here', { name: placeName(here) })]] : [])
    .concat(near.map(e => [`entity:${e.entity_id}`, tr('web_give_to', { name: e.name })]))
    .concat((STATE.inventoryTree || []).flatMap(root => containersIn(root.contents, item.instance_id, [])));
  const dest = await uiAsk(tr('web_move_q', { name: item.name || item.item_id }), { options });
  if (!dest) return;
  const cut = dest.indexOf(':');
  try {
    const res = await fetch('/api/session/inventory/move', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        instance_id: item.instance_id,
        dest_holder_kind: dest.slice(0, cut),
        dest_holder_id: dest.slice(cut + 1)
      })
    });
    if (!res.ok) await failed(await res.json().catch(() => ({})));
  } catch (err) {
    console.error(err);
  }
  refreshInventory();
}

async function refreshInventory() {
  const container = document.getElementById('tabletop-inventory-list');
  try {
    const res = await fetch('/api/session/inventory');
    if (!res.ok) return;
    const data = await res.json();
    const playerEid = STATE.activeSession.player_entity_id || 'player';
    const here = STATE.activeSession.current_location;
    const names = data.names || {};
    // The player's own things first, then what lies here, then the rest.
    const rank = r => (r.holder_id === playerEid ? 0 : (r.holder_id === here ? 1 : 2));
    const tree = (data.tree || []).filter(r => (r.contents || []).length).sort((a, b) => rank(a) - rank(b));
    STATE.inventoryTree = tree;
    container.innerHTML = '';
    if (!tree.some(r => r.holder_id === playerEid)) {
      container.innerHTML = `<p class="empty-state">${escapeHtml(tr('web_no_items'))}</p>`;
    }
    tree.forEach(root => {
      const box = document.createElement('div');
      box.className = 'entity-box';
      const title = root.holder_id === playerEid ? tr('web_on_me') : (names[root.holder_id] || root.holder_id);
      box.innerHTML = `<div class="entity-box-header"><span>${escapeHtml(title)}</span></div>`;
      renderInvNodes(root.contents, box);
      container.appendChild(box);
    });
  } catch (err) {
    console.error('Failed to load inventory:', err);
  }
}

function renderLoreHits(hits) {
  const box = document.getElementById('tabletop-lore-hits');
  if (!box) return;
  const list = hits || [];
  if (!list.length) {
    box.innerHTML = `<span class="save-meta">${escapeHtml(tr('web_nothing_this_turn'))}</span>`;
    return;
  }
  box.innerHTML = '';
  list.forEach(h => {
    const row = document.createElement('div');
    row.className = 'lore-hit';
    row.title = h.content || '';
    row.innerHTML = `<strong>${escapeHtml(h.name || '—')}</strong>
      <span class="save-meta">${escapeHtml(h.category || '')}</span>`;
    box.appendChild(row);
  });
}

function setupSidebarMiniTabs() {
  document.querySelectorAll('.sidebar-mini-tabs .tab-btn').forEach(btn => {
    btn.onclick = () => {
      document.querySelectorAll('.sidebar-mini-tabs .tab-btn').forEach(b => b.classList.toggle('active', b === btn));
      document.querySelectorAll('.sidebar-left .entities-list').forEach(p => p.classList.toggle('hidden', p.id !== btn.dataset.panel));
    };
  });
  document.querySelectorAll('#tabletop-pane-tabs .tab-btn').forEach(btn => { btn.onclick = () => showPane(btn.dataset.pane); });
}

// ── Ambiance audio (dual-<audio> crossfade, mirrors ui/ambiance_manager.py) ──
const AMBIANCE_FADE_DURATION_MS = 3000;
const AMBIANCE_FADE_STEP_MS = 50;

function getAmbiancePlayers() {
  // Created lazily so a fresh <audio> pair exists even if index.html doesn't
  // declare them; two elements alternate active/fading roles like Qt's dual QMediaPlayer.
  if (!STATE.ambiancePlayerA) {
    STATE.ambiancePlayerA = new Audio();
    STATE.ambiancePlayerA.loop = true;
    STATE.ambiancePlayerB = new Audio();
    STATE.ambiancePlayerB.loop = true;
    STATE.ambianceActive = STATE.ambiancePlayerA;
    STATE.ambianceFading = STATE.ambiancePlayerB;
  }
  return { active: STATE.ambianceActive, fading: STATE.ambianceFading };
}

function isAudioEnabled() {
  return !STATE.config || STATE.config.enable_audio !== false;
}

function setAmbianceVolume(vol) {
  STATE.ambianceVolume = Math.max(0, Math.min(1, vol));
  if (!STATE.ambianceFadeTimer) {
    const { active } = getAmbiancePlayers();
    active.volume = STATE.ambianceVolume;
  }
}

function stopAmbiance() {
  if (STATE.ambianceFadeTimer) {
    clearInterval(STATE.ambianceFadeTimer);
    STATE.ambianceFadeTimer = null;
  }
  if (STATE.ambiancePlayerA) STATE.ambiancePlayerA.pause();
  if (STATE.ambiancePlayerB) STATE.ambiancePlayerB.pause();
  STATE.ambianceTag = null;
  updateAmbianceLabel();
}

async function updateAmbiance(tag) {
  if (!isAudioEnabled() || !tag || tag === STATE.ambianceTag) return;
  STATE.ambianceTag = tag;

  let track = null;
  try {
    const res = await fetch(`/api/audio/track?tag=${encodeURIComponent(tag)}`);
    const data = await res.json();
    track = data.file;
  } catch (err) {
    console.error('Failed to fetch ambiance track:', err);
  }

  if (!track) {
    // No bundled tracks for this tag (the app ships with none by default) --
    // mirrors AmbianceManager.update_ambiance()'s stop_all() fallback.
    stopAmbiance();
    return;
  }

  const { active, fading } = getAmbiancePlayers();
  // Swap roles: the previously-active player now fades out.
  STATE.ambianceActive = fading;
  STATE.ambianceFading = active;
  const newActive = STATE.ambianceActive;
  const newFading = STATE.ambianceFading;

  newActive.src = `/audio/${encodeURIComponent(tag)}/${encodeURIComponent(track)}`;
  newActive.volume = 0;
  newActive.play().catch(() => {});

  if (STATE.ambianceFadeTimer) clearInterval(STATE.ambianceFadeTimer);
  let progress = 0;
  STATE.ambianceFadeTimer = setInterval(() => {
    progress += AMBIANCE_FADE_STEP_MS / AMBIANCE_FADE_DURATION_MS;
    if (progress >= 1) {
      progress = 1;
      clearInterval(STATE.ambianceFadeTimer);
      STATE.ambianceFadeTimer = null;
      newFading.pause();
    }
    newActive.volume = progress * STATE.ambianceVolume;
    newFading.volume = (1 - progress) * STATE.ambianceVolume;
  }, AMBIANCE_FADE_STEP_MS);

  updateAmbianceLabel(track);
}

function updateAmbianceLabel() {
  // Nothing plays (no track for this mood): no volume to set.
  document.getElementById('status-audio').hidden = !STATE.ambianceTag;
  document.getElementById('status-audio-label').textContent = STATE.ambianceTag ? `${tr('ambiance')} ${STATE.ambianceTag}` : '';
}

function sendTravelIntent(locId, locName) {
  if (STATE.isGenerating) return showToast(tr('web_writing'));
  const input = document.getElementById('chat-input');
  const said = tr('web_i_go_to', { name: locName });
  let typed = input.value.trim();  // kept: the journey comes after it
  if (STATE.travel) typed = typed.replace(STATE.travel.said, '').trim();
  input.value = typed ? `${typed} ${said}` : said;
  STATE.travel = { id: locId, said };  // the engine makes the journey while the text holds this sentence
  fitInput();
  showPane('story');
  input.focus();
}

// The writing box grows with the text.
function fitInput() {
  const input = document.getElementById('chat-input');
  input.style.height = 'auto';
  input.style.height = `${Math.min(input.scrollHeight + 2, 160)}px`;
  if (STATE.activeSession && STATE.activeSession.save_id) writeSession(`axiom_draft_${STATE.activeSession.save_id}`, input.value || null);
}

function setGenerating(on, statusMsg) {
  STATE.isGenerating = !!on;
  document.getElementById('status-cancel-btn').classList.toggle('hidden', !on);
  document.getElementById('chat-stop-btn').classList.toggle('hidden', !on);
  document.getElementById('chat-send-btn').classList.toggle('hidden', !!on);
  document.getElementById('chat-send-btn').disabled = !!on;
  document.querySelectorAll('#chat-history .bubble-action-btn, #btn-open-memory, #tabletop-travel-options button')
    .forEach(b => { b.disabled = !!on || b.dataset.off === '1'; });
  refreshUndoButton();
  if (!on) {
    STATE.streamAbort = null;
    showStatus(statusMsg || STATE.outcomeMessage || tr('ready'));
    STATE.outcomeMessage = '';
  } else if (statusMsg) {
    showStatus(statusMsg);
  }
}

function refreshUndoButton() {
  const off = STATE.isGenerating || !STATE.activeSession || !STATE.activeSession.turn_id;
  ['btn-undo-turn', 'btn-tabletop-rewind'].forEach(id => { document.getElementById(id).disabled = off; });
}

async function cancelActiveGeneration() {
  try {
    await fetch('/api/session/cancel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({})
    });
  } catch (err) {
    console.error(err);
  }
  if (STATE.streamAbort) {
    try { STATE.streamAbort.abort(); } catch (e) {}
  }
  setGenerating(false, tr('web_stopped'));
}

function parseSseChunk(buffer, onEvent) {
  const parts = buffer.split('\n\n');
  const rest = parts.pop();
  for (const block of parts) {
    let event = 'message';
    const dataLines = [];
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim();
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
    }
    if (!dataLines.length) continue;
    let payload = {};
    try { payload = JSON.parse(dataLines.join('\n')); } catch (e) { payload = { text: dataLines.join('\n') }; }
    onEvent(event, payload);
  }
  return rest;
}

// The steps of a turn, as the server names them. An unknown one (a mod's) is shown as it is.
function turnStatus(message) {
  if (/^Generating narrative/.test(message)) return tr('web_writing');
  if (/^Ready/.test(message)) return tr('web_finishing');
  return message;
}

// As low as possible, without losing what the player just said: a long answer is read
// from its first line.
function scrollToTurn() {
  const chat = document.getElementById('chat-history');
  const said = [...chat.querySelectorAll('.chat-bubble.player')].pop();
  const bottom = chat.scrollHeight - chat.clientHeight;
  chat.scrollTop = said ? Math.min(bottom, said.offsetTop - chat.offsetTop - 8) : bottom;
}

function isChatAtBottom() {
  const box = document.getElementById('chat-history');
  return box.scrollHeight - box.scrollTop - box.clientHeight < 60;
}

function showWaiting() {
  const bubble = appendBubble('narrator', '', {});
  bubble.id = 'waiting-bubble';
  bubble.classList.add('waiting');
  bubble.querySelector('.bubble-text').innerHTML = `<span class="dots" aria-hidden="true"><i></i><i></i><i></i></span> ${escapeHtml(tr('web_writing'))}`;
}

// A turn that failed: why, what to do, and the text is still in the writing box.
function showTurnError(err, retry) {
  if (STATE.linkProblem) return;  // the banner says it
  const known = explainError(err && err.message);
  const box = appendBubble('system', '', {});
  box.querySelector('.bubble-text').textContent = known.text;
  if (known.raw) {
    const details = document.createElement('details');
    details.innerHTML = `<summary>${escapeHtml(tr('web_details'))}</summary><code>${escapeHtml(known.raw)}</code>`;
    box.appendChild(details);
  }
  const row = document.createElement('div');
  row.className = 'bubble-controls';
  const add = (label, action) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'btn-secondary btn-sm';
    b.textContent = label;
    b.onclick = action;
    row.appendChild(b);
  };
  if (retry) add(tr('web_try_again'), retry);
  if (known.key.startsWith('ai_') && !/^ai_(cut|too_slow|service_down|empty)$/.test(known.key)) add(tr('web_ai_settings'), () => openSettings('settings-panel-llm'));
  box.appendChild(row);
  const chat = document.getElementById('chat-history');
  chat.scrollTop = chat.scrollHeight;
}

async function streamSessionTurn(body) {
  const controller = new AbortController();
  STATE.streamAbort = controller;
  const res = await fetch('/api/session/turn/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal: controller.signal,
  });
  if (!res.ok || !res.body) {
    let err = '';
    try { err = (await res.json()).error || err; } catch (e) {}
    throw new Error(err);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = '';
  let liveText = '';
  let liveBubble = null;
  let doneSnapshot = null;
  let streamError = null;
  let cancelled = false;

  const ensureLiveBubble = () => {
    if (liveBubble) return liveBubble;
    liveBubble = appendBubble('narrator', '', { streaming: true });
    return liveBubble;
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    buf = parseSseChunk(buf, (event, data) => {
      if (event === 'status' && data.message) showStatus(turnStatus(data.message));
      else if (event === 'token') {
        liveText += data.text || '';
        const visibleText = liveText
          .replace(/~~~json[\s\S]*?(~~~|$)/g, '')
          .replace(/```json[\s\S]*?(```|$)/g, '');
        if (!visibleText.trim()) return;
        document.getElementById('waiting-bubble')?.remove();
        const follow = isChatAtBottom();
        const bubble = ensureLiveBubble();
        const textDiv = bubble.querySelector('.bubble-text');
        if (textDiv) textDiv.textContent = visibleText;
        const chatHistory = document.getElementById('chat-history');
        if (follow) scrollToTurn();  // unless one reads higher up
      } else if (event === 'mods_stopped') {
        for (const name of data.names) showToast(tr('mod_stopped', { name }), 12000);
      } else if (event === 'done') {
        doneSnapshot = data;
      } else if (event === 'cancelled') {
        streamError = '';
        cancelled = true;
      } else if (event === 'error') {
        streamError = data.error || '?';
      }
    });
  }

  if (cancelled) {
    if (liveBubble) liveBubble.remove();
    throw new DOMException('cancelled', 'AbortError');
  }
  if (streamError) {
    if (liveBubble) liveBubble.remove();
    throw new Error(streamError);
  }
  if (!doneSnapshot) {
    if (liveBubble) liveBubble.remove();
    throw new Error('The connection was cut before the end of the turn. Reload the game to see whether it was saved.');
  }
  return doneSnapshot;
}

// Buttons that ask something else than an action (axiom/shortcuts.py), and their names.
const SHORTCUTS = { continue: 'web_continue_story', evening: 'web_to_evening', morning: 'web_to_morning', ending: 'web_end_story' };

async function runShortcut(key) {
  if (STATE.isGenerating) return;
  await submitTurn(`/${key}`, tr(SHORTCUTS[key]));
}

async function submitTurn(overrideText, displayText) {
  const inputEl = document.getElementById('chat-input');
  const text = (overrideText != null ? String(overrideText) : inputEl.value).trim();
  if (STATE.isGenerating) return;
  if (!text) return inputEl.focus();

  const isMultiplayer = STATE.activeSession && STATE.activeSession.difficulty === 'Multiplayer';

  if (isMultiplayer) {
    const selEl = document.getElementById('mp-player-select');
    const playerId = selEl.value;
    if (!playerId) return;

    if (!STATE.pendingIntents) STATE.pendingIntents = {};
    STATE.pendingIntents[playerId] = text;

    const playerName = selEl.options[selEl.selectedIndex].text;
    appendBubble('system', `${playerName}: "${text}"`, { isPrep: true });

    inputEl.value = '';
    updateMultiplayerLobby();

    const roster = (STATE.activeSession.players || []).map(p => p.entity_id);
    if (roster.length === 0) return;

    const remaining = roster.filter(pid => !STATE.pendingIntents[pid]);
    if (remaining.length > 0) {
      return;
    }

    const intentsPayload = Object.assign({}, STATE.pendingIntents);
    STATE.pendingIntents = {};
    setGenerating(true, tr('web_writing'));
    try {
      const result = await streamSessionTurn({ intents: intentsPayload });
      if (result) {
        STATE.activeSession = Object.assign({}, STATE.activeSession, result);
        rebuildChatFromHistory({ animateLastNarrative: false });
        updateAmbiance(result.game_state_tag);
        await refreshTabletopState();
        updateMultiplayerLobby();
        reportRejectedChanges(result);
        if (result.hardcore_death) await handleHardcoreDeath();
      }
    } catch (err) {
      console.error(err);
      if (err.name !== 'AbortError') showTurnError(err);
      STATE.pendingIntents = Object.assign({}, intentsPayload, STATE.pendingIntents);
      delete STATE.pendingIntents[playerId];  // the last player sends again, the others keep theirs
      if (!inputEl.value) inputEl.value = text;
      updateMultiplayerLobby();
    } finally {
      setGenerating(false);
    }
    return;
  }

  const travel = overrideText == null && STATE.travel && text.includes(STATE.travel.said.replace(/[.。]$/, '')) ? STATE.travel.id : '';
  inputEl.value = '';
  fitInput();
  document.querySelectorAll('#chat-history .chat-bubble.system').forEach(b => b.remove());
  appendBubble('player', displayText || text, {});
  showWaiting();
  const chat = document.getElementById('chat-history');
  chat.scrollTop = chat.scrollHeight;
  setGenerating(true, tr('web_writing'));
  const giveBack = () => {  // nothing to type again
    if (overrideText == null && !inputEl.value) inputEl.value = text;
    fitInput();
  };
  try {
    const result = await streamSessionTurn(travel ? { player_input: text, travel_to: travel } : { player_input: text });
    STATE.travel = null;
    const seen = isChatAtBottom() ? null : chat.scrollTop;
    STATE.activeSession = Object.assign({}, STATE.activeSession, result);
    rebuildChatFromHistory();
    updateAmbiance(result.game_state_tag);
    await refreshTabletopState();
    rememberChanges();
    if (seen === null) scrollToTurn();
    else chat.scrollTop = seen;  // the page does not jump under the reader
    reportRejectedChanges(result);
    if (result.hardcore_death) await handleHardcoreDeath();
    if (result.player_death) await uiAlert(tr('death_normal_text'));
  } catch (err) {
    rebuildChatFromHistory();
    chat.scrollTop = chat.scrollHeight;
    giveBack();
    if (/^travel_/.test(err.message)) STATE.travel = null;  // sent again, it is an ordinary action
    if (err.name !== 'AbortError') {
      console.error(err);
      showTurnError(err, () => submitTurn(overrideText == null ? undefined : overrideText, displayText));
    }
  } finally {
    const ph = document.getElementById('image-placeholder-bubble');
    if (ph) ph.remove();
    setGenerating(false);
    if (window.innerWidth > 900) inputEl.focus();
  }
}

// ── Hardcore mode: permadeath confirm + irrevocable deletion ──
function stripHtml(html) {
  const tmp = document.createElement('div');
  tmp.innerHTML = String(html || '').replace(/<br\s*\/?>/gi, '\n');
  return tmp.textContent || tmp.innerText || '';
}

async function handleHardcoreDeath() {
  setGenerating(false);
  await uiAlert(stripHtml(tr('death_text')));
  stopAmbiance();
  try {
    const res = await fetch('/api/session/hardcore-delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({})
    });
    if (res.ok) await uiAlert(stripHtml(tr('save_deleted_text')));
    else await failed(await res.json().catch(() => ({})));
  } catch (err) {
    console.error(err);
  } finally {
    STATE.activeSession = null;
    await goHome();
  }
}

// ── Chat rendering: history events -> bubbles with edit/regenerate/variant-nav ──

function rebuildChatFromHistory(opts = {}) {
  const chatHistory = document.getElementById('chat-history');
  const top = isChatAtBottom() ? null : chatHistory.scrollTop;  // one stays where one was reading
  chatHistory.innerHTML = '';
  const history = (STATE.activeSession && STATE.activeSession.history) || [];
  history.forEach((ev, idx) => {
    const isLast = idx === history.length - 1;
    const animate = !!(opts.animateLastNarrative && isLast && ev.event_type === 'narrative_text');
    renderHistoryEvent(ev, animate, isLast);
  });
  chatHistory.scrollTop = top === null ? chatHistory.scrollHeight : top;
}

function renderHistoryEvent(ev, animate, isLast) {
  const p = ev.payload;
  if (ev.event_type === 'user_input' || ev.event_type === 'hero_intent') {
    const text = (p && typeof p === 'object') ? (p.text || '') : String(p || '');
    const role = ev.event_type === 'hero_intent' ? 'hero' : 'player';
    appendBubble(role, ev.shortcut ? tr(SHORTCUTS[ev.shortcut]) : text, { turnId: ev.turn_id, eventType: ev.shortcut ? 'shortcut' : ev.event_type });
  } else if (ev.event_type === 'narrative_text') {
    let text = '', activeIdx = 0, totalVariants = 1;
    if (p && typeof p === 'object') {
      if (Array.isArray(p.variants)) {
        activeIdx = p.active || 0;
        totalVariants = p.variants.length;
        text = p.variants[activeIdx] || '';
      } else {
        text = p.text || '';
      }
    } else {
      text = String(p || '');
    }
    appendBubble('narrator', text, {
      turnId: ev.turn_id, eventType: 'narrative_text', activeIdx, totalVariants, animate,
      isLast: !!isLast,
      // Images are keyed by turn number on disk (assets/<save_id>/turn_<n>.png);
      // not every turn has one, so the <img> just hides itself on 404.
      imgCandidate: true,
    });
  }
}

function appendBubble(role, text, opts = {}) {
  const chatHistory = document.getElementById('chat-history');
  const bubble = document.createElement('div');
  bubble.className = `chat-bubble ${role}`;
  if (opts.turnId != null) bubble.dataset.turn = opts.turnId;
  chatHistory.appendChild(bubble);

  const textDiv = document.createElement('div');
  textDiv.className = 'bubble-text';
  bubble.appendChild(textDiv);

  const cleanText = (text || '').replace(/~~~json[\s\S]*?~~~/g, '').replace(/```json[\s\S]*?```/g, '').trim();

  const finishBubble = () => {
    if (opts.imgCandidate && STATE.activeSession && isModUsable('axiom.illustrations')) {
      const img = document.createElement('img');
      img.className = 'chat-illustration';
      img.alt = '';
      const customUrls = STATE.turnIllustrationUrls || {};
      const baseUrl = customUrls[opts.turnId] || `/assets/${STATE.activeSession.save_id}/turn_${opts.turnId}.png`;
      const bust = STATE.illustrationBust ? `?v=${STATE.illustrationBust}` : '';
      img.src = `${baseUrl}${bust}`;
      img.onerror = () => img.remove();
      img.onclick = () => openLightbox(img.src);
      bubble.appendChild(img);
    }
    if (opts.turnId !== undefined && opts.turnId !== null) {
      appendBubbleControls(bubble, cleanText, opts);
      if (role === 'narrator') addChanges(bubble, opts.turnId);
    }
    if (!opts.turnId) chatHistory.scrollTop = chatHistory.scrollHeight;
  };

  if (!opts.animate) {
    textDiv.innerHTML = formatMarkdown(cleanText);
    finishBubble();
  } else {
    // Fast client-side reveal over already-complete text (backend is not
    // token-streaming). Target ~0.4s total so it feels animated but finishes
    // almost immediately; background tabs snap to full text (browsers throttle
    // timers/rAF when the window is unfocused).
    startFastTypewriter(cleanText, textDiv, chatHistory, finishBubble);
  }
  return bubble;
}

/** Cancel any in-flight typewriter (interval or rAF). */
function stopTypewriter() {
  if (STATE.typewriterTimer) {
    clearInterval(STATE.typewriterTimer);
    STATE.typewriterTimer = null;
  }
  if (STATE.typewriterRaf) {
    cancelAnimationFrame(STATE.typewriterRaf);
    STATE.typewriterRaf = null;
  }
}

/**
 * Reveal `fullText` into `textDiv` in a short animated burst.
 * Completes in roughly TYPEWRITER_TARGET_MS regardless of length (chunked).
 */
function startFastTypewriter(fullText, textDiv, chatHistory, onDone) {
  stopTypewriter();
  const len = fullText.length;
  if (len === 0) {
    textDiv.innerHTML = '';
    onDone();
    return;
  }

  // ~400ms full reveal; clamp so tiny messages still animate a beat and
  // huge ones don't crawl. ~10×+ faster than the old 1 char / 15ms path.
  const TYPEWRITER_TARGET_MS = 400;
  const MIN_CHUNK = 24;
  const start = performance.now();
  let index = 0;
  let lastFormatAt = 0;

  const isAtBottom = () => (chatHistory.scrollHeight - chatHistory.scrollTop - chatHistory.clientHeight) <= 35;
  let autoScroll = isAtBottom();
  const onScroll = () => {
    autoScroll = isAtBottom();
  };
  chatHistory.addEventListener('scroll', onScroll, { passive: true });

  const finish = () => {
    chatHistory.removeEventListener('scroll', onScroll);
    document.removeEventListener('visibilitychange', onVis);
    stopTypewriter();
    textDiv.innerHTML = formatMarkdown(fullText);
    if (autoScroll) {
      chatHistory.scrollTop = chatHistory.scrollHeight;
    }
    onDone();
  };

  // If the user tabs away mid-reveal, browsers freeze rAF/timers — snap done.
  const onVis = () => {
    if (document.hidden && STATE.typewriterRaf) finish();
  };
  document.addEventListener('visibilitychange', onVis);

  const tick = (now) => {
    if (document.hidden) {
      finish();
      return;
    }
    const elapsed = now - start;
    const progress = Math.min(1, elapsed / TYPEWRITER_TARGET_MS);
    // Time-based target index, but always advance by at least MIN_CHUNK.
    const timeTarget = Math.ceil(progress * len);
    index = Math.min(len, Math.max(timeTarget, index + MIN_CHUNK));

    // Avoid formatMarkdown every frame (expensive). Plain text mid-reveal;
    // reformat every ~80 chars and once at the end for *bold*/italics.
    if (index >= len || index - lastFormatAt >= 80) {
      textDiv.innerHTML = formatMarkdown(fullText.slice(0, index));
      lastFormatAt = index;
    } else {
      textDiv.textContent = fullText.slice(0, index);
    }
    if (autoScroll) {
      chatHistory.scrollTop = chatHistory.scrollHeight;
    }

    if (index < len) {
      STATE.typewriterRaf = requestAnimationFrame(tick);
    } else {
      finish();
    }
  };

  STATE.typewriterRaf = requestAnimationFrame(tick);
}

function appendBubbleControls(bubble, currentText, opts) {
  const controls = document.createElement('div');
  controls.className = 'bubble-controls';
  const action = (label, tip, run) => {
    const btn = document.createElement('button');
    btn.className = 'bubble-action-btn';
    btn.type = 'button';
    btn.textContent = label;
    btn.title = tip || '';
    btn.disabled = STATE.isGenerating;
    btn.onclick = run;
    controls.appendChild(btn);
  };

  if (opts.eventType === 'narrative_text') {
    if (opts.isLast) {
      const jumps = isModUsable('axiom.time') ? ['evening', 'morning'] : [];
      ['continue', ...jumps, 'ending'].forEach(key => action(tr(SHORTCUTS[key]), tr(`${SHORTCUTS[key]}_tip`), () => runShortcut(key)));
    }
    if (opts.turnId > 0) action(tr('web_rewrite'), tr('web_rewrite_tip'), () => regenerateMessage(opts.turnId));  // the opening is written by the universe
    if (opts.totalVariants > 1) {
      const nav = document.createElement('span');
      nav.className = 'variant-nav';

      const prevBtn = document.createElement('button');
      prevBtn.className = 'bubble-action-btn';
      prevBtn.textContent = '<';
      prevBtn.disabled = opts.activeIdx <= 0;
      prevBtn.dataset.off = prevBtn.disabled ? '1' : '';
      prevBtn.setAttribute('aria-label', tr('web_other_version'));
      prevBtn.onclick = () => switchVariant(opts.turnId, opts.activeIdx - 1);

      const label = document.createElement('span');
      label.className = 'variant-label';
      label.textContent = `${opts.activeIdx + 1}/${opts.totalVariants}`;

      const nextBtn = document.createElement('button');
      nextBtn.className = 'bubble-action-btn';
      nextBtn.textContent = '>';
      nextBtn.disabled = opts.activeIdx >= opts.totalVariants - 1;
      nextBtn.dataset.off = nextBtn.disabled ? '1' : '';
      nextBtn.setAttribute('aria-label', tr('web_other_version'));
      nextBtn.onclick = () => switchVariant(opts.turnId, opts.activeIdx + 1);

      nav.appendChild(prevBtn);
      nav.appendChild(label);
      nav.appendChild(nextBtn);
      controls.appendChild(nav);
    }
  }

  action(tr('edit'), '', () => startEditMessage(opts.turnId, opts.eventType, currentText));
  bubble.appendChild(controls);
}

function reportRejectedChanges(result) {
  const names = ((result && result.rejected_changes) || []).slice(0, 3).map(r => r.stat_key || r.stat || wordOf(r.item_name || String(r.item_id || '').replace(/_/g, ' '))).filter(Boolean);
  if (names.length) showOutcome(tr('web_refused', { names: names.join(', ') }));
}

function renderColoredDiff(el, text) {
  if (!el) return;
  const src = text || '';
  if (!src.trim()) {
    el.textContent = tr('preview_no_changes');
    return;
  }
  el.innerHTML = '';
  src.split('\n').forEach(line => {
    const span = document.createElement('div');
    if (line.startsWith('+') && !line.startsWith('+++')) span.className = 'diff-added';
    else if (line.startsWith('-') && !line.startsWith('---')) span.className = 'diff-removed';
    else span.className = 'diff-meta';
    span.textContent = line || ' ';
    el.appendChild(span);
  });
}

function applySessionUpdate(data) {
  STATE.activeSession = Object.assign({}, STATE.activeSession, data);
  rebuildChatFromHistory();
}

function startEditMessage(turnId, eventType, currentText) {
  STATE.editingMessageTurnId = turnId;
  STATE.editingMessageEventType = eventType;
  document.getElementById('edit-message-title').textContent =
    tr(eventType === 'user_input' ? 'web_edit_action' : 'web_edit_text');
  document.getElementById('edit-message-hint').textContent =
    tr(eventType === 'user_input' ? 'web_edit_action_d' : 'web_edit_text_d');
  document.getElementById('edit-message-textarea').value = currentText;
  openModal('modal-edit-message');
}

async function submitMessageEdit() {
  const newText = document.getElementById('edit-message-textarea').value.trim();
  if (!newText || STATE.isGenerating) return;
  closeAllModals();
  setGenerating(true, eventEditStatusLabel());
  let kept = false;
  try {
    const res = await fetch('/api/session/edit-message', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        event_type: STATE.editingMessageEventType,
        turn_id: STATE.editingMessageTurnId,
        new_text: newText,
      })
    });
    if (res.ok) {
      const updated = await res.json();
      forgetChanges(STATE.editingMessageTurnId);
      applySessionUpdate(updated);
      if (updated.game_state_tag) updateAmbiance(updated.game_state_tag);
      await refreshTabletopState();
      if (updated.hardcore_death) await handleHardcoreDeath();
      kept = true;
      showToast(tr('web_saved'));
    } else {
      await failed(await res.json().catch(() => ({})));
    }
  } catch (err) {
    console.error(err);
    showStatus(tr('ready'));
  } finally {
    setGenerating(false);
    if (!kept) openModal('modal-edit-message');  // the text typed is still in it
  }
}

function eventEditStatusLabel() {
  return tr(STATE.editingMessageEventType === 'user_input' ? 'web_writing' : 'web_saving');
}

// The turns written again: what they changed is not known any more.
function forgetChanges(fromTurn) {
  Object.keys(STATE.turnChanges || {}).forEach(t => { if (Number(t) >= Number(fromTurn)) delete STATE.turnChanges[t]; });
}

async function regenerateMessage(turnId) {
  if (STATE.isGenerating) return;
  setGenerating(true, tr('web_writing'));
  try {
    const res = await fetch('/api/session/regenerate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ turn_id: turnId })
    });
    if (res.ok) {
      applySessionUpdate(await res.json());
      await refreshTabletopState();
    } else {
      await failed(await res.json().catch(() => ({})));
    }
  } catch (err) {
    console.error(err);
    showStatus(tr('ready'));
  } finally {
    setGenerating(false);
  }
}

async function switchVariant(turnId, variantIndex) {
  try {
    const res = await fetch('/api/session/variant', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ turn_id: turnId, variant_index: variantIndex })
    });
    if (res.ok) {
      applySessionUpdate(await res.json());
    } else {
      await failed(await res.json().catch(() => ({})));
    }
  } catch (err) {
    console.error(err);
  }
}

// Only http(s), same-origin paths and inline images are allowed as markdown
// targets; anything else (javascript:, vbscript:, data:text/html...) becomes '#'.
// `url` is already HTML-escaped by formatMarkdown, so it is attribute-safe.
function safeUrl(url) {
  const u = String(url || '').trim();
  const decoded = u.replace(/&amp;/g, '&').replace(/&#39;/g, "'").replace(/&quot;/g, '"');
  if (/^(https?:\/\/|\/(?!\/)|data:image\/(png|jpe?g|gif|webp);)/i.test(decoded)) return u;
  return '#';
}

function formatMarkdown(text) {
  // Escape raw HTML first -- text comes from the LLM/DB and must not be able
  // to inject markup; the markdown-ish substitutions below then reintroduce
  // only the specific tags we intend (img/a/b/i/br).
  // Each generated tag is put aside at once: a later substitution must never run inside
  // an attribute already written (that is how a crafted text could add a script).
  const tags = [];
  const keep = tag => `\u0000${tags.push(tag) - 1}\u0000`;
  let html = escapeHtml(text == null ? '' : String(text).replace(/\u0000/g, ''));
  // Images: ![alt](url)
  // One kept on another site would tell that site who reads: a link, opened only by the player.
  html = html.replace(/!\[([^\]\u0000]*)\]\((https?:[^)\u0000]*)\)/gi, (_m, alt, url) =>
    keep(`<a href="${safeUrl(url)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(tr('web_remote_image_tip'))}">🖼 ${alt || escapeHtml(tr('web_remote_image'))}</a>`));
  html = html.replace(/!\[([^\]\u0000]*)\]\(([^)\u0000]*)\)/g, (_m, alt, url) => keep(`<img src="${safeUrl(url)}" alt="${alt}" style="max-width: 100%; max-height: 400px; border-radius: var(--border-radius); margin: 8px 0; display: block;">`));
  // Links: [text](url)
  html = html.replace(/\[([^\]]*)\]\(([^)\u0000]*)\)/g, (_m, label, url) => keep(`<a href="${safeUrl(url)}" target="_blank" rel="noopener noreferrer" style="color: var(--blue); text-decoration: underline;">`) + label + keep('</a>'));
  // Titles
  html = html.replace(/^#{1,4} +(.+)$/gm, '<b>$1</b>');
  // Bold
  html = html.replace(/\*\*(.*?)\*\*/g, '<b>$1</b>');
  // Italics
  html = html.replace(/\*(.*?)\*/g, '<i>$1</i>');
  html = html.replace(/(\S)\*|\*(?=\S)/g, '$1');  // one left alone: a slip of the narrator
  // Newlines
  html = html.replace(/\n/g, '<br>');
  return html.replace(/\u0000(\d+)\u0000/g, (_m, i) => tags[Number(i)]);
}

// ── Mini-Dico & RAG Lore Search ──
async function runLoreSearch(query) {
  if (!STATE.activeSession) return;
  const container = document.getElementById('minidico-results');
  container.innerHTML = `<p class="empty-state">${escapeHtml(tr('web_thinking'))}</p>`;
  try {
    const res = await fetch(`/api/session/lore?query=${encodeURIComponent(query)}`);
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      container.innerHTML = `<p class="card-error">${escapeHtml(explainError(err.error).text)}</p>`;
      return;
    }
    const data = await res.json();
    container.innerHTML = '';
    if (data.answer) {
      const card = document.createElement('div');
      card.className = 'lore-hit-card';
      card.innerHTML = `
        <div class="title">${escapeHtml(query)}</div>
        <div class="content" style="line-height: 1.5; color: var(--text);">${formatMarkdown(data.answer)}</div>
      `;
      container.appendChild(card);
    } else {
      container.innerHTML = `<p class="empty-state">${escapeHtml(tr('web_no_answer'))}</p>`;
    }
  } catch (err) {
    console.error(err);
    container.innerHTML = `<p class="card-error">${escapeHtml(tr('web_offline'))}</p>`;
  }
}

// ── Creator Studio ──
function creatorPicture() {
  return JSON.stringify(collectCreator());
}

const inCreator = () => document.getElementById('view-creator').classList.contains('active');
const formUnsaved = () => inCreator() && !!STATE.creatorData && creatorPicture() !== STATE.creatorSaved;

function creatorHasUnsavedWork() {
  return formUnsaved() || (inCreator() && fileUnsaved());
}

// False: the player stays in the creator.
async function leaveCreator() {
  if (inCreator() && !(await leaveOpenFile())) return false;
  if (!creatorHasUnsavedWork()) return true;
  const what = await uiAsk(tr('web_unsaved_q'), { options: [['save', tr('web_unsaved_save')], ['drop', tr('web_unsaved_drop')]] });
  if (what === null) return false;
  return what === 'drop' || saveCreatorChanges();
}

// ── A new world, one question at a time. Only the name is needed ──
const newWorldPages = () => [...document.querySelectorAll('.new-world-page')];
const newWorldStep = () => newWorldPages().findIndex(p => !p.hidden);

function showNewWorldStep(step) {
  const pages = newWorldPages();
  pages.forEach((page, i) => { page.hidden = i !== step; });
  document.getElementById('new-world-step').textContent = tr('new_world_step', { step: step + 1, count: pages.length });
  document.getElementById('new-world-back').hidden = step === 0;
  document.getElementById('new-world-next').textContent = tr(step === pages.length - 1 ? 'web_create_world' : 'new_world_next');
  pages[step].querySelector('input, textarea').focus({ preventScroll: true });
}

async function createWorld() {
  const field = (id) => document.getElementById(`new-world-${id}`);
  const name = field('name').value.trim();
  const answers = { health: field('health').checked, money: field('money').checked };
  ['description', 'world', 'place', 'opening', 'person', 'who'].forEach(id => { answers[id] = field(id).value.trim(); });
  const button = document.getElementById('new-world-next');
  button.disabled = true;
  try {
    const res = await fetch('/api/universes/create', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, answers })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      await failed(res.status === 409 ? tr('web_world_exists', { name }) : data);
      if (res.status === 409) showNewWorldStep(0);
      return;
    }
    closeAllModals();
    await refreshHub();
    await openCreatorStudio(data.path);
    if (!answers.opening) {  // still empty: the AI can write the rest
      document.querySelector('#view-creator [data-target="studio-tab-populate"]').click();
      const prompt = document.getElementById('pop-prompt');
      if (!prompt.value) prompt.value = [answers.description, answers.world].filter(Boolean).join('\n');
      prompt.focus();
    }
  } catch (err) {
    console.error(err);
    await failed(err);
  } finally {
    button.disabled = false;
  }
}

// The id of a new thing, made from its name when none is typed ("La Taverne" -> "la_taverne").
function newId(typed, name, taken, prefix) {
  if (typed) return typed;
  const base = String(name || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, '_').replace(/^_+|_+$/g, '') || prefix;
  let id = base;
  for (let n = 2; taken.includes(id); n++) id = `${base}_${n}`;
  return id;
}

// What an "Add" button needs: the name, and an id nobody has yet.
function idForNew(idField, name, list, key, prefix) {
  const taken = (list || []).map(x => x[key]);
  const id = newId(document.getElementById(idField).value.trim(), name, taken, prefix);
  if (!taken.includes(id)) return id;
  uiAlert(tr('web_id_taken', { id }));
  return '';
}

async function openCreatorStudio(universePath) {
  if (STATE.selectedUniversePath !== universePath) STATE.openFile = null;
  STATE.selectedUniversePath = universePath;
  STATE.selectedMapNodeId = STATE.selectedMapEdge = null;
  showStatus(tr('web_loading'));
  try {
    const res = await fetch(`/api/creator/data?universe=${encodeURIComponent(universePath)}`);
    const data = await res.json();
    if (!res.ok) {
      // fetch() only rejects on network failure, not on 4xx/5xx -- without this
      // check a backend error silently became an "empty Creator Studio" (every
      // tab renders blank from undefined fields, with nothing telling the user why).
      throw new Error(data.error || `Server returned ${res.status}`);
    }
    STATE.creatorData = data;

    // Fill tabs UI
    fillCreatorMeta();
    fillCreatorStats();
    fillCreatorEntities();
    fillCreatorMap();
    fillCreatorRules();
    fillCreatorEvents();
    fillCreatorSetup();
    fillCreatorLore();
    fillCreatorFiles();

    const world = document.getElementById('meta-name').value || tr('creator_studio');
    document.getElementById('creator-title').textContent = world;
    STATE.creatorSaved = creatorPicture();
    // A world still empty: everything is proposed to the AI. Otherwise, one chooses.
    const empty = !(data.entities || []).length && !(data.lore || []).length;
    document.querySelectorAll('.populate-targets-grid input').forEach(box => { box.checked = empty; });
    showScreen('view-creator');
    showStatus(tr('ready'));
  } catch (err) {
    console.error(err);
    await failed(err);
  }
}

function fillCreatorMeta() {
  const meta = STATE.creatorData.metadata || {};
  document.getElementById('meta-name').value = meta.universe_name || meta.name || '';
  document.getElementById('meta-description').value = meta.universe_description || meta.description || '';
  document.getElementById('meta-system-prompt').value = meta.system_prompt || '';
  document.getElementById('meta-global-lore').value = meta.global_lore || '';
  document.getElementById('meta-first-message').value = meta.first_message || '';
  document.getElementById('meta-tension').value = meta.world_tension_level ?? 0.3;
  const rawComp = meta.companion_mode_enabled !== undefined ? meta.companion_mode_enabled : meta.companion_enabled;
  document.getElementById('meta-companion-enabled').checked = (rawComp === true || rawComp === 1 || rawComp === '1' || rawComp === 'true');
  document.getElementById('meta-companion-hero-id').value = meta.companion_hero_id || 'hero';
}

const trStat = (type) => tr(type === 'categorical' ? 'web_cr_word' : 'web_cr_number');

function emptyRow(tbody, columns, key) {
  tbody.innerHTML = `<tr><td colspan="${columns}" class="empty-state">${escapeHtml(tr(key))}</td></tr>`;
}

function fillCreatorStats() {
  const table = document.getElementById('table-stats').querySelector('tbody');
  table.innerHTML = '';
  
  // Fill Presets Combo
  const presets = STATE.creatorData.stat_presets || {};
  const combo = document.getElementById('stats-preset-combo');
  combo.innerHTML = '';
  for (const key of Object.keys(presets)) {
    const opt = document.createElement('option');
    opt.value = key;
    const genre = 'genre_' + key.toLowerCase().replace(/[^a-z0-9]/g, '_');
    opt.textContent = tr(genre) === genre ? key : tr(genre);
    combo.appendChild(opt);
  }

  const defs = STATE.creatorData.stats || [];
  if (!defs.length) emptyRow(table, 6, 'web_cr_none');
  defs.forEach((stat, rIdx) => {
    const row = document.createElement('tr');
    if (stat.stat_id === STATE.creatorEditingStatId) row.className = 'selected';
    const desc = stat.description || '';
    row.innerHTML = `
      <td class="stat-id-cell">${escapeHtml(stat.stat_id)}</td>
      <td>${escapeHtml(stat.name || '')}</td>
      <td><span class="save-meta">${escapeHtml(trStat(stat.value_type || 'numeric'))}</span></td>
      <td class="stat-desc-cell" title="${escapeHtml(desc)}">${escapeHtml(desc)}</td>
      <td>${creatorStatSummaryBadge(stat)}</td>
      <td class="col-actions">
        <button type="button" class="btn-secondary btn-sm" data-edit="1">${escapeHtml(tr('edit'))}</button>
        <button type="button" class="btn-table-del">&times;</button>
      </td>
    `;
    row.querySelector('[data-edit]').onclick = (e) => {
      e.stopPropagation();
      openCreatorStatEditor(stat.stat_id);
    };
    row.querySelector('.btn-table-del').onclick = (e) => {
      e.stopPropagation();
      if (STATE.creatorEditingStatId === stat.stat_id) {
        STATE.creatorEditingStatId = null;
        closeAllModals();
      }
      STATE.creatorData.stats.splice(rIdx, 1);
      fillCreatorStats();
    };
    row.onclick = () => openCreatorStatEditor(stat.stat_id);
    table.appendChild(row);
  });
}

// ── Mod extensions (axiom.ui.web slots: side panels, action buttons, settings tabs) ──
async function refreshModExtensions() {
  const section = document.getElementById('mod-extensions-section');
  if (!section) return;
  try {
    const res = await fetch('/api/mods/web-extensions');
    if (!res.ok) return;
    const data = await res.json();
    const panelsBox = document.getElementById('mod-side-panels');
    const buttonsBox = document.getElementById('mod-action-buttons');
    panelsBox.innerHTML = '';
    buttonsBox.innerHTML = '';
    (data.side_panels || []).forEach(p => {
      const box = document.createElement('div');
      box.className = 'entity-box mod-side-panel';
      box.innerHTML = `<div class="entity-box-header"><span>${escapeHtml(p.title)}</span></div>`;
      const body = document.createElement('div');
      body.className = 'mod-side-panel-text';
      body.textContent = p.text || '';
      box.appendChild(body);
      panelsBox.appendChild(box);
    });
    (data.action_buttons || []).forEach(b => {
      const btn = document.createElement('button');
      btn.className = 'btn-secondary w-100';
      btn.textContent = b.label;
      btn.onclick = () => runModAction(b.id);
      buttonsBox.appendChild(btn);
    });
    section.hidden = !((data.side_panels || []).length || (data.action_buttons || []).length);
  } catch (err) {
    console.error(err);
  }
}

async function runModAction(actionId) {
  try {
    const res = await fetch('/api/mods/action', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: actionId })
    });
    const data = await res.json();
    if (res.ok) { if (data.message) showToast(data.message); } else await failed(data);
  } catch (err) {
    console.error(err);
  }
  await refreshTabletopState();
}

async function loadModSettingsTabs() {
  const nav = document.querySelector('#modal-settings .settings-tabs');
  const content = document.querySelector('#modal-settings .settings-content');
  if (!nav || !content) return;
  nav.querySelectorAll('.mod-settings-tab-btn').forEach(el => el.remove());
  content.querySelectorAll('.mod-settings-panel').forEach(el => el.remove());
  STATE.modSettingsTabs = [];
  try {
    const res = await fetch('/api/mods/web-extensions');
    if (!res.ok) return;
    const data = await res.json();
    STATE.modSettingsTabs = data.settings_tabs || [];
  } catch (err) {
    console.error(err);
    return;
  }
  STATE.modSettingsTabs.forEach(tab => {
    const panelId = `mod-settings-panel-${tab.id}`;
    const btn = document.createElement('button');
    btn.className = 'settings-tab-btn mod-settings-tab-btn';
    btn.textContent = tab.title;
    btn.onclick = () => {
      nav.querySelectorAll('.settings-tab-btn').forEach(b => b.classList.remove('active'));
      content.querySelectorAll('.settings-panel').forEach(p => p.classList.remove('active'));
      btn.classList.add('active');
      document.getElementById(panelId).classList.add('active');
    };
    nav.appendChild(btn);
    const panel = document.createElement('div');
    panel.id = panelId;
    panel.className = 'settings-panel mod-settings-panel';
    tab.fields.forEach(f => {
      const group = document.createElement('div');
      group.className = 'form-group';
      const label = document.createElement('label');
      label.textContent = f.label;
      const input = document.createElement('input');
      input.dataset.key = f.key;
      input.dataset.type = f.type;
      if (f.type === 'bool') {
        input.type = 'checkbox';
        input.checked = !!f.value;
      } else {
        input.type = f.type === 'number' ? 'number' : 'text';
        input.value = (f.value === null || f.value === undefined) ? '' : f.value;
      }
      group.appendChild(label);
      group.appendChild(input);
      panel.appendChild(group);
    });
    content.appendChild(panel);
  });
}

// ── Options of the mods: profiles, and what each option costs ──
async function loadOptions() {
  STATE.options = null;
  try {
    const res = await fetch('/api/options');
    if (res.ok) STATE.options = await res.json();
  } catch (err) {
    console.error(err);
  }
  document.getElementById('options-tab-btn').hidden = !STATE.options;
  if (STATE.options) renderOptions();
}

// Nothing is saved before "Save": the page keeps what is chosen.
async function doOptions(action, ...args) {
  const res = await fetch('/api/options', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, args, chosen: STATE.options.chosen })
  });
  const data = await res.json();
  if (!res.ok) return failed(data);
  STATE.options = data;
  renderOptions();
}

function renderOptions() {
  const table = STATE.options;
  const panel = document.getElementById('settings-panel-options');
  const focused = document.activeElement && panel.contains(document.activeElement) ? document.activeElement.dataset.id : '';
  const word = (key, other) => (tr(key) === key ? other : tr(key));
  const names = { auto: 'options_profile_auto', light: 'options_profile_light', balanced: 'options_profile_balanced', full: 'options_profile_full' };
  const card = (name, title, about) => `<button type="button" class="choice-card" data-profile="${escapeHtml(name)}" data-id="p:${escapeHtml(name)}"
    aria-pressed="${name === table.profile}"><strong>${escapeHtml(title)}</strong><span class="save-meta">${escapeHtml(about)}</span></button>`;
  panel.innerHTML = `<p class="hint">${escapeHtml(tr('options_intro'))}</p>
    <div class="choice-cards">${table.profiles.map(n => card(n, word(names[n], n), word(`${names[n]}_d`, ''))).join('')}
      ${table.own_profiles.map(n => card(n, n, '')).join('')}</div>
    <div class="options-actions">
      ${table.changed ? `<span class="save-meta">${escapeHtml(tr('options_changed'))}</span>` : ''}
      <button type="button" class="btn-link" data-act="save">${escapeHtml(tr('options_save_as'))}</button>
      ${table.own_profiles.includes(table.profile) ? `<button type="button" class="btn-link" data-act="delete">${escapeHtml(tr('options_delete'))}</button>` : ''}
    </div>`;
  table.options.forEach(o => {
    const title = word(o.title_key, o.title);
    const loses = o.loses ? word(o.loses_key, o.loses) : '';
    const about = loses ? tr(o.type === 'bool' ? 'options_without' : 'options_reduced', { loses }) : '';
    const saves = o.saves.map(s => word(`options_saves_${s}`, s)).join(', ');
    const row = document.createElement('label');
    row.className = 'option-row';
    row.title = o.mod_name;
    const field = o.type === 'bool'
      ? `<input type="checkbox" class="switch" data-id="${escapeHtml(o.id)}" ${o.value ? 'checked' : ''}>`
      : o.type === 'choice'
        ? `<select data-id="${escapeHtml(o.id)}">${o.choices.map((c, i) => `<option value="${i}" ${c === o.value ? 'selected' : ''}>${escapeHtml(word(`options_choice_${c}`, c))}</option>`).join('')}</select>`
        : `<input type="number" data-id="${escapeHtml(o.id)}" min="${escapeHtml(o.min)}" max="${escapeHtml(o.max)}" value="${escapeHtml(o.value)}">`;
    row.innerHTML = `${field}<span class="option-words"><span>${escapeHtml(title)}</span><span class="save-meta">${escapeHtml(about)}</span></span>
      <span class="save-meta option-gain">${escapeHtml(saves)}</span>`;
    const input = row.querySelector('input, select');
    input.onchange = () => {
      if (o.type === 'bool') return doOptions('set_value', o.id, input.checked);
      if (o.type === 'choice') return doOptions('set_value', o.id, o.choices[input.value]);
      const n = Math.min(Math.max(parseInt(input.value, 10) || 0, o.min), o.max);
      return doOptions('set_value', o.id, n);
    };
    panel.appendChild(row);
  });
  panel.querySelectorAll('[data-profile]').forEach(b => { b.onclick = () => doOptions('set_profile', b.dataset.profile); });
  panel.querySelector('[data-act=save]').onclick = async () => {
    const name = await uiPrompt(tr('options_name'));
    if (name) await doOptions('save_profile', name);
  };
  const del = panel.querySelector('[data-act=delete]');
  if (del) del.onclick = () => doOptions('delete_profile', table.profile);
  if (focused) [...panel.querySelectorAll('[data-id]')].find(el => el.dataset.id === focused)?.focus();
}

async function saveModSettingsTabs() {
  if (STATE.options) await doOptions('save');
  for (const tab of (STATE.modSettingsTabs || [])) {
    const panel = document.getElementById(`mod-settings-panel-${tab.id}`);
    if (!panel) continue;
    const values = {};
    panel.querySelectorAll('input[data-key]').forEach(input => {
      values[input.dataset.key] = input.dataset.type === 'bool' ? input.checked : input.value;
    });
    try {
      const res = await fetch('/api/mods/web-settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: tab.id, values })
      });
      if (!res.ok) {
        const data = await res.json();
        await failed(`${tab.title} : ${data.error || ''}`);
      }
    } catch (err) {
      console.error(err);
    }
  }
}

function escapeHtml(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function creatorStatSummaryBadge(stat) {
  const p = creatorStatParams(stat);
  if (!p.temporary) return `<span class="stat-badge lasting">${escapeHtml(tr('web_cr_lasting'))}</span>`;
  const dyn = (p.dynamics && typeof p.dynamics === 'object') ? p.dynamics : {};
  const kind = dyn.kind || 'heal';
  const pace = dyn.pace || 'medium';
  return `<span class="stat-badge temp">${escapeHtml([tr(`dyn_kind_${kind}`), tr(`dyn_pace_${pace}`)].map(t => t.split(' — ')[0]).join(' · '))}</span>`;
}

function creatorStatParams(stat) {
  if (!stat.parameters || typeof stat.parameters !== 'object' || Array.isArray(stat.parameters)) {
    stat.parameters = {};
  }
  return stat.parameters;
}

function creatorStatOptionsText(params) {
  if (params.options && Array.isArray(params.options)) return params.options.join(', ');
  const min = params.min;
  const max = params.max;
  if (min != null || max != null) return `min:${min != null ? min : 0}, max:${max != null ? max : 100}`;
  return '';
}

function minutesToScale(minutes) {
  const m = Number(minutes) || 0;
  if (m >= 1440 && m % 1440 === 0) return { n: m / 1440, unit: 'days' };
  if (m >= 60 && m % 60 === 0) return { n: m / 60, unit: 'hours' };
  return { n: m || 1, unit: 'minutes' };
}

function creatorPaceMinutes(kind, pace) {
  const table = {
    heal: { fast: 240, medium: 1440, slow: 20160 },
    buildup: { fast: 8, medium: 30, slow: 240 },
    duration: { fast: 90, medium: 480, slow: 1440 }
  };
  const row = table[kind] || table.heal;
  return row[pace] || row.medium;
}

function scaleToMinutes(n, unit) {
  const v = Math.max(1, Number(n) || 1);
  if (unit === 'days') return v * 1440;
  if (unit === 'hours') return v * 60;
  return v;
}

function creatorEditingStat() {
  if (!STATE.creatorData || !STATE.creatorEditingStatId) return null;
  return (STATE.creatorData.stats || []).find(s => s.stat_id === STATE.creatorEditingStatId) || null;
}

function openCreatorStatEditor(statId) {
  STATE.creatorEditingStatId = statId;
  fillCreatorStatEditor();
  openModal('modal-edit-stat');
  fillCreatorStats();
}

function fillCreatorStatEditor() {
  const stat = creatorEditingStat();
  const title = document.getElementById('edit-stat-title');
  if (!stat || !title) return;
  const p = creatorStatParams(stat);
  const dyn = (p.dynamics && typeof p.dynamics === 'object') ? p.dynamics : {};
  const kind = dyn.kind || 'heal';
  const minutes = Number(kind === 'buildup' ? (dyn.peak_hold_minutes || 8) : (dyn.heal_minutes || 10080));
  const scale = minutesToScale(minutes);
  title.textContent = stat.name || stat.stat_id;
  document.getElementById('edit-stat-name').value = stat.name || '';
  document.getElementById('edit-stat-type').value = stat.value_type || 'numeric';
  document.getElementById('edit-stat-desc').value = stat.description || '';
  document.getElementById('edit-stat-min').value = p.min != null ? p.min : '';
  document.getElementById('edit-stat-max').value = p.max != null ? p.max : '';
  document.getElementById('edit-stat-temporary').checked = !!p.temporary;
  document.getElementById('edit-stat-kind').value = kind;
  document.getElementById('edit-stat-pace').value = dyn.pace || 'medium';
  document.getElementById('edit-stat-resting').value = dyn.resting != null ? dyn.resting : '';
  document.getElementById('edit-stat-scale-n').value = scale.n;
  document.getElementById('edit-stat-scale-unit').value = scale.unit;
  document.getElementById('edit-stat-crash').value = [].concat(dyn.crash_on || []).join(', ');
  document.getElementById('edit-stat-extend').value = [].concat(dyn.extend_on || []).join(', ');
  const applies = document.getElementById('edit-stat-applies');
  const selected = new Set(stat.applies_to || []);
  applies.innerHTML = '';
  creatorTypeCatalog().forEach(t => {
    const opt = document.createElement('option');
    opt.value = t.type_id;
    opt.textContent = typeName(t);
    opt.selected = selected.has(t.type_id);
    applies.appendChild(opt);
  });
  syncCreatorStatEditorChrome();
}

function syncCreatorStatEditorChrome() {
  const temp = document.getElementById('edit-stat-temporary').checked;
  const kind = document.getElementById('edit-stat-kind').value;
  document.getElementById('edit-stat-temp-fields').classList.toggle('hidden', !temp);
  document.getElementById('edit-stat-lasting-hint').classList.toggle('hidden', temp);
  document.getElementById('edit-stat-events-wrap').classList.toggle('hidden', !temp || kind !== 'buildup');
  const hints = {
    heal: tr('dyn_hint_heal') || 'Time pulls this toward resting (a wound closing, vitality returning). No crash tags — healing is not an orgasm switch.',
    buildup: tr('dyn_hint_buildup') || 'The scene raises it. Pace is how long it can sit at max. Crash tags snap it to resting; extend tags hold the peak.',
    duration: tr('dyn_hint_duration') || 'A short overlay that wears off on its own (a dose, a rush).'
  };
  document.getElementById('edit-stat-kind-hint').textContent = hints[kind] || '';
}

function applyCreatorStatEditor(remapPace) {
  const stat = creatorEditingStat();
  if (!stat) return;
  const p = creatorStatParams(stat);
  stat.name = document.getElementById('edit-stat-name').value.trim() || stat.name;
  stat.value_type = document.getElementById('edit-stat-type').value;
  stat.description = document.getElementById('edit-stat-desc').value;
  const minV = document.getElementById('edit-stat-min').value;
  const maxV = document.getElementById('edit-stat-max').value;
  if (minV !== '') p.min = Number(minV);
  if (maxV !== '') p.max = Number(maxV);
  const applies = document.getElementById('edit-stat-applies');
  stat.applies_to = Array.from(applies.selectedOptions).map(o => o.value);
  const temp = document.getElementById('edit-stat-temporary').checked;
  p.temporary = temp;
  if (!temp) {
    syncCreatorStatEditorChrome();
    return;
  }
  if (!p.dynamics || typeof p.dynamics !== 'object') p.dynamics = {};
  const kind = document.getElementById('edit-stat-kind').value || 'heal';
  const pace = document.getElementById('edit-stat-pace').value || 'medium';
  const kindChanged = remapPace || p.dynamics.kind !== kind || p.dynamics.pace !== pace;
  p.dynamics.kind = kind;
  p.dynamics.pace = pace;
  p.dynamics.inferred = false;
  const rest = document.getElementById('edit-stat-resting').value;
  if (rest !== '') p.dynamics.resting = Number(rest);
  let minutes = scaleToMinutes(
    document.getElementById('edit-stat-scale-n').value,
    document.getElementById('edit-stat-scale-unit').value
  );
  if (kindChanged) {
    minutes = creatorPaceMinutes(kind, pace);
    const scaled = minutesToScale(minutes);
    document.getElementById('edit-stat-scale-n').value = scaled.n;
    document.getElementById('edit-stat-scale-unit').value = scaled.unit;
  }
  if (kind === 'buildup') {
    p.dynamics.peak_hold_minutes = minutes;
    p.dynamics.crash_on = document.getElementById('edit-stat-crash').value.split(',').map(s => s.trim()).filter(Boolean);
    p.dynamics.extend_on = document.getElementById('edit-stat-extend').value.split(',').map(s => s.trim()).filter(Boolean);
  } else {
    p.dynamics.heal_minutes = minutes;
    p.dynamics.crash_on = [];
    p.dynamics.extend_on = [];
  }
  syncCreatorStatEditorChrome();
}

async function classifyCreatorStat(statId) {
  if (!STATE.creatorData) return;
  const stat = (STATE.creatorData.stats || []).find(s => s.stat_id === statId);
  if (!stat) return;
  showStatus(tr('web_thinking'));
  try {
    const hint = (STATE.creatorData.metadata && (STATE.creatorData.metadata.global_lore || STATE.creatorData.metadata.name)) || '';
    const res = await fetch('/api/creator/infer-stats', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ stats: [stat], world_hint: hint })
    });
    if (!res.ok) {
      showStatus(tr('web_cr_not_classified'));
      return;
    }
    const data = await res.json();
    const hit = (data.stats || [])[0];
    if (!hit) return;
    const live = (STATE.creatorData.stats || []).find(s => s.stat_id === statId);
    if (!live) return;
    if (hit.parameters) live.parameters = hit.parameters;
    if (hit.description && !(live.description || '').trim()) live.description = hit.description;
    fillCreatorStats();
    if (STATE.creatorEditingStatId === statId) fillCreatorStatEditor();
    showStatus(tr('ready'));
  } catch (err) {
    console.error(err);
    showStatus(tr('web_cr_not_classified'));
  }
}

async function inferCreatorStatDynamics() {
  if (!STATE.creatorData || !STATE.selectedUniversePath) return;
  showStatus(tr('web_thinking'));
  try {
    const hint = (STATE.creatorData.metadata && (STATE.creatorData.metadata.global_lore || STATE.creatorData.metadata.name)) || '';
    const res = await fetch('/api/creator/infer-stats', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ stats: STATE.creatorData.stats || [], world_hint: hint })
    });
    if (!res.ok) {
      await failed(await res.json().catch(() => ({})));
      return;
    }
    const data = await res.json();
    const incoming = data.stats || [];
    const byId = {};
    incoming.forEach(s => { if (s.stat_id) byId[s.stat_id] = s; });
    (STATE.creatorData.stats || []).forEach(stat => {
      const hit = byId[stat.stat_id];
      if (!hit) return;
      if (hit.parameters) stat.parameters = hit.parameters;
      if (hit.description && !(stat.description || '').trim()) stat.description = hit.description;
    });
    fillCreatorStats();
    if (STATE.creatorEditingStatId) fillCreatorStatEditor();
    showToast(tr('web_done'));
  } catch (err) {
    console.error(err);
    await failed(err);
  }
}

// The types the game knows are translated, those of the author keep their name.
function typeName(t) {
  const key = `entity_${t.type_id}`;
  return tr(key) !== key ? tr(key) : (t.name || t.type_id);
}

function creatorTypeCatalog() {
  const list = (STATE.creatorData && STATE.creatorData.entity_types) || [];
  if (list.length) return list;
  return [
    { type_id: 'player', name: 'Player', role: 'player', is_builtin: true },
    { type_id: 'npc', name: 'NPC', role: 'npc', is_builtin: true },
    { type_id: 'faction', name: 'Faction', role: 'faction', is_builtin: true },
    { type_id: 'world', name: 'World', role: 'world', is_builtin: true },
  ];
}

function statAppliesToType(def, typeId) {
  const links = def.applies_to || [];
  if (!links.length) return true;
  return links.includes(typeId);
}

function refreshCreatorTypeSelect() {
  const sel = document.getElementById('entities-new-type');
  if (!sel) return;
  const current = sel.value;
  sel.innerHTML = '';
  creatorTypeCatalog().forEach(t => {
    const opt = document.createElement('option');
    opt.value = t.type_id;
    opt.textContent = `${typeName(t)}`;
    sel.appendChild(opt);
  });
  if ([...sel.options].some(o => o.value === current)) sel.value = current;
  // One player is enough: the next one is somebody met.
  if (sel.value === 'player' && (STATE.creatorData.entities || []).some(e => e.entity_type === 'player')) sel.value = 'npc';
}

// The table is drawn again to mark the chosen row: the cell just clicked keeps the cursor.
function redrawAndRefocus(tableId, cell, draw) {
  const { key, idx } = (cell && cell.dataset) || {};
  draw();
  if (!key) return;
  const again = document.querySelector(`#${tableId} [data-key="${key}"][data-idx="${idx}"]`);
  if (again) again.focus();
}

function fillCreatorEntities() {
  refreshCreatorTypeSelect();
  const table = document.getElementById('table-entities').querySelector('tbody');
  table.innerHTML = '';
  const list = STATE.creatorData.entities || [];
  if (!list.length) emptyRow(table, 5, 'web_cr_none');
  list.forEach((ent, rIdx) => {
    const row = document.createElement('tr');
    if (ent.entity_id === STATE.creatorActiveEntityId) row.className = 'selected';
    row.innerHTML = `
      <td><input type="text" value="${escapeHtml(ent.entity_id)}" readonly></td>
      <td><input type="text" value="${escapeHtml(typeName({ type_id: ent.entity_type }))}" readonly></td>
      <td><input type="text" value="${escapeHtml(ent.name)}" data-key="name" data-idx="${rIdx}"></td>
      <td><input type="text" value="${escapeHtml(ent.description || '')}" data-key="description" data-idx="${rIdx}"></td>
      <td><button class="btn-table-del">&times;</button></td>
    `;
    row.onclick = (e) => {
      if (e.target.className === 'btn-table-del' || STATE.creatorActiveEntityId === ent.entity_id) return;
      STATE.creatorActiveEntityId = ent.entity_id;
      redrawAndRefocus('table-entities', e.target, fillCreatorEntities);
    };
    row.querySelector('.btn-table-del').onclick = () => {
      STATE.creatorData.entities.splice(rIdx, 1);
      if (STATE.creatorActiveEntityId === ent.entity_id) STATE.creatorActiveEntityId = null;
      fillCreatorEntities();
    };
    row.querySelectorAll('input').forEach(el => {
      el.onchange = (e) => {
        const key = e.target.getAttribute('data-key');
        const idx = parseInt(e.target.getAttribute('data-idx'));
        STATE.creatorData.entities[idx][key] = e.target.value;
      };
    });
    table.appendChild(row);
  });

  // Load right panel initial stats for active entity
  const header = document.getElementById('entity-stats-header');
  const grid = document.getElementById('entity-stats-grid');
  grid.innerHTML = '';
  if (!STATE.creatorActiveEntityId) {
    header.textContent = tr('web_cr_choose_character');
    document.getElementById('entities-assign-stats-btn').hidden = true;
    return;
  }
  
  const ent = list.find(e => e.entity_id === STATE.creatorActiveEntityId);
  if (!ent) return;
  header.textContent = tr('web_cr_starts_with', { name: ent.name });
  document.getElementById('entities-assign-stats-btn').hidden = false;
  
  const activeStats = ent.stats || {};
  const statDefs = (STATE.creatorData.stats || []).filter(def => statAppliesToType(def, ent.entity_type));
  
  const places = STATE.creatorData.locations || [];
  if (places.length) {
    const key = Object.keys(activeStats).find(isPlaceStat) || 'Location';
    const row = document.createElement('div');
    row.className = 'form-group';
    const known = places.some(p => p.location_id === activeStats[key]);
    row.innerHTML = `<label>${escapeHtml(tr('web_cr_starts_at'))}</label><select aria-label="${escapeHtml(tr('web_cr_starts_at'))}">
      <option value="">—</option>${activeStats[key] && !known ? `<option>${escapeHtml(activeStats[key])}</option>` : ''}
      ${places.map(p => `<option value="${escapeHtml(p.location_id)}">${escapeHtml(p.name)}</option>`).join('')}</select>`;
    const pick = row.querySelector('select');
    pick.value = activeStats[key] || '';
    pick.onchange = () => {
      if (!ent.stats) ent.stats = {};
      if (pick.value) ent.stats[key] = pick.value; else delete ent.stats[key];
    };
    grid.appendChild(row);
  }

  statDefs.filter(def => !isPlaceStat(def.stat_id) || !places.length).forEach(def => {
    const row = document.createElement('div');
    row.className = 'form-group';
    const val = activeStats[def.stat_id] ?? '';
    row.innerHTML = `
      <label>${escapeHtml(def.name)}</label>
      <input type="text" value="${escapeHtml(val)}" aria-label="${escapeHtml(def.name)}" data-stat="${escapeHtml(def.stat_id)}">
    `;
    row.querySelector('input').onchange = (e) => {
      const sId = e.target.getAttribute('data-stat');
      if (!ent.stats) ent.stats = {};
      ent.stats[sId] = e.target.value;
    };
    grid.appendChild(row);
  });
}

function fillCreatorMap() {
  const tree = document.getElementById('map-hierarchy-tree');
  tree.innerHTML = '';
  const locations = STATE.creatorData.locations || [];
  
  // Fill Add Scale Combo
  const scaleCombo = document.getElementById('map-new-scale');
  const scaleBefore = scaleCombo.value || 'building';
  scaleCombo.innerHTML = '';
  const scales = ["universe", "galaxy", "world", "country", "zone", "city", "district", "building", "room", "poi"];
  scales.forEach(s => {
    const opt = document.createElement('option');
    opt.value = s;
    opt.textContent = tr(`scale_${s}`);
    scaleCombo.appendChild(opt);
  });
  scaleCombo.value = scaleBefore;

  if (!locations.length) tree.innerHTML = `<li class="empty-state">${escapeHtml(tr('web_cr_none'))}</li>`;

  // Group by parent hierarchy
  const known = new Set(locations.map(l => l.location_id));
  const roots = locations.filter(l => !l.parent_id || !known.has(l.parent_id));  // a lost parent hides nothing
  roots.forEach(root => {
    tree.appendChild(renderMapTreeNode(root, locations));
  });

  // Load graph canvas arrays
  STATE.mapView = null;
  STATE.mapNodes = locations.map(l => ({
    id: l.location_id,
    name: l.name,
    scale: l.scale,
    x: 0,
    y: 0,
    kmX: typeof l.x === 'number' ? l.x : Math.random() * 20,
    kmY: typeof l.y === 'number' ? l.y : Math.random() * 12
  }));

  const connections = STATE.creatorData.connections || [];
  STATE.mapEdges = connections.map(c => ({
    source: c.source_id,
    target: c.target_id,
    distance: c.distance_km ?? 1
  }));

  drawCanvasMap();
}

function renderMapTreeNode(loc, allLocs) {
  const li = document.createElement('li');
  const children = allLocs.filter(l => l.parent_id === loc.location_id);
  li.innerHTML = `<span>${escapeHtml(loc.name)}</span> <span class="save-meta">${escapeHtml(tr(`scale_${loc.scale}`))}</span>`;
  li.onclick = (e) => {
    e.stopPropagation();
    STATE.selectedMapNodeId = loc.location_id;
    // Highlight node in editor
    drawCanvasMap();
  };

  if (children.length > 0) {
    li.classList.add('has-children');
    const ul = document.createElement('ul');
    ul.className = 'tree-widget';
    children.forEach(c => {
      ul.appendChild(renderMapTreeNode(c, allLocs));
    });
    li.appendChild(ul);
  }
  return li;
}

// A rule in words, as the desktop studio says it: "When Air ≤ 0, then Health −10".
const RULE_SIGNS = { '<=': '≤', '>=': '≥', '==': '=', '!=': '≠' };

function conditionText(cond) {
  if (cond.clauses) return `(${cond.clauses.map(conditionText).join(` ${tr(cond.operator === 'OR' ? 'or' : 'and')} `)})`;
  const cmp = cond.comparator || cond.operator || '==';
  return `${cond.stat || '…'} ${RULE_SIGNS[cmp] || cmp} ${cond.value ?? ''}`;
}

function effectText(act) {
  const value = act.event ?? act.delta ?? act.value ?? '';
  if (act.type === 'trigger_event') {
    return String(value).toLowerCase() === 'player_death' ? tr('rule_player_dies') : `${tr('action_trigger_event')} ${value}`;
  }
  const number = Number(value);
  if (act.type !== 'stat_change' || value === '' || isNaN(number)) return `${act.stat || '…'} ${act.type === 'stat_change' ? '' : '= '}${value}`;
  return `${act.stat || '…'} ${number < 0 ? '−' : '+'}${Math.abs(number)}`;
}

function ruleSentence(rule) {
  const group = Array.isArray(rule.conditions) ? { clauses: rule.conditions } : (rule.conditions || {});
  const joint = ` ${tr(String(group.operator).toUpperCase() === 'OR' ? 'or' : 'and')} `;
  const when = (group.clauses || []).map(conditionText).join(joint);
  const then = (rule.actions || []).map(effectText).join(', ');
  return `${tr('web_cr_if')} ${when || '…'}, ${tr('web_cr_then')} ${then || '…'}`;
}

// "-2,5" and the long minus that this page writes itself are numbers too.
const readNumber = (typed) => parseFloat(String(typed).replace(/[−–]/g, '-').replace(',', '.').replace(/\s/g, '')) || 0;

// The form is under the list: without this, a click seems to do nothing.
const showRuleDetail = () => document.getElementById('rule-detail').scrollIntoView({ block: 'nearest' });

function fillCreatorRules() {
  const list = document.getElementById('rules-list');
  const rules = STATE.creatorData.rules || [];
  if (!rules.some(r => r.rule_id === STATE.creatorActiveRuleId)) STATE.creatorActiveRuleId = rules.length ? rules[0].rule_id : null;
  list.innerHTML = rules.length ? '' : `<p class="empty-state">${escapeHtml(tr('web_cr_none'))}</p>`;
  rules.forEach(rule => {
    const card = document.createElement('button');
    card.type = 'button';
    card.className = 'rule-card';
    card.setAttribute('aria-pressed', String(rule.rule_id === STATE.creatorActiveRuleId));
    card.innerHTML = `<strong>${escapeHtml(rule.rule_id)}</strong><span>${escapeHtml(ruleSentence(rule))}</span>`;
    card.onclick = () => {
      STATE.creatorActiveRuleId = rule.rule_id;
      fillCreatorRules();
      list.querySelector('[aria-pressed="true"]').focus();
      showRuleDetail();
    };
    list.appendChild(card);
  });

  // Conditions & Actions subgrids
  const condTable = document.getElementById('table-conditions').querySelector('tbody');
  const actionTable = document.getElementById('table-actions').querySelector('tbody');
  condTable.innerHTML = '';
  actionTable.innerHTML = '';

  const rule = rules.find(r => r.rule_id === STATE.creatorActiveRuleId);
  document.getElementById('rule-detail').hidden = !rule;
  if (!rule) return;
  // Only the sentence is written again while one types: the field keeps the focus.
  const retell = () => { list.querySelector('[aria-pressed="true"] span').textContent = ruleSentence(rule); };
  document.getElementById('rule-detail-name').textContent = rule.rule_id;
  document.getElementById('rule-delete-btn').onclick = () => {
    rules.splice(rules.indexOf(rule), 1);
    fillCreatorRules();
  };
  const target = document.getElementById('rule-target');
  target.value = rule.target_entity || '*';
  target.onchange = () => { rule.target_entity = target.value.trim() || '*'; };
  const priority = document.getElementById('rule-priority');
  priority.value = rule.priority || 0;
  priority.onchange = () => { rule.priority = parseInt(priority.value) || 0; };

  // Normalize  const rule = rules.find(r => r.rule_id === STATE.creatorActiveRuleId);
  if (!rule) return;

  // Normalize engine canonical conditions format: { operator: "AND", clauses: [...] }
  if (Array.isArray(rule.conditions)) {
    rule.conditions = {
      operator: 'AND',
      clauses: rule.conditions.map(c => ({
        stat: c.stat || '',
        comparator: c.comparator || c.operator || '==',
        value: c.value !== undefined ? c.value : ''
      }))
    };
  } else if (!rule.conditions || typeof rule.conditions !== 'object') {
    rule.conditions = { operator: 'AND', clauses: [] };
  }
  if (!Array.isArray(rule.conditions.clauses)) {
    rule.conditions.clauses = [];
  }

  const operator = document.getElementById('rule-operator');
  operator.value = String(rule.conditions.operator || 'AND').toUpperCase();
  operator.onchange = () => { rule.conditions.operator = operator.value; retell(); };

  // Fill conditions
  const conditions = rule.conditions.clauses;
  conditions.forEach((cond, cIdx) => {
    const cmp = cond.comparator || cond.operator || '==';
    const row = document.createElement('tr');
    // A group written in the files of the world is shown, not edited here.
    row.innerHTML = cond.clauses ? `<td colspan="3">${escapeHtml(conditionText(cond))}</td><td><button class="btn-table-del">&times;</button></td>` : `
      <td>${statSelectHtml(cond.stat || '', cIdx)}</td>
      <td>
        <select data-key="comparator" data-idx="${cIdx}">
          <option value="==" ${cmp === '==' ? 'selected' : ''}>=</option>
          <option value="!=" ${cmp === '!=' ? 'selected' : ''}>≠</option>
          <option value="<=" ${cmp === '<=' ? 'selected' : ''}>≤</option>
          <option value=">=" ${cmp === '>=' ? 'selected' : ''}>≥</option>
          <option value="<" ${cmp === '<' ? 'selected' : ''}>&lt;</option>
          <option value=">" ${cmp === '>' ? 'selected' : ''}>&gt;</option>
        </select>
      </td>
      <td><input type="text" value="${escapeHtml(cond.value !== undefined ? cond.value : '')}" data-key="value" data-idx="${cIdx}"></td>
      <td><button class="btn-table-del">&times;</button></td>
    `;
    row.querySelector('.btn-table-del').onclick = () => {
      rule.conditions.clauses.splice(cIdx, 1);
      fillCreatorRules();
    };
    row.querySelectorAll('input, select').forEach(el => {
      el.onchange = (e) => {
        const key = e.target.getAttribute('data-key');
        const idx = parseInt(e.target.getAttribute('data-idx'));
        rule.conditions.clauses[idx][key] = e.target.value;
        if (key === 'comparator') delete rule.conditions.clauses[idx].operator;
        retell();
      };
    });
    condTable.appendChild(row);
  });

  // Fill actions
  const actions = rule.actions || [];
  actions.forEach((act, aIdx) => {
    const displayVal = act.type === 'trigger_event'
      ? (act.event !== undefined ? act.event : (act.value || ''))
      : (act.type === 'stat_change'
          ? (act.delta !== undefined ? act.delta : (act.value || ''))
          : (act.value !== undefined ? act.value : (act.delta || '')));
    const row = document.createElement('tr');
    row.innerHTML = `
      <td>
        <select data-key="type" data-idx="${aIdx}">
          <option value="stat_change" ${act.type === 'stat_change' ? 'selected' : ''}>${escapeHtml(tr('action_stat_change'))}</option>
          <option value="stat_set" ${act.type === 'stat_set' ? 'selected' : ''}>${escapeHtml(tr('action_stat_set'))}</option>
          <option value="trigger_event" ${act.type === 'trigger_event' ? 'selected' : ''}>${escapeHtml(tr('action_trigger_event'))}</option>
          <option value="set_status" ${act.type === 'set_status' ? 'selected' : ''}>${escapeHtml(tr('action_set_status'))}</option>
        </select>
      </td>
      <td>${statSelectHtml(act.stat || '', aIdx)}</td>
      <td><input type="text" value="${escapeHtml(displayVal)}" data-key="value" data-idx="${aIdx}"></td>
      <td><button class="btn-table-del">&times;</button></td>
    `;
    row.querySelector('.btn-table-del').onclick = () => {
      rule.actions.splice(aIdx, 1);
      fillCreatorRules();
    };
    row.querySelectorAll('input, select').forEach(el => {
      el.onchange = (e) => {
        const key = e.target.getAttribute('data-key');
        const idx = parseInt(e.target.getAttribute('data-idx'));
        const val = e.target.value;
        const targetAct = rule.actions[idx];
        if (key === 'value') {
          if (targetAct.type === 'stat_change') {
            targetAct.delta = readNumber(val);
            e.target.value = targetAct.delta;  // what is kept, not what was typed
            delete targetAct.value;
            delete targetAct.event;
          } else if (targetAct.type === 'trigger_event') {
            targetAct.event = val;
            delete targetAct.value;
            delete targetAct.delta;
          } else {
            targetAct.value = val;
            delete targetAct.delta;
            delete targetAct.event;
          }
        } else {
          targetAct[key] = val;
          if (key === 'type') {
            const cur = targetAct.event ?? targetAct.delta ?? targetAct.value ?? '';
            delete targetAct.event;
            delete targetAct.delta;
            delete targetAct.value;
            if (val === 'trigger_event') targetAct.event = String(cur);
            else if (val === 'stat_change') targetAct.delta = readNumber(cur);
            else targetAct.value = String(cur);
          }
        }
        retell();
      };
    });
    actionTable.appendChild(row);
  });
  wireStudioFillDown(document.getElementById('table-conditions'));
  wireStudioFillDown(document.getElementById('table-actions'));
}

function statSelectHtml(selected, idx) {
  const stats = (STATE.creatorData && STATE.creatorData.stats) || [];
  const opts = [`<option value="">—</option>`].concat(stats.map(s => {
    const id = s.stat_id || '';
    const sel = id === selected ? 'selected' : '';
    return `<option value="${escapeHtml(id)}" ${sel}>${escapeHtml(s.name || id)}</option>`;
  }));
  return `<select data-key="stat" data-idx="${idx}">${opts.join('')}</select>`;
}

function wireStudioFillDown(root) {
  if (!root) return;
  root.querySelectorAll('input, select').forEach(input => {
    if (input.dataset.fillDown) return;
    input.dataset.fillDown = '1';
    input.addEventListener('click', (e) => {
      if (!e.shiftKey) return;
      const td = input.closest('td');
      const tr = input.closest('tr');
      if (!td || !tr || !tr.previousElementSibling) return;
      const col = Array.from(tr.children).indexOf(td);
      const src = tr.previousElementSibling.children[col]
        && tr.previousElementSibling.children[col].querySelector('input, select');
      if (!src) return;
      input.value = src.value;
      input.dispatchEvent(new Event('change'));
    });
  });
}

function fillCreatorEvents() {
  const cal = STATE.creatorData.calendar || {};
  // Explicit defaults: a stored 0 (midnight, minute 0) is a value, not "missing".
  const calValue = (v, dflt) => (v === undefined || v === null) ? dflt : v;
  document.getElementById('cal-mph').value = calValue(cal.minutes_per_hour, 60);
  document.getElementById('cal-hpd').value = calValue(cal.hours_per_day, 24);
  document.getElementById('cal-start-day').value = calValue(cal.start_day, 1);
  document.getElementById('cal-start-hour').value = calValue(cal.start_hour, 0);
  document.getElementById('cal-start-minute').value = calValue(cal.start_minute, 0);
  document.getElementById('cal-months').value = (cal.month_names || []).join(', ');

  const events = STATE.creatorData.events || [];
  const table = document.getElementById('table-events').querySelector('tbody');
  table.innerHTML = '';
  if (!events.length) emptyRow(table, 5, 'web_cr_none');
  events.forEach((ev, rIdx) => {
    const row = document.createElement('tr');
    row.innerHTML = `
      <td><input type="text" value="${escapeHtml(ev.event_id)}" readonly></td>
      <td><input type="number" value="${ev.trigger_minute}" data-key="trigger_minute" data-idx="${rIdx}"></td>
      <td><input type="text" value="${escapeHtml(ev.title)}" data-key="title" data-idx="${rIdx}"></td>
      <td><input type="text" value="${escapeHtml(ev.description || '')}" data-key="description" data-idx="${rIdx}"></td>
      <td><button class="btn-table-del">&times;</button></td>
    `;
    row.querySelector('.btn-table-del').onclick = () => {
      STATE.creatorData.events.splice(rIdx, 1);
      fillCreatorEvents();
    };
    row.querySelectorAll('input').forEach(el => {
      el.onchange = (e) => {
        const key = e.target.getAttribute('data-key');
        const idx = parseInt(e.target.getAttribute('data-idx'));
        let val = e.target.value;
        if (key === 'trigger_minute') val = parseInt(val) || 0;
        STATE.creatorData.events[idx][key] = val;
      };
    });
    table.appendChild(row);
  });
  updateCalendarPreview();
}

function fillCreatorSetup() {
  const table = document.getElementById('table-setup').querySelector('tbody');
  table.innerHTML = '';
  const qs = STATE.creatorData.setup_questions || [];
  if (!qs.length) emptyRow(table, 7, 'web_cr_none');
  qs.forEach((q, rIdx) => {
    const row = document.createElement('tr');
    row.innerHTML = `
      <td><input type="text" value="${escapeHtml(q.setup_id)}" readonly></td>
      <td><input type="text" value="${escapeHtml(q.question)}" data-key="question" data-idx="${rIdx}"></td>
      <td>
        <select data-key="type" data-idx="${rIdx}">
          <option value="text" ${q.type === 'text' ? 'selected' : ''}>${escapeHtml(tr('web_cr_q_text'))}</option>
          <option value="single_choice" ${q.type === 'single_choice' ? 'selected' : ''}>${escapeHtml(tr('web_cr_q_single'))}</option>
          <option value="multi_choice" ${q.type === 'multi_choice' ? 'selected' : ''}>${escapeHtml(tr('web_cr_q_multi'))}</option>
        </select>
      </td>
      <td><input type="text" value="${escapeHtml(optionsText(q.options))}" data-key="options" data-idx="${rIdx}"></td>
      <td><input type="number" value="${q.max_selections || 1}" data-key="max_selections" data-idx="${rIdx}"></td>
      <td><input type="number" value="${q.priority || 0}" data-key="priority" data-idx="${rIdx}"></td>
      <td><button class="btn-table-del">&times;</button></td>
    `;
    row.querySelector('.btn-table-del').onclick = () => {
      STATE.creatorData.setup_questions.splice(rIdx, 1);
      fillCreatorSetup();
    };
    row.querySelectorAll('input, select').forEach(el => {
      el.onchange = (e) => {
        const key = e.target.getAttribute('data-key');
        const idx = parseInt(e.target.getAttribute('data-idx'));
        let val = e.target.value;
        if (key === 'options') {
          val = parseOptions(val);
          e.target.value = optionsText(val);
        } else if (key === 'max_selections' || key === 'priority') {
          val = parseInt(val) || 0;
        }
        STATE.creatorData.setup_questions[idx][key] = val;
      };
    });
    table.appendChild(row);
  });
}

function fillCreatorLore() {
  const table = document.getElementById('table-lore').querySelector('tbody');
  table.innerHTML = '';
  const lore = STATE.creatorData.lore || [];
  
  // Repopulate Categories combo
  const catCombo = document.getElementById('lore-new-category');
  catCombo.innerHTML = '';
  const cats = ['lore_general', 'lore_faction', 'lore_place', 'lore_character', 'lore_magic'].map(k => tr(k));
  (STATE.creatorData.lore || []).forEach(e => { if (e.category && !cats.includes(e.category)) cats.push(e.category); });
  cats.forEach(c => {
    const opt = document.createElement('option');
    opt.value = c;
    opt.textContent = c;
    catCombo.appendChild(opt);
  });

  if (!lore.length) emptyRow(table, 5, 'web_cr_none');
  lore.forEach((entry, rIdx) => {
    const row = document.createElement('tr');
    row.innerHTML = `
      <td><input type="text" value="${escapeHtml(entry.category || tr('lore_general'))}" data-key="category" data-idx="${rIdx}"></td>
      <td><input type="text" value="${escapeHtml(entry.name)}" data-key="name" data-idx="${rIdx}"></td>
      <td><input type="text" value="${escapeHtml(entry.keywords || '')}" data-key="keywords" data-idx="${rIdx}" class="${entry.keywords ? '' : 'warn-empty'}" placeholder="${escapeHtml(tr('web_cr_keywords_ph'))}"></td>
      <td><input type="text" value="${escapeHtml(entry.text || '')}" data-key="text" data-idx="${rIdx}"></td>
      <td>
        <button class="btn-table-del">&times;</button>
      </td>
    `;
    row.querySelector('.btn-table-del').onclick = () => {
      STATE.creatorData.lore.splice(rIdx, 1);
      fillCreatorLore();
    };
    row.querySelectorAll('input').forEach(el => {
      el.onchange = (e) => {
        const key = e.target.getAttribute('data-key');
        const idx = parseInt(e.target.getAttribute('data-idx'));
        STATE.creatorData.lore[idx][key] = e.target.value;
      };
    });
    table.appendChild(row);
  });
  wireStudioFillDown(document.getElementById('table-lore'));
}

function fillCreatorFiles() {
  const isFolder = STATE.creatorData.is_folder;
  if (isFolder) {
    document.getElementById('files-panel-folder').classList.remove('hidden');
    document.getElementById('files-panel-flat').classList.add('hidden');
    renderFilesTree(STATE.creatorData.files || []);
  } else {
    document.getElementById('files-panel-folder').classList.add('hidden');
    document.getElementById('files-panel-flat').classList.remove('hidden');
  }
}

function renderFilesTree(files) {
  const tree = document.getElementById('files-tree');
  tree.innerHTML = '';
  
  // Standard list of text files
  files.forEach(f => {
    const li = document.createElement('li');
    li.textContent = f.rel_path;
    li.onclick = () => loadFileToEditor(f.rel_path);
    li.tabIndex = 0;
    li.onkeydown = (e) => { if (e.key === 'Enter') li.click(); };
    tree.appendChild(li);
  });
  document.getElementById('files-current-path').textContent = tr('web_cr_choose_file');
}

const fileUnsaved = () => !!STATE.openFile && document.getElementById('files-editor-textarea').value !== STATE.openFileText;

// True when the file shown can be left: saved, or given up.
async function leaveOpenFile() {
  if (!fileUnsaved()) return true;
  const what = await uiAsk(tr('web_unsaved_q'), { options: [['save', tr('web_unsaved_save')], ['drop', tr('web_unsaved_drop')]] });
  if (what === null) return false;
  if (what === 'save') return saveActiveFile();
  STATE.openFile = null;
  return true;
}

async function loadFileToEditor(relPath) {
  if (!(await leaveOpenFile())) return;
  try {
    const res = await fetch(`/api/creator/file?universe=${encodeURIComponent(STATE.selectedUniversePath)}&rel_path=${encodeURIComponent(relPath)}`);
    const data = await res.json();
    const ed = document.getElementById('files-editor-textarea');
    ed.value = data.content;
    STATE.openFile = relPath;
    STATE.openFileText = ed.value;
    ed.removeAttribute('readonly');
    document.getElementById('files-current-path').textContent = relPath;
    const saveBtn = document.getElementById('files-save-btn');
    saveBtn.classList.remove('disabled');
    saveBtn.removeAttribute('disabled');
  } catch (err) {
    console.error(err);
  }
}

// Resolves to true when the file is saved.
async function saveActiveFile() {
  const relPath = STATE.openFile;
  if (!relPath) return false;
  const content = document.getElementById('files-editor-textarea').value;
  if (formUnsaved() && !(await saveCreatorChanges())) return false;  // the other tabs are read again below
  try {
    const res = await fetch(`/api/creator/file?universe=${encodeURIComponent(STATE.selectedUniversePath)}&rel_path=${encodeURIComponent(relPath)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content })
    });
    if (res.ok) {
      // Reload creator Studio to fetch compiled updates
      STATE.openFileText = content;
      await openCreatorStudio(STATE.selectedUniversePath);
      document.getElementById('files-current-path').textContent = relPath;
      showToast(tr('files_saved_refreshed'));
      return true;
    }
    await failed(await res.json().catch(() => ({})));
  } catch (err) {
    console.error(err);
    await failed(err);
  }
  return false;
}

async function convertLegacyUniverse() {
  if (!(await uiConfirm(tr('files_convert_confirm'), tr('files_convert_btn'), false))) return;
  showStatus(tr('web_saving'));
  try {
    const res = await fetch('/api/creator/convert', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ universe_path: STATE.selectedUniversePath })
    });
    if (res.ok) {
      const data = await res.json();
      await openCreatorStudio(data.new_path);
      showToast(tr('files_converted_msg'));
    } else {
      await failed(await res.json().catch(() => ({})));
    }
  } catch (err) {
    console.error(err);
  }
}

// What the page shows, back into STATE.creatorData.
function collectCreator() {
  // Sync metadata edits (canonical engine keys)
  if (!STATE.creatorData.metadata) STATE.creatorData.metadata = {};
  const meta = STATE.creatorData.metadata;
  meta.universe_name = document.getElementById('meta-name').value;
  meta.universe_description = document.getElementById('meta-description').value;
  meta.system_prompt = document.getElementById('meta-system-prompt').value;
  meta.global_lore = document.getElementById('meta-global-lore').value;
  meta.first_message = document.getElementById('meta-first-message').value;
  meta.world_tension_level = parseFloat(document.getElementById('meta-tension').value);
  if (isNaN(meta.world_tension_level)) meta.world_tension_level = 0.3;
  meta.companion_mode_enabled = document.getElementById('meta-companion-enabled').checked ? '1' : '0';
  meta.companion_hero_id = document.getElementById('meta-companion-hero-id').value;

  // Sync Calendar (assign back so new calendar_config rows are persisted)
  const cal = STATE.creatorData.calendar || {};
  const calInt = (id, dflt) => {
    const v = parseInt(document.getElementById(id).value, 10);
    return isNaN(v) ? dflt : v;
  };
  cal.minutes_per_hour = calInt('cal-mph', 60) || 60;
  cal.hours_per_day = calInt('cal-hpd', 24) || 24;
  cal.start_day = calInt('cal-start-day', 1) || 1;
  cal.start_hour = calInt('cal-start-hour', 0);
  cal.start_minute = calInt('cal-start-minute', 0);
  cal.month_names = document.getElementById('cal-months').value.split(',').map(s => s.trim()).filter(Boolean);
  STATE.creatorData.calendar = cal;
  return STATE.creatorData;
}

// True when it is saved.
async function saveCreatorChanges() {
  if (!STATE.creatorData || STATE.savingCreator) return false;
  const picture = creatorPicture();
  STATE.savingCreator = true;
  showStatus(tr('web_saving'));
  try {
    const res = await fetch(`/api/creator/save?universe=${encodeURIComponent(STATE.selectedUniversePath)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(STATE.creatorData)
    });
    if (res.ok) {
      STATE.creatorSaved = picture;
      document.getElementById('creator-title').textContent = document.getElementById('meta-name').value || tr('creator_studio');
      await refreshHub();
      showToast(tr('universe_saved'));
      return true;
    }
    await failed(await res.json().catch(() => ({})));
  } catch (err) {
    console.error(err);
    await failed(err);
  } finally {
    STATE.savingCreator = false;
  }
  return false;
}

// Saves, then lists what is unfinished in the world.
async function checkMyWorld() {
  if (!(await saveCreatorChanges())) return;
  try {
    const res = await fetch(`/api/creator/check?universe=${encodeURIComponent(STATE.selectedUniversePath)}`);
    const points = await res.json().catch(() => ({}));
    if (!res.ok) return await failed(points);
    await uiAlert(points.length
      ? `${tr('world_check_title')}\n\n${points.map(p => `• ${tr(p.key, p.values)}`).join('\n')}`
      : tr('world_check_fine'));
  } catch (err) {
    console.error(err);
    await failed(err);
  }
}

// ── 2D Canvas Interactive Map Editor ──
// The connection under the pointer (its line or its distance label), or null.
function mapEdgeAt(x, y) {
  return STATE.mapEdges.find(edge => {
    const s = STATE.mapNodes.find(n => n.id === edge.source);
    const t = STATE.mapNodes.find(n => n.id === edge.target);
    if (!s || !t) return false;
    if (Math.abs(x - (s.x + t.x) / 2) <= 25 && Math.abs(y - (s.y + t.y) / 2) <= 10) return true;
    const len2 = (t.x - s.x) ** 2 + (t.y - s.y) ** 2 || 1;
    const k = Math.max(0, Math.min(1, ((x - s.x) * (t.x - s.x) + (y - s.y) * (t.y - s.y)) / len2));
    return Math.hypot(x - (s.x + k * (t.x - s.x)), y - (s.y + k * (t.y - s.y))) <= 6;
  }) || null;
}

// The whole map fits in the frame, whatever its size and the screen's: a world is stored
// in km, the nodes are placed in pixels.
function fitMap(width, height) {
  const nodes = STATE.mapNodes;
  if (!nodes.length || !width || !height) return { k: 20, dx: 200, dy: 200 };
  const xs = nodes.map(n => n.kmX), ys = nodes.map(n => n.kmY);
  const left = Math.min(...xs), top = Math.min(...ys);
  const w = Math.max(...xs) - left, h = Math.max(...ys) - top;
  const k = Math.min(20, (width - 140) / (w || 1), (height - 110) / (h || 1));
  const view = { k, dx: (width - w * k) / 2 - left * k, dy: (height - 20 - h * k) / 2 - top * k };
  nodes.forEach(n => { n.x = n.kmX * k + view.dx; n.y = n.kmY * k + view.dy; });
  return view;
}

// Where to put a new place: beside the others, not on top of them.
function freeSpot(n) {
  const nodes = STATE.mapNodes;
  if (!n || !nodes.length) return { x: 0, y: 0 };
  const step = Math.max(6, 90 / (STATE.mapView || { k: 20 }).k);
  return { x: Math.round(Math.min(...nodes.map(p => p.kmX)) + (n % 4) * step), y: Math.round(Math.max(...nodes.map(p => p.kmY)) + (n % 4 ? 0 : step)) };
}

function mapPoint(e) {
  const rect = document.getElementById('map-canvas').getBoundingClientRect();
  return { x: e.clientX - rect.left, y: e.clientY - rect.top };
}

function mapKm(point) {
  const { k, dx, dy } = STATE.mapView || { k: 20, dx: 200, dy: 200 };
  const digits = k < 20 ? 0 : 1;
  return { x: Number(((point.x - dx) / k).toFixed(digits)), y: Number(((point.y - dy) / k).toFixed(digits)) };
}

function setupCanvasMapHandlers() {
  const canvas = document.getElementById('map-canvas');
  if (!canvas) return;

  canvas.addEventListener('pointerdown', (e) => {
    const { x: mouseX, y: mouseY } = mapPoint(e);

    // Check hit node
    const hit = STATE.mapNodes.find(n => {
      const dist = Math.hypot(n.x - mouseX, n.y - mouseY);
      return dist <= 25; // Circle radius
    });

    if (hit) {
      if (e.shiftKey) {
        // Start connection
        STATE.mapConnectingSource = hit.id;
      } else {
        // Drag node
        STATE.mapDragNode = hit;
        STATE.selectedMapNodeId = hit.id;
      }
    } else {
      STATE.selectedMapNodeId = null;
    }
    STATE.selectedMapEdge = hit ? null : mapEdgeAt(mouseX, mouseY);
    drawCanvasMap();
  });

  canvas.addEventListener('pointermove', (e) => {
    if (!STATE.mapDragNode) return;
    Object.assign(STATE.mapDragNode, mapPoint(e));
    
    // Update raw positions in creator data
    const rawNode = STATE.creatorData.locations.find(l => l.location_id === STATE.mapDragNode.id);
    if (rawNode) {
      Object.assign(rawNode, mapKm(STATE.mapDragNode));
    }

    drawCanvasMap();
  });

  canvas.addEventListener('pointerup', async (e) => {
    if (STATE.mapConnectingSource) {
      const { x: mouseX, y: mouseY } = mapPoint(e);
      const hit = STATE.mapNodes.find(n => {
        const dist = Math.hypot(n.x - mouseX, n.y - mouseY);
        return dist <= 25;
      });
      const source = STATE.mapConnectingSource;
      STATE.mapConnectingSource = null;
      if (hit && hit.id !== source) await linkPlaces(source, hit.id);
    }
    STATE.mapDragNode = null;
    drawCanvasMap();
  });

  canvas.addEventListener('dblclick', async (e) => {
    const { x, y } = mapKm(mapPoint(e));

    const locName = await uiPrompt(tr('location_name'));
    if (!locName) return;
    const locId = newId('', locName, (STATE.creatorData.locations || []).map(l => l.location_id), 'place');

    if (!STATE.creatorData.locations) STATE.creatorData.locations = [];
    STATE.creatorData.locations.push({
      location_id: locId,
      name: locName,
      scale: 'room',
      x,
      y
    });

    fillCreatorMap();
  });

  window.addEventListener('keydown', (e) => {
    const creatorView = document.getElementById('view-creator');
    const isCreatorActive = creatorView && creatorView.classList.contains('active');
    if (isCreatorActive && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
      e.preventDefault();
      saveCreatorChanges();
      return;
    }
    if (e.key === 'Delete' && isCreatorActive) {
      const mapTab = document.getElementById('studio-tab-map');
      const tag = (e.target && e.target.tagName) || '';
      if (!mapTab || !mapTab.classList.contains('active') || tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') {
        return;
      }
      deleteMapSelection();
    }
  });
  document.getElementById('map-delete-btn').onclick = deleteMapSelection;
  // The same without Shift, for a phone
  document.getElementById('map-link-btn').onclick = async () => {
    const source = STATE.selectedMapNodeId;
    const others = STATE.mapNodes.filter(n => n.id !== source).map(n => [n.id, n.name]);
    const target = await uiAsk(tr('web_cr_link_q'), { options: others });
    if (target) await linkPlaces(source, target);
  };
}

async function linkPlaces(source, target) {
  const answer = await uiPrompt(tr('web_cr_distance_q'), '1');
  if (answer === null) return;
  const distance = Math.max(0, parseFloat(String(answer).replace(',', '.')) || 0);
  STATE.mapEdges.push({ source, target, distance });
  if (!STATE.creatorData.connections) STATE.creatorData.connections = [];
  STATE.creatorData.connections.push({ source_id: source, target_id: target, distance_km: distance });
  drawCanvasMap();
}

function deleteMapSelection() {
  if (STATE.selectedMapEdge) {
    const { source, target } = STATE.selectedMapEdge;
    const linked = (a, b) => (a === source && b === target) || (a === target && b === source);
    STATE.mapEdges = STATE.mapEdges.filter(edge => !linked(edge.source, edge.target));
    STATE.creatorData.connections = (STATE.creatorData.connections || []).filter(c => !linked(c.source_id, c.target_id));
    STATE.selectedMapEdge = null;
    drawCanvasMap();
    return;
  }
  const id = STATE.selectedMapNodeId;
  if (!id) return;
  STATE.creatorData.locations = (STATE.creatorData.locations || []).filter(l => l.location_id !== id);
  STATE.creatorData.connections = (STATE.creatorData.connections || []).filter(c => c.source_id !== id && c.target_id !== id);
  STATE.selectedMapNodeId = null;
  fillCreatorMap();
}

function drawCanvasMap() {
  const canvas = document.getElementById('map-canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  document.getElementById('map-delete-btn').disabled = !(STATE.selectedMapNodeId || STATE.selectedMapEdge);
  document.getElementById('map-link-btn').disabled = !STATE.selectedMapNodeId || STATE.mapNodes.length < 2;
  
  // Set dimensions based on bounding element
  const parent = canvas.parentElement;
  canvas.width = parent.clientWidth;
  canvas.height = parent.clientHeight;

  ctx.clearRect(0, 0, canvas.width, canvas.height);

  // Draw grid
  ctx.strokeStyle = '#1e1e2e';
  ctx.lineWidth = 1;
  const gridSize = 20;
  for (let x = 0; x < canvas.width; x += gridSize) {
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, canvas.height);
    ctx.stroke();
  }
  for (let y = 0; y < canvas.height; y += gridSize) {
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(canvas.width, y);
    ctx.stroke();
  }

  if (!STATE.mapView && canvas.width) STATE.mapView = fitMap(canvas.width, canvas.height);

  // Draw Connections (Lines)
  STATE.mapEdges.forEach(edge => {
    const s = STATE.mapNodes.find(n => n.id === edge.source);
    const t = STATE.mapNodes.find(n => n.id === edge.target);
    if (!s || !t) return;

    ctx.beginPath();
    const chosen = STATE.selectedMapEdge;
    const isChosen = chosen && [chosen.source, chosen.target].includes(edge.source) && [chosen.source, chosen.target].includes(edge.target);
    ctx.strokeStyle = isChosen ? '#89b4fa' : '#585b70';
    ctx.lineWidth = 2;
    ctx.setLineDash([5, 5]);
    ctx.moveTo(s.x, s.y);
    ctx.lineTo(t.x, t.y);
    ctx.stroke();
    ctx.setLineDash([]); // Reset

    // Draw distance badge
    const midX = (s.x + t.x) / 2;
    const midY = (s.y + t.y) / 2;
    ctx.fillStyle = '#11111b';
    ctx.fillRect(midX - 25, midY - 10, 50, 20);
    ctx.strokeStyle = '#313244';
    ctx.strokeRect(midX - 25, midY - 10, 50, 20);
    
    ctx.fillStyle = '#a6adc8';
    ctx.font = '10px sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText(`${edge.distance} km`, midX, midY + 4);
  });

  // Draw Locations (Nodes)
  STATE.mapNodes.forEach(node => {
    ctx.beginPath();
    ctx.arc(node.x, node.y, 25, 0, Math.PI * 2);
    ctx.fillStyle = node.id === STATE.selectedMapNodeId ? '#a6e3a1' : '#89b4fa';
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = '#cdd6f4';
    ctx.stroke();

    // Node Label
    ctx.fillStyle = '#cdd6f4';
    ctx.font = '12px sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText(node.name, node.x, node.y + 40);
  });
}

// ── Modal Handlers & UI Events ──
// A picture the AI names in its text and that does not exist leaves no broken frame.
document.addEventListener('error', (e) => {
  if (e.target.tagName === 'IMG' && e.target.closest('.bubble-text')) e.target.remove();
}, true);

function setupModalHandlers() {
  setupBackButton();
  document.querySelectorAll('.modal-close').forEach(btn => { btn.onclick = () => leaveModal(); });
  document.querySelectorAll('.modal-overlay').forEach(overlay => {
    const box = overlay.querySelector('.modal-box');
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-modal', 'true');
    const title = overlay.querySelector('.modal-header h2');
    if (title) {
      title.id = title.id || `${overlay.id}-title`;
      box.setAttribute('aria-labelledby', title.id);
    }
  });
  // A dialog that holds typed text is not lost by a click beside it.
  const KEEP = ['modal-settings', 'modal-edit-save', 'modal-edit-message', 'modal-edit-stat', 'modal-ask', 'modal-first-mods', 'modal-mods', 'modal-new-world'];
  window.addEventListener('click', (e) => {
    if (e.target.classList.contains('modal-overlay') && !KEEP.includes(e.target.id)) closeAllModals();
    // Menus: open on click, closed by any other click (a slider or a box of the menu keeps it open)
    const menu = e.target.closest('.menu-btn');
    document.querySelectorAll('.menu-btn[aria-expanded="true"]').forEach(b => {
      if (b !== menu && !(e.target.closest('.dropdown-keep') && !e.target.closest('button'))) b.setAttribute('aria-expanded', 'false');
    });
    if (menu) menu.setAttribute('aria-expanded', menu.getAttribute('aria-expanded') === 'true' ? 'false' : 'true');
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      const menu = document.querySelector('.menu-btn[aria-expanded="true"]');
      if (menu) { menu.setAttribute('aria-expanded', 'false'); menu.focus(); }
      else if (STATE.closeAsk) STATE.closeAsk(null);
      else if (!document.getElementById('modal-first-mods').classList.contains('show')) leaveModal();
    }
    if (e.key === 'Tab') keepFocusInside(e);
  });
}

function keepFocusInside(e) {
  const open = [...document.querySelectorAll('.modal-overlay.show')];
  const top = open.find(o => o.id === 'modal-ask') || open[0];
  if (!top) return;
  const items = [...top.querySelectorAll('button, input, select, textarea, a[href], summary, [tabindex="0"]')]
    .filter(el => !el.disabled && el.offsetParent !== null);
  if (!items.length) return;
  const first = items[0], last = items[items.length - 1];
  if (!top.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
  else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
}

function closeAllModals() {
  const open = document.querySelectorAll('.modal-overlay.show:not(#modal-ask)');
  open.forEach(modal => modal.classList.remove('show'));
  if (open.length && STATE.beforeModal && STATE.beforeModal.isConnected) STATE.beforeModal.focus();
  STATE.beforeModal = null;
}

// What a window holds, to know whether something was typed in it.
const modalPicture = (overlay) => JSON.stringify([...overlay.querySelectorAll('input, textarea, select')]
  .map(el => (el.type === 'checkbox' || el.type === 'radio' ? el.checked : el.value)));

// Escape: nothing typed is lost without a question.
async function leaveModal() {
  const open = document.querySelector('.modal-overlay.show:not(#modal-ask)');
  const guarded = open && ['modal-edit-message', 'modal-edit-save', 'modal-settings', 'modal-new-world'].includes(open.id);
  if (guarded && modalPicture(open) !== STATE.modalOpened && !(await uiConfirm(tr('web_drop_typed_q'), tr('web_unsaved_drop')))) return;
  closeAllModals();
}

function openModal(id) {
  const opener = STATE.beforeModal || document.activeElement;
  document.querySelectorAll('.modal-overlay.show:not(#modal-ask)').forEach(modal => modal.classList.remove('show'));
  STATE.beforeModal = opener;
  const overlay = document.getElementById(id);
  overlay.classList.add('show');
  const target = overlay.querySelector('.modal-body input:not([type=file]):not([hidden]), .modal-body textarea, .modal-body select, .modal-body button, button');
  if (target) target.focus({ preventScroll: true });
  STATE.modalOpened = modalPicture(overlay);
}

function setupTabHandlers() {
  // Creator Studio only — Setup / save-editor tabs reuse .studio-tabs but
  // use data-setup-tab / data-save-tab and have their own handlers.
  document.querySelectorAll('#view-creator .studio-tabs .tab-btn[data-target]').forEach(btn => {
    btn.onclick = (e) => {
      const targetId = e.currentTarget.getAttribute('data-target');
      const panel = targetId ? document.getElementById(targetId) : null;
      if (!panel) return;

      document.querySelectorAll('#view-creator .studio-tabs .tab-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('#view-creator .studio-tab-panel').forEach(p => p.classList.remove('active'));

      e.currentTarget.classList.add('active');
      panel.classList.add('active');

      if (targetId === 'studio-tab-map') {
        setTimeout(drawCanvasMap, 50);
      }
    };
  });

  // Settings tabs only (do NOT match Memory modal tabs — those use
  // data-memory-tab and are wired in setupUIEventListeners).
  document.querySelectorAll('#modal-settings .settings-tabs .settings-tab-btn').forEach(btn => {
    btn.onclick = (e) => {
      document.querySelectorAll('#modal-settings .settings-tabs .settings-tab-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('#modal-settings .settings-panel').forEach(p => p.classList.remove('active'));
      
      e.target.classList.add('active');
      const targetId = e.target.getAttribute('data-target');
      const panel = targetId ? document.getElementById(targetId) : null;
      if (panel) panel.classList.add('active');
    };
  });
}

function setupUIEventListeners() {
  // Menu Actions
  document.getElementById('btn-menu-settings').onclick = () => openSettings();
  document.getElementById('hub-ai-btn').onclick = () => openSettings('settings-panel-llm');
  document.getElementById('ai-badge').onclick = () => openSettings('settings-panel-llm');
  const modsMenuBtn = document.getElementById('btn-menu-mods');
  if (modsMenuBtn) modsMenuBtn.onclick = () => openModsManager();
  setupModsManagerListeners();
  const illustrateBtn = document.getElementById('btn-illustrate-scene');
  if (illustrateBtn) illustrateBtn.onclick = () => illustrateCurrentScene();
  document.getElementById('btn-menu-diag').onclick = () => openModal('modal-diagnostics');
  document.getElementById('first-language').onchange = (e) => changeLanguage(e.target.value);
  document.getElementById('btn-menu-about').onclick = () => {
    document.getElementById('about-content').innerHTML = `${tr('about_text')}<br><br><b>Axiom ${escapeHtml(STATE.tr.axiom_version || '')}</b>`;
    openModal('modal-about');
  };
  document.getElementById('btn-menu-explain').onclick = explainCurrentPage;
  document.getElementById('btn-menu-help-directory').onclick = () => {
    document.getElementById('help-search-input').value = '';
    renderHelpDirectory('');
    openModal('modal-help-directory');
  };
  document.getElementById('help-search-input').oninput = (e) => {
    renderHelpDirectory(e.target.value);
  };
  document.querySelectorAll('[data-first-mods]').forEach(btn => {
    btn.onclick = () => chooseFirstMods(btn.getAttribute('data-first-mods'));
  });
  setupTutorials();
  document.getElementById('btn-menu-hub').onclick = goHome;
  document.getElementById('btn-menu-quit').onclick = async () => {
    if (!(await leaveCreator())) return;
    window.close();  // browsers often refuse: then one is told what to do
    uiAlert(tr('web_quit'));
  };
  window.addEventListener('beforeunload', (e) => { if (creatorHasUnsavedWork()) e.preventDefault(); });
  document.getElementById('status-cancel-btn').onclick = () => cancelActiveGeneration();
  document.getElementById('chat-stop-btn').onclick = () => cancelActiveGeneration();
  document.getElementById('btn-undo-turn').onclick = () => undoLastTurn();
  document.getElementById('chat-input').oninput = fitInput;

  const hubBtn = document.getElementById('btn-tabletop-hub');
  if (hubBtn) hubBtn.onclick = goHome;

  const rewindHdr = document.getElementById('btn-tabletop-rewind');
  if (rewindHdr) rewindHdr.onclick = () => openCheckpointDialog();

  const verbSlider = document.getElementById('chat-verbosity');
  if (verbSlider) {
    verbSlider.oninput = () => {
      const label = document.getElementById('chat-verbosity-label');
      const level = VERBOSITY_LEVELS[parseInt(verbSlider.value, 10)] || 'talkative';
      if (label) label.textContent = tr(level);
    };
    verbSlider.onchange = async () => {
      const level = VERBOSITY_LEVELS[parseInt(verbSlider.value, 10)] || 'talkative';
      try {
        await fetch('/api/session/verbosity', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ level })
        });
        if (STATE.activeSession) STATE.activeSession.verbosity = level;
      } catch (err) {
        console.error(err);
      }
    };
  }

  const canonBtn = document.getElementById('btn-canonize');
  if (canonBtn) canonBtn.onclick = () => runCanonize(true);

  const canonAutoBox = document.getElementById('chat-canon-auto');
  if (canonAutoBox) {
    canonAutoBox.onchange = async () => {
      try {
        await fetch('/api/session/auto-canonize', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ enabled: canonAutoBox.checked })
        });
        if (STATE.activeSession) STATE.activeSession.auto_canonize = canonAutoBox.checked;
      } catch (err) {
        console.error('Failed to update auto-canonize:', err);
      }
    };
  }

  const checkpointApply = document.getElementById('checkpoint-apply-btn');
  if (checkpointApply) checkpointApply.onclick = () => applyCheckpointRewind();

  document.getElementById('setting-llm-backend').onchange = () => { stashAiFields(); showAiFields(); };
  document.querySelectorAll('[data-browse-models]').forEach(btn => { btn.onclick = () => openModelBrowser(); });
  document.getElementById('model-search').oninput = renderModelList;

  const paramsSave = document.getElementById('settings-params-save-btn');
  if (paramsSave) paramsSave.onclick = () => saveUniverseParams();

  const extractNow = document.getElementById('settings-extract-now-btn');
  if (extractNow) extractNow.onclick = () => {
    closeAllModals();
    memoryExtractNow();
  };
  const browseMem = document.getElementById('settings-browse-memory-btn');
  if (browseMem) browseMem.onclick = () => {
    closeAllModals();
    openMemoryEditor();
  };

  const wallpaperBrowse = document.getElementById('setting-wallpaper-browse');
  const wallpaperFile = document.getElementById('setting-wallpaper-file');
  if (wallpaperBrowse && wallpaperFile) {
    wallpaperBrowse.onclick = () => wallpaperFile.click();
    wallpaperFile.onchange = () => {
      const file = wallpaperFile.files && wallpaperFile.files[0];
      if (!file) return;
      if (file.size > 5 * 1024 * 1024) {
        uiAlert(tr('web_wallpaper_too_big'));
        return;
      }
      const reader = new FileReader();
      reader.onload = () => {
        const dataUrl = String(reader.result || '');
        document.getElementById('setting-wallpaper').value = dataUrl;
        applyWallpaper(dataUrl);
      };
      reader.readAsDataURL(file);
    };
  }

  document.addEventListener('keydown', (e) => {
    if (!document.getElementById('view-tabletop').classList.contains('active')) return;
    const tag = (e.target && e.target.tagName) || '';
    if (tag === 'TEXTAREA' || tag === 'INPUT') return;
    if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.key === 'y')) {
      e.preventDefault();
      openCheckpointDialog();
    }
  });

  const memBtn = document.getElementById('btn-open-memory');
  if (memBtn) memBtn.onclick = () => openMemoryEditor();
  document.querySelectorAll('#memory-tabs .settings-tab-btn').forEach(btn => {
    btn.onclick = () => {
      showMemoryTab(btn.getAttribute('data-memory-tab'));
      STATE.memorySelectedId = null;
      renderMemoryList();
    };
  });
  const memAdd = document.getElementById('memory-add-fact-btn');
  const memEdit = document.getElementById('memory-edit-btn');
  const memDel = document.getElementById('memory-delete-btn');
  const memExt = document.getElementById('memory-extract-btn');
  const memRef = document.getElementById('memory-refresh-btn');
  if (memAdd) memAdd.onclick = () => memoryAddFact();
  if (memEdit) memEdit.onclick = () => memoryEditSelected();
  if (memDel) memDel.onclick = () => memoryDeleteSelected();
  if (memExt) memExt.onclick = () => memoryExtractNow();
  if (memRef) memRef.onclick = () => loadMemoryData();

  // Mini-Dico search triggers
  const minidicoSearch = document.getElementById('minidico-search');
  const minidicoAskBtn = document.getElementById('minidico-ask-btn');
  const triggerMinidico = () => {
    const val = minidicoSearch.value.trim();
    if (val) runLoreSearch(val);
  };
  if (minidicoSearch) {
    minidicoSearch.onkeypress = (e) => {
      if (e.key === 'Enter') triggerMinidico();
    };
  }
  if (minidicoAskBtn) {
    minidicoAskBtn.onclick = triggerMinidico;
  }

  document.getElementById('map-open-btn').onclick = openMap;

  // Settings Save
  document.getElementById('settings-save-btn').onclick = async () => {
    await saveModSettingsTabs();
    await saveConfig();
  };
  document.getElementById('edit-save-apply-btn').onclick = submitSaveEdit;
  document.getElementById('edit-message-apply-btn').onclick = submitMessageEdit;
  document.querySelectorAll('#edit-save-tabs .tab-btn').forEach(btn => {
    btn.onclick = () => switchSaveEditTab(btn.getAttribute('data-save-tab'));
  });
  const modAdd = document.getElementById('edit-mod-add-btn');
  if (modAdd) modAdd.onclick = addSaveModifier;
  const modEnt = document.getElementById('edit-mod-entity');
  if (modEnt) modEnt.onchange = fillSaveModifierSelects;
  const invAdd = document.getElementById('edit-inv-add-btn');
  if (invAdd) invAdd.onclick = () => {
    if (!STATE.editingSaveState) return;
    const name = (document.getElementById('edit-inv-name').value || '').trim();
    if (!name) return;
    const qty = parseInt(document.getElementById('edit-inv-qty').value, 10) || 1;
    const holder = (document.getElementById('edit-inv-holder').value || 'entity:').split(':');
    const isC = document.getElementById('edit-inv-container').checked;
    if (!STATE.editingSaveState.inventory) STATE.editingSaveState.inventory = [];
    STATE.editingSaveState.inventory.push({
      instance_id: 'tmp-' + Date.now(),
      item_id: name.toLowerCase().replace(/[^a-z0-9]+/g, '_'),
      name,
      quantity: qty,
      holder_kind: holder[0] || 'entity',
      holder_id: holder.slice(1).join(':'),
      is_container: isC
    });
    document.getElementById('edit-inv-name').value = '';
    renderSaveInventory();
  };
  const loreAdd = document.getElementById('edit-lore-add-btn');
  if (loreAdd) loreAdd.onclick = () => {
    if (!STATE.editingSaveState) return;
    if (!STATE.editingSaveState.session_lore) STATE.editingSaveState.session_lore = [];
    STATE.editingSaveState.session_lore.push({
      entry_id: '', name: '', category: tr('lore_general'), keywords: '', content: ''
    });
    renderSaveLore();
  };
  const addTypeBtn = document.getElementById('entities-add-type-btn');
  if (addTypeBtn) addTypeBtn.onclick = async () => {
    const typeId = await uiPrompt(tr('web_cr_type_q'));
    if (!typeId) return;
    const role = await uiAsk(tr('web_cr_role_q', { name: typeId }), {
      options: ['npc', 'faction', 'player', 'world'].map(r => [r, tr(`entity_${r}`)])
    });
    if (!role) return;
    if (!STATE.creatorData.entity_types) STATE.creatorData.entity_types = creatorTypeCatalog();
    const id = newId('', typeId, [], 'type');
    if (STATE.creatorData.entity_types.some(t => t.type_id === id)) return;
    STATE.creatorData.entity_types.push({
      type_id: id,
      name: typeId.trim(),
      role: ['player', 'npc', 'faction', 'world'].includes(role) ? role : 'npc',
      is_builtin: false
    });
    refreshCreatorTypeSelect();
    fillCreatorStats();
  };
  
  // Test connection settings
  document.getElementById('settings-test-btn').onclick = testAi;

  // Run diagnostics
  document.getElementById('diag-run-btn').onclick = async () => {
    const out = document.getElementById('diag-output');
    out.textContent = tr('diagnostic_running');
    document.getElementById('diag-run-btn').disabled = true;
    const runTests = document.getElementById('diag-tests-checkbox').checked;
    try {
      const res = await fetch(`/api/diagnostic?tests=${runTests}`);
      const data = await res.json();
      out.textContent = data.report || data.error;
      document.getElementById('diag-copy-btn').disabled = !data.report;
    } catch(err) {
      out.textContent = tr('web_offline');
    } finally {
      document.getElementById('diag-run-btn').disabled = false;
    }
  };
  document.getElementById('diag-copy-btn').onclick = async () => {
    try {
      await navigator.clipboard.writeText(document.getElementById('diag-output').textContent);
      showToast(tr('diagnostic_copied'));
    } catch (err) {
      getSelection().selectAllChildren(document.getElementById('diag-output'));
    }
  };

  // Setup Form Submit (Start New Save)
  document.getElementById('setup-form').onsubmit = async (e) => {
    e.preventDefault();
    if (STATE.startingGame) return;  // a double click makes one game
    const answers = {};
    document.querySelectorAll('.setup-question-box[data-id]').forEach(box => {
      const id = box.getAttribute('data-id');
      const textEl = box.querySelector(`input[name="setup_q_${id}"][type="text"]`);
      if (textEl) {
        answers[id] = textEl.value;
      } else {
        // Choice
        const selected = Array.from(box.querySelectorAll(`input[name="setup_q_${id}"]:checked`)).map(el => el.value);
        answers[id] = selected.join(', ');
      }
    });

    const playerName = document.getElementById('setup-player-name').value.trim() || tr('web_default_name');
    const playerPersona = document.getElementById('setup-player-persona').value;
    const difficulty = document.getElementById('setup-difficulty').value;

    const submit = document.getElementById('setup-submit-btn');
    STATE.startingGame = true;
    submit.disabled = true;
    try {
      const res = await fetch('/api/saves/create', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          universe_path: STATE.selectedUniversePath,
          player_name: playerName,
          player_persona: playerPersona,
          difficulty: difficulty,
          challenge: document.getElementById('setup-challenge').value,
          setup_answers: answers
        })
      });
      if (res.ok) {
        const data = await res.json();
        await startSession(STATE.selectedUniversePath, data.save_id, difficulty);
      } else {
        await failed(await res.json().catch(() => ({})));
      }
    } catch (err) {
      console.error(err);
    } finally {
      STATE.startingGame = false;
      submit.disabled = false;
    }
  };

  document.getElementById('setup-back-btn').onclick = goHome;

  // Tabletop Controls
  document.getElementById('chat-send-btn').onclick = () => submitTurn();
  document.getElementById('chat-input').onkeydown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {  // isComposing: Chinese, Japanese, Korean typing
      e.preventDefault();
      submitTurn();
    }
  };

  // Timeline Rewind
  document.getElementById('timeline-rewind-btn').onclick = () => rewindTo(parseInt(document.getElementById('timeline-slider').value, 10));
  document.getElementById('timeline-slider').oninput = (e) => {
    document.getElementById('timeline-turn-label').textContent = tr('turn_fmt', { count: e.target.value });
    document.getElementById('timeline-rewind-btn').disabled = Number(e.target.value) >= STATE.activeSession.turn_id;
  };

  // Creator back & Save changes
  document.getElementById('creator-back-btn').onclick = goHome;
  document.getElementById('creator-save-btn').onclick = saveCreatorChanges;
  document.getElementById('creator-check-btn').onclick = checkMyWorld;

  // Add category lore btn
  document.getElementById('lore-add-category-btn').onclick = async () => {
    const catName = await uiPrompt(tr('add_category_tooltip'));
    if (!catName) return;
    const combo = document.getElementById('lore-new-category');
    const opt = document.createElement('option');
    opt.value = catName;
    opt.textContent = catName;
    combo.appendChild(opt);
    combo.value = catName;
  };

  // Add Persona (Settings tab)
  document.getElementById('personas-add-btn').onclick = () => {
    if (!STATE.personas) STATE.personas = [];
    STATE.personas.push({ persona_id: generatePersonaId(), name: tr('web_character_new'), description: '' });
    fillPersonasTable();
    document.querySelector('#table-personas tr:last-child input').select();
  };

  // Add Stats Creator Studio
  const inferBtn = document.getElementById('stats-infer-btn');
  if (inferBtn) inferBtn.onclick = inferCreatorStatDynamics;
  const statDone = document.getElementById('edit-stat-done-btn');
  if (statDone) statDone.onclick = () => {
    applyCreatorStatEditor(false);
    fillCreatorStats();
    closeAllModals();
  };
  const statReclass = document.getElementById('edit-stat-reclassify-btn');
  if (statReclass) statReclass.onclick = () => {
    applyCreatorStatEditor(false);
    if (STATE.creatorEditingStatId) classifyCreatorStat(STATE.creatorEditingStatId);
  };
  ['edit-stat-name', 'edit-stat-type', 'edit-stat-desc', 'edit-stat-min', 'edit-stat-max',
   'edit-stat-resting', 'edit-stat-scale-n', 'edit-stat-scale-unit',
   'edit-stat-crash', 'edit-stat-extend', 'edit-stat-applies'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.onchange = () => applyCreatorStatEditor(false);
  });
  const tempEl = document.getElementById('edit-stat-temporary');
  if (tempEl) tempEl.onchange = () => applyCreatorStatEditor(false);
  ['edit-stat-kind', 'edit-stat-pace'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.onchange = () => applyCreatorStatEditor(true);
  });
  document.getElementById('stats-add-btn').onclick = () => {
    const name = document.getElementById('stats-new-name').value.trim();
    if (!name) return document.getElementById('stats-new-name').focus();
    const id = idForNew('stats-new-id', name, STATE.creatorData.stats, 'stat_id', 'stat');
    const note = (document.getElementById('stats-new-desc').value || '').trim();
    const type = document.getElementById('stats-new-type').value;
    if (!id) return;
    STATE.creatorData.stats.push({ stat_id: id, name, value_type: type, description: note, parameters: {} });
    fillCreatorStats();
    document.getElementById('stats-new-id').value = '';
    document.getElementById('stats-new-name').value = '';
    document.getElementById('stats-new-desc').value = '';
    classifyCreatorStat(id);
  };

  // Apply Presets Creator Studio
  document.getElementById('stats-apply-preset-btn').onclick = () => {
    const key = document.getElementById('stats-preset-combo').value;
    const preset = STATE.creatorData.stat_presets[key] || [];
    const before = STATE.creatorData.stats.length;
    preset.forEach(stat => {
      if (!STATE.creatorData.stats.some(s => s.stat_id === stat.id)) {
        STATE.creatorData.stats.push({
          stat_id: stat.id,
          name: stat.name,
          value_type: stat.value_type,
          description: stat.description || '',
          parameters: stat.parameters || {}
        });
      }
    });
    fillCreatorStats();
    document.querySelectorAll('#table-stats tbody tr')[before]?.scrollIntoView({ block: 'center' });
  };

  // Add Entities Creator Studio
  document.getElementById('entities-add-btn').onclick = () => {
    const type = document.getElementById('entities-new-type').value;
    const name = document.getElementById('entities-new-name').value.trim();
    if (!name) return document.getElementById('entities-new-name').focus();
    const id = idForNew('entities-new-id', name, STATE.creatorData.entities, 'entity_id', 'character');
    if (!id) return;
    STATE.creatorActiveEntityId = id;
    STATE.creatorData.entities.push({ entity_id: id, entity_type: type, name, description: '', stats: {} });
    refreshCreatorTypeSelect();
    fillCreatorEntities();
    document.getElementById('entities-new-id').value = '';
    document.getElementById('entities-new-name').value = '';
  };

  // Add Rules Creator Studio
  document.getElementById('rules-add-btn').onclick = () => {
    const typed = document.getElementById('rules-new-id').value.trim();
    const id = newId('', typed, (STATE.creatorData.rules || []).map(r => r.rule_id), 'rule');
    if (!STATE.creatorData.rules) STATE.creatorData.rules = [];
    STATE.creatorActiveRuleId = id;
    STATE.creatorData.rules.push({
      rule_id: id,
      priority: 0,
      target_entity: '*',
      conditions: { operator: 'AND', clauses: [] },
      actions: []
    });
    fillCreatorRules();
    showRuleDetail();
    document.getElementById('rules-new-id').value = '';
  };

  const lorePop = document.getElementById('lore-populate-btn');
  if (lorePop) lorePop.onclick = () => triggerPopulateTargets(['lore']);
  const mapPop = document.getElementById('map-populate-btn');
  if (mapPop) mapPop.onclick = () => triggerPopulateTargets(['map']);
  const assignStats = document.getElementById('entities-assign-stats-btn');
  if (assignStats) assignStats.onclick = () => {
    if (!STATE.creatorActiveEntityId || !STATE.creatorData) return;
    const ent = (STATE.creatorData.entities || []).find(e => e.entity_id === STATE.creatorActiveEntityId);
    if (!ent) return;
    if (!ent.stats) ent.stats = {};
    (STATE.creatorData.stats || []).filter(def => statAppliesToType(def, ent.entity_type)).forEach(def => {
      if (ent.stats[def.stat_id] == null || ent.stats[def.stat_id] === '') {
        ent.stats[def.stat_id] = def.value_type === 'numeric' ? '0' : '';
      }
    });
    fillCreatorEntities();
    showStatus(tr('web_done'));
  };

  document.getElementById('cond-add-btn').onclick = () => {
    if (!STATE.creatorActiveRuleId) return;
    const rules = STATE.creatorData.rules || [];
    const rule = rules.find(r => r.rule_id === STATE.creatorActiveRuleId);
    if (!rule) return;
    if (!rule.conditions || Array.isArray(rule.conditions)) {
      rule.conditions = { operator: 'AND', clauses: Array.isArray(rule.conditions) ? rule.conditions : [] };
    }
    if (!Array.isArray(rule.conditions.clauses)) rule.conditions.clauses = [];
    rule.conditions.clauses.push({ stat: '', comparator: '==', value: '' });
    fillCreatorRules();
  };

  document.getElementById('action-add-btn').onclick = () => {
    if (!STATE.creatorActiveRuleId) return;
    const rules = STATE.creatorData.rules || [];
    const rule = rules.find(r => r.rule_id === STATE.creatorActiveRuleId);
    if (!rule) return;
    if (!rule.actions) rule.actions = [];
    rule.actions.push({ type: 'stat_change', stat: '', delta: 0 });
    fillCreatorRules();
  };

  // Add Map Locations Creator Studio
  document.getElementById('map-add-btn').onclick = () => {
    const name = document.getElementById('map-new-name').value.trim();
    const scale = document.getElementById('map-new-scale').value;
    if (!name) return document.getElementById('map-new-name').focus();
    const id = idForNew('map-new-id', name, STATE.creatorData.locations, 'location_id', 'place');
    if (!id) return;
    
    if (!STATE.creatorData.locations) STATE.creatorData.locations = [];
    const n = STATE.creatorData.locations.length;
    STATE.creatorData.locations.push({
      location_id: id,
      name,
      scale,
      ...freeSpot(n)
    });

    fillCreatorMap();
    document.getElementById('map-new-id').value = '';
    document.getElementById('map-new-name').value = '';
  };

  // Add Lore Book Creator Studio
  document.getElementById('lore-add-btn').onclick = () => {
    const cat = document.getElementById('lore-new-category').value;
    const name = document.getElementById('lore-new-name').value.trim();
    if (!name) return document.getElementById('lore-new-name').focus();
    if (!STATE.creatorData.lore) STATE.creatorData.lore = [];
    STATE.creatorData.lore.push({
      entry_id: generatePersonaId(),
      category: cat,
      name,
      keywords: '',
      text: ''
    });

    fillCreatorLore();
    document.getElementById('lore-new-name').value = '';
  };

  // Add setup questions Creator Studio
  document.getElementById('setup-add-btn').onclick = () => {
    const question = document.getElementById('setup-new-question').value.trim();
    const type = document.getElementById('setup-new-type').value;
    if (!question) return document.getElementById('setup-new-question').focus();
    const id = idForNew('setup-new-id', question.slice(0, 40), STATE.creatorData.setup_questions, 'setup_id', 'question');
    if (!id) return;

    if (!STATE.creatorData.setup_questions) STATE.creatorData.setup_questions = [];
    STATE.creatorData.setup_questions.push({
      setup_id: id,
      question,
      type,
      options: [],
      max_selections: 1,
      priority: 0
    });

    fillCreatorSetup();
    document.getElementById('setup-new-id').value = '';
    document.getElementById('setup-new-question').value = '';
  };

  // Add Event Creator Studio
  document.getElementById('events-add-btn').onclick = () => {
    const trigger = parseInt(document.getElementById('events-new-trigger').value) || 0;
    const title = document.getElementById('events-new-title').value.trim();
    if (!title) return document.getElementById('events-new-title').focus();
    const id = idForNew('events-new-id', title, STATE.creatorData.events, 'event_id', 'event');
    if (!id) return;
    if (!STATE.creatorData.events) STATE.creatorData.events = [];
    STATE.creatorData.events.push({
      event_id: id,
      trigger_minute: trigger,
      title: title,
      description: ""
    });

    fillCreatorEvents();
    document.getElementById('events-new-id').value = '';
    document.getElementById('events-new-title').value = '';
    document.getElementById('events-new-trigger').value = '0';
  };

  // Populate wizard direct generation
  document.getElementById('pop-run-btn').onclick = () => triggerPopulate(false);
  document.getElementById('pop-preview-btn').onclick = () => triggerPopulate(true);

  const canonApply = document.getElementById('canonize-apply-btn');
  if (canonApply) canonApply.onclick = () => applyCanonizeSelection();

  // Apply populate preview (Creator Studio)
  document.getElementById('diff-apply-btn').onclick = async () => {
    showStatus(tr('web_saving'));
    try {
      const res = await fetch(`/api/creator/populate/apply?universe=${encodeURIComponent(STATE.selectedUniversePath)}`, {
        method: 'POST'
      });
      if (res.ok) {
        closeAllModals();
        await openCreatorStudio(STATE.selectedUniversePath);
        showToast(tr('web_done'));
      } else {
        await failed(await res.json().catch(() => ({})));
      }
    } catch(err) {
      console.error(err);
    }
  };

  // Calendar config change
  const calInputs = ['cal-mph', 'cal-hpd', 'cal-start-day', 'cal-start-hour', 'cal-start-minute', 'cal-months'];
  calInputs.forEach(id => {
    document.getElementById(id).onchange = updateCalendarPreview;
  });

  // Files save button
  document.getElementById('files-save-btn').onclick = saveActiveFile;
  document.getElementById('files-convert-btn').onclick = convertLegacyUniverse;

  // New Universe creation
  document.getElementById('hub-create-btn').onclick = () => {
    const form = document.getElementById('new-world-form');
    form.reset();
    document.getElementById('new-world-health').checked = true;
    showNewWorldStep(0);
    openModal('modal-new-world');
  };
  document.getElementById('new-world-back').onclick = () => showNewWorldStep(newWorldStep() - 1);
  document.getElementById('new-world-form').onsubmit = (e) => {
    e.preventDefault();
    if (!document.getElementById('new-world-name').value.trim()) return showNewWorldStep(0);
    if (newWorldStep() < newWorldPages().length - 1) showNewWorldStep(newWorldStep() + 1);
    else createWorld();
  };

  // Import .axiom
  const hubImportFile = document.getElementById('hub-import-file');
  document.getElementById('hub-import-btn').onclick = () => {
    if (hubImportFile) hubImportFile.click();
  };
  if (hubImportFile) {
    hubImportFile.onchange = async () => {
      const file = hubImportFile.files && hubImportFile.files[0];
      if (!file) return;
      showStatus(tr('web_loading'));
      try {
        await uploadUniverseFile('/api/universes/import', file);
        await refreshHub();
        showToast(tr('web_imported'));
      } catch (err) {
        await failed(err);
      }
      hubImportFile.value = '';
    };
  }
  const hubImportStFile = document.getElementById('hub-import-st-file');
  document.getElementById('hub-import-st-btn').onclick = () => {
    if (hubImportStFile) hubImportStFile.click();
  };
  if (hubImportStFile) {
    hubImportStFile.onchange = async () => {
      const file = hubImportStFile.files && hubImportStFile.files[0];
      if (!file) return;
      showStatus(tr('web_loading'));
      try {
        await uploadUniverseFile('/api/universes/import-st', file);
        await refreshHub();
        showToast(tr('web_imported'));
      } catch (err) {
        await failed(err);
      }
      hubImportStFile.value = '';
    };
  }
  // Audio volume slider
  document.getElementById('volume-slider').oninput = async (e) => {
    const vol = parseFloat(e.target.value) / 100;
    setAmbianceVolume(vol);
    try {
      await fetch('/api/audio/volume', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ volume: vol })
      });
    } catch(err) {
      console.error(err);
    }
  };
}

function updateCalendarPreview() {
  const mph = parseInt(document.getElementById('cal-mph').value, 10) || 60;
  const hpd = parseInt(document.getElementById('cal-hpd').value, 10) || 24;
  const startDay = parseInt(document.getElementById('cal-start-day').value, 10) || 1;
  const parsedHour = parseInt(document.getElementById('cal-start-hour').value, 10);
  const startHour = isNaN(parsedHour) ? 8 : parsedHour;
  const parsedMin = parseInt(document.getElementById('cal-start-minute').value, 10);
  const startMinute = isNaN(parsedMin) ? 0 : parsedMin;
  const monthsStr = document.getElementById('cal-months').value;
  const months = monthsStr.split(',').map(s => s.trim()).filter(Boolean);

  const monthName = monthWords(months[0] || 'Month 1');
  document.getElementById('cal-preview-text').textContent = tr('time_fmt', {
    year: 1, month: monthName, day: startDay,
    hour: String(startHour).padStart(2, '0'), minute: String(startMinute).padStart(2, '0'), phase: ''
  }).replace(/\s*[(（]\s*[)）]/, '');
}

const POPULATE_TARGETS = ['meta', 'stats', 'entities', 'map', 'rules', 'events', 'lore'];

async function triggerPopulate(previewOnly) {
  const targets = POPULATE_TARGETS.filter(t => document.getElementById(`pop-target-${t}`).checked);
  if (!targets.length) return uiAlert(tr('web_pop_nothing'));
  await populate(targets, document.getElementById('pop-prompt').value.trim(), previewOnly);
}

const triggerPopulateTargets = (targets) => populate(targets, '', false);

// The AI writes `targets`. What was typed in the creator is saved first: the AI builds on it.
async function populate(targets, promptText, previewOnly) {
  if (!STATE.selectedUniversePath || STATE.populating) return;
  if (inCreator() && !(await leaveOpenFile())) return;
  if (creatorHasUnsavedWork() && !(await saveCreatorChanges())) return;
  const buttons = ['pop-run-btn', 'pop-preview-btn', 'lore-populate-btn', 'map-populate-btn', 'creator-save-btn'].map(id => document.getElementById(id));
  const logBox = document.getElementById('pop-logs');
  STATE.populating = true;
  buttons.forEach(b => { b.disabled = true; });
  document.getElementById('view-creator').inert = true;  // what is typed now would be replaced at the end
  document.getElementById('pop-log-container').classList.remove('hidden');
  const started = Date.now();
  const tick = () => {
    const text = tr('web_pop_working', { seconds: Math.round((Date.now() - started) / 1000) });
    logBox.textContent = text;
    showStatus(text);
  };
  tick();
  const timer = setInterval(tick, 1000);
  const universe = STATE.selectedUniversePath;
  try {
    const res = await fetch(`/api/creator/populate?universe=${encodeURIComponent(universe)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ targets, prompt: promptText, preview: !!previewOnly })
    });
    const data = await res.json().catch(() => ({}));
    clearInterval(timer);
    if (!res.ok) {
      const known = explainError(data.error);
      // What was written before the failure is kept: shown, or the next save would erase it.
      if (!previewOnly && STATE.selectedUniversePath === universe) await openCreatorStudio(universe);
      logBox.textContent = known.key ? known.text : `${known.text} ${data.error || ''}`;
      await failed(data);
      return;
    }
    const lines = Object.entries(data.counts || {}).map(([target, made]) => {
      const n = made && typeof made === 'object' ? (made.added_locs || 0) + (made.added_conns || 0) : Number(made);
      return `${tr(`web_pop_${target}`)} : ${n ? `+${n}` : tr('web_pop_none')}`;
    });
    if (previewOnly) {
      renderColoredDiff(document.getElementById('diff-content'), data.diff);
      document.getElementById('diff-apply-btn').disabled = !data.diff;
      openModal('modal-diff');
    } else if (STATE.selectedUniversePath === universe) {
      await openCreatorStudio(universe);
    }
    logBox.textContent = lines.join('\n');
    showToast(tr('web_done'));
  } catch (err) {
    console.error(err);
    logBox.textContent = tr('web_offline');
  } finally {
    clearInterval(timer);
    STATE.populating = false;
    document.getElementById('view-creator').inert = false;
    buttons.forEach(b => { b.disabled = false; });
  }
}

function isModEnabled(modId) {
  if (STATE.modsById && STATE.modsById[modId]) {
    return !!STATE.modsById[modId].enabled;
  }
  if (!STATE.config || !STATE.config.mod_settings) return true;
  const modConf = STATE.config.mod_settings[modId];
  if (modConf && typeof modConf === 'object' && modConf.enabled === false) return false;
  return true;
}

function isModUsable(modId) {
  if (STATE.modsById && Object.keys(STATE.modsById).length > 0) {
    const info = STATE.modsById[modId];
    return !!(info && info.usable);
  }
  return isModEnabled(modId);
}

function _setVisible(elOrSelector, visible) {
  const el = typeof elOrSelector === 'string' ? document.querySelector(elOrSelector) : elOrSelector;
  if (el) el.style.display = visible ? '' : 'none';
}

function applyWebModVisibility() {
  updateHelpSystemVisibility();

  // Hub SillyTavern button
  _setVisible('#hub-import-st-btn', isModUsable('axiom.sillytavern'));

  // Companion mode
  const companionOption = document.querySelector('#setup-difficulty option[value="Companion"]');
  if (companionOption) {
    companionOption.hidden = companionOption.disabled = !isModUsable('axiom.companion');
    if (companionOption.disabled && companionOption.selected) companionOption.parentElement.value = 'Normal';
  }

  // Tabletop controls
  const illusUsable = isModUsable('axiom.illustrations');
  _setVisible('#btn-illustrate-scene', illusUsable);

  const timeUsable = isModUsable('axiom.time');
  _setVisible('#chat-clock-label', timeUsable);
  _setVisible('#timeline-clock', timeUsable);
  _setVisible('#btn-undo-turn', isModUsable('axiom.turn'));
  _setVisible('.sidebar-mini-tabs [data-panel="tabletop-timeline-list"]', timeUsable);
  if (!timeUsable) {
    const tlPanel = document.getElementById('tabletop-timeline-list');
    if (tlPanel) tlPanel.classList.add('hidden');
  }

  const invUsable = isModUsable('axiom.inventory');
  _setVisible('.sidebar-mini-tabs [data-panel="tabletop-inventory-list"]', invUsable);
  _setVisible('#edit-save-tabs [data-save-tab="inventory"]', invUsable);
  if (!invUsable) {
    const invPanel = document.getElementById('tabletop-inventory-list');
    if (invPanel) invPanel.classList.add('hidden');
  }

  const livingUsable = isModUsable('axiom.living_memory');
  const ragUsable = isModUsable('axiom.rag');
  _setVisible('#btn-open-memory', livingUsable);

  const turnUsable = isModUsable('axiom.turn');
  _setVisible('#btn-canonize', turnUsable);
  const canonLbl = document.querySelector('.canon-auto-label');
  if (canonLbl) canonLbl.style.display = turnUsable ? '' : 'none';

  // Settings modal tabs & controls
  const providersUsable = isModUsable('axiom.providers');
  _setVisible('#modal-settings .settings-tab-btn[data-target="settings-panel-llm"]', providersUsable);
  _setVisible('#modal-settings .settings-tab-btn[data-target="settings-panel-image"]', illusUsable);
  _setVisible('#modal-settings .settings-tab-btn[data-target="settings-panel-memory"]', livingUsable);
  // If the currently active settings tab was just hidden, switch to the first visible tab.
  const activeSettingsBtn = document.querySelector('#modal-settings .settings-tab-btn.active');
  if (activeSettingsBtn && activeSettingsBtn.style.display === 'none') {
    const firstVisible = Array.from(document.querySelectorAll('#modal-settings .settings-tab-btn'))
      .find(b => b.style.display !== 'none');
    if (firstVisible) firstVisible.click();
  }
  // Same for sidebar mini-tabs (timeline/inventory hidden while active).
  const activeMiniBtn = document.querySelector('.sidebar-mini-tabs .tab-btn.active');
  if (activeMiniBtn && activeMiniBtn.style.display === 'none') {
    const firstMini = Array.from(document.querySelectorAll('.sidebar-mini-tabs .tab-btn'))
      .find(b => b.style.display !== 'none');
    if (firstMini) firstMini.click();
  }
  const ragInput = document.getElementById('setting-rag-chunks');
  if (ragInput && ragInput.closest('.form-group')) {
    ragInput.closest('.form-group').style.display = ragUsable ? '' : 'none';
  }
  const chronInput = document.getElementById('setting-chronicler');
  if (chronInput && chronInput.closest('.form-group')) {
    chronInput.closest('.form-group').style.display = timeUsable ? '' : 'none';
  }

  // Creator Studio & Save Editor mod-gated controls
  const dynUsable = isModUsable('core.stat_dynamics');
  _setVisible('#stats-infer-btn', dynUsable);
  _setVisible('#edit-stat-reclassify-btn', dynUsable);
  _setVisible('#edit-save-tabs [data-save-tab="modifiers"]', dynUsable);
  _setVisible('.studio-tabs [data-target="studio-tab-events"]', timeUsable);
}

function updateHelpSystemVisibility() {
  const helpEnabled = isModUsable('axiom.help_system');
  ['btn-menu-explain', 'btn-menu-help-directory', 'btn-menu-tour', 'hub-learn-btn'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.style.display = helpEnabled ? '' : 'none';
  });
  applyDocTooltips();
}

function applyDocTooltips() {
  const helpEnabled = isModUsable('axiom.help_system');
  const on = helpEnabled && STATE.config && STATE.config.doc_tooltips_enabled !== false;
  document.querySelectorAll('[data-doc]').forEach(el => {
    const ref = el.getAttribute('data-doc') || '';
    const parts = ref.split('.');
    if (parts.length < 2) return;
    if (!on) {
      el.removeAttribute('title');
      return;
    }
    const title = tr(`doc_${parts[0]}_${parts[1]}_t`);
    const body = tr(`doc_${parts[0]}_${parts[1]}`);
    const text = [title, body].filter(s => s && s !== `doc_${parts[0]}_${parts[1]}_t` && s !== `doc_${parts[0]}_${parts[1]}`).join(' — ');
    if (text) el.title = text;
  });
}

async function checkSessionIntegrity() {
  try {
    const res = await fetch('/api/session/integrity');
    if (!res.ok) return;
    const data = await res.json();
    if (data.ok === false) {
      console.warn('State cache mismatch', data.mismatches);
      showStatus(tr('integrity_mismatch'));
    }
  } catch (err) {
    console.error(err);
  }
}

// ── Status Bar Helpers ──
// A message that must outlive the end of the generation (setGenerating(false)).
function showOutcome(msg) {
  STATE.outcomeMessage = msg;
  showStatus(msg);
}

function showStatus(msg) {
  document.getElementById('status-text').textContent = msg;
}

// ── Story Memory editor (facts / beliefs / mental models) ──
async function openMemoryEditor() {
  if (!STATE.activeSession) return uiAlert(tr('memory_browser_no_session'));
  STATE.memorySelectedId = null;
  showMemoryTab('story');
  openModal('modal-memory');
  await loadMemoryData();
}

function showMemoryTab(tab) {
  STATE.memoryTab = tab;
  document.querySelectorAll('#memory-tabs .settings-tab-btn').forEach(b => {
    b.classList.toggle('active', b.getAttribute('data-memory-tab') === tab);
  });
}

async function loadMemoryData() {
  try {
    const res = await fetch('/api/session/memory');
    if (!res.ok) return failed(await res.json().catch(() => ({})));
    STATE.memoryData = await res.json();
    renderMemoryList();
  } catch (err) {
    console.error(err);
  }
}

function renderMemoryList() {
  const root = document.getElementById('memory-list');
  if (!root) return;
  const data = STATE.memoryData || { facts: [], beliefs: [], mental_models: [] };
  const tab = STATE.memoryTab || 'models';
  document.getElementById('memory-add-fact-btn').hidden = tab !== 'facts';
  document.getElementById('memory-edit-btn').hidden = tab === 'story' || STATE.memorySelectedId == null;
  document.getElementById('memory-delete-btn').hidden = tab === 'story' || STATE.memorySelectedId == null;
  document.getElementById('memory-extract-btn').hidden = data.living === false;
  document.getElementById('memory-hint').textContent = tr(tab === 'story' ? 'web_mem_story_d' : 'web_mem_list_d');

  if (tab === 'story') {
    root.innerHTML = data.story
      ? `<div class="memory-story">${formatMarkdown(data.story)}</div>`
      : `<p class="empty-state">${escapeHtml(tr(data.living === false ? 'web_mem_off' : 'web_mem_story_none'))}</p>`;
    return;
  }

  let rows = [];
  if (tab === 'facts') {
    rows = (data.facts || []).map(f => ({
      id: f.fact_id,
      title: f.statement,
      meta: [tr('turn_fmt', { count: f.turn_id })].concat(f.entities || []).join(' · '),
    }));
  } else if (tab === 'beliefs') {
    rows = (data.beliefs || []).map(b => ({
      id: b.observation_id,
      title: b.statement,
      meta: `${b.subject || tr('memory_browser_world')} · ${tr('turn_fmt', { count: b.updated_turn_id })}`,
    }));
  } else {
    rows = (data.mental_models || []).map(m => ({
      id: m.model_id,
      title: m.summary,
      meta: `${m.subject || tr('memory_browser_world')} · ${tr('turn_fmt', { count: m.updated_turn_id })}`,
    }));
  }

  if (!rows.length) {
    const emptyKey = tab === 'facts'
      ? 'memory_browser_empty_facts'
      : (tab === 'beliefs' ? 'memory_browser_empty_beliefs' : 'memory_browser_empty_models');
    root.innerHTML = `<p class="empty-state">${escapeHtml(tr(emptyKey))}</p>`;
    return;
  }

  root.innerHTML = rows.map(r => {
    const sel = STATE.memorySelectedId === r.id ? ' selected' : '';
    const title = escapeHtml(r.title);
    const meta = escapeHtml(r.meta);
    return `<div class="memory-row${sel}" data-id="${r.id}" role="button" tabindex="0">
      <div class="memory-row-title">${title}</div>
      <div class="memory-row-meta">${meta}</div>
    </div>`;
  }).join('');

  root.querySelectorAll('.memory-row').forEach(el => {
    el.onclick = () => {
      STATE.memorySelectedId = Number(el.getAttribute('data-id'));
      renderMemoryList();
      root.querySelector('.memory-row.selected')?.focus();
    };
    el.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); el.click(); } };
  });
}


async function memoryMutate(path, body) {
  const res = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || data.disabled || data.error) {
    await failed(data);
    return null;
  }
  if (data.memory) {
    STATE.memoryData = data.memory;
    STATE.memorySelectedId = null;
    renderMemoryList();
  }
  return data;
}

async function memoryAddFact() {
  const statement = await uiPrompt(tr('memory_browser_col_fact'), '', { area: true });
  if (statement == null) return;
  const text = statement.trim();
  if (!text) return;
  await memoryMutate('/api/session/memory/fact', { action: 'create', statement: text });
}

async function memoryEditSelected() {
  if (STATE.memorySelectedId == null) {
    return;
  }
  const tab = STATE.memoryTab;
  const data = STATE.memoryData || {};
  if (tab === 'facts') {
    const f = (data.facts || []).find(x => x.fact_id === STATE.memorySelectedId);
    if (!f) return;
    const statement = await uiPrompt(tr('memory_browser_col_fact'), f.statement, { area: true });
    if (statement == null) return;
    await memoryMutate('/api/session/memory/fact', {
      action: 'update', fact_id: f.fact_id, statement: statement.trim(),
    });
  } else if (tab === 'beliefs') {
    const b = (data.beliefs || []).find(x => x.observation_id === STATE.memorySelectedId);
    if (!b) return;
    const statement = await uiPrompt(tr('memory_browser_col_belief'), b.statement, { area: true });
    if (statement == null) return;
    const subject = await uiPrompt(tr('memory_browser_col_subject'), b.subject || '', { empty: true });
    if (subject == null) return;
    await memoryMutate('/api/session/memory/belief', {
      action: 'update',
      observation_id: b.observation_id,
      statement: statement.trim(),
      subject: subject.trim(),
    });
  } else {
    const m = (data.mental_models || []).find(x => x.model_id === STATE.memorySelectedId);
    if (!m) return;
    const summary = await uiPrompt(tr('memory_browser_col_profile'), m.summary, { area: true });
    if (summary == null) return;
    const subject = await uiPrompt(tr('memory_browser_col_subject'), m.subject || '', { empty: true });
    if (subject == null) return;
    await memoryMutate('/api/session/memory/model', {
      action: 'update',
      model_id: m.model_id,
      summary: summary.trim(),
      subject: subject.trim(),
    });
  }
}

async function memoryDeleteSelected() {
  if (STATE.memorySelectedId == null) {
    return;
  }
  if (!(await uiConfirm(tr('memory_browser_delete_confirm'), tr('delete')))) return;
  const tab = STATE.memoryTab;
  if (tab === 'facts') {
    await memoryMutate('/api/session/memory/fact', {
      action: 'delete', fact_id: STATE.memorySelectedId,
    });
  } else if (tab === 'beliefs') {
    await memoryMutate('/api/session/memory/belief', {
      action: 'delete', observation_id: STATE.memorySelectedId,
    });
  } else {
    await memoryMutate('/api/session/memory/model', {
      action: 'delete', model_id: STATE.memorySelectedId,
    });
  }
}

async function memoryExtractNow() {
  if (!STATE.activeSession) return uiAlert(tr('memory_browser_no_session'));
  const btn = document.getElementById('memory-extract-btn');
  btn.disabled = true;
  showStatus(tr('memory_extracting'));
  document.getElementById('memory-hint').textContent = tr('memory_extracting');
  try {
    const res = await fetch('/api/session/memory/extract', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.status === 'error') return await failed(data);
    if (data.memory) {
      STATE.memoryData = data.memory;
      STATE.memorySelectedId = null;
      if ((data.facts_stored || 0) > 0) showMemoryTab('facts');  // where the news is
    }
    showToast(data.status === 'skipped' ? tr('web_mem_nothing_new') : tr('memory_extracted_fmt', { count: data.facts_stored || 0 }));
  } catch (err) {
    console.error(err);
    await failed(err);
  } finally {
    btn.disabled = false;
    renderMemoryList();
  }
}

function openLightbox(src) {
  const img = document.getElementById('lightbox-image');
  if (!img) return;
  img.src = src;
  openModal('modal-lightbox');
}

function showImagePlaceholder() {
  const existing = document.getElementById('image-placeholder-bubble');
  if (existing) existing.remove();
  const chatHistory = document.getElementById('chat-history');
  if (!chatHistory) return;
  const bubble = document.createElement('div');
  bubble.id = 'image-placeholder-bubble';
  bubble.className = 'chat-bubble system';
  bubble.textContent = tr('generating_image') || 'Generating illustration…';
  chatHistory.appendChild(bubble);
  chatHistory.scrollTop = chatHistory.scrollHeight;
}

async function openCheckpointDialog() {
  if (!STATE.activeSession || STATE.isGenerating) return;
  const now = STATE.activeSession.turn_id || 0;
  let turns = [];
  try {
    const res = await fetch('/api/session/checkpoints');
    if (res.ok) turns = (await res.json()).map(Number);
  } catch (err) {
    console.error(err);
    return;
  }
  if (!turns.length) turns = Array.from({ length: now + 1 }, (_, i) => i);
  turns = turns.filter(t => t < now).sort((a, b) => b - a);
  // Each turn is known by what the player did.
  const said = {};
  (STATE.activeSession.history || []).forEach(ev => {
    if (ev.event_type !== 'user_input' || ev.turn_id in said) return;  // the first one: the others come from mods
    const text = (ev.payload && ev.payload.text) || (typeof ev.payload === 'string' ? ev.payload : '');
    said[ev.turn_id] = ev.shortcut ? tr(SHORTCUTS[ev.shortcut]) : text;
  });
  const list = document.getElementById('checkpoint-list');
  list.innerHTML = '';
  STATE.pendingCheckpointTurn = turns.length ? turns[0] : null;
  document.getElementById('checkpoint-apply-btn').disabled = !turns.length;
  if (!turns.length) list.innerHTML = `<li class="empty-state">${escapeHtml(tr('web_no_turn_yet'))}</li>`;
  turns.forEach((turn, i) => {
    const li = document.createElement('li');
    li.className = 'checkpoint-item' + (i === 0 ? ' selected' : '');
    li.tabIndex = 0;
    li.innerHTML = `<div class="save-name">${escapeHtml(tr('turn_fmt', { count: turn }))}</div>
      <div class="save-meta clamp">${escapeHtml(turn === 0 ? tr('web_story_start') : (said[turn] || ''))}</div>`;
    li.onclick = () => {
      list.querySelectorAll('.checkpoint-item').forEach(el => el.classList.toggle('selected', el === li));
      STATE.pendingCheckpointTurn = turn;
    };
    li.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); li.click(); } };
    list.appendChild(li);
  });
  openModal('modal-checkpoints');
}

async function applyCheckpointRewind() {
  if (STATE.pendingCheckpointTurn == null) return;
  if (await rewindTo(STATE.pendingCheckpointTurn)) closeAllModals();
}

// One click back; the action is put back in the writing box, to be said otherwise.
async function undoLastTurn() {
  const turn = STATE.activeSession && STATE.activeSession.turn_id;
  if (!turn) return;
  const last = (STATE.activeSession.history || []).filter(ev => ev.event_type === 'user_input' && ev.turn_id === turn)[0];  // then those added by mods
  const text = last && last.payload && last.payload.text;
  if (!(await rewindTo(turn - 1, tr('web_undo_q')))) return;
  const input = document.getElementById('chat-input');
  if (text && !last.shortcut && !input.value) input.value = text;
  fitInput();
}

// Resolves to true when the game went back.
async function rewindTo(turn, question) {
  if (STATE.isGenerating) return false;
  if (!(await uiConfirm(question || tr('web_go_back_q', { turn }), tr('web_go_back_ok')))) return false;
  showStatus(tr('web_loading'));
  try {
    const res = await fetch('/api/session/rewind', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target_turn_id: turn })
    });
    if (!res.ok) {
      await failed(await res.json().catch(() => ({})));
      return false;
    }
    forgetChanges(turn + 1);
    STATE.activeSession = Object.assign({}, STATE.activeSession, await res.json());
    rebuildChatFromHistory();
    await refreshTabletopState();
    const chat = document.getElementById('chat-history');
    chat.scrollTop = chat.scrollHeight;
    showToast(tr('web_went_back', { turn }));
    if (STATE.activeSession.backup_failed) await uiAlert(tr('rewind_backup_failed'));
    return true;
  } catch (err) {
    console.error(err);
    return false;
  }
}

async function runCanonize(preview) {
  if (!STATE.activeSession || STATE.isGenerating) return;
  showToast(tr('web_canonize_working'));
  try {
    const res = await fetch('/api/session/canonize', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ preview: !!preview })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      await failed(data);
      return;
    }
    if (data.applied) {
      showToast(tr('web_done'));
      return;
    }
    if (!data.diff && !(data.diffs && data.diffs.length)) {
      showToast(tr('web_canonize_none'));
      return;
    }
    STATE.canonPreview = data;
    renderCanonizePicker(data);
    openModal('modal-canonize');
    showStatus(tr('ready'));
  } catch (err) {
    console.error(err);
    await failed(err);
  }
}

function renderCanonizePicker(data) {
  const box = document.getElementById('canonize-picks');
  if (!box) return;
  box.innerHTML = '';
  const lore = data.lore_entries || [];
  const ents = data.entities || [];
  if (!lore.length && !ents.length) {
    box.innerHTML = `<p class="empty-state">${escapeHtml(tr('web_canonize_none'))}</p>`;
  }
  lore.forEach((entry, i) => {
    const id = `canon-lore-${i}`;
    const wrap = document.createElement('label');
    wrap.className = 'canon-pick';
    wrap.innerHTML = `
      <input type="checkbox" id="${id}" data-kind="lore" data-idx="${i}" checked>
      <div>
        <strong>${escapeHtml(entry.name || '—')}</strong>
        <span class="save-meta"> ${escapeHtml(entry.category || tr('lore_general'))}${entry.keywords ? ' · ' + escapeHtml(entry.keywords) : ''}</span>
        <div class="canon-pick-body">${escapeHtml(entry.content || '')}</div>
      </div>
    `;
    box.appendChild(wrap);
  });
  ents.forEach((ent, i) => {
    const id = `canon-ent-${i}`;
    const wrap = document.createElement('label');
    wrap.className = 'canon-pick';
    wrap.innerHTML = `
      <input type="checkbox" id="${id}" data-kind="entity" data-idx="${i}" checked>
      <div>
        <strong>${escapeHtml(ent.name || '—')}</strong>
        <span class="save-meta"> ${escapeHtml(ent.entity_type || 'npc')}</span>
        <div class="canon-pick-body">${escapeHtml(ent.description || '')}</div>
      </div>
    `;
    box.appendChild(wrap);
  });
  const raw = data.diff || (data.diffs || []).map(d => d.diff || '').join('\n\n');
  renderColoredDiff(document.getElementById('canonize-diff'), raw);
}

async function applyCanonizeSelection() {
  if (!STATE.canonPreview) return;
  const lore = [];
  const entities = [];
  document.querySelectorAll('#canonize-picks input[type="checkbox"]:checked').forEach(cb => {
    const idx = parseInt(cb.getAttribute('data-idx'), 10);
    const kind = cb.getAttribute('data-kind');
    if (kind === 'lore' && STATE.canonPreview.lore_entries[idx]) {
      lore.push(STATE.canonPreview.lore_entries[idx]);
    }
    if (kind === 'entity' && STATE.canonPreview.entities[idx]) {
      entities.push(STATE.canonPreview.entities[idx]);
    }
  });
  if (!lore.length && !entities.length) {
    return uiAlert(tr('web_tick_one'));
  }
  const scopeEl = document.querySelector('input[name="canon-scope"]:checked');
  const scope = (scopeEl && scopeEl.value) || 'save';
  showStatus(tr('web_saving'));
  try {
    const res = await fetch('/api/session/canonize/apply', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ lore_entries: lore, entities, scope })
    });
    const data = await res.json().catch(() => ({}));
    STATE.canonPreview = null;
    if (!res.ok) {
      await failed(data);
      return;
    }
    closeAllModals();
    showToast(tr('web_done'));
  } catch (err) {
    console.error(err);
    await failed(err);
  }
}

// The models the AI typed in the form offers (saved or not).
async function openModelBrowser() {
  stashAiFields();
  STATE.models = null;
  document.getElementById('model-search').value = '';
  renderModelList();
  openModal('modal-models');
  document.querySelectorAll('#modal-models .modal-close').forEach(b => { b.onclick = () => openModal('modal-settings'); });
  try {
    const res = await fetch('/api/models', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config: STATE.config })
    });
    const data = await res.json().catch(() => ({}));
    STATE.models = data.models || [];
    STATE.modelsError = data.error || '';
  } catch (err) {
    STATE.models = [];
  }
  renderModelList();
}

function renderModelList() {
  const list = document.getElementById('model-list');
  if (!STATE.models) {
    list.innerHTML = `<li class="empty-state">${escapeHtml(tr('loading_models'))}</li>`;
    return;
  }
  const wanted = document.getElementById('model-search').value.trim().toLowerCase();
  const models = STATE.models.filter(m => m.toLowerCase().includes(wanted)).sort();
  list.innerHTML = '';
  if (!models.length) {
    const why = STATE.modelsError ? explainError(STATE.modelsError).text : tr('web_ai_no_models');
    list.innerHTML = `<li class="empty-state">${escapeHtml(wanted ? '—' : why)}</li>`;
    return;
  }
  models.forEach(mid => {
    const li = document.createElement('li');
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'checkpoint-item w-100';
    btn.textContent = mid;
    btn.onclick = () => {
      const local = isLocalAi(document.getElementById('setting-llm-backend').value);
      document.getElementById(local ? 'setting-universal-model' : 'setting-cloud-model').value = mid;
      openModal('modal-settings');
    };
    li.appendChild(btn);
    list.appendChild(li);
  });
}

async function saveUniverseParams() {
  const uni = STATE.selectedUniversePath || null;
  const temp = parseFloat(document.getElementById('setting-univ-temp').value);
  const topP = parseFloat(document.getElementById('setting-univ-top-p').value);
  try {
    const res = await fetch('/api/universe/params', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        universe_path: uni,
        llm_temperature: temp,
        llm_top_p: topP,
      })
    });
    if (res.ok) showToast(tr('web_saved'));
    else await failed(await res.json().catch(() => ({})));
  } catch (err) {
    console.error(err);
  }
}

// ── Structured save editor ──
function switchSaveEditTab(tab) {
  document.querySelectorAll('#edit-save-tabs .tab-btn').forEach(b => {
    b.classList.toggle('active', b.getAttribute('data-save-tab') === tab);
  });
  ['entities', 'inventory', 'lore', 'modifiers', 'toml'].forEach(name => {
    const panel = document.getElementById(`edit-save-panel-${name}`);
    if (panel) panel.classList.toggle('hidden', name !== tab);
  });
}

function lookupEntityStat(stats, def) {
  const empty = { key: (def && def.stat_id) || '', value: '' };
  if (!stats || !def) return empty;
  if (stats[def.stat_id] != null) return { key: def.stat_id, value: stats[def.stat_id] };
  if (def.name && stats[def.name] != null) return { key: def.name, value: stats[def.name] };
  const wantId = String(def.stat_id || '').toLowerCase();
  const wantName = String(def.name || '').toLowerCase();
  for (const k of Object.keys(stats)) {
    const lk = String(k).toLowerCase();
    if (lk === wantId || (wantName && lk === wantName)) return { key: k, value: stats[k] };
  }
  return empty;
}

function statAppliesToSaveEntity(def, typeId) {
  const links = def.applies_to || [];
  if (!links.length) return true;
  return links.includes(typeId);
}

function renderSaveEntityList() {
  const box = document.getElementById('edit-save-entity-list');
  if (!box || !STATE.editingSaveState) return;
  box.innerHTML = '';
  (STATE.editingSaveState.entities || []).forEach(ent => {
    const row = document.createElement('button');
    row.type = 'button';
    row.className = 'edit-save-entity-btn' + (STATE.editingSaveEntityId === ent.entity_id ? ' active' : '');
    row.innerHTML = `<strong>${escapeHtml(ent.name || ent.entity_id)}</strong><span class="save-meta">${escapeHtml(typeName({ type_id: ent.entity_type }))}</span>`;
    row.onclick = () => {
      STATE.editingSaveEntityId = ent.entity_id;
      renderSaveEntityList();
      renderSaveEntityStats();
    };
    box.appendChild(row);
  });
}

function renderSaveEntityStats() {
  const grid = document.getElementById('edit-save-entity-stats');
  const header = document.getElementById('edit-save-entity-header');
  const st = STATE.editingSaveState;
  if (!grid || !st) return;
  const ent = (st.entities || []).find(e => e.entity_id === STATE.editingSaveEntityId);
  if (!ent) {
    header.textContent = '';
    grid.innerHTML = '';
    return;
  }
  header.textContent = ent.name;
  grid.innerHTML = '';
  const defs = st.stat_definitions || [];
  const shown = defs.filter(d => statAppliesToSaveEntity(d, ent.entity_type));
  const keys = new Set(shown.map(d => d.stat_id));
  Object.keys(ent.stats || {}).forEach(k => { if (!String(k).startsWith('__')) keys.add(k); });
  const rows = shown.length ? shown : Object.keys(ent.stats || {}).map(k => ({ stat_id: k, name: k, value_type: 'categorical' }));
  rows.forEach(def => {
    if (shown.length && !statAppliesToSaveEntity(def, ent.entity_type) && !(def.stat_id in (ent.stats || {}))) return;
    const wrap = document.createElement('div');
    wrap.className = 'form-group';
    const found = lookupEntityStat(ent.stats, def);
    const val = found.value != null ? found.value : '';
    wrap.innerHTML = `<label>${escapeHtml(def.name || def.stat_id)}</label><input type="text" aria-label="${escapeHtml(def.name || def.stat_id)}" value="${escapeHtml(fmtNum(val))}">`;
    wrap.querySelector('input').onchange = (e) => {
      if (!ent.stats) ent.stats = {};
      const writeKey = found.key || def.stat_id;
      if (writeKey !== def.stat_id && def.stat_id in ent.stats) delete ent.stats[def.stat_id];
      ent.stats[writeKey] = e.target.value;
    };
    grid.appendChild(wrap);
  });
  if (!rows.length) {
    grid.innerHTML = `<span class="save-meta">${escapeHtml(tr('web_no_stats'))}</span>`;
  }
}

function fillSaveModifierSelects() {
  const entSel = document.getElementById('edit-mod-entity');
  const statSel = document.getElementById('edit-mod-stat');
  if (!entSel || !statSel || !STATE.editingSaveState) return;
  const st = STATE.editingSaveState;
  const prevEnt = entSel.value;
  const prevStat = statSel.value;
  entSel.innerHTML = '';
  (st.entities || []).forEach(e => {
    const opt = document.createElement('option');
    opt.value = e.entity_id;
    opt.textContent = e.name || e.entity_id;
    entSel.appendChild(opt);
  });
  if ([...entSel.options].some(o => o.value === prevEnt)) entSel.value = prevEnt;
  const ent = (st.entities || []).find(e => e.entity_id === entSel.value);
  statSel.innerHTML = '';
  const defs = st.stat_definitions || [];
  const shown = defs.filter(d => !ent || statAppliesToSaveEntity(d, ent.entity_type));
  (shown.length ? shown : defs).forEach(d => {
    const opt = document.createElement('option');
    opt.value = d.name || d.stat_id;
    opt.textContent = d.name || d.stat_id;
    statSel.appendChild(opt);
  });
  if ([...statSel.options].some(o => o.value === prevStat)) statSel.value = prevStat;
}

function renderSaveModifiers() {
  const box = document.getElementById('edit-save-modifiers-list');
  if (!box || !STATE.editingSaveState) return;
  fillSaveModifierSelects();
  const items = STATE.editingSaveState.modifiers || [];
  box.innerHTML = '';
  if (!items.length) {
    box.innerHTML = `<p class="empty-state">${escapeHtml(tr('web_cr_none'))}</p>`;
    return;
  }
  items.forEach((m, idx) => {
    const row = document.createElement('div');
    row.className = 'inv-row';
    const name = (STATE.editingSaveNames || {})[m.entity_id] || m.entity_id;
    const sign = Number(m.delta) >= 0 ? '+' : '';
    row.innerHTML = `<span>${escapeHtml(name)} · ${escapeHtml(m.stat_key)} ${sign}${escapeHtml(fmtNum(m.delta))}</span><span class="save-meta">${escapeHtml(showMinutes(m.minutes_remaining))}</span>`;
    const del = document.createElement('button');
    del.type = 'button';
    del.className = 'btn-table-del';
    del.textContent = '×';
    del.onclick = () => {
      STATE.editingSaveState.modifiers.splice(idx, 1);
      renderSaveModifiers();
    };
    row.appendChild(del);
    box.appendChild(row);
  });
}

function addSaveModifier() {
  if (!STATE.editingSaveState) return;
  const entityId = document.getElementById('edit-mod-entity').value;
  const statKey = document.getElementById('edit-mod-stat').value;
  const delta = parseFloat(document.getElementById('edit-mod-delta').value);
  const minutes = parseInt(document.getElementById('edit-mod-minutes').value, 10);
  if (!entityId || !statKey || Number.isNaN(delta) || !minutes || minutes < 1) return;
  if (!STATE.editingSaveState.modifiers) STATE.editingSaveState.modifiers = [];
  STATE.editingSaveState.modifiers.push({
    entity_id: entityId,
    stat_key: statKey,
    delta,
    minutes_remaining: minutes,
  });
  renderSaveModifiers();
}

function saveInvHolderLabel(it) {
  const names = STATE.editingSaveNames || {};
  if (it.holder_kind !== 'instance') return escapeHtml(names[it.holder_id] || it.holder_id);
  const parent = (STATE.editingSaveState.inventory || []).find(x => x.instance_id === it.holder_id);
  return escapeHtml(tr('web_in', { name: parent ? (parent.name || parent.item_id) : it.holder_id }));
}

function renderSaveInventory() {
  const box = document.getElementById('edit-save-inventory-tree');
  const holderSel = document.getElementById('edit-inv-holder');
  if (!box || !STATE.editingSaveState) return;
  const items = STATE.editingSaveState.inventory || [];
  box.innerHTML = '';
  if (!items.length) {
    box.innerHTML = `<p class="empty-state">${escapeHtml(tr('web_cr_none'))}</p>`;
  }
  items.forEach((it, idx) => {
    const row = document.createElement('div');
    row.className = 'inv-row';
    const label = `${escapeHtml(it.name || it.item_id)}`;
    row.innerHTML = `<span>${label}</span><span class="save-meta">${saveInvHolderLabel(it)}</span>
      <input type="number" min="1" value="${it.quantity || 1}" style="width:64px;">
      <button type="button" class="btn-table-del">&times;</button>`;
    row.querySelector('input').onchange = (e) => { it.quantity = parseInt(e.target.value, 10) || 1; };
    row.querySelector('button').onclick = () => {
      STATE.editingSaveState.inventory.splice(idx, 1);
      renderSaveInventory();
    };
    box.appendChild(row);
  });
  if (holderSel) {
    holderSel.innerHTML = '';
    (STATE.editingSaveState.entities || []).forEach(e => {
      const o = document.createElement('option');
      o.value = `entity:${e.entity_id}`;
      o.textContent = e.name;
      holderSel.appendChild(o);
    });
    items.filter(i => i.is_container).forEach(i => {
      const o = document.createElement('option');
      o.value = `instance:${i.instance_id}`;
      o.textContent = tr('web_in', { name: i.name || i.item_id });
      holderSel.appendChild(o);
    });
  }
}

function renderSaveLore() {
  const box = document.getElementById('edit-save-lore-list');
  if (!box || !STATE.editingSaveState) return;
  box.innerHTML = '';
  (STATE.editingSaveState.session_lore || []).forEach((entry, idx) => {
    const card = document.createElement('div');
    card.className = 'lore-edit-card';
    const emptyKw = !(entry.keywords || '').trim();
    card.innerHTML = `
      <div class="form-group"><label>${escapeHtml(tr('web_col_name'))}</label><input data-k="name" value="${escapeHtml(entry.name || '')}"></div>
      <div class="form-group"><label>${escapeHtml(tr('web_cr_category'))}</label><input data-k="category" value="${escapeHtml(entry.category || '')}"></div>
      <div class="form-group"><label>${escapeHtml(tr('web_cr_keywords'))}</label>
        <input data-k="keywords" value="${escapeHtml(entry.keywords || '')}" placeholder="${escapeHtml(tr('web_cr_keywords_ph'))}" class="${emptyKw ? 'warn-empty' : ''}"></div>
      <div class="form-group"><label>${escapeHtml(tr('web_cr_content'))}</label><textarea data-k="content" rows="3">${escapeHtml(entry.content || '')}</textarea></div>
      <button type="button" class="btn-table-del">${escapeHtml(tr('remove'))}</button>`;
    card.querySelectorAll('input, textarea').forEach(el => {
      el.onchange = () => { entry[el.getAttribute('data-k')] = el.value; };
    });
    card.querySelector('button').onclick = () => {
      STATE.editingSaveState.session_lore.splice(idx, 1);
      renderSaveLore();
    };
    box.appendChild(card);
  });
}

async function editSave(universePath, saveId, dbPath) {
  showStatus(tr('web_loading'));
  try {
    const q = new URLSearchParams({ save_id: saveId || '' });
    if (universePath) q.set('universe', universePath);
    if (dbPath) q.set('db', dbPath);
    const res = await fetch(`/api/saves/state?${q.toString()}`);
    if (!res.ok) {
      return await failed(await res.json().catch(() => ({})));
    }
    const data = await res.json();
    STATE.editingSaveUniversePath = universePath;
    STATE.editingSaveId = saveId;
    STATE.editingSaveDbPath = dbPath || data.db_path || '';
    STATE.editingSaveState = data;
    // The player first: it is mostly them one corrects.
    (data.entities || []).sort((x, y) => (y.entity_type === 'player') - (x.entity_type === 'player'));
    STATE.editingSaveEntityId = (data.entities && data.entities[0] && data.entities[0].entity_id) || null;
    STATE.editingSaveNames = {};
    (data.entities || []).forEach(e => { STATE.editingSaveNames[e.entity_id] = e.name; });

    const tomlRes = await fetch(`/api/saves/export?universe=${encodeURIComponent(universePath)}&save_id=${encodeURIComponent(saveId)}`);
    if (tomlRes.ok) {
      const t = await tomlRes.json();
      STATE.editingSaveOriginalToml = t.toml;
      document.getElementById('edit-save-toml-textarea').value = t.toml || '';
    }

    switchSaveEditTab('entities');
    renderSaveEntityList();
    renderSaveEntityStats();
    renderSaveInventory();
    renderSaveLore();
    renderSaveModifiers();
    STATE.editingSaveOpened = JSON.stringify(STATE.editingSaveState);
    openModal('modal-edit-save');
    showStatus(tr('ready'));
  } catch (err) {
    console.error(err);
    await failed(err);
  }
}

async function submitSaveEdit() {
  showStatus(tr('web_saving'));
  try {
    const editedToml = document.getElementById('edit-save-toml-textarea').value;
    const textChanged = editedToml !== (STATE.editingSaveOriginalToml || '');
    const formChanged = JSON.stringify(STATE.editingSaveState) !== STATE.editingSaveOpened;
    if (!textChanged && !formChanged) {
      closeAllModals();
      return showToast(tr('save_edit_nochange_msg'));
    }
    // Both were used: the form first, then what differs in the text.
    if (formChanged && !(await postSaveForm(!textChanged))) return;
    if (textChanged) {
      const res = await fetch('/api/saves/edit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          universe_path: STATE.editingSaveUniversePath,
          save_id: STATE.editingSaveId,
          original_toml: STATE.editingSaveOriginalToml || '',
          edited_toml: editedToml
        })
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        closeAllModals();
        await refreshHub();
        await loadSetupSaves();
        showToast(data.status === 'no_change' ? tr('save_edit_nochange_msg') : tr('web_saved'));
      } else {
        await failed(data);
      }
    }
  } catch (err) {
    console.error(err);
    await failed(err);
  }
}

// What was changed in the lists. True when it is saved.
async function postSaveForm(last) {
  try {
    const st = STATE.editingSaveState || {};
    const entities = {};
    (st.entities || []).forEach(e => { entities[e.entity_id] = e.stats || {}; });
    const res = await fetch('/api/saves/state', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        universe_path: STATE.editingSaveUniversePath,
        save_id: STATE.editingSaveId,
        db_path: STATE.editingSaveDbPath || '',
        entities,
        inventory: st.inventory || [],
        session_lore: st.session_lore || [],
        modifiers: st.modifiers || []
      })
    });
    if (!res.ok) {
      await failed(await res.json().catch(() => ({})));
      return false;
    }
    if (last) {
      closeAllModals();
      await refreshHub();
      await loadSetupSaves();
      showToast(tr('web_saved'));
    }
    STATE.editingSaveOpened = JSON.stringify(STATE.editingSaveState);
    return true;
  } catch (err) {
    console.error(err);
    await failed(err);
    return false;
  }
}

// ── Help System & Multiplayer Registries ──
// What the help explains and what the tutorials show come from the help mod (/api/help).
let HELP_PAGES = {}, TUTORIALS = {}, TUTORIALS_DONE = [];

async function loadHelp() {
  try {
    const help = await (await fetch('/api/help')).json();
    [HELP_PAGES, TUTORIALS, TUTORIALS_DONE] = [help.pages, help.tutorials, help.done];
  } catch (err) {
    console.error(err);
  }
}

// ── Tutorials: the list, then a card in a corner that leads to the right screen and
// surrounds the button in question. Nothing is locked meanwhile. ──
const TUTO_SHOWN = {
  'app.menu': '.menu-bar .menu-left',
  'hub.resume': '.save-item .play-save-btn',
  'hub.card_menu': '.universe-card .card-head .menu-btn',
  'hub.card_saves': '.universe-card .all-saves-btn',
  'settings.pages': '#modal-settings .settings-tabs',
  'settings.test_connection': '#settings-test-btn',
  'settings.language': '#setting-language',
  'settings.basic_prompt': '#setting-basic-prompt',
  'tabletop.chat_input': '#chat-input',
  'tabletop.sidebar_stats': '.sidebar-left',
  'tabletop.travel': '#tabletop-travel-options',
  'tabletop.changes': '.turn-changes',
  'tabletop.undo': '#btn-undo-turn',
  'creator.pages': '#view-creator .studio-tabs',
  'creator_meta.world_lore': '#meta-global-lore',
  'creator.check': '#creator-check-btn',
  'mods.list': '#mods-list',
  'mods.install': '#mods-install-btn',
  'mods.change': '#mods-change-btn',
  'make.prompt': '#mod-gen-prompt',
  'make.go': '#mod-gen-btn',
};
const TUTO_SETTINGS = { ai: 'llm', story: 'general' };  // the other pages have the same name

function openTutorials() {
  closeTutorial();
  const list = document.getElementById('tutorials-list');
  list.innerHTML = Object.entries(TUTORIALS).map(([name, steps]) => `
    <button type="button" class="tuto-choice" data-tutorial="${name}">
      <strong>${TUTORIALS_DONE.includes(name) ? '✓ ' : ''}${escapeHtml(tr(`tuto_${name}_t`))}</strong>
      <span class="save-meta">${escapeHtml(tr('tuto_steps', { count: steps.length }))}</span>
      <span class="about">${escapeHtml(tr(`tuto_${name}_d`))}</span>
    </button>`).join('');
  list.querySelectorAll('button').forEach(b => {
    b.onclick = () => { closeAllModals(); showTutorial(b.dataset.tutorial, 0); };
  });
  openModal('modal-tutorials');
}

const tutorialStep = () => STATE.tutorial && TUTORIALS[STATE.tutorial.name][STATE.tutorial.index];
// "[[key]]": the words written on that button.
const tutorialText = (key) => tr(key).replace(/\[\[(\w+)\]\]/g, (_, k) => tr(k === 'test_connection' ? 'web_ai_test' : k).replace(/&/g, '').replace(/[….:： ]+$/, ''));

function showTutorial(name, index) {
  STATE.tutorial = { name, index };
  const steps = TUTORIALS[name], step = steps[index][0];
  document.getElementById('tuto-where').textContent =
    `${tr(`tuto_${name}_t`)} · ${tr('tour_step_fmt', { current: index + 1, total: steps.length })}`;
  document.getElementById('tuto-title').textContent = tr(`tuto_${name}_${step}_t`);
  document.getElementById('tuto-text').textContent = tutorialText(`tuto_${name}_${step}`);
  document.getElementById('tuto-back').disabled = !index;
  document.getElementById('tuto-next').textContent = tr(index === steps.length - 1 ? 'tour_finish' : 'tour_next');
  document.getElementById('tuto-card').hidden = false;
  clearInterval(STATE.tutorialTimer);
  STATE.tutorialTimer = setInterval(followTutorial, 150);
  followTutorial(true);
}

function closeTutorial() {
  clearInterval(STATE.tutorialTimer);
  STATE.tutorial = null;
  document.getElementById('tuto-card').hidden = document.getElementById('tuto-ring').hidden = true;
}

function screenNow() {
  const modal = document.querySelector('.modal-overlay.show');
  if (modal && modal.id === 'modal-settings') {
    const tab = document.querySelector('#modal-settings .settings-tab-btn.active');
    return `settings:${tab ? tab.dataset.target.replace('settings-panel-', '') : ''}`;
  }
  if (modal && modal.id === 'modal-mods') return document.querySelector('[data-mods-tab="generate"]').classList.contains('active') ? 'make' : 'mods';
  if (modal) return '';
  const view = document.querySelector('.screen-view.active').id.replace('view-', '');
  if (view !== 'creator') return view;
  const tab = document.querySelector('#view-creator .studio-tabs .tab-btn.active');
  return `creator:${tab ? tab.dataset.target.replace('studio-tab-', '') : ''}`;
}

const screenOnSite = (screen) => {
  const [kind, page] = screen.split(':');
  return kind === 'settings' ? `settings:${TUTO_SETTINGS[page] || page}` : screen;
};

async function showScreenOfTutorial() {
  const [kind, page] = screenOnSite(tutorialStep()[1]).split(':');
  if (kind === 'settings') return openSettings(`settings-panel-${page}`);
  if (kind === 'mods' || kind === 'make') {
    await openModsManager();
    document.querySelector(`[data-mods-tab="${kind === 'make' ? 'generate' : 'installed'}"]`).click();
    return;
  }
  await leaveModal();
  if (document.querySelector('.modal-overlay.show')) return;
  const worlds = STATE.universes.slice().sort((a, b) => lastPlayed(b).localeCompare(lastPlayed(a)) || a.name.localeCompare(b.name));
  if (kind === 'hub') return goHome();
  if (kind === 'tabletop') {
    const world = worlds.find(u => (u.saves || []).length);
    const save = world && world.saves.slice().sort((a, b) => String(b.last_updated).localeCompare(String(a.last_updated)))[0];
    if (save) await startSession(world.path, save.save_id, save.difficulty);
    else document.getElementById('tuto-text').textContent = tr('tuto_none');
    return;
  }
  if (!worlds.length || !(await leaveCreator())) return;
  if (kind === 'setup') return loadSetupView(worlds[0].path, 'story');
  if (!document.getElementById('view-creator').classList.contains('active')) await openCreatorStudio(worlds[0].path);
  document.querySelector(`#view-creator .studio-tabs [data-target="studio-tab-${page}"]`)?.click();
}

function followTutorial(first) {
  if (!STATE.tutorial) return;
  const [, screen, ref] = tutorialStep();
  const there = screenNow() === screenOnSite(screen);
  document.getElementById('tuto-show').hidden = there;
  const ring = document.getElementById('tuto-ring'), card = document.getElementById('tuto-card');
  const shown = there && ref ? [...document.querySelectorAll(TUTO_SHOWN[ref] || `[data-doc="${ref}"]`)].find(el => el.offsetParent) : null;
  ring.hidden = !shown;
  let box = null;
  if (shown) {
    if (first === true || STATE.tutorial.seen !== shown) shown.scrollIntoView({ block: 'nearest' });
    STATE.tutorial.seen = shown;
    box = shown.getBoundingClientRect();
    Object.assign(ring.style, { left: `${box.left - 6}px`, top: `${box.top - 6}px`, width: `${box.width + 12}px`, height: `${box.height + 12}px` });
  }
  // Bottom left (the buttons that confirm are on the right), or the first corner where the
  // card does not hide what it speaks of.
  const w = card.offsetWidth, h = card.offsetHeight, right = innerWidth - w - 16, down = innerHeight - h - 40;
  const hides = ([x, y]) => box && x < box.right + 12 && x + w > box.left - 12 && y < box.bottom + 12 && y + h > box.top - 12;
  const [x, y] = [[16, down], [right, 56], [16, 56], [right, down]].find(c => !hides(c)) || [16, down];
  Object.assign(card.style, { left: `${Math.max(8, x)}px`, top: `${Math.max(8, y)}px` });
}

function setupTutorials() {
  const byId = (id) => document.getElementById(id);
  byId('tuto-close').onclick = closeTutorial;
  byId('tuto-list').onclick = openTutorials;
  byId('tuto-show').onclick = showScreenOfTutorial;
  byId('tuto-back').onclick = () => showTutorial(STATE.tutorial.name, STATE.tutorial.index - 1);
  byId('tuto-next').onclick = () => {
    const { name, index } = STATE.tutorial;
    if (index < TUTORIALS[name].length - 1) return showTutorial(name, index + 1);
    if (!TUTORIALS_DONE.includes(name)) TUTORIALS_DONE.push(name);
    fetch('/api/help/done', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) }).catch(() => {});
    openTutorials();
  };
  byId('btn-menu-tour').onclick = openTutorials;
  byId('hub-learn-btn').onclick = openTutorials;
}

function getCurrentHelpPage() {
  const visible = document.querySelector('.screen-view.active');
  if (!visible) return 'hub';
  const id = visible.id;
  if (id === 'view-hub') return 'hub';
  if (id === 'view-setup') return 'setup';
  if (id === 'view-tabletop') return 'tabletop';
  if (id === 'view-creator') {
    const activeTab = document.querySelector('.studio-tab-panel.active');
    if (activeTab) {
      const tabId = activeTab.id;
      if (tabId === 'studio-tab-meta') return 'creator_meta';
      const pageKey = tabId.replace('studio-tab-', 'creator_');
      if (HELP_PAGES[pageKey] && HELP_PAGES[pageKey].length > 0) {
        return pageKey;
      }
    }
    return 'creator';
  }
  return 'hub';
}

function explainCurrentPage() {
  const page = getCurrentHelpPage();
  const titleKey = `doc_page_${page}_t`;
  const introKey = `doc_page_${page}`;
  
  let html = `<p style="font-weight: 500; margin-bottom: 16px;">${tr(introKey) || ''}</p>`;
  
  const elements = HELP_PAGES[page] || [];
  if (elements.length > 0) {
    html += `<div style="display: flex; flex-direction: column; gap: 12px;">`;
    elements.forEach(el => {
      const elTitleKey = `doc_${page}_${el}_t`;
      const elBodyKey = `doc_${page}_${el}`;
      
      html += `<div style="background-color: var(--crust); border: 1px solid var(--surface0); border-radius: var(--border-radius); padding: 12px;">`;
      html += `<strong style="color: var(--lavender); display: block; margin-bottom: 4px;">${tr(elTitleKey) || el}</strong>`;
      html += `<span style="display: block; color: var(--text);">${tr(elBodyKey) || ''}</span>`;
      
      html += `</div>`;
    });
    html += `</div>`;
  }
  
  document.getElementById('explain-title').textContent = tr(titleKey) || 'Help';
  document.getElementById('explain-body').innerHTML = html;
  
  openModal('modal-explain');
}

function renderHelpDirectory(searchQuery = '') {
  const container = document.getElementById('help-directory-list');
  container.innerHTML = '';
  
  const query = searchQuery.toLowerCase().trim();
  
  for (const [page, elements] of Object.entries(HELP_PAGES)) {
    const pageTitle = tr(`doc_page_${page}_t`) || page;
    const pageIntro = tr(`doc_page_${page}`) || '';
    
    const matchedElements = elements.filter(el => {
      const elTitle = (tr(`doc_${page}_${el}_t`) || '').toLowerCase();
      const elBody = (tr(`doc_${page}_${el}`) || '').toLowerCase();
      return elTitle.includes(query) || elBody.includes(query);
    });
    
    const pageTitleMatched = pageTitle.toLowerCase().includes(query) || pageIntro.toLowerCase().includes(query);
    
    if (query && !pageTitleMatched && matchedElements.length === 0) {
      continue;
    }
    
    const section = document.createElement('div');
    section.style.marginBottom = '8px';
    section.innerHTML = `
      <h3 style="color: var(--blue); border-bottom: 1px solid var(--surface0); padding-bottom: 4px; margin-bottom: 8px; font-size: 16px;">${pageTitle}</h3>
      <p style="font-size: 13px; color: var(--subtext); margin-bottom: 12px; font-style: italic;">${pageIntro}</p>
    `;
    
    const elList = document.createElement('div');
    elList.style.display = 'flex';
    elList.style.flexDirection = 'column';
    elList.style.gap = '8px';
    elList.style.paddingLeft = '12px';
    
    const elementsToRender = query ? matchedElements : elements;
    elementsToRender.forEach(el => {
      const elTitle = tr(`doc_${page}_${el}_t`) || el;
      const elBody = tr(`doc_${page}_${el}`) || '';
      
      const elDiv = document.createElement('div');
      elDiv.style.backgroundColor = 'var(--crust)';
      elDiv.style.border = '1px solid var(--surface0)';
      elDiv.style.borderRadius = 'var(--border-radius-sm)';
      elDiv.style.padding = '8px 12px';
      
      let elHtml = `<strong style="color: var(--lavender); display: block; font-size: 13px;">${elTitle}</strong>`;
      elHtml += `<span style="font-size: 13px; color: var(--text);">${elBody}</span>`;
      
      elDiv.innerHTML = elHtml;
      elList.appendChild(elDiv);
    });
    
    if (elementsToRender.length > 0 || pageTitleMatched) {
      section.appendChild(elList);
      container.appendChild(section);
    }
  }
  
  if (container.children.length === 0) {
    container.innerHTML = `<p style="color: var(--subtext); text-align: center; margin-top: 24px;">${escapeHtml(tr('web_no_answer'))}</p>`;
  }
}

function updateMultiplayerLobby() {
  const lobby = document.getElementById('multiplayer-lobby');
  if (!lobby) return;

  const session = STATE.activeSession;
  if (!session || session.difficulty !== 'Multiplayer') {
    lobby.classList.add('hidden');
    return;
  }

  lobby.classList.remove('hidden');

  if (!session.players || session.players.length === 0) {
    const playersList = [];
    const statsKeys = Object.keys(session.current_stats || {});
    statsKeys.forEach(k => {
      if (k === 'player') {
        playersList.push({ entity_id: 'player', name: session.player_name });
      } else if (k.startsWith('player_')) {
        playersList.push({ entity_id: k, name: k });
      }
    });
    if (playersList.length === 0) {
      playersList.push({ entity_id: 'player', name: session.player_name || 'Player' });
    }
    session.players = playersList;
  }

  const select = document.getElementById('mp-player-select');
  const currentVal = select.value;
  select.innerHTML = '';
  session.players.forEach(p => {
    const opt = document.createElement('option');
    opt.value = p.entity_id;
    opt.textContent = p.name;
    select.appendChild(opt);
  });

  if (currentVal && Array.from(select.options).some(o => o.value === currentVal)) {
    select.value = currentVal;
  }

  if (!STATE.pendingIntents) STATE.pendingIntents = {};

  const roster = session.players.map(p => p.entity_id);
  const remaining = roster.filter(pid => !STATE.pendingIntents[pid]);

  const statusSpan = document.getElementById('mp-lobby-status');
  if (remaining.length > 0) {
    if (STATE.pendingIntents[select.value] && remaining.includes(remaining[0])) {
      select.value = remaining[0];
    }
    const remainingNames = remaining.map(pid => {
      const pObj = session.players.find(p => p.entity_id === pid);
      return pObj ? pObj.name : pid;
    });
    statusSpan.textContent = tr('mp_waiting_for', { name: remainingNames.join(', ') });
  } else {
    statusSpan.textContent = tr('web_writing');
  }

  const queuedContainer = document.getElementById('mp-queued-container');
  const queuedList = document.getElementById('mp-queued-list');
  queuedList.innerHTML = '';

  const queuedPids = Object.keys(STATE.pendingIntents);
  if (queuedPids.length > 0) {
    queuedContainer.classList.remove('hidden');
    queuedPids.forEach(pid => {
      const pObj = session.players.find(p => p.entity_id === pid);
      const name = pObj ? pObj.name : pid;
      const text = STATE.pendingIntents[pid];

      const li = document.createElement('li');
      li.innerHTML = `<strong>${escapeHtml(name)}:</strong> "${escapeHtml(text)}" `;
      const delBtn = document.createElement('button');
      delBtn.className = 'btn-table-del';
      delBtn.innerHTML = '&times;';
      delBtn.style.marginLeft = '8px';
      delBtn.onclick = () => {
        delete STATE.pendingIntents[pid];
        updateMultiplayerLobby();
      };
      li.appendChild(delBtn);
      queuedList.appendChild(li);
    });
  } else {
    queuedContainer.classList.add('hidden');
  }
}


// ── On-demand Scene Illustration (Tabletop) ──
async function illustrateCurrentScene() {
  if (!STATE.activeSession) return;
  if (!isModUsable('axiom.illustrations')) return;
  // "mock" (the default) draws a one-pixel test picture: say that nothing is set up.
  if ((STATE.config || {}).image_backend === 'mock') {
    uiAlert(tr('image_not_configured'));
    return;
  }
  const btn = document.getElementById('btn-illustrate-scene');
  if (btn) btn.disabled = true;
  showImagePlaceholder();
  showStatus(tr('generating_image') || 'Generating illustration…');
  try {
    const res = await fetch('/api/session/illustrate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({})
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.url) {
      STATE.turnIllustrationUrls = STATE.turnIllustrationUrls || {};
      if (data.turn_id !== undefined && data.turn_id !== null) {
        STATE.turnIllustrationUrls[data.turn_id] = data.url;
      } else if (STATE.activeSession && STATE.activeSession.turn_id !== undefined) {
        STATE.turnIllustrationUrls[STATE.activeSession.turn_id] = data.url;
      }
      STATE.illustrationBust = Date.now();
      rebuildChatFromHistory({ animateLastNarrative: false });
      showStatus(tr('ready') || 'Ready.');
    } else {
      await failed(data);
    }
  } catch (err) {
    console.error(err);
    await failed(err);
  } finally {
    const ph = document.getElementById('image-placeholder-bubble');
    if (ph) ph.remove();
    if (btn) btn.disabled = false;
  }
}

// ── Web Mods Manager (Installed + Load Order + Conflicts + AI Creator) ──
async function refreshModsOverview() {
  try {
    const res = await fetch('/api/mods/overview');
    if (!res.ok) return null;
    const data = await res.json();
    STATE.modsOverview = data;
    STATE.modsById = {};
    (data.mods || []).forEach(m => { STATE.modsById[m.id] = m; });
    return data;
  } catch (err) {
    console.error('Failed to load mods overview:', err);
    return null;
  }
}

// ---- Mod stores: a site that offers mods, added by its address (axiom/kernel/stores.py) ----

const STORES = { mods: [], reading: 0 };

const postJson = (url, body) => fetch(url, {
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
});

async function loadStores(address = '') {
  const select = document.getElementById('stores-which');
  const wanted = address || select.value;
  let stores = [];
  try { stores = (await (await fetch('/api/stores')).json()).stores; } catch (err) { return await failed(err); }
  select.replaceChildren(...stores.map(s => Object.assign(new Option(s.name, s.address), { title: s.address })));
  if (stores.some(s => s.address === wanted)) select.value = wanted;
  document.getElementById('stores-bar').classList.toggle('hidden', !stores.length);
  await readStore();
}

async function readStore() {
  const address = document.getElementById('stores-which').value;
  const status = document.getElementById('stores-status');
  const turn = ++STORES.reading;
  STORES.mods = [];
  renderStore();
  status.textContent = address ? tr('web_loading') : tr('stores_none');
  if (!address) return;
  let data = {};
  try { data = await (await fetch('/api/stores/mods?address=' + encodeURIComponent(address))).json(); }
  catch (err) { data = { problem: tr('web_offline') }; }
  if (turn !== STORES.reading) return;  // another store was chosen meanwhile
  STORES.mods = data.mods || [];
  status.textContent = data.problem || data.error || (STORES.mods.length ? data.description : tr('stores_empty'));
  renderStore();
}

function renderStore() {
  const words = document.getElementById('stores-search').value.toLowerCase().split(/\s+/).filter(Boolean);
  const list = document.getElementById('stores-list');
  list.replaceChildren();
  STORES.mods.filter(m => words.every(w => `${m.name} ${m.description} ${m.author} ${m.id}`.toLowerCase().includes(w))).forEach(m => {
    const needs = m.dependencies.filter(d => !/^(axiom|core)\./.test(d));
    const card = document.createElement('div');
    card.className = 'mods-detail-box store-mod';
    card.innerHTML = `<div><strong>${escapeHtml(m.name)}</strong>
      <span class="save-meta">${escapeHtml([m.author, m.version].filter(Boolean).join(' · '))}</span>
      <p>${escapeHtml(m.description)}</p>
      ${needs.length ? `<p class="save-meta">${escapeHtml(tr('stores_needs', { mods: needs.join(', ') }))}</p>` : ''}</div>`;
    if (m.state === 'new' || m.state === 'update') {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn-primary btn-sm';
      btn.textContent = tr(m.state === 'new' ? 'mods_install_ok' : 'stores_update');
      btn.setAttribute('aria-label', `${btn.textContent} ${m.name}`);
      btn.onclick = () => installFromStore(m, btn);
      card.append(btn);
    } else {
      const word = { installed: 'stores_installed', shipped: 'mods_shipped' }[m.state] || 'stores_incompatible';
      card.insertAdjacentHTML('beforeend', `<span class="save-meta">${escapeHtml(tr(word))}</span>`);
    }
    list.append(card);
  });
}

async function installFromStore(m, btn) {
  if (!(await uiConfirm(tr('mods_install_q', { name: m.name }), tr('mods_install_ok')))) return;
  btn.disabled = true;
  try {
    const res = await postJson('/api/stores/install', { address: document.getElementById('stores-which').value, mod_id: m.id });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return await uiAlert(data.error || tr('web_offline'));
    await installedMod(data);
    await readStore();
  } catch (err) {
    console.error(err);
    await failed(err);
  } finally {
    btn.disabled = false;
  }
}

function setupStores() {
  document.getElementById('stores-add-form').onsubmit = async (e) => {
    e.preventDefault();
    const field = document.getElementById('stores-address');
    const btn = e.target.querySelector('button');
    if (!field.value.trim()) return;
    btn.disabled = true;
    try {
      const res = await postJson('/api/stores/add', { address: field.value.trim() });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return await uiAlert(data.error || tr('web_offline'));
      field.value = '';
      await loadStores(data.address);
    } catch (err) {
      await failed(err);
    } finally {
      btn.disabled = false;
    }
  };
  document.getElementById('stores-which').onchange = readStore;
  document.getElementById('stores-search').oninput = renderStore;
  document.getElementById('stores-remove-btn').onclick = async () => {
    const which = document.getElementById('stores-which');
    if (!(await uiConfirm(tr('stores_remove_q', { name: which.selectedOptions[0].textContent }), tr('mods_remove')))) return;
    const res = await postJson('/api/stores/remove', { address: which.value });
    if (!res.ok) return await failed(await res.json().catch(() => ({})));
    await loadStores();
  };
}

function setupModsManagerListeners() {
  setupStores();
  const tabs = document.querySelectorAll('#mods-modal-tabs [data-mods-tab]');
  tabs.forEach(btn => {
    btn.onclick = () => {
      const target = btn.getAttribute('data-mods-tab');
      tabs.forEach(b => b.classList.toggle('active', b === btn));
      const pInst = document.getElementById('mods-panel-installed');
      const pGen = document.getElementById('mods-panel-generate');
      if (pInst) pInst.classList.toggle('hidden', target !== 'installed');
      if (pGen) pGen.classList.toggle('hidden', target !== 'generate');
      document.getElementById('mods-panel-stores').classList.toggle('hidden', target !== 'stores');
      if (target === 'stores') loadStores();
    };
  });

  const searchEl = document.getElementById('mods-search-input');
  if (searchEl) searchEl.oninput = () => renderModsManager();

  ['all', 'enabled', 'disabled'].forEach(mode => {
    const btn = document.getElementById(`mods-filter-${mode}`);
    if (btn) {
      btn.onclick = () => {
        STATE.modsFilterMode = mode;
        renderModsManager();
      };
    }
  });

  const upBtn = document.getElementById('mods-move-up-btn');
  const downBtn = document.getElementById('mods-move-down-btn');
  const resetBtn = document.getElementById('mods-reset-order-btn');
  if (upBtn) upBtn.onclick = () => moveModPriority(-1);
  if (downBtn) downBtn.onclick = () => moveModPriority(1);
  if (resetBtn) resetBtn.onclick = () => resetModPriority();

  const file = document.getElementById('mods-install-file');
  document.getElementById('mods-install-btn').onclick = () => file.click();
  file.onchange = async () => {
    const chosen = file.files[0];
    if (chosen) await installModFile(chosen);
    file.value = '';
  };
  document.getElementById('mods-remove-btn').onclick = () => removeSelectedMod();
  document.getElementById('mods-change-btn').onclick = () => {
    askModCreator(STATE.modsById[STATE.selectedModId]);
    document.querySelector('[data-mods-tab="generate"]').click();
  };
  document.getElementById('mod-gen-new-btn').onclick = () => askModCreator(null);

  const genBtn = document.getElementById('mod-gen-btn');
  const applyBtn = document.getElementById('mod-gen-apply-btn');
  const fixBtn = document.getElementById('mod-gen-fix-btn');
  if (genBtn) genBtn.onclick = () => generateModFromWeb();
  if (fixBtn) fixBtn.onclick = () => generateModFromWeb(STATE.generatedModProblem);
  if (applyBtn) applyBtn.onclick = () => applyGeneratedModFromWeb();
}

async function openModsManager() {
  await refreshModsOverview();
  STATE.modsFilterMode = 'all';
  const searchEl = document.getElementById('mods-search-input');
  if (searchEl) searchEl.value = '';
  renderModsManager();
  if (!STATE.generatedModStagedDir) askModCreator(null);
  openModal('modal-mods');
}

// What the second tab asks the AI: a new mod, or another version of `mod`.
function askModCreator(mod) {
  STATE.modToChange = mod ? { id: mod.id, name: mod.name } : null;
  STATE.generatedModStagedDir = null;
  const kind = mod ? 'mod_change' : 'mod_creator';
  document.getElementById('mod-gen-change').classList.toggle('hidden', !mod);
  document.getElementById('mod-gen-change-title').textContent = mod ? tr('mod_change_title', { name: mod.name }) : '';
  document.getElementById('mod-gen-intro').textContent = tr(`${kind}_intro`);
  document.getElementById('mod-gen-prompt').placeholder = tr(`${kind}_placeholder`);
  document.getElementById('mod-gen-btn').textContent = tr(`${kind}_generate`);
  document.getElementById('mod-gen-status').textContent = '';
  document.getElementById('mod-gen-preview').classList.add('hidden');
  document.getElementById('mod-gen-apply-btn').classList.add('hidden');
  showModProblem('');
}

function _isModEffectivelyOn(m) {
  return m.status === 'active' || m.status === 'next_launch_on';
}

// What is searched and filtered, by group: a player looks for "the inventory", not for a turn pipeline.
const MOD_GROUPS = { added: 'mods_group_added', game: 'mods_group_game', tools: 'mods_group_tools', technical: 'mods_group_technical' };

function visibleMods() {
  const query = document.getElementById('mods-search-input').value.trim().toLowerCase();
  const found = STATE.modsOverview.mods.filter(m => {
    const on = _isModEffectivelyOn(m);
    if ((STATE.modsFilterMode === 'enabled' && !on) || (STATE.modsFilterMode === 'disabled' && on)) return false;
    return [m.id, m.name, m.description, m.category].some(t => (t || '').toLowerCase().includes(query));
  });
  const order = Object.keys(MOD_GROUPS);
  return found.sort((a, b) => order.indexOf(a.group) - order.indexOf(b.group));  // stable: the priority stays inside a group
}

function renderModsManager() {
  const overview = STATE.modsOverview;
  if (!overview) return;
  const mods = overview.mods || [];

  // Safe mode banner
  const safeBanner = document.getElementById('mods-safe-mode-banner');
  if (safeBanner) {
    if (overview.safe_mode) {
      safeBanner.textContent = `🛡️ ${tr('mods_safe_mode_banner')}`;
      safeBanner.classList.remove('hidden');
    } else {
      safeBanner.classList.add('hidden');
    }
  }

  // Exclusive slot conflicts banner
  const conflictsBanner = document.getElementById('mods-conflicts-banner');
  if (conflictsBanner) {
    const conflicts = overview.exclusive_conflicts || [];
    const lines = (overview.unreadable || []).map(u => `⚠️ ${escapeHtml(tr('mods_unreadable', u))}`);
    if (conflicts.length > 0) {
      const parts = conflicts.map(c => {
        const others = (c.contenders || []).slice(1).join(', ');
        return `<code>${escapeHtml(c.slot)}</code> → ${escapeHtml(tr('mods_conflicts_winner', { winner: c.winner, others }))}`;
      });
      lines.push(`⚠️ <strong>${escapeHtml(tr('mods_conflicts_title'))}:</strong> ${parts.join(' &nbsp;|&nbsp; ')}`);
    }
    conflictsBanner.innerHTML = lines.join('<br>');
    conflictsBanner.classList.toggle('hidden', !lines.length);
  }

  const enabledCount = mods.filter(_isModEffectivelyOn).length;
  const disabledCount = mods.length - enabledCount;
  const filtered = visibleMods();

  const btnAll = document.getElementById('mods-filter-all');
  const btnEn = document.getElementById('mods-filter-enabled');
  const btnDis = document.getElementById('mods-filter-disabled');
  if (btnAll) { btnAll.textContent = tr('mods_filter_all', { count: mods.length }); btnAll.classList.toggle('active', STATE.modsFilterMode === 'all'); }
  if (btnEn) { btnEn.textContent = tr('mods_filter_enabled', { count: enabledCount }); btnEn.classList.toggle('active', STATE.modsFilterMode === 'enabled'); }
  if (btnDis) { btnDis.textContent = tr('mods_filter_disabled', { count: disabledCount }); btnDis.classList.toggle('active', STATE.modsFilterMode === 'disabled'); }

  const summary = document.getElementById('mods-summary');
  if (summary) {
    summary.textContent = `${mods.length} mods • ${enabledCount} ${tr('mods_status_enabled').toLowerCase()} • ${disabledCount} ${tr('mods_status_disabled').toLowerCase()}`;
  }

  const listEl = document.getElementById('mods-list');
  if (!listEl) return;
  listEl.innerHTML = '';

  const hasCustomOrder = Array.isArray(overview.user_order) && overview.user_order.length > 0;
  let selectedFound = false;

  let group = '';
  filtered.forEach(m => {
    if (m.group !== group) {
      group = m.group;
      listEl.insertAdjacentHTML('beforeend', `<div class="mods-group">${escapeHtml(tr(MOD_GROUPS[group]))}</div>`);
    }
    const on = _isModEffectivelyOn(m);
    const row = document.createElement('div');
    row.className = 'mods-list-item' + (on ? '' : ' disabled-item') + (STATE.selectedModId === m.id ? ' selected' : '');
    if (STATE.selectedModId === m.id) selectedFound = true;
    row.innerHTML = `
      <input type="checkbox" class="switch" ${on ? 'checked' : ''} aria-label="${escapeHtml(m.name)}">
      <button type="button" class="mods-pick"><strong>${escapeHtml(m.name)}</strong>
        <span class="mods-list-item-sub">${escapeHtml((m.description || '').trim() || m.id)}</span></button>
      ${m.status.startsWith('next_launch') ? `<span class="save-meta">${escapeHtml(tr('mods_next_launch'))}</span>` : ''}`;
    const pick = () => { STATE.selectedModId = m.id; };
    row.querySelector('.switch').onchange = async (e) => {
      pick();
      e.target.disabled = true;
      await toggleSelectedMod();
      renderModsManager();  // refused: as it was
    };
    row.querySelector('.mods-pick').onclick = () => {
      pick();
      renderModsManager();
      listEl.querySelector('.selected .mods-pick')?.focus({ preventScroll: true });
    };
    listEl.appendChild(row);
  });

  if (!selectedFound && filtered.length > 0) {
    STATE.selectedModId = filtered[0].id;
    const firstBtn = listEl.querySelector('.mods-list-item');
    if (firstBtn) firstBtn.classList.add('selected');
  } else if (filtered.length === 0) {
    STATE.selectedModId = null;
  }

  // Priority buttons state
  const visIdx = filtered.findIndex(m => m.id === STATE.selectedModId);
  const upBtn = document.getElementById('mods-move-up-btn');
  const downBtn = document.getElementById('mods-move-down-btn');
  const resetBtn = document.getElementById('mods-reset-order-btn');
  const beside = (n) => visIdx >= 0 && filtered[visIdx + n] && filtered[visIdx + n].group === filtered[visIdx].group;
  if (upBtn) upBtn.disabled = !beside(-1);
  if (downBtn) downBtn.disabled = !beside(1);
  if (resetBtn) resetBtn.disabled = !hasCustomOrder;

  renderModDetails(STATE.selectedModId ? STATE.modsById[STATE.selectedModId] : null);
}

function renderModDetails(m) {
  const emptyEl = document.getElementById('mods-detail-empty');
  const contentEl = document.getElementById('mods-detail-content');
  if (!m) {
    if (emptyEl) emptyEl.classList.remove('hidden');
    if (contentEl) contentEl.classList.add('hidden');
    return;
  }
  if (emptyEl) emptyEl.classList.add('hidden');
  if (contentEl) contentEl.classList.remove('hidden');

  document.getElementById('mods-detail-title').textContent = `${m.category_icon || '🧩'} ${m.name}`;

  document.getElementById('mods-remove-btn').hidden = !m.removable;
  document.getElementById('mods-change-btn').hidden = !m.changeable;

  let statusText = `○ ${tr('mods_status_disabled')}`;
  let statusCls = 'off';
  let noticeText = '';
  if (m.status === 'active') {
    statusText = `● ${tr('mods_status_enabled')}`;
    statusCls = 'ok';
  } else if (m.status === 'next_launch_on') {
    statusText = `● ${tr('mods_status_enabled')} (${tr('mods_next_launch')})`;
    statusCls = 'ok';
    noticeText = `ℹ️ ${tr('mods_enable_restart_notice')}`;
  } else if (m.status === 'next_launch_off') {
    statusText = `○ ${tr('mods_status_disabled')} (${tr('mods_next_launch')})`;
    statusCls = 'warn';
    noticeText = `⚠️ ${tr('mods_restart_required_notice')}`;
  } else if (m.status === 'not_loaded') {
    statusText = `✕ ${tr('mods_status_not_loaded')}`;
    statusCls = 'warn';
    noticeText = `⚠️ ${tr('mods_not_loaded_notice', { reason: m.reason || '' })}`;
  }

  document.getElementById('mods-detail-badges').innerHTML = `
    <span class="mods-badge ${statusCls}">${escapeHtml(statusText)}</span>
    <span class="mods-badge">${escapeHtml(m.category_icon || '🧩')} ${escapeHtml(m.category || '')}</span>
  `;

  const noticeEl = document.getElementById('mods-detail-notice');
  if (noticeText) {
    noticeEl.textContent = noticeText;
    noticeEl.classList.remove('hidden');
  } else {
    noticeEl.classList.add('hidden');
  }

  document.getElementById('mods-detail-desc').textContent = (m.description || '').trim() || tr('mods_no_description');

  const lines = [`<code>${escapeHtml(m.id)}</code> v${escapeHtml(m.version)} · #${escapeHtml(m.priority)}`];
  lines.push(`<strong>${escapeHtml(tr('mods_meta_provides'))}:</strong> <code>${escapeHtml((m.provides || []).join(', ') || '—')}</code>`);
  if ((m.hooks || []).length) {
    lines.push(`<strong>${escapeHtml(tr('mods_meta_hooks_subscribed'))}:</strong> ${m.hooks.map(h => `<code>${escapeHtml(h)}</code>`).join(', ')}`);
  }
  if ((m.slots || []).length) {
    lines.push(`<strong>${escapeHtml(tr('mods_meta_slots_contributed'))}:</strong> ${m.slots.map(s => `<code>${escapeHtml(s)}</code>`).join(', ')}`);
  }
  if ((m.provides_slots || []).length) {
    lines.push(`<strong>${escapeHtml(tr('mods_meta_slots_provided'))}:</strong> ${m.provides_slots.map(s => `<code>${escapeHtml(s)}</code>`).join(', ')}`);
  }
  if ((m.patches || []).length) {
    lines.push(`<strong>${escapeHtml(tr('mods_meta_patches'))}:</strong> ${m.patches.map(p => `<code>${escapeHtml(p)}</code>`).join(', ')}`);
  }
  const deps = Object.keys(m.dependencies || {});
  if (deps.length) {
    lines.push(`<strong>${escapeHtml(tr('mods_meta_dependencies'))}:</strong> ${deps.map(d => `<code>${escapeHtml(d)}</code>`).join(', ')}`);
  }
  if ((m.python_requires || []).length) {
    lines.push(`<strong>${escapeHtml(tr('mods_meta_python_deps'))}:</strong> ${m.python_requires.map(p => `<code>${escapeHtml(p)}</code>`).join(', ')}`);
  }
  if ((m.conflicts || []).length) {
    const cLines = m.conflicts.map(c => c.role === 'winner'
      ? `🏆 ${escapeHtml(tr('mods_conflict_slot_winner', { slot: c.slot, others: (c.others || []).join(', ') }))}`
      : `⚠️ ${escapeHtml(tr('mods_conflict_slot_overridden', { slot: c.slot, winner: c.winner }))}`);
    lines.push(`<strong>${escapeHtml(tr('mods_conflicts_title'))}:</strong><br>${cLines.join('<br>')}`);
  }
  document.getElementById('mods-detail-changes').innerHTML = lines.join('<br>');

  const typeStr = m.is_archive ? tr('mods_type_archive') : tr('mods_type_directory');
  const authorStr = m.author || tr('mods_author_unknown');
  const apiStr = m.axiom_api === 1 ? `v1 (${tr('mods_api_compatible')})` : `v${m.axiom_api}`;
  document.getElementById('mods-detail-meta').innerHTML = `
    <strong>${escapeHtml(tr('mods_meta_type'))}:</strong> ${escapeHtml(typeStr)} &nbsp;•&nbsp;
    <strong>${escapeHtml(tr('mods_meta_author'))}:</strong> ${escapeHtml(authorStr)} &nbsp;•&nbsp;
    <strong>${escapeHtml(tr('mods_meta_api_compat'))}:</strong> ${escapeHtml(apiStr)}<br>
    <strong>${escapeHtml(tr('mods_meta_location'))}:</strong> <code>${escapeHtml(m.path)}</code>
  `;
}

async function installedMod(data) {
  STATE.selectedModId = data.mod_id;
  await modsChanged();
  if (data.outcome === 'failed') await uiAlert(tr('mods_enable_failed', { mod_id: data.mod_id, reason: data.reason }));
  else if (data.outcome === 'next_launch') await uiAlert(tr('mods_enable_next_launch_notice'));
  else showToast(`${data.name} : ${tr('mods_status_enabled')}`);
}

async function installModFile(file) {
  if (!(await uiConfirm(tr('mods_install_q', { name: file.name }), tr('mods_install_ok')))) return;
  const form = new FormData();
  form.append('file', file);
  try {
    const res = await fetch('/api/mods/install', { method: 'POST', body: form });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return await uiAlert(data.error || tr('web_offline'));  // it says what is wrong in the mod
    await installedMod(data);
  } catch (err) {
    console.error(err);
    await failed(err);
  }
}

async function removeSelectedMod() {
  const m = STATE.modsById[STATE.selectedModId];
  if (!m || !(await uiConfirm(tr('mods_remove_q', { name: m.name }), tr('mods_remove')))) return;
  try {
    const res = await fetch('/api/mods/uninstall', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mod_id: m.id })
    });
    if (!res.ok) return await failed(await res.json().catch(() => ({})));
    STATE.selectedModId = null;
    await modsChanged();
    showToast(tr('web_done'));
  } catch (err) {
    console.error(err);
    await failed(err);
  }
}

async function modsChanged() {
  await loadConfig();
  await refreshModsOverview();
  applyWebModVisibility();
  renderModsManager();
}

async function toggleSelectedMod() {
  if (!STATE.selectedModId) return;
  const m = STATE.modsById[STATE.selectedModId];
  if (!m) return;
  const currentlyOn = m.status !== 'next_launch_off' && (m.enabled || m.status === 'active');
  const newState = !currentlyOn;

  if (m.id === 'axiom.ui.web' && !newState) {
    const ok = await uiConfirm(tr('web_mod_disable_self'), tr('mods_btn_disable'));
    if (!ok) return;
  }

  try {
    const res = await fetch('/api/mods/toggle', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mod_id: m.id, enabled: newState })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      await failed(data);
      return;
    }
    if (data.hot_result === 'next_launch') {
      await uiAlert(tr(newState ? 'mods_enable_next_launch_notice' : 'mods_restart_required_notice'));
    } else if (newState && data.reason) {
      await uiAlert(tr('mods_enable_failed', { mod_id: m.id, reason: data.reason }));
    } else if (!newState) {
      if (Array.isArray(data.dependents) && data.dependents.length > 0) {
        await uiAlert(tr('mods_dependents_disabled', { mod_id: m.id, dependents: data.dependents.join(', ') }));
      }
    }
    await loadConfig();
    await refreshModsOverview();
    applyWebModVisibility();
    renderModsManager();
    showToast(`${m.name} : ${newState ? tr('mods_status_enabled') : tr('mods_status_disabled')}`);
  } catch (err) {
    console.error(err);
    await failed(err);
  }
}

async function moveModPriority(delta) {
  if (!STATE.modsOverview || !STATE.selectedModId) return;
  const mods = STATE.modsOverview.mods || [];
  const visible = visibleMods();
  const visIdx = visible.findIndex(m => m.id === STATE.selectedModId);
  const targetVisIdx = visIdx + delta;
  if (visIdx < 0 || targetVisIdx < 0 || targetVisIdx >= visible.length || visible[targetVisIdx].group !== visible[visIdx].group) return;

  const fullOrder = mods.map(m => m.id);
  const iA = fullOrder.indexOf(visible[visIdx].id);
  const iB = fullOrder.indexOf(visible[targetVisIdx].id);
  [fullOrder[iA], fullOrder[iB]] = [fullOrder[iB], fullOrder[iA]];

  try {
    const res = await fetch('/api/mods/order', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ order: fullOrder })
    });
    if (res.ok) {
      const data = await res.json();
      STATE.modsOverview = data;
      STATE.modsById = {};
      (data.mods || []).forEach(m => { STATE.modsById[m.id] = m; });
      renderModsManager();
    }
  } catch (err) {
    console.error(err);
  }
}

async function resetModPriority() {
  try {
    const res = await fetch('/api/mods/order', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ order: [] })
    });
    if (res.ok) {
      const data = await res.json();
      STATE.modsOverview = data;
      STATE.modsById = {};
      (data.mods || []).forEach(m => { STATE.modsById[m.id] = m; });
      renderModsManager();
    }
  } catch (err) {
    console.error(err);
  }
}

// With `problem`: the AI corrects the mod it just wrote. Without: it writes a new one.
async function generateModFromWeb(problem = '') {
  const promptEl = document.getElementById('mod-gen-prompt');
  const statusEl = document.getElementById('mod-gen-status');
  const previewEl = document.getElementById('mod-gen-preview');
  const applyBtn = document.getElementById('mod-gen-apply-btn');
  const genBtn = document.getElementById('mod-gen-btn');
  const prompt = (promptEl && promptEl.value || '').trim();
  const stagedDir = STATE.generatedModStagedDir;
  if (problem ? !stagedDir : !prompt) return;
  if (genBtn) genBtn.disabled = true;
  showModProblem('');
  if (applyBtn) applyBtn.classList.add('hidden');
  if (previewEl) previewEl.classList.add('hidden');
  if (statusEl) statusEl.textContent = tr('mod_creator_working');

  try {
    const res = await fetch(problem ? '/api/mods/fix' : '/api/mods/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(problem ? { staged_dir: stagedDir, problem } : { prompt, mod_id: (STATE.modToChange || {}).id })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      if (statusEl) statusEl.textContent = tr('mod_creator_error', { reason: String(data.error || res.statusText).slice(0, 800) });
      showModProblem(problem);
      return;
    }
    STATE.generatedModStagedDir = data.staged_dir;
    const m = data.manifest || {};
    STATE.generatedModName = m.name || data.mod_id;
    document.getElementById('mod-gen-manifest').innerHTML = `
      <strong>${escapeHtml(m.name || data.mod_id)}</strong> (<code>${escapeHtml(data.mod_id)}</code> v${escapeHtml(m.version || '0.1.0')})<br>
      <span>${escapeHtml(m.description || '')}</span><br>
      <em>${escapeHtml(tr(data.has_code ? 'mod_creator_has_code' : 'mod_creator_no_code'))}</em>
      ${data.error_report ? `<pre style="margin-top:6px;color:var(--red);white-space:pre-wrap;">${escapeHtml(data.error_report)}</pre>` : ''}
    `;
    const diffs = data.file_diffs || {};
    const diffText = typeof diffs === 'object'
      ? Object.entries(diffs).map(([f, d]) => `=== ${f} ===\n${d}`).join('\n\n')
      : String(diffs);
    document.getElementById('mod-gen-diffs').textContent = diffText;
    if (previewEl) previewEl.classList.remove('hidden');
    if (applyBtn && data.tests_passed) applyBtn.classList.remove('hidden');
    if (statusEl) statusEl.textContent = data.tests_passed
      ? tr('mod_creator_ready')
      : tr('mod_creator_invalid');
    if (!data.tests_passed) showModProblem(data.error_report || '');
  } catch (err) {
    console.error(err);
    if (statusEl) statusEl.textContent = tr('web_offline');
  } finally {
    if (genBtn) genBtn.disabled = false;
  }
}

function showModProblem(problem) {
  STATE.generatedModProblem = problem;
  const btn = document.getElementById('mod-gen-fix-btn');
  if (btn) btn.classList.toggle('hidden', !problem);
}

async function applyGeneratedModFromWeb() {
  if (!STATE.generatedModStagedDir) return;
  const statusEl = document.getElementById('mod-gen-status');
  const applyBtn = document.getElementById('mod-gen-apply-btn');
  if (applyBtn) applyBtn.disabled = true;
  if (statusEl) statusEl.textContent = tr('mod_creator_installing');
  try {
    const res = await fetch('/api/mods/apply', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ staged_dir: STATE.generatedModStagedDir })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      if (statusEl) statusEl.textContent = tr('mod_creator_error', { reason: String(data.error || res.statusText).slice(0, 800) });
      if (res.status === 422) showModProblem(String(data.error));
      return;
    }
    STATE.generatedModStagedDir = null;
    if (applyBtn) applyBtn.classList.add('hidden');
    if (statusEl) statusEl.textContent = data.outcome === 'failed'
      ? tr('mods_enable_failed', { mod_id: STATE.generatedModName, reason: data.reason })
      : tr(`mod_creator_installed_${data.outcome}`, { name: STATE.generatedModName });
    await refreshModsOverview();
    applyWebModVisibility();
    renderModsManager();
  } catch (err) {
    console.error(err);
    await failed(err);
  } finally {
    if (applyBtn) applyBtn.disabled = false;
  }
}
