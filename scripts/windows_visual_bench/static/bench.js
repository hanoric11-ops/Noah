(() => {
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  let toastTimer = null;

  async function loadIcons() {
    try {
      const response = await fetch('/api/icons', { cache: 'no-store' });
      if (!response.ok) return;
      const icons = await response.json();
      $$('[data-icon]').forEach((node) => {
        const markup = icons[node.dataset.icon];
        if (markup) node.innerHTML = markup;
      });
    } catch (_) {
      // Emoji/text fallbacks remain visible if the icon endpoint is unavailable.
    }
  }

  function showToast(text, duration = 2200) {
    const node = $('#toast');
    if (!node) return;
    node.textContent = text;
    node.classList.add('visible');
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => node.classList.remove('visible'), duration);
  }

  function setPage(name, options = {}) {
    const exists = $(`[data-page="${name}"]`);
    if (!exists) return;
    $$('.page').forEach((page) => page.classList.toggle('active', page.dataset.page === name));
    $$('.nav-button').forEach((button) => button.classList.toggle('active', button.dataset.nav === name));
    if (name === 'avatar' && options.sub) setAvatarPane(options.sub);
    if (name === 'memory' && options.memoryTab) setMemoryPane(options.memoryTab);
    $('#pageArea').scrollTop = 0;
  }

  function setAvatarPane(name) {
    $$('.avatar-pane').forEach((pane) => pane.classList.toggle('active', pane.dataset.avatarPane === name));
    $$('[data-avatar-tab]').forEach((button) => button.classList.toggle('active', button.dataset.avatarTab === name));
  }

  function setMemoryPane(name) {
    $$('.memory-pane').forEach((pane) => pane.classList.toggle('active', pane.dataset.memoryPane === name));
    $$('[data-memory-tab]').forEach((button) => button.classList.toggle('active', button.dataset.memoryTab === name));
  }

  function openTarget(button) {
    const page = button.dataset.openPage;
    if (page) {
      setPage(page, {
        sub: button.dataset.openSub,
        memoryTab: button.dataset.openMemoryTab,
      });
    }
  }

  $$('.nav-button').forEach((button) => {
    button.addEventListener('click', () => setPage(button.dataset.nav));
  });
  $$('[data-open-page]').forEach((button) => button.addEventListener('click', () => openTarget(button)));
  $$('[data-avatar-tab]').forEach((button) => button.addEventListener('click', () => setAvatarPane(button.dataset.avatarTab)));
  $$('[data-memory-tab]').forEach((button) => button.addEventListener('click', () => setMemoryPane(button.dataset.memoryTab)));
  $$('[data-demo]').forEach((button) => button.addEventListener('click', () => showToast(button.dataset.demo)));
  $$('[data-focus]').forEach((button) => button.addEventListener('click', () => {
    const target = document.getElementById(button.dataset.focus);
    if (target) target.focus();
  }));

  // The search shell matches the Windows title bar and navigates among the
  // five areas being visually reviewed; it never calls a real assistant.
  const searchInput = $('#globalSearch');
  const searchBox = $('#searchResults');
  const searchablePages = [
    ['Командный центр', 'home', 'home'],
    ['Диалог', 'chat', 'chat'],
    ['Память и Дела', 'memory', 'memory'],
    ['Персонаж и Студия', 'avatar', 'sparkle'],
    ['Инструменты', 'tools', 'puzzle'],
    ['Разум и Щит', 'mind', 'brain'],
    ['Настройки', 'settings', 'settings'],
    ['Система', 'system', 'journal'],
  ];
  function renderSearch(query) {
    const q = query.trim().toLocaleLowerCase('ru');
    if (!q) { searchBox.hidden = true; searchBox.replaceChildren(); return; }
    const matches = searchablePages.filter(([label]) => label.toLocaleLowerCase('ru').includes(q));
    searchBox.replaceChildren();
    matches.forEach(([label, page, icon]) => {
      const button = document.createElement('button');
      const iconNode = document.createElement('span');
      iconNode.className = 'icon-slot';
      iconNode.innerHTML = ($(`[data-icon="${icon}"]`) || {}).innerHTML || '';
      const text = document.createElement('span');
      text.textContent = label;
      button.append(iconNode, text);
      button.addEventListener('click', () => { setPage(page); searchInput.value = ''; searchBox.hidden = true; });
      searchBox.append(button);
    });
    if (!matches.length) {
      const empty = document.createElement('div');
      empty.className = 'search-empty';
      empty.textContent = 'В этом визуальном стенде поиск по действиям отключён';
      searchBox.append(empty);
    }
    searchBox.hidden = false;
  }
  searchInput.addEventListener('input', () => renderSearch(searchInput.value));
  searchInput.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') { searchBox.hidden = true; searchInput.blur(); }
    if (event.key === 'Enter') {
      const first = $('button', searchBox);
      if (first) first.click();
      else showToast('Действия поиска в визуальном режиме отключены');
    }
  });
  document.addEventListener('click', (event) => {
    if (!event.target.closest('.global-search')) searchBox.hidden = true;
  });
  document.addEventListener('keydown', (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault(); searchInput.focus(); searchInput.select();
    }
  });

  // Demo chat keeps text local to this browser tab.
  const chatForm = $('#chatForm');
  const chatInput = $('#chatInput');
  const chatMessages = $('#chatMessages');
  chatForm.addEventListener('submit', (event) => {
    event.preventDefault();
    const text = chatInput.value.trim();
    if (!text) return;
    appendMessage('Вы · сейчас', text, true);
    chatInput.value = '';
    window.setTimeout(() => appendMessage('Ной · визуальный стенд', 'Сообщение отображено. В этом стенде подключение к модели отключено.', false), 300);
  });
  function appendMessage(meta, text, isUser) {
    const metaNode = document.createElement('div');
    metaNode.className = `message-meta${isUser ? ' user-meta' : ''}`;
    metaNode.textContent = meta;
    const bubble = document.createElement('div');
    bubble.className = `chat-bubble ${isUser ? 'user-bubble' : 'assistant-bubble'}`;
    bubble.textContent = text;
    chatMessages.append(metaNode, bubble);
    chatMessages.scrollTop = chatMessages.scrollHeight;
  }
  const suggestionClose = $('.suggestion-close');
  if (suggestionClose) suggestionClose.addEventListener('click', () => $('.suggestion-row').remove());

  // Browser-local task and fact lists mimic the Windows page without using
  // NOAH_DATA_DIR or touching the user's real profile.
  const TASKS_KEY = 'noah-windows-visual-bench-tasks-v1';
  const FACTS_KEY = 'noah-windows-visual-bench-facts-v1';
  function readLocal(key, fallback) {
    try { return JSON.parse(localStorage.getItem(key) || 'null') ?? fallback; } catch (_) { return fallback; }
  }
  function writeLocal(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (_) { /* private mode */ }
  }
  let tasks = readLocal(TASKS_KEY, [
    { text: 'Проверить Центр управления', done: false },
    { text: 'Посмотреть состояние аватара', done: false },
  ]);
  let facts = readLocal(FACTS_KEY, ['Windows-style стенд работает в режиме предпросмотра']);
  const taskList = $('#taskList');
  const factList = $('#factList');
  function renderTasks() {
    taskList.replaceChildren();
    tasks.forEach((task, index) => {
      const li = document.createElement('li');
      li.classList.toggle('done', task.done);
      const check = document.createElement('input');
      check.type = 'checkbox'; check.checked = Boolean(task.done); check.setAttribute('aria-label', 'Отметить задачу');
      check.addEventListener('change', () => { tasks[index].done = check.checked; writeLocal(TASKS_KEY, tasks); renderTasks(); });
      const label = document.createElement('span'); label.textContent = task.text;
      const remove = document.createElement('button'); remove.type = 'button'; remove.textContent = '×'; remove.title = 'Удалить задачу';
      remove.addEventListener('click', () => { tasks.splice(index, 1); writeLocal(TASKS_KEY, tasks); renderTasks(); });
      li.append(check, label, remove); taskList.append(li);
    });
    $('#reminderCount').textContent = String(tasks.filter((task) => !task.done).length);
  }
  $('#taskForm').addEventListener('submit', (event) => {
    event.preventDefault();
    const input = $('#taskInput'); const text = input.value.trim();
    if (!text) return;
    tasks.push({ text, done: false }); writeLocal(TASKS_KEY, tasks); input.value = ''; renderTasks();
    showToast('Задача добавлена в локальный список стенда');
  });
  function renderFacts() {
    factList.replaceChildren();
    facts.forEach((fact, index) => {
      const li = document.createElement('li'); li.className = 'memory-fact'; li.textContent = `#${index + 1} · ${fact}`; factList.append(li);
    });
    $('#memoryCount').textContent = String(facts.length);
  }
  $('#factForm').addEventListener('submit', (event) => {
    event.preventDefault();
    const input = $('#factInput'); const text = input.value.trim();
    if (!text) return;
    facts.push(text); writeLocal(FACTS_KEY, facts); input.value = ''; renderFacts();
    showToast('Факт сохранён только в браузере этого стенда');
  });
  renderTasks(); renderFacts();

  // Avatar preview: the 2D image is the same bundled Noah preview used by the
  // Windows panel; WebGL mode embeds the real local Three.js/VRM viewer.
  const avatarFrame = $('#avatarWebGL');
  const avatarSprite = $('#avatarSprite');
  const avatarStage = $('#avatarStage');
  const avatarCaption = $('#avatarCaption');
  const sleepMark = $('#sleepMark');
  let avatarStyle = 'android';
  let avatarRenderer = '2d';
  let objectUrl = '';
  const avatarLabels = {
    android: 'Ной (RobotExpressive · CC0)',
    'aria-3d': 'Ария (VRM 1.0)',
    'seed-san': 'Seed-san (VRM)',
    'cat-cc0': 'Кот (GLB · CC0)',
    'dragon-cc0': 'Дракон (GLB · CC0)',
  };
  function avatarApi() {
    try { return avatarFrame.contentWindow && avatarFrame.contentWindow.NoahAvatarAPI; } catch (_) { return null; }
  }
  function callAvatar(method, ...args) {
    const api = avatarApi();
    if (!api || typeof api[method] !== 'function') return false;
    try { api[method](...args); return true; } catch (_) { return false; }
  }
  function updateAvatarCaption() {
    const renderName = avatarRenderer === '2d' ? 'QPainter' : 'Web3D';
    avatarCaption.textContent = `Активен: ${avatarLabels[avatarStyle] || avatarStyle} · профиль «default» · рендер ${renderName}`;
  }
  function setAvatarStyle(style) {
    avatarStyle = style;
    if (avatarLabels[style]) avatarSprite.src = `/web3d/models/previews/${style}.png`;
    avatarSprite.alt = avatarLabels[style] || style;
    updateAvatarCaption();
    callAvatar('setStyle', style, '');
  }
  function setAvatarRenderer(mode) {
    avatarRenderer = mode;
    const useWebGL = mode === 'web3d';
    avatarSprite.hidden = useWebGL;
    avatarFrame.hidden = !useWebGL;
    avatarStage.classList.toggle('webgl-active', useWebGL);
    updateAvatarCaption();
    if (useWebGL) {
      window.setTimeout(() => callAvatar('setStyle', avatarStyle, ''), 200);
    }
  }
  avatarFrame.addEventListener('load', () => {
    window.setTimeout(() => {
      callAvatar('setStyle', avatarStyle, '');
      callAvatar('setState', 'idle');
    }, 250);
  });
  $$('[data-avatar-style]').forEach((button) => button.addEventListener('click', () => {
    $$('[data-avatar-style]').forEach((item) => item.classList.toggle('active', item === button));
    setAvatarStyle(button.dataset.avatarStyle);
    showToast(`Персонаж: ${button.textContent.trim()}`);
  }));
  $('#rendererMode').addEventListener('change', (event) => setAvatarRenderer(event.target.value));
  $('#cameraMode').addEventListener('change', (event) => callAvatar('setCameraMode', event.target.value));
  $('#avatarSize').addEventListener('input', (event) => {
    const value = Number(event.target.value);
    $('#avatarSizeValue').textContent = `${value} px`;
    avatarSprite.style.width = `${Math.min(230, value + 80)}px`;
    avatarSprite.style.height = `${Math.min(230, value + 80)}px`;
  });
  $$('[data-avatar-state]').forEach((button) => button.addEventListener('click', () => {
    $$('[data-avatar-state]').forEach((item) => item.classList.toggle('active', item === button));
    callAvatar('setState', button.dataset.avatarState);
    sleepMark.hidden = button.dataset.avatarState !== 'idle';
    showToast(`Состояние аватара: ${button.textContent.trim()}`);
  }));
  $$('[data-avatar-emotion]').forEach((button) => button.addEventListener('click', () => {
    $$('[data-avatar-emotion]').forEach((item) => item.classList.toggle('active', item === button));
    callAvatar('setEmotion', button.dataset.avatarEmotion);
    showToast(`Микроэмоция: ${button.textContent.trim()}`);
  }));
  $$('[data-avatar-action]').forEach((button) => button.addEventListener('click', () => {
    const action = button.dataset.avatarAction;
    if (action === 'setSpeaking') {
      callAvatar('setSpeaking', true, .82);
      window.setTimeout(() => callAvatar('setSpeaking', false, 0), 3000);
      showToast('Тест липсинка · 3 секунды');
    } else if (action === 'resetOrbit') {
      callAvatar('resetOrbit'); showToast('Ракурс сброшен');
    } else if (action === 'triggerNod') {
      callAvatar('triggerNod'); showToast('Кивок');
    } else {
      callAvatar('triggerAction', action, 2.0); showToast(`Демо-действие: ${action}`);
    }
  }));
  $('#modelFile').addEventListener('change', (event) => {
    const file = event.target.files && event.target.files[0];
    if (!file) return;
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = URL.createObjectURL(file);
    avatarStyle = file.name;
    avatarRenderer = 'web3d';
    $('#rendererMode').value = 'web3d';
    avatarSprite.hidden = true; avatarFrame.hidden = false;
    updateAvatarCaption();
    callAvatar('setStyle', file.name, objectUrl);
    showToast(`Модель выбрана: ${file.name} · используется только в этой вкладке`);
  });

  // Temporary live QA bridge. The viewer token is tab-scoped and sent only
  // in a same-origin header; it is never appended to a URL or stored long-term.
  const QA_TOKEN_KEY = 'noah-visual-qa-viewer-token-v1';
  let qaViewerToken = '';
  let qaInfo = null;
  let qaLastResultSeq = 0;
  let qaFrameObjectUrl = '';
  try { qaViewerToken = sessionStorage.getItem(QA_TOKEN_KEY) || ''; } catch (_) { /* storage disabled */ }
  const qaConnection = $('#qaConnection');
  const qaExpiry = $('#qaExpiry');
  const qaFrame = $('#liveFrame');
  const qaFramePlaceholder = $('#qaFramePlaceholder');
  const qaFrameMeta = $('#qaFrameMeta');
  const qaResults = $('#qaResults');

  function clearQaViewerToken(message = 'Сессия не подключена') {
    qaViewerToken = '';
    qaInfo = null;
    qaLastResultSeq = 0;
    qaResults.replaceChildren();
    const emptyResults = document.createElement('p');
    emptyResults.className = 'muted-copy';
    emptyResults.textContent = 'Команд пока нет.';
    qaResults.append(emptyResults);
    try { sessionStorage.removeItem(QA_TOKEN_KEY); } catch (_) { /* storage disabled */ }
    if (qaFrameObjectUrl) URL.revokeObjectURL(qaFrameObjectUrl);
    qaFrameObjectUrl = '';
    qaFrame.hidden = true;
    qaFrame.removeAttribute('src');
    qaFramePlaceholder.hidden = false;
    qaFramePlaceholder.textContent = 'Пока нет кадра. Запусти агент Windows и оставь окно Noah открытым.';
    qaFrameMeta.textContent = message;
    qaExpiry.textContent = 'Сессия не подключена';
  }

  async function qaRequest(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (qaViewerToken) headers['X-Bridge-Token'] = qaViewerToken;
    const response = await fetch(path, { ...options, headers, cache: 'no-store' });
    let payload = {};
    try { payload = await response.json(); } catch (_) { /* image endpoints are fetched separately */ }
    if (!response.ok || payload.ok === false) {
      throw new Error(payload.error || `HTTP ${response.status}`);
    }
    return payload;
  }

  async function refreshQaInfo() {
    try {
      const response = await fetch('/api/bridge/info', { cache: 'no-store' });
      const info = await response.json();
      qaInfo = info;
      if (!info.enabled) {
        if (qaViewerToken) clearQaViewerToken('Временный мост выключен или истёк.');
        qaConnection.textContent = 'Мост выключен';
        qaExpiry.textContent = 'Сессия не подключена';
        return;
      }
      if (qaViewerToken && !info.viewerPaired) clearQaViewerToken('Токен просмотрщика больше не действует.');
      if (!qaViewerToken) {
        qaConnection.textContent = info.pairingAvailable ? 'Ожидает сопряжения' : 'Нужен новый код сопряжения';
        qaExpiry.textContent = info.pairingAvailable ? `Код действует ещё ${info.pairingExpiresInSeconds || 0} с` : 'Сессия не подключена';
      } else {
        qaConnection.textContent = info.agentConnected ? 'Windows-агент онлайн' : (info.agentPaired ? 'Агент подключён · ждём сигнал' : 'Браузер связан · ждём Windows-агент');
        if (info.testRunning) qaConnection.textContent += ' · тест выполняется';
        qaExpiry.textContent = `Сессия истечёт через ${Math.ceil((info.expiresInSeconds || 0) / 60)} мин`;
      }
    } catch (_) {
      qaConnection.textContent = 'Сервер стенда недоступен';
      qaExpiry.textContent = 'Статус моста не получен';
    }
  }

  async function pairQaViewer() {
    const code = $('#qaPairCode').value.trim().toUpperCase();
    if (!/^[A-HJ-NP-Z2-9]{12}$/.test(code)) { showToast('Код сопряжения должен содержать 12 символов'); return; }
    const button = $('#qaPair'); button.disabled = true;
    try {
      const payload = await qaRequest('/api/bridge/pair', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ role: 'viewer', code }),
      });
      if (!payload.token) throw new Error('Сервер не выдал токен просмотрщика.');
      qaViewerToken = payload.token;
      try { sessionStorage.setItem(QA_TOKEN_KEY, qaViewerToken); } catch (_) { /* in-memory session still works */ }
      $('#qaPairCode').value = '';
      showToast('Браузер сопряжён. Теперь запусти Windows-агент.');
      await refreshQaInfo();
      await pollQaResults();
    } catch (error) {
      showToast(`Сопряжение не выполнено: ${error.message}`, 4200);
    } finally { button.disabled = false; }
  }

  async function qaHeartbeat() {
    if (!qaViewerToken) return;
    // Keep the short-lived local session alive while the owner switches to the
    // Windows confirmation dialog or another app. The server still expires it
    // after a bounded idle grace and the hard session TTL.
    try { await qaRequest('/api/bridge/heartbeat'); }
    catch (error) {
      if (/401|410|token|expired|closed/i.test(error.message)) clearQaViewerToken('Сессия завершена или отозвана.');
    }
  }

  async function pollQaFrame() {
    if (!qaViewerToken || document.hidden || !$('[data-page="live"]').classList.contains('active')) return;
    try {
      const meta = await qaRequest('/api/bridge/meta');
      if (!meta.frameAvailable) {
        qaFrameMeta.textContent = qaInfo && qaInfo.agentConnected ? 'Агент онлайн; ожидаю окно Noah.' : 'Ожидаю Windows-агент.';
        return;
      }
      const response = await fetch('/api/bridge/frame', { headers: { 'X-Bridge-Token': qaViewerToken }, cache: 'no-store' });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const blob = await response.blob();
      if (blob.type !== 'image/png') throw new Error('Ожидался PNG-кадр окна Noah.');
      if (qaFrameObjectUrl) URL.revokeObjectURL(qaFrameObjectUrl);
      qaFrameObjectUrl = URL.createObjectURL(blob);
      qaFrame.src = qaFrameObjectUrl;
      qaFrame.hidden = false;
      qaFramePlaceholder.hidden = true;
      const m = meta.metadata || {};
      const dims = m.width && m.height ? `${m.width}×${m.height}` : 'размер не указан';
      const capturedAt = Number(m.capturedAt);
      const hasCaptureTime = Number.isFinite(capturedAt) && capturedAt > 0;
      const captured = hasCaptureTime ? new Date(capturedAt * 1000).toLocaleTimeString() : 'время не указано';
      const ageSeconds = hasCaptureTime ? Math.max(0, Math.floor(Date.now() / 1000 - capturedAt)) : null;
      const freshness = ageSeconds === null ? '' : ageSeconds > 5 ? ` · УСТАРЕЛ: ${ageSeconds} с` : ` · ${ageSeconds} с назад`;
      qaFrameMeta.textContent = `Реальный кадр окна Noah · ${dims} · снят ${captured}${freshness}`;
    } catch (error) {
      if (/401|410|token|expired|closed/i.test(error.message)) clearQaViewerToken('Сессия завершена или отозвана.');
    }
  }

  function addQaResult(item) {
    if (!qaResults) return;
    if (qaResults.querySelector('.muted-copy')) qaResults.replaceChildren();
    const row = document.createElement('div'); row.className = 'qa-result';
    const status = document.createElement('b'); status.textContent = String(item.status || 'result').toUpperCase();
    const message = document.createElement('span');
    const when = item.ts ? new Date(Number(item.ts) * 1000).toLocaleTimeString() : '';
    message.textContent = `${when ? `${when} · ` : ''}${item.message || ''}${item.output ? `\n${item.output}` : ''}`;
    row.append(status, message); qaResults.prepend(row);
    while (qaResults.children.length > 30) qaResults.lastElementChild.remove();
  }

  async function pollQaResults() {
    if (!qaViewerToken) return;
    try {
      const payload = await qaRequest(`/api/bridge/results?since=${qaLastResultSeq}`);
      (payload.results || []).forEach((item) => {
        qaLastResultSeq = Math.max(qaLastResultSeq, Number(item.seq) || 0);
        addQaResult(item);
      });
    } catch (error) {
      if (/401|410|token|expired|closed/i.test(error.message)) clearQaViewerToken('Сессия завершена или отозвана.');
    }
  }

  async function queueQaCommand(command) {
    if (!qaViewerToken) { showToast('Сначала сопряги браузер и Windows-агент'); return false; }
    try {
      const payload = await qaRequest('/api/bridge/commands', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(command),
      });
      if (payload.id) addQaResult({ status: 'queued', message: `Команда поставлена в очередь · ${payload.id}` });
      showToast('Команда передана Windows-агенту');
      return true;
    } catch (error) {
      showToast(`Команда отклонена: ${error.message}`, 4200);
      return false;
    }
  }

  $('#qaPair').addEventListener('click', pairQaViewer);
  $('#qaRefreshFrame').addEventListener('click', async () => { await refreshQaInfo(); await pollQaFrame(); });
  $('#qaNavigateBtn').addEventListener('click', () => queueQaCommand({ type: 'navigate', page: $('#qaNavigate').value }));
  $('#qaScrollUp').addEventListener('click', () => queueQaCommand({ type: 'scroll', delta: 800 }));
  $('#qaScrollDown').addEventListener('click', () => queueQaCommand({ type: 'scroll', delta: -800 }));
  $('#qaChatForm').addEventListener('submit', (event) => {
    event.preventDefault();
    const text = $('#qaChatText').value.trim();
    if (!text) return;
    queueQaCommand({ type: 'chat.send', text }).then((ok) => { if (ok) $('#qaChatText').value = ''; });
  });
  $('#qaActionForm').addEventListener('submit', (event) => {
    event.preventDefault();
    const name = $('#qaActionName').value.trim();
    let args;
    try { args = JSON.parse($('#qaActionArgs').value || '{}'); } catch (_) { showToast('Параметры должны быть корректным JSON'); return; }
    if (!name || !args || typeof args !== 'object' || Array.isArray(args)) { showToast('Укажи имя действия и JSON-объект аргументов'); return; }
    queueQaCommand({ type: 'action.run', name, args });
  });
  $('#qaTestForm').addEventListener('submit', (event) => {
    event.preventDefault();
    const profile = $('#qaTestProfile').value;
    if (!Object.prototype.hasOwnProperty.call(TEST_PROFILE_LABELS, profile)) { showToast('Неизвестный профиль проверки'); return; }
    const label = TEST_PROFILE_LABELS[profile];
    if (!window.confirm(`Запросить запуск «${label}» на Windows-ПК?\n\nНа самом ПК появится отдельное подтверждение. Код запуска не меняется.`)) return;
    queueQaCommand({ type: 'test.run', profile });
  });
  const TEST_PROFILE_LABELS = Object.freeze({
    supervisor_ipc: 'IPC Надзирателя',
    wake_native: 'Native Core и wake PCM',
    full_pytest: 'Полный pytest',
    full_check: 'Аппаратная проверка + lint + pytest',
  });
  $('#qaCloseSession').addEventListener('click', async () => {
    if (!qaViewerToken || !window.confirm('Завершить live-мост и отозвать токены браузера и Windows-агента?')) return;
    try { await qaRequest('/api/bridge/close', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }); }
    catch (_) { /* local token is still cleared below */ }
    clearQaViewerToken('Мост завершён пользователем.');
    qaConnection.textContent = 'Сессия отозвана';
    showToast('Live QA мост завершён и отозван');
  });
  refreshQaInfo();
  window.setInterval(() => {
    refreshQaInfo();
    qaHeartbeat();
    pollQaFrame();
    pollQaResults();
  }, 2500);

  // Island, profile and window controls are visual-only.
  const islandPanel = $('#islandPanel');
  $('#islandToggle').addEventListener('click', () => { islandPanel.hidden = !islandPanel.hidden; });
  $('#islandClose').addEventListener('click', () => { islandPanel.hidden = true; });
  $('#toastClose').addEventListener('click', () => $('#reminderToast').hidden = true);
  $('.profile-button').addEventListener('click', () => showToast('Профиль default · переключение профиля отключено в стенде'));
  $('.collapse-button').addEventListener('click', () => {
    $('.shell').classList.toggle('sidebar-collapsed');
    showToast('Размер навигации переключён');
  });

  fetch('/api/status', { cache: 'no-store' }).then((response) => response.json()).then((status) => {
    document.title = `NOAH v${status.version} — Windows-style visual bench`;
    document.body.dataset.web3d = status.web3dAssets ? 'ready' : 'missing';
  }).catch(() => {});
  loadIcons();
})();
