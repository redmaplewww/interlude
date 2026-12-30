'use strict';
(() => {
  const root = $('civil');
  if (!root) return;

  const SUBJECTS = [
    ['all', '全部模块'],
    ['commonsense', '常识判断'],
    ['verbal', '言语理解'],
    ['quant', '数量关系'],
    ['logic', '判断推理'],
    ['data', '资料分析'],
  ];
  const SUBJECTS_ONLY = SUBJECTS.filter(([key]) => key !== 'all');
  const SUBJECT_MAP = Object.fromEntries(SUBJECTS);
  const MODES = [
    ['smart', '智能推荐'],
    ['mistakes', '错题与到期优先'],
    ['unseen', '未做新题'],
    ['favorites', '收藏专练'],
    ['random', '随机抽题'],
  ];
  const DIFF_MAP = { 1: '基础', 2: '中等', 3: '进阶' };
  const TABS = ['practice', 'mock', 'mistakes', 'bank', 'stats'];
  const MISTAKE_PAGE_SIZE = 10;
  const BANK_PAGE_SIZE = 10;
  const MOCK_PRESETS = [
    {
      preset: 'quick10',
      title: '10 题碎片快测',
      meta: '8 分钟',
      desc: '跨模块随机抽 10 题',
      action: '开始 10 题',
    },
    {
      preset: 'module15',
      title: '15 题单模块专项',
      meta: '12 分钟',
      desc: '自选一个模块做专项',
      action: '开始 15 题',
      pickSubject: true,
    },
    {
      preset: 'mini20',
      title: '20 题行测微模考',
      meta: '18 分钟',
      desc: '五模块均衡组卷，含整套资料分析',
      action: '开始 20 题',
    },
  ];
  const EMPTY_REASONS = {
    no_mistakes: '当前范围没有待巩固错题。',
    all_seen: '当前范围的新题都做过了，换个模式或模块试试。',
    no_favorites: '还没有收藏题目，点题头 ☆ 收藏几道再练。',
    no_questions: '当前筛选条件下暂无题目。',
  };

  let tab = 'practice';
  let statsData = null;
  let prefsLoaded = false;
  let statsEpoch = 0;

  // 速刷练习
  let practiceSubject = 'all';
  let practiceTopic = '';
  let practiceDifficulty = '';
  let practiceMode = 'smart';
  let currentQuestion = null;
  let currentResult = null;
  let practiceEmptyReason = null;
  let practiceSubmitting = false;
  let practiceDrill = null;
  let practiceMaterialId = null;
  let practiceInterval = null;
  let questionStartedAt = 0;
  let questionElapsedBase = 0;
  let practiceEpoch = 0;
  let practiceNoteDraft = null;

  // 限时模考
  let mockSession = null;
  let mockReport = null;
  let mockAnswers = {};
  let mockFlags = new Set();
  let mockIndex = 0;
  let mockModuleSubject = 'verbal';
  let mockTimer = null;
  let mockDeadline = 0;
  let mockDurationMs = 0;
  let mockStartAt = 0;
  let mockStarting = false;
  let mockSubmitting = false;
  let mockMaterialId = null;

  // 错题与收藏
  let mistakeTab = 'active';
  let mistakeSubject = 'all';
  let mistakeSearch = '';
  let mistakePage = 0;
  let mistakeData = null;
  let mistakeEpoch = 0;
  let mistakeExpanded = new Set();
  let mistakeRedo = new Map();
  let mistakeNoteDrafts = new Map();
  let mistakeSearchTimer = null;

  // 题库工坊
  let bankSubject = 'all';
  let bankTopic = '';
  let bankSource = 'all';
  let bankFavOnly = false;
  let bankSearch = '';
  let bankPage = 0;
  let bankData = null;
  let bankEpoch = 0;
  let showAddForm = false;
  let editingId = null;
  let showPaste = false;
  let pastePreview = null;
  let pasteSubject = 'commonsense';
  let pasteParsing = false;
  let pasteImporting = false;
  let bankSearchTimer = null;

  // 模考报告
  let reportNoteDrafts = new Map();

  function esc(value) {
    return String(value ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function num(value, fallback = 0) {
    const n = Number(value);
    return Number.isFinite(n) ? n : fallback;
  }

  function clampPct(value) {
    return Math.max(0, Math.min(100, num(value, 0)));
  }

  function formatClock(totalSeconds) {
    const s = Math.max(0, Math.floor(num(totalSeconds, 0)));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
  }

  function formatMs(ms) {
    return formatClock(Math.round(num(ms, 0) / 1000));
  }

  function formatWhen(ts) {
    const raw = num(ts, 0);
    if (!raw) return '';
    const date = new Date(raw < 1e12 ? raw * 1000 : raw);
    if (Number.isNaN(date.getTime())) return '';
    const mm = String(date.getMonth() + 1).padStart(2, '0');
    const dd = String(date.getDate()).padStart(2, '0');
    const hh = String(date.getHours()).padStart(2, '0');
    const mi = String(date.getMinutes()).padStart(2, '0');
    return `${mm}月${dd}日 ${hh}:${mi}`;
  }

  function subjectOptions(includeAll = true, selected = 'all') {
    const list = includeAll ? SUBJECTS : SUBJECTS_ONLY;
    return list.map(([key, name]) => `<option value="${key}"${key === selected ? ' selected' : ''}>${esc(name)}</option>`).join('');
  }

  function difficultyOptions(selected = '') {
    return `<option value="">全部难度</option>` + [1, 2, 3].map(level => `<option value="${level}"${String(selected) === String(level) ? ' selected' : ''}>${esc(DIFF_MAP[level])}</option>`).join('');
  }

  function modeOptions(selected = 'smart') {
    return MODES.map(([key, name]) => `<option value="${key}"${key === selected ? ' selected' : ''}>${esc(name)}</option>`).join('');
  }

  function optionButtons(options, opts = {}) {
    const mode = opts.mode || 'answer';
    const chosen = opts.chosen || '';
    const correct = opts.correct || '';
    const disabled = Boolean(opts.disabled) || mode === 'static' || (mode === 'answer' && Boolean(correct));
    return (options || []).map(opt => {
      const key = String(opt.key || '').toUpperCase();
      let cls = 'cv-opt';
      if (correct) {
        if (key === correct) cls += ' is-correct';
        else if (chosen && key === chosen) cls += ' is-wrong';
      } else if (chosen && key === chosen) {
        cls += ' is-selected';
      }
      let attr = '';
      if (mode === 'answer') attr = `data-cv-choice="${esc(key)}"`;
      else if (mode === 'mock') attr = `data-mock-choice="${esc(key)}"`;
      else if (mode === 'redo') attr = `data-redo-choice="${esc(key)}" data-redo-qid="${esc(opts.questionId || '')}"`;
      return `<button type="button" class="${cls}" ${attr} ${disabled ? 'disabled' : ''}>
        <span class="cv-opt-key">${esc(key)}</span>
        <span class="cv-opt-text">${esc(opt.text ?? '')}</span>
      </button>`;
    }).join('');
  }

  function renderDataTable(table) {
    if (!table || !Array.isArray(table.headers) || !Array.isArray(table.rows)) return '';
    const head = table.headers.map(cell => `<th>${esc(cell)}</th>`).join('');
    const body = table.rows.map(row => {
      const cells = Array.isArray(row) ? row : [];
      return `<tr>${cells.map(cell => `<td>${esc(cell)}</td>`).join('')}</tr>`;
    }).join('');
    return `<div class="cv-table-wrap"><table class="cv-data-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
  }

  function materialHtml(material, siblings = [], currentId = '', siblingAttr = 'data-cv-sibling') {
    if (!material) return '';
    const sibs = (siblings || [])
      .filter(item => item && item.id !== undefined && item.id !== null)
      .slice()
      .sort((a, b) => num(a.order) - num(b.order));
    const current = String(currentId ?? '');
    const siblingBar = sibs.length > 1
      ? `<div class="cv-siblings" role="group" aria-label="同组小题">
          ${sibs.map((item, idx) => {
            const order = num(item.order, idx + 1) || (idx + 1);
            const active = String(item.id) === current;
            return `<button type="button" class="cv-sibling${active ? ' is-active' : ''}" ${siblingAttr}="${esc(item.id)}">第 ${esc(order)} 问</button>`;
          }).join('')}
        </div>`
      : '';
    return `<section class="cv-material">
      <div class="cv-material-head">
        <strong>${esc(material.title || '资料')}</strong>
        ${sibs.length > 1 ? `<span>共 ${sibs.length} 问</span>` : ''}
      </div>
      ${material.text ? `<p class="cv-material-text">${esc(material.text)}</p>` : ''}
      ${renderDataTable(material.table)}
      ${siblingBar}
    </section>`;
  }

  function buildShell() {
    const practiceFilterOptions = SUBJECTS.map(([key, name]) => `<option value="${key}">${esc(name)}</option>`).join('');
    const difficultyOpts = difficultyOptions('');
    const modeOpts = modeOptions('smart');
    const pasteSubjects = subjectOptions(false, pasteSubject);
    const mistakeScopeButtons = [
      ['active', '待巩固错题', 'cv-scope-active-count'],
      ['resolved', '已掌握错题', 'cv-scope-resolved-count'],
      ['favorites', '收藏夹', 'cv-scope-favorites-count'],
      ['notes', '我的笔记', 'cv-scope-notes-count'],
    ].map(([key, label, countId]) => `<button type="button" data-cv-scope="${key}" aria-pressed="${key === 'active'}"><span>${label}</span><em id="${countId}">0</em></button>`).join('');

    return `
      <div class="cv-tools">
        <div class="cv-tabs" role="tablist" aria-label="考公刷题子功能">
          <button type="button" role="tab" data-cv-tab="practice" aria-selected="true">速刷练习</button>
          <button type="button" role="tab" data-cv-tab="mock" aria-selected="false">限时模考</button>
          <button type="button" role="tab" data-cv-tab="mistakes" aria-selected="false">错题与收藏</button>
          <button type="button" role="tab" data-cv-tab="bank" aria-selected="false">题库工坊</button>
          <button type="button" role="tab" data-cv-tab="stats" aria-selected="false">能力诊断</button>
        </div>
        <div class="cv-quick-bar">
          <button type="button" class="cv-btn" id="cv-popup-mode"></button>
        </div>
      </div>

      <div id="cv-panel-practice" role="tabpanel">
        <div class="cv-grid">
          <div class="cv-card cv-practice-card">
            <div class="cv-filters">
              <select id="cv-practice-subject" aria-label="刷题模块">${practiceFilterOptions}</select>
              <select id="cv-practice-topic" aria-label="二级考点"><option value="">全部考点</option></select>
              <select id="cv-practice-difficulty" aria-label="题目难度">${difficultyOpts}</select>
              <select id="cv-practice-mode" aria-label="刷题模式">${modeOpts}</select>
              <button type="button" class="cv-btn ghost" id="cv-skip">换一题</button>
            </div>
            <div id="cv-material-host"></div>
            <div id="cv-question-main"></div>
          </div>
          <aside class="cv-side">
            <div class="cv-card">
              <div class="cv-qhead"><strong>今日目标</strong><span id="cv-goal-text" class="cv-badge soft"></span></div>
              <div class="cv-goal-wrap">
                <div class="cv-goal-ring" id="cv-goal-ring" style="--pct:0">
                  <div class="cv-goal-ring-inner">
                    <strong id="cv-goal-done">0</strong>
                    <span id="cv-goal-total">/ 20 题</span>
                  </div>
                </div>
              </div>
              <div class="cv-stat-grid" id="cv-mini-stats"></div>
            </div>
            <div class="cv-card">
              <div class="cv-qhead"><strong>待巩固错题</strong><span id="cv-shortcut-count" class="cv-badge warn">0</span></div>
              <div class="cv-quick-bar">
                <button type="button" class="cv-btn primary" id="cv-shortcut-drill">刷错题</button>
                <button type="button" class="cv-btn ghost" id="cv-shortcut-open">错题本</button>
              </div>
            </div>
            <div class="cv-card">
              <div class="cv-qhead"><strong>在对话框旁打开</strong></div>
              <div class="cv-offer-list" id="cv-offer-hosts"></div>
              <div id="cv-offer-msg" class="cv-offer-msg" role="status"></div>
            </div>
          </aside>
        </div>
      </div>

      <div id="cv-panel-mock" role="tabpanel" hidden>
        <div id="cv-mock-home"></div>
        <div id="cv-mock-exam" hidden>
          <div class="cv-mock-topbar">
            <div class="cv-mock-topline">
              <strong id="cv-mock-title"></strong>
              <span id="cv-mock-countdown" class="cv-countdown">00:00</span>
              <button type="button" class="cv-btn primary" id="cv-mock-submit">交卷</button>
            </div>
            <div class="cv-countdown-track"><div class="cv-countdown-fill" id="cv-mock-countdown-bar"></div></div>
          </div>
          <div class="cv-grid">
            <div class="cv-card">
              <div id="cv-mock-material-host"></div>
              <div id="cv-mock-qmain"></div>
            </div>
            <aside class="cv-side">
              <div class="cv-card">
                <div class="cv-mock-progress">
                  <span id="cv-mock-answered"></span>
                  <span id="cv-mock-flagged"></span>
                </div>
                <div class="cv-mock-grid" id="cv-mock-grid"></div>
              </div>
            </aside>
          </div>
        </div>
        <div id="cv-mock-report" hidden></div>
      </div>

      <div id="cv-panel-mistakes" role="tabpanel" hidden>
        <div class="cv-card">
          <div class="cv-scope-tabs" role="group" aria-label="错题范围">${mistakeScopeButtons}</div>
          <div class="cv-filters">
            <select id="cv-m-subject" aria-label="错题模块">${practiceFilterOptions}</select>
            <input id="cv-m-search" type="search" placeholder="搜索题干、考点、解析或笔记">
            <button type="button" class="cv-btn primary" id="cv-m-drill">抽 10 题专练</button>
            <div class="cv-export-group" aria-label="导出当前范围">
              <a class="cv-btn ghost" id="cv-m-export-md" href="/civil-export?scope=mistakes&amp;format=md&amp;subject=all">Markdown 讲义</a>
              <a class="cv-btn ghost" id="cv-m-export-csv" href="/civil-export?scope=mistakes&amp;format=csv&amp;subject=all">CSV</a>
              <a class="cv-btn ghost" id="cv-m-export-json" href="/civil-export?scope=mistakes&amp;format=json&amp;subject=all">JSON</a>
            </div>
          </div>
          <div class="cv-list" id="cv-mistake-list"></div>
          <div class="cv-pagination" id="cv-mistake-pager"></div>
        </div>
      </div>

      <div id="cv-panel-bank" role="tabpanel" hidden>
        <div class="cv-card">
          <div class="cv-filters">
            <select id="cv-b-subject" aria-label="题库模块">${practiceFilterOptions}</select>
            <select id="cv-b-topic" aria-label="题库考点"><option value="">全部考点</option></select>
            <select id="cv-b-source" aria-label="题目来源">
              <option value="all">全部来源</option>
              <option value="builtin">内置题库</option>
              <option value="custom">自定义题库</option>
            </select>
            <input id="cv-b-search" type="search" placeholder="搜索题干、考点或解析">
            <label class="cv-check"><input type="checkbox" id="cv-b-fav"> 仅看收藏</label>
            <button type="button" class="cv-btn primary" id="cv-toggle-paste">粘贴真题文本解析入库</button>
            <button type="button" class="cv-btn" id="cv-toggle-add">+ 单题录入</button>
            <button type="button" class="cv-btn ghost" id="cv-import-btn">导入 JSON</button>
            <input type="file" id="cv-import-file" accept=".json,application/json" hidden>
            <a class="cv-btn ghost" id="cv-b-export" href="/civil-export?scope=all&amp;format=json&amp;subject=all">导出题库</a>
          </div>

          <div id="cv-paste-panel" class="cv-paste-panel" hidden>
            <div class="cv-paste-grid">
              <select id="cv-paste-subject" aria-label="入库模块">${pasteSubjects}</select>
              <input id="cv-paste-topic" type="text" placeholder="默认考点（不填则记为“真题导入”）">
            </div>
            <textarea id="cv-paste-text" rows="8" placeholder="粘贴真题文本，可一次粘贴多道题"></textarea>
            <details class="cv-format-example">
              <summary>格式示例</summary>
              <pre>1. 题干内容
A. 选项一
B. 选项二
C. 选项三
D. 选项四
答案：A
解析：可选
秒杀切入点：可选</pre>
            </details>
            <div class="cv-actions">
              <div class="cv-quick-bar">
                <button type="button" class="cv-btn primary" id="cv-paste-preview">解析预览</button>
                <button type="button" class="cv-btn primary" id="cv-paste-import" disabled>确认入库</button>
              </div>
              <button type="button" class="cv-btn ghost" id="cv-paste-cancel">取消</button>
            </div>
            <div id="cv-paste-result"></div>
          </div>

          <form id="cv-add-form" class="cv-form" hidden>
            <div class="full cv-form-title" id="cv-form-title">单题录入</div>
            <select id="cv-f-subject" aria-label="科目">${subjectOptions(false, 'commonsense')}</select>
            <input id="cv-f-topic" type="text" placeholder="考点（如 逻辑填空）">
            <select id="cv-f-diff" aria-label="难度">
              <option value="1">基础</option>
              <option value="2" selected>中等</option>
              <option value="3">进阶</option>
            </select>
            <input id="cv-f-kp" type="text" placeholder="秒杀切入点（可选）">
            <input id="cv-f-rec" type="number" min="5" max="600" step="1" value="50" placeholder="建议用时（秒）" aria-label="建议用时（秒）">
            <textarea id="cv-f-stem" class="full" placeholder="输入题干内容" required></textarea>
            <input id="cv-f-a" type="text" placeholder="选项 A" required>
            <input id="cv-f-b" type="text" placeholder="选项 B" required>
            <input id="cv-f-c" type="text" placeholder="选项 C" required>
            <input id="cv-f-d" type="text" placeholder="选项 D" required>
            <select id="cv-f-ans" aria-label="正确答案">
              <option value="A">答案 A</option>
              <option value="B">答案 B</option>
              <option value="C">答案 C</option>
              <option value="D">答案 D</option>
            </select>
            <textarea id="cv-f-exp" class="full" placeholder="解析（可选）"></textarea>
            <div class="full cv-actions">
              <button type="submit" class="cv-btn primary" id="cv-f-submit">保存题目</button>
              <button type="button" class="cv-btn ghost" id="cv-cancel-add">取消</button>
            </div>
          </form>

          <div class="cv-list" id="cv-bank-list"></div>
          <div class="cv-pagination" id="cv-bank-pager"></div>
        </div>
      </div>

      <div id="cv-panel-stats" role="tabpanel" hidden>
        <div class="cv-grid">
          <div class="cv-stack">
            <div class="cv-card">
              <div class="cv-qhead"><strong>能力诊断</strong></div>
              <div class="cv-stat-grid" id="cv-stats-overview"></div>
              <div class="cv-goal-row">
                <label for="cv-goal-input">每日目标（题）</label>
                <input id="cv-goal-input" type="number" min="5" max="200" step="1">
                <button type="button" class="cv-btn primary" id="cv-save-goal">保存目标</button>
              </div>
            </div>
            <div class="cv-card">
              <div class="cv-qhead"><strong>五大模块正确率 × 平均用时</strong></div>
              <div class="cv-diag-list" id="cv-subject-bars"></div>
            </div>
            <div class="cv-card">
              <div class="cv-qhead"><strong>薄弱二级考点</strong></div>
              <div id="cv-weak-topics"></div>
            </div>
          </div>
          <aside class="cv-side">
            <div class="cv-card">
              <div class="cv-qhead"><strong>近 12 周刷题热力图</strong></div>
              <div class="cv-heatmap-wrap" id="cv-heatmap"></div>
              <div class="cv-heatmap-legend" aria-hidden="true">
                <span>少</span>
                <i class="cv-heat-cell"></i>
                <i class="cv-heat-cell is-l1"></i>
                <i class="cv-heat-cell is-l2"></i>
                <i class="cv-heat-cell is-l3"></i>
                <i class="cv-heat-cell is-l4"></i>
                <span>多</span>
              </div>
            </div>
            <div class="cv-card">
              <div class="cv-qhead"><strong>历史模考记录</strong></div>
              <div id="cv-stats-mocks"></div>
            </div>
          </aside>
        </div>
      </div>
    `;
  }

  function isCivilVisible() {
    if (document.visibilityState === 'hidden' || root.hidden) return false;
    const id = location.hash.slice(1);
    return id === 'civil' || id.startsWith('civil/');
  }

  // -- 练习计时器 -------------------------------------------------------

  function getPracticeElapsed() {
    const running = questionStartedAt ? Math.max(0, performance.now() - questionStartedAt) : 0;
    return Math.max(0, questionElapsedBase + running);
  }

  function clearPracticeInterval() {
    if (practiceInterval) {
      clearInterval(practiceInterval);
      practiceInterval = null;
    }
  }

  function updatePracticeTimerDisplay() {
    const node = $('cv-timer');
    if (!node) return;
    const elapsed = Math.floor(getPracticeElapsed() / 1000);
    const recommended = Math.max(1, Math.round(num(currentResult?.recommendedSeconds ?? currentQuestion?.recommendedSeconds, 45)));
    node.textContent = `${formatClock(elapsed)} / 建议 ${recommended}s`;
    node.classList.toggle('is-over', elapsed > recommended);
  }

  function pausePracticeTimer() {
    if (questionStartedAt) {
      questionElapsedBase += Math.max(0, performance.now() - questionStartedAt);
      questionStartedAt = 0;
    }
    clearPracticeInterval();
    updatePracticeTimerDisplay();
  }

  function resumePracticeTimer() {
    if (!currentQuestion || currentResult || practiceInterval) return;
    if (!isCivilVisible() || tab !== 'practice') return;
    if (!questionStartedAt) questionStartedAt = performance.now();
    practiceInterval = setInterval(() => {
      if (!isCivilVisible() || tab !== 'practice' || !currentQuestion || currentResult) {
        pausePracticeTimer();
        return;
      }
      updatePracticeTimerDisplay();
    }, 250);
    updatePracticeTimerDisplay();
  }

  function resetPracticeTimer() {
    clearPracticeInterval();
    questionStartedAt = 0;
    questionElapsedBase = 0;
    if (currentQuestion && !currentResult) resumePracticeTimer();
    updatePracticeTimerDisplay();
  }

  // -- 模考计时器 -------------------------------------------------------

  function stopMockTimer() {
    if (mockTimer) {
      clearInterval(mockTimer);
      mockTimer = null;
    }
  }

  function updateMockTimerDisplay() {
    if (!mockSession) return;
    const remainingMs = Math.max(0, mockDeadline - Date.now());
    const remainingSec = Math.ceil(remainingMs / 1000);
    const node = $('cv-mock-countdown');
    if (node) {
      node.textContent = formatClock(remainingSec);
      node.classList.toggle('is-low', remainingSec <= 60);
    }
    const bar = $('cv-mock-countdown-bar');
    if (bar) {
      const pct = mockDurationMs > 0 ? clampPct(remainingMs / mockDurationMs * 100) : 0;
      bar.style.width = pct.toFixed(2) + '%';
      bar.classList.toggle('is-low', remainingSec <= 60);
    }
  }

  function startMockTimer() {
    stopMockTimer();
    if (!mockSession || mockReport || tab !== 'mock' || !isCivilVisible()) return;
    if (mockDeadline - Date.now() <= 0) {
      updateMockTimerDisplay();
      submitMock(true);
      return;
    }
    updateMockTimerDisplay();
    mockTimer = setInterval(() => {
      if (!isCivilVisible() || tab !== 'mock' || !mockSession || mockReport) {
        stopMockTimer();
        return;
      }
      updateMockTimerDisplay();
      if (mockDeadline - Date.now() <= 0) {
        stopMockTimer();
        submitMock(true);
      }
    }, 250);
  }

  function stopAllTimers() {
    pausePracticeTimer();
    stopMockTimer();
    if (mistakeSearchTimer) {
      clearTimeout(mistakeSearchTimer);
      mistakeSearchTimer = null;
    }
    if (bankSearchTimer) {
      clearTimeout(bankSearchTimer);
      bankSearchTimer = null;
    }
  }

  // -- 统计 -------------------------------------------------------------

  function mergeScopeCountsFromStats(stats) {
    if (!stats || !mistakeData) return;
    if (stats.activeMistakes !== undefined) mistakeData.activeCount = stats.activeMistakes;
    if (stats.resolvedMistakes !== undefined) mistakeData.resolvedCount = stats.resolvedMistakes;
    if (stats.favoriteCount !== undefined) mistakeData.favoriteCount = stats.favoriteCount;
    if (stats.notedCount !== undefined) mistakeData.notedCount = stats.notedCount;
  }

  function applyStats(stats) {
    if (!stats) return;
    statsData = stats;
    mergeScopeCountsFromStats(stats);
    renderStatsWidgets();
  }

  async function loadStats() {
    const epoch = ++statsEpoch;
    try {
      const data = await post('civil-stats', {});
      if (epoch !== statsEpoch) return;
      statsData = data;
      mergeScopeCountsFromStats(data);
      if (!prefsLoaded) {
        const prefs = data.prefs || {};
        practiceSubject = SUBJECTS.some(([key]) => key === prefs.subject) ? prefs.subject : 'all';
        practiceMode = MODES.some(([key]) => key === prefs.practiceMode) ? prefs.practiceMode : 'smart';
        prefsLoaded = true;
        syncPracticeFilters();
      }
      renderStatsWidgets();
    } catch (e) {
      toast('读取考公统计失败：' + e.message);
    }
  }

  function topicListFor(subject) {
    const map = statsData?.topicsBySubject || {};
    const out = [];
    const push = item => {
      const topic = typeof item === 'string' ? item : (item?.topic || item?.name || '');
      if (topic && !out.includes(topic)) out.push(topic);
    };
    if (subject === 'all') {
      if (Array.isArray(map)) {
        map.forEach(item => push(item));
      } else if (map && typeof map === 'object') {
        Object.values(map).forEach(list => {
          if (Array.isArray(list)) list.forEach(item => push(item));
        });
      }
    } else if (Array.isArray(map)) {
      map.forEach(item => {
        if (item && (item.subject === subject || !item.subject)) push(item);
      });
    } else if (map && typeof map === 'object' && Array.isArray(map[subject])) {
      map[subject].forEach(item => push(item));
    }
    return out;
  }

  function refreshPracticeTopicOptions(subject = practiceSubject, selected = practiceTopic) {
    const sel = $('cv-practice-topic');
    if (!sel) return;
    const topics = topicListFor(subject);
    sel.innerHTML = `<option value="">全部考点</option>` + topics.map(topic => `<option value="${esc(topic)}">${esc(topic)}</option>`).join('');
    sel.value = selected && topics.includes(selected) ? selected : '';
  }

  function syncPracticeFilters() {
    const subjectSel = $('cv-practice-subject');
    if (subjectSel) subjectSel.value = SUBJECTS.some(([key]) => key === practiceSubject) ? practiceSubject : 'all';
    const modeSel = $('cv-practice-mode');
    if (modeSel) modeSel.value = MODES.some(([key]) => key === practiceMode) ? practiceMode : 'smart';
    const diffSel = $('cv-practice-difficulty');
    if (diffSel) diffSel.value = ['', '1', '2', '3'].includes(String(practiceDifficulty)) ? String(practiceDifficulty) : '';
    refreshPracticeTopicOptions(practiceSubject, practiceTopic);
  }

  function renderStatsWidgets() {
    if (!statsData) return;
    const todayDone = num(statsData.todayDone, 0);
    const goal = Math.max(1, num(statsData.dailyGoal, 20));
    const todayAcc = Math.round(num(statsData.todayAccuracy, 0));
    const pct = clampPct(todayDone / goal * 100);
    const activeMistakes = num(statsData.activeMistakes, 0);

    const goalText = $('cv-goal-text');
    if (goalText) goalText.textContent = `${Math.round(pct)}%`;
    const doneNode = $('cv-goal-done');
    if (doneNode) doneNode.textContent = String(todayDone);
    const totalNode = $('cv-goal-total');
    if (totalNode) totalNode.textContent = `/ ${goal} 题`;
    const ring = $('cv-goal-ring');
    if (ring) ring.style.setProperty('--pct', String(pct));
    const shortcut = $('cv-shortcut-count');
    if (shortcut) shortcut.textContent = `${activeMistakes} 道`;

    const miniHtml = [
      ['今日正确率', `${todayAcc}%`],
      ['累计刷题', `${num(statsData.totalAttempts, 0)}`],
      ['收藏题目', `${num(statsData.favoriteCount, 0)}`],
      ['题库总数', `${num(statsData.totalQuestions, 0)}`],
    ].map(([label, value]) => `<div class="cv-stat-box"><span>${label}</span><strong>${esc(value)}</strong></div>`).join('');
    const mini = $('cv-mini-stats');
    if (mini) mini.innerHTML = miniHtml;

    const overview = $('cv-stats-overview');
    if (overview) {
      overview.innerHTML = [
        ['总刷题量', `${num(statsData.totalAttempts, 0)} 题`],
        ['真实总正确率', `${num(statsData.trueOverallAccuracy, 0).toFixed(1)}%`],
        ['近 50 题正确率', `${num(statsData.recent50Accuracy, 0).toFixed(1)}%`],
        ['平均单题用时', `${num(statsData.avgSeconds, 0).toFixed(1)}s`],
      ].map(([label, value]) => `<div class="cv-stat-box"><span>${label}</span><strong>${esc(value)}</strong></div>`).join('');
    }

    const goalInput = $('cv-goal-input');
    if (goalInput && document.activeElement !== goalInput) goalInput.value = String(goal);

    renderStatsSubjects();
    renderStatsWeak();
    renderStatsHeatmap();
    renderStatsMocks();
    updateMistakeScopeUI();
  }

  function renderStatsSubjects() {
    const box = $('cv-subject-bars');
    if (!box) return;
    const subjects = Array.isArray(statsData?.bySubject) ? statsData.bySubject : [];
    if (!subjects.length) {
      box.innerHTML = '<div class="cv-empty">暂无统计数据。</div>';
      return;
    }
    box.innerHTML = subjects.map(item => {
      const names = item.name || SUBJECT_MAP[item.subject] || item.subject || '';
      const acc = clampPct(item.accuracy);
      const avg = num(item.avgSeconds, 0);
      const rec = num(item.recommendedSeconds, 0);
      const timePct = rec > 0 ? clampPct(avg / rec * 100) : 0;
      const over = rec > 0 && avg > rec;
      return `<div class="cv-diag-row">
        <div class="cv-diag-head">
          <b>${esc(names)}</b>
          <span>已做 ${esc(num(item.attempted, 0))} / ${esc(num(item.total, 0))} 题</span>
        </div>
        <div class="cv-dual-bars">
          <div class="cv-bar-line">
            <span class="cv-bar-label">正确率</span>
            <div class="cv-bar-track"><div class="cv-bar-fill" style="width:${acc.toFixed(1)}%"></div></div>
            <em>${acc.toFixed(1)}%</em>
          </div>
          <div class="cv-bar-line">
            <span class="cv-bar-label">平均用时</span>
            <div class="cv-bar-track"><div class="cv-bar-fill is-time${over ? ' is-over' : ''}" style="width:${timePct.toFixed(1)}%"></div></div>
            <em>${avg.toFixed(1)}s${rec > 0 ? ` / 建议 ${rec}s` : ''}</em>
          </div>
        </div>
      </div>`;
    }).join('');
  }

  function renderStatsWeak() {
    const box = $('cv-weak-topics');
    if (!box) return;
    const weak = Array.isArray(statsData?.weakTopics) ? statsData.weakTopics : [];
    if (!weak.length) {
      box.innerHTML = '<div class="cv-empty">做几题后这里会列出需要加强的二级考点。</div>';
      return;
    }
    box.innerHTML = `<div class="cv-weak-list">${weak.map(item => {
      const subjectName = item.subjectName || SUBJECT_MAP[item.subject] || item.subject || '';
      const topic = item.topic || '';
      return `<div class="cv-weak-item">
        <div class="cv-weak-main">
          <strong>${esc(subjectName)} · ${esc(topic)}</strong>
          <span>正确率 ${num(item.accuracy, 0).toFixed(0)}% · 错 ${esc(num(item.wrongCount, 0))} 次 · 练过 ${esc(num(item.attemptCount, 0))} 次</span>
        </div>
        <button type="button" class="cv-btn" data-cv-attack-subject="${esc(item.subject || '')}" data-cv-attack-topic="${esc(topic)}">去突击 →</button>
      </div>`;
    }).join('')}</div>`;
    box.querySelectorAll('[data-cv-attack-subject]').forEach(btn => {
      btn.onclick = () => jumpToPractice(btn.dataset.cvAttackSubject, btn.dataset.cvAttackTopic);
    });
  }

  function renderStatsHeatmap() {
    const box = $('cv-heatmap');
    if (!box) return;
    const cells = Array.isArray(statsData?.heatmap) ? statsData.heatmap.slice(-84) : [];
    if (!cells.length) {
      box.innerHTML = '<div class="cv-empty">暂无刷题记录。</div>';
      return;
    }
    box.innerHTML = `<div class="cv-heatmap">${cells.map(item => {
      const count = num(item.count, 0);
      const correct = num(item.correct, 0);
      let level = '';
      if (count > 24) level = ' is-l4';
      else if (count > 12) level = ' is-l3';
      else if (count > 4) level = ' is-l2';
      else if (count > 0) level = ' is-l1';
      const title = `${item.date || ''}：${count} 题${count ? `，答对 ${correct}` : ''}`;
      return `<i class="cv-heat-cell${level}" title="${esc(title)}"></i>`;
    }).join('')}</div>`;
  }

  function mockHistoryHtml(history) {
    const list = Array.isArray(history) ? history : [];
    if (!list.length) return '<div class="cv-empty">还没有模考记录。</div>';
    return `<div class="cv-history-list">${list.map(item => {
      const when = formatWhen(item.finishedAt || item.createdAt);
      const acc = num(item.accuracy, 0).toFixed(1);
      return `<div class="cv-history-item">
        <div class="cv-history-main">
          <strong>${esc(item.title || '模考')}</strong>
          <span>${esc(when)}</span>
        </div>
        <div class="cv-history-meta">
          <b>${esc(num(item.score, 0))} 分</b>
          <span>正确 ${esc(num(item.correctCount, 0))} / ${esc(num(item.totalCount, 0))} · ${acc}% · 用时 ${formatMs(item.elapsedMs)}</span>
        </div>
      </div>`;
    }).join('')}</div>`;
  }

  function renderStatsMocks() {
    const statsBox = $('cv-stats-mocks');
    if (statsBox) statsBox.innerHTML = mockHistoryHtml(statsData?.mockHistory);
    const mockBox = $('cv-mock-history');
    if (mockBox) mockBox.innerHTML = mockHistoryHtml(statsData?.mockHistory);
  }

  // -- 速刷练习 ---------------------------------------------------------

  function practiceEmptyText() {
    return EMPTY_REASONS[practiceEmptyReason] || '当前筛选条件下暂无题目，请切换模块或刷题模式。';
  }

  function bindMaterialSiblings(scope) {
    scope.querySelectorAll('[data-cv-sibling]').forEach(btn => {
      btn.onclick = () => {
        if (!currentQuestion || String(currentQuestion.id) === String(btn.dataset.cvSibling)) return;
        loadQuestionById(btn.dataset.cvSibling);
      };
    });
  }

  function renderPracticeMaterial(question) {
    const host = $('cv-material-host');
    if (!host) return;
    if (question && question.material) {
      const id = String(question.material.id || '');
      if (practiceMaterialId !== id || host.dataset.materialId !== id) {
        host.innerHTML = materialHtml(question.material, question.materialSiblings, question.id);
        host.dataset.materialId = id;
        practiceMaterialId = id;
        bindMaterialSiblings(host);
      } else {
        host.querySelectorAll('[data-cv-sibling]').forEach(btn => {
          btn.classList.toggle('is-active', String(btn.dataset.cvSibling) === String(question.id));
        });
      }
    } else {
      if (host.innerHTML) host.innerHTML = '';
      delete host.dataset.materialId;
      practiceMaterialId = null;
    }
  }

  function renderPracticeQuestion() {
    renderPracticeMaterial(currentQuestion);
    const box = $('cv-question-main');
    if (!box) return;
    if (!currentQuestion) {
      box.innerHTML = `<div class="cv-empty">${esc(practiceEmptyText())}</div>`;
      updatePracticeTimerDisplay();
      return;
    }
    const q = currentQuestion;
    const res = currentResult;
    const fav = Boolean(q.isFavorite);
    const recommended = Math.max(1, Math.round(num(res?.recommendedSeconds ?? q.recommendedSeconds, 45)));
    const drillBar = practiceDrill
      ? `<div class="cv-drill-bar">
          <span>专练 ${Math.min(practiceDrill.index + 1, practiceDrill.ids.length)} / ${practiceDrill.ids.length}</span>
          <button type="button" class="cv-btn ghost" id="cv-exit-drill">退出专练</button>
        </div>`
      : '';

    box.innerHTML = `
      ${drillBar}
      <div class="cv-qhead">
        <div class="cv-badges">
          <span class="cv-badge">${esc(SUBJECT_MAP[q.subject] || q.subject || '行测')}</span>
          <span class="cv-badge soft">${esc(q.topic || '行测')}</span>
          <span class="cv-badge soft">${esc(DIFF_MAP[q.difficulty] || '中等')}</span>
          ${q.mistake ? `<span class="cv-badge warn">错题 ×${esc(num(q.mistake.wrongCount, 0))}</span>` : ''}
        </div>
        <div class="cv-qhead-right">
          <span class="cv-timer" id="cv-timer">00:00 / 建议 ${recommended}s</span>
          <button type="button" class="cv-btn ghost" id="cv-fav-btn">${fav ? '★ 已收藏' : '☆ 收藏'}</button>
        </div>
      </div>
      <p class="cv-stem">${esc(q.stem)}</p>
      <div class="cv-options">
        ${optionButtons(q.options, {
          mode: 'answer',
          chosen: res ? res.chosen : null,
          correct: res ? res.correctAnswer : null,
        })}
      </div>
      ${res ? `<div class="cv-result ${res.isCorrect ? 'is-correct' : 'is-wrong'}">
        <div class="cv-result-head">
          <strong>${res.isCorrect ? '回答正确' : `回答错误 · 正确答案 ${esc(res.correctAnswer)}`}</strong>
          <span>用时 ${formatMs(getPracticeElapsed())}</span>
        </div>
        ${res.keyPoint ? `<div class="cv-keypoint"><span class="cv-keypoint-label">秒杀切入点</span><p>${esc(res.keyPoint)}</p></div>` : ''}
        <p class="cv-explain">${esc(res.explanation || '暂无解析')}</p>
      </div>` : ''}
      <div class="cv-note-box">
        <label class="cv-note-label" for="cv-q-note">随手笔记</label>
        <div class="cv-note-row">
          <textarea id="cv-q-note" rows="2" placeholder="记下错因、公式或易混点">${esc(practiceNoteDraft !== null ? practiceNoteDraft : (q.note || ''))}</textarea>
          <button type="button" class="cv-btn" id="cv-save-note">保存笔记</button>
        </div>
      </div>
      <div class="cv-actions">
        <span class="cv-shortcut-hint">A–D / 1–4 作答，Enter 下一题</span>
        ${res ? `<button type="button" class="cv-btn primary" id="cv-next-btn">下一题</button>` : ''}
      </div>
    `;

    if (drillBar) {
      const exitBtn = $('cv-exit-drill');
      if (exitBtn) exitBtn.onclick = () => {
        practiceDrill = null;
        loadNextQuestion(q.id);
      };
    }

    const favBtn = $('cv-fav-btn');
    if (favBtn) favBtn.onclick = async () => {
      try {
        const r = await post('civil-favorite', { questionId: q.id });
        q.isFavorite = Boolean(r.isFavorite);
        favBtn.textContent = q.isFavorite ? '★ 已收藏' : '☆ 收藏';
        loadStats();
      } catch (e) {
        toast(e.message);
      }
    };

    box.querySelectorAll('[data-cv-choice]').forEach(btn => {
      btn.onclick = () => submitChoice(btn.dataset.cvChoice);
    });

    const noteInput = $('cv-q-note');
    if (noteInput) noteInput.oninput = () => { practiceNoteDraft = noteInput.value; };

    const saveNoteBtn = $('cv-save-note');
    if (saveNoteBtn) saveNoteBtn.onclick = async () => {
      const input = $('cv-q-note');
      const note = input ? input.value : '';
      try {
        const r = await post('civil-note', { questionId: q.id, note });
        q.note = r.note || '';
        if (currentResult) currentResult.note = q.note;
        practiceNoteDraft = null;
        if (input) input.value = q.note;
        toast('笔记已保存');
      } catch (e) {
        toast(e.message);
      }
    };

    const nextBtn = $('cv-next-btn');
    if (nextBtn) nextBtn.onclick = () => advancePractice();
    updatePracticeTimerDisplay();
  }

  function applyPracticeQuestion(payload) {
    currentQuestion = payload?.question || null;
    currentResult = null;
    practiceEmptyReason = payload?.emptyReason || null;
    practiceSubmitting = false;
    practiceNoteDraft = null;
    applyStats(payload?.stats);
    resetPracticeTimer();
    renderPracticeQuestion();
  }

  async function loadNextQuestion(excludeId = null) {
    const epoch = ++practiceEpoch;
    const payload = {
      subject: practiceSubject,
      mode: practiceMode,
      excludeId: excludeId || null,
    };
    if (practiceTopic) payload.topic = practiceTopic;
    if (practiceDifficulty !== '') payload.difficulty = Number(practiceDifficulty);
    try {
      const data = await post('civil-next', payload);
      if (epoch !== practiceEpoch) return;
      applyPracticeQuestion(data);
    } catch (e) {
      if (epoch !== practiceEpoch) return;
      toast('取题失败：' + e.message);
    }
  }

  async function loadQuestionById(questionId) {
    if (!questionId) return;
    const epoch = ++practiceEpoch;
    try {
      const data = await post('civil-next', { questionId });
      if (epoch !== practiceEpoch) return;
      applyPracticeQuestion(data);
    } catch (e) {
      if (epoch !== practiceEpoch) return;
      toast('取题失败：' + e.message);
    }
  }

  function advancePractice() {
    if (practiceDrill) {
      practiceDrill.index += 1;
      if (practiceDrill.index >= practiceDrill.ids.length) {
        const total = practiceDrill.ids.length;
        practiceDrill = null;
        toast(`专练完成，共 ${total} 题`);
        loadNextQuestion(currentQuestion?.id || null);
      } else {
        loadQuestionById(practiceDrill.ids[practiceDrill.index]);
      }
      return;
    }
    loadNextQuestion(currentQuestion?.id || null);
  }

  function startDrill(ids) {
    if (!ids || !ids.length) return;
    practiceDrill = { ids, index: 0 };
    setTab('practice', true, { skipLoad: true });
    loadQuestionById(ids[0]);
  }

  function jumpToPractice(subject, topic) {
    const nextSubject = SUBJECTS.some(([key]) => key === subject) ? subject : 'all';
    practiceDrill = null;
    practiceSubject = nextSubject;
    practiceTopic = topic || '';
    practiceDifficulty = '';
    practiceMode = 'smart';
    syncPracticeFilters();
    const topicSel = $('cv-practice-topic');
    if (topicSel && practiceTopic && ![...topicSel.options].some(opt => opt.value === practiceTopic)) {
      const opt = document.createElement('option');
      opt.value = practiceTopic;
      opt.textContent = practiceTopic;
      topicSel.appendChild(opt);
    }
    if (topicSel) topicSel.value = practiceTopic;
    setTab('practice', true, { skipLoad: true });
    loadNextQuestion();
    toast(`已锁定 ${SUBJECT_MAP[nextSubject] || nextSubject}${practiceTopic ? ` · ${practiceTopic}` : ''}`);
  }

  async function submitChoice(chosen) {
    if (!currentQuestion || currentResult || practiceSubmitting) return;
    practiceSubmitting = true;
    const elapsedMs = Math.max(1, Math.round(getPracticeElapsed()));
    pausePracticeTimer();
    questionElapsedBase = elapsedMs;
    questionStartedAt = 0;
    try {
      const res = await post('civil-submit', {
        questionId: currentQuestion.id,
        chosen,
        elapsedMs,
        mode: practiceMode,
      });
      currentResult = { ...res, chosen };
      currentQuestion.note = res.note ?? currentQuestion.note ?? '';
      currentQuestion.keyPoint = res.keyPoint ?? currentQuestion.keyPoint ?? '';
      currentQuestion.recommendedSeconds = res.recommendedSeconds ?? currentQuestion.recommendedSeconds;
      currentQuestion.mistake = res.mistake ?? currentQuestion.mistake;
      practiceSubmitting = false;
      applyStats(res.stats);
      renderPracticeQuestion();
    } catch (e) {
      practiceSubmitting = false;
      toast(e.message);
      resumePracticeTimer();
    }
  }

  // -- 限时模考 ---------------------------------------------------------

  function bindMockSiblingButtons(scope) {
    scope.querySelectorAll('[data-mock-sibling]').forEach(btn => {
      btn.onclick = () => {
        const id = String(btn.dataset.mockSibling || '');
        const idx = (mockSession?.questions || []).findIndex(item => String(item.id) === id);
        if (idx >= 0 && idx !== mockIndex) {
          mockIndex = idx;
          renderMockExam();
        }
      };
    });
  }

  function renderMock() {
    const home = $('cv-mock-home');
    const exam = $('cv-mock-exam');
    const report = $('cv-mock-report');
    if (!home || !exam || !report) return;
    if (mockReport) {
      home.hidden = true;
      exam.hidden = true;
      report.hidden = false;
      stopMockTimer();
      renderMockReport();
    } else if (mockSession) {
      home.hidden = true;
      exam.hidden = false;
      report.hidden = true;
      renderMockExam();
      startMockTimer();
    } else {
      home.hidden = false;
      exam.hidden = true;
      report.hidden = true;
      stopMockTimer();
      renderMockHome();
    }
  }

  function renderMockHome() {
    const box = $('cv-mock-home');
    if (!box) return;
    const presetsHtml = MOCK_PRESETS.map(item => `<div class="cv-preset">
      <div class="cv-preset-head">
        <strong>${esc(item.title)}</strong>
        <span>${esc(item.meta)}</span>
      </div>
      <p>${esc(item.desc)}</p>
      ${item.pickSubject ? `<select id="cv-mock-subject" aria-label="专项模块">${subjectOptions(false, mockModuleSubject)}</select>` : ''}
      <button type="button" class="cv-btn primary" data-cv-preset="${esc(item.preset)}">${esc(item.action)}</button>
    </div>`).join('');

    box.innerHTML = `
      <div class="cv-card">
        <div class="cv-mock-presets">${presetsHtml}</div>
      </div>
      <div class="cv-card cv-mock-history-card">
        <div class="cv-qhead"><strong>历史模考记录</strong></div>
        <div id="cv-mock-history">${mockHistoryHtml(statsData?.mockHistory)}</div>
      </div>
    `;

    const subjectSel = $('cv-mock-subject');
    if (subjectSel) subjectSel.onchange = () => { mockModuleSubject = subjectSel.value; };
    box.querySelectorAll('[data-cv-preset]').forEach(btn => {
      btn.onclick = () => startMock(btn.dataset.cvPreset);
    });
  }

  async function startMock(preset) {
    if (mockStarting) return;
    mockStarting = true;
    const subject = preset === 'module15' ? (mockModuleSubject || 'verbal') : 'all';
    try {
      const res = await post('civil-mock-start', { preset, subject });
      mockSession = res;
      mockReport = null;
      mockAnswers = {};
      mockFlags = new Set();
      mockIndex = 0;
      mockSubmitting = false;
      mockStartAt = Date.now();
      mockDurationMs = Math.max(1, num(res.durationSec, 0)) * 1000;
      mockDeadline = Date.now() + mockDurationMs;
      mockMaterialId = null;
      reportNoteDrafts.clear();
      const host = $('cv-mock-material-host');
      if (host) {
        host.innerHTML = '';
        delete host.dataset.materialId;
      }
      renderMock();
    } catch (e) {
      toast('开始模考失败：' + e.message);
    } finally {
      mockStarting = false;
    }
  }

  function renderMockExam() {
    if (!mockSession) return;
    const questions = Array.isArray(mockSession.questions) ? mockSession.questions : [];
    const q = questions[mockIndex] || null;
    const title = $('cv-mock-title');
    if (title) title.textContent = mockSession.title || '限时模考';
    updateMockTimerDisplay();

    const answeredCount = questions.filter(item => Boolean(mockAnswers[item.id])).length;
    const progress = $('cv-mock-answered');
    if (progress) progress.textContent = `已答 ${answeredCount} / ${questions.length}`;
    const flaggedInfo = $('cv-mock-flagged');
    if (flaggedInfo) flaggedInfo.textContent = `标疑 ${mockFlags.size}`;

    const grid = $('cv-mock-grid');
    if (grid) {
      grid.innerHTML = questions.map((item, idx) => {
        const id = item.id;
        const answered = Boolean(mockAnswers[id]);
        const flagged = mockFlags.has(id);
        let cls = 'cv-grid-btn';
        if (idx === mockIndex) cls += ' is-current';
        if (answered) cls += ' is-answered';
        if (flagged) cls += ' is-flagged';
        if (!answered) cls += ' is-unanswered';
        return `<button type="button" class="${cls}" data-mock-jump="${idx}" aria-label="第 ${idx + 1} 题${answered ? '，已答' : '，未答'}${flagged ? '，标疑' : ''}">${idx + 1}${flagged ? '<span class="cv-flag-dot"></span>' : ''}</button>`;
      }).join('');
      grid.querySelectorAll('[data-mock-jump]').forEach(btn => {
        btn.onclick = () => {
          const idx = Number(btn.dataset.mockJump);
          if (Number.isInteger(idx) && idx >= 0 && idx < questions.length && idx !== mockIndex) {
            mockIndex = idx;
            renderMockExam();
          }
        };
      });
    }

    const materialHost = $('cv-mock-material-host');
    if (materialHost) {
      if (q && q.material) {
        const materialId = String(q.material.id || '');
        if (mockMaterialId !== materialId || materialHost.dataset.materialId !== materialId) {
          const inPaper = new Set(questions.map(item => String(item.id)));
          const sibs = (q.materialSiblings || []).filter(item => item && inPaper.has(String(item.id)));
          materialHost.innerHTML = materialHtml(q.material, sibs, q.id, 'data-mock-sibling');
          materialHost.dataset.materialId = materialId;
          mockMaterialId = materialId;
          bindMockSiblingButtons(materialHost);
        } else {
          materialHost.querySelectorAll('[data-mock-sibling]').forEach(btn => {
            btn.classList.toggle('is-active', String(btn.dataset.mockSibling) === String(q.id));
          });
        }
      } else {
        if (materialHost.innerHTML) materialHost.innerHTML = '';
        delete materialHost.dataset.materialId;
        mockMaterialId = null;
      }
    }

    const qmain = $('cv-mock-qmain');
    if (!qmain) return;
    if (!q) {
      qmain.innerHTML = '<div class="cv-empty">本场模考暂无题目。</div>';
      return;
    }
    const flagged = mockFlags.has(q.id);
    const chosen = mockAnswers[q.id] || '';
    qmain.innerHTML = `
      <div class="cv-qhead">
        <div class="cv-badges">
          <span class="cv-badge soft">第 ${mockIndex + 1} / ${questions.length} 题</span>
          <span class="cv-badge">${esc(SUBJECT_MAP[q.subject] || q.subjectName || q.subject || '行测')}</span>
          <span class="cv-badge soft">${esc(q.topic || '行测')}</span>
          <span class="cv-badge soft">${esc(DIFF_MAP[q.difficulty] || '中等')}</span>
        </div>
        <button type="button" class="cv-btn ${flagged ? 'primary' : 'ghost'}" id="cv-mock-flag">${flagged ? '已标疑' : '标疑'}</button>
      </div>
      <p class="cv-stem">${esc(q.stem)}</p>
      <div class="cv-options">
        ${optionButtons(q.options, { mode: 'mock', chosen })}
      </div>
      <div class="cv-actions cv-mock-nav">
        <button type="button" class="cv-btn ghost" id="cv-mock-prev" ${mockIndex <= 0 ? 'disabled' : ''}>上一题</button>
        <span class="cv-nav-pos">${mockIndex + 1} / ${questions.length}</span>
        <button type="button" class="cv-btn ghost" id="cv-mock-next" ${mockIndex >= questions.length - 1 ? 'disabled' : ''}>下一题</button>
      </div>
    `;

    const flagBtn = $('cv-mock-flag');
    if (flagBtn) flagBtn.onclick = () => {
      if (mockFlags.has(q.id)) mockFlags.delete(q.id);
      else mockFlags.add(q.id);
      renderMockExam();
    };
    qmain.querySelectorAll('[data-mock-choice]').forEach(btn => {
      btn.onclick = () => {
        mockAnswers[q.id] = btn.dataset.mockChoice;
        renderMockExam();
      };
    });
    const prevBtn = $('cv-mock-prev');
    if (prevBtn) prevBtn.onclick = () => {
      if (mockIndex > 0) {
        mockIndex -= 1;
        renderMockExam();
      }
    };
    const nextBtn = $('cv-mock-next');
    if (nextBtn) nextBtn.onclick = () => {
      if (mockIndex < questions.length - 1) {
        mockIndex += 1;
        renderMockExam();
      }
    };
  }

  async function submitMock(auto = false) {
    if (!mockSession || mockSubmitting || mockReport) return;
    const questions = Array.isArray(mockSession.questions) ? mockSession.questions : [];
    const unanswered = questions.filter(item => !mockAnswers[item.id]).length;
    if (!auto && unanswered > 0 && !window.confirm(`还有 ${unanswered} 题未作答，确认交卷？`)) return;
    mockSubmitting = true;
    stopMockTimer();
    const elapsedMs = Math.max(1, Math.min(mockDurationMs || (Date.now() - mockStartAt), Date.now() - mockStartAt));
    try {
      const res = await post('civil-mock-submit', {
        sessionId: mockSession.sessionId || mockSession.id,
        answers: mockAnswers,
        elapsedMs,
        flags: Array.from(mockFlags),
      });
      mockReport = res;
      mockSubmitting = false;
      renderMock();
      loadStats();
    } catch (e) {
      mockSubmitting = false;
      if (mockDeadline - Date.now() <= 0) {
        updateMockTimerDisplay();
        const submitBtn = $('cv-mock-submit');
        if (submitBtn) submitBtn.disabled = false;
        toast('交卷失败：' + e.message + '，请点击「交卷」重试');
        return;
      }
      toast('交卷失败：' + e.message);
      startMockTimer();
    }
  }

  function reportQuestionCard(q, idx) {
    const id = String(q.id);
    const chosen = q.chosen || '';
    const correct = q.correctAnswer || q.answer || '';
    const statusBadge = q.isUnanswered
      ? '<span class="cv-badge warn">未作答</span>'
      : q.isCorrect
        ? '<span class="cv-badge ok">正确</span>'
        : '<span class="cv-badge warn">错误</span>';
    const noteVal = reportNoteDrafts.has(id) ? reportNoteDrafts.get(id) : (q.note || '');
    return `<article class="cv-item cv-report-card" data-report-id="${esc(id)}">
      <div class="cv-item-head">
        <div class="cv-badges">
          <span class="cv-badge soft">第 ${idx + 1} 题</span>
          <span class="cv-badge">${esc(SUBJECT_MAP[q.subject] || q.subjectName || q.subject || '行测')}</span>
          <span class="cv-badge soft">${esc(q.topic || '行测')}</span>
          ${statusBadge}
        </div>
        <button type="button" class="cv-btn ghost" data-report-fav="${esc(id)}">${q.isFavorite ? '★ 已收藏' : '☆ 收藏'}</button>
      </div>
      ${q.material ? materialHtml(q.material, [], '') : ''}
      <p class="cv-item-stem">${esc(q.stem)}</p>
      <div class="cv-options cv-report-options">
        ${optionButtons(q.options, { mode: 'static', chosen, correct })}
      </div>
      ${q.keyPoint ? `<div class="cv-keypoint"><span class="cv-keypoint-label">秒杀切入点</span><p>${esc(q.keyPoint)}</p></div>` : ''}
      <p class="cv-explain">${esc(q.explanation || '暂无解析')}</p>
      <div class="cv-note-row">
        <input type="text" data-report-note-input="${esc(id)}" value="${esc(noteVal)}" placeholder="记下错因或速记要点">
        <button type="button" class="cv-btn" data-report-save-note="${esc(id)}">保存笔记</button>
      </div>
    </article>`;
  }

  function renderMockReport() {
    const box = $('cv-mock-report');
    if (!box || !mockReport) return;
    const r = mockReport;
    const questions = Array.isArray(r.questions) ? r.questions : [];
    const bySubject = Array.isArray(r.bySubject) ? r.bySubject : [];
    const weakTopics = Array.isArray(r.weakTopics) ? r.weakTopics : [];
    box.innerHTML = `<div class="cv-card cv-report-summary">
      <div class="cv-qhead">
        <div class="cv-report-title">
          <strong>${esc(r.title || '模考报告')}</strong>
          <span class="cv-report-sub">${esc(formatWhen(r.finishedAt || r.createdAt))}</span>
        </div>
        <button type="button" class="cv-btn primary" id="cv-report-again">再考一场</button>
      </div>
      <div class="cv-stat-grid cv-report-stats">
        <div class="cv-stat-box"><span>得分</span><strong>${esc(num(r.score, 0))}</strong></div>
        <div class="cv-stat-box"><span>正确率</span><strong>${num(r.accuracy, 0).toFixed(1)}%</strong></div>
        <div class="cv-stat-box"><span>答对 / 总题</span><strong>${esc(num(r.correctCount, 0))} / ${esc(num(r.totalCount, questions.length))}</strong></div>
        <div class="cv-stat-box"><span>总用时</span><strong>${formatMs(r.elapsedMs)}</strong></div>
      </div>
      ${num(r.unansweredCount, 0) > 0 ? `<p class="cv-report-note">未作答 ${esc(num(r.unansweredCount, 0))} 题</p>` : ''}
      <div class="cv-report-section">
        <strong class="cv-section-title">各模块正确率 × 平均用时</strong>
        <div class="cv-table-wrap">
          <table class="cv-table">
            <thead><tr><th>模块</th><th>正确率</th><th>平均用时</th><th>建议用时</th><th>对比</th></tr></thead>
            <tbody>${bySubject.map(item => {
              const acc = num(item.accuracy, 0);
              const avg = num(item.avgSeconds, 0);
              const rec = num(item.recommendedSeconds, 0);
              const diff = avg - rec;
              let cmp = '—';
              let cmpCls = '';
              if (rec > 0) {
                if (diff > 0.5) { cmp = `慢 ${diff.toFixed(1)}s`; cmpCls = 'is-slow'; }
                else if (diff < -0.5) { cmp = `快 ${Math.abs(diff).toFixed(1)}s`; cmpCls = 'is-fast'; }
                else cmp = '持平';
              }
              return `<tr>
                <td>${esc(item.name || item.subjectName || SUBJECT_MAP[item.subject] || item.subject || '')}</td>
                <td>${acc.toFixed(1)}%（${esc(num(item.correct, 0))}/${esc(num(item.total, 0))}）</td>
                <td>${avg.toFixed(1)}s</td>
                <td>${rec > 0 ? `${esc(rec)}s` : '—'}</td>
                <td class="${cmpCls}">${esc(cmp)}</td>
              </tr>`;
            }).join('')}</tbody>
          </table>
        </div>
      </div>
      ${weakTopics.length ? `<div class="cv-report-section">
        <strong class="cv-section-title">薄弱考点</strong>
        <div class="cv-weak-chips">${weakTopics.map(item => `<button type="button" class="cv-weak-chip" data-report-attack-subject="${esc(item.subject || '')}" data-report-attack-topic="${esc(item.topic || '')}">
          <span>${esc(item.subjectName || SUBJECT_MAP[item.subject] || item.subject || '')} · ${esc(item.topic || '')}</span>
          <em>正确率 ${num(item.accuracy, 0).toFixed(0)}%</em>
        </button>`).join('')}</div>
      </div>` : ''}
      <div class="cv-report-section">
        <strong class="cv-section-title">逐题复盘</strong>
        <div class="cv-report-list">${questions.map((q, idx) => reportQuestionCard(q, idx)).join('')}</div>
      </div>
    </div>`;

    const again = $('cv-report-again');
    if (again) again.onclick = () => {
      mockReport = null;
      mockSession = null;
      mockAnswers = {};
      mockFlags = new Set();
      mockIndex = 0;
      reportNoteDrafts.clear();
      renderMock();
    };

    box.querySelectorAll('[data-report-attack-subject]').forEach(btn => {
      btn.onclick = () => jumpToPractice(btn.dataset.reportAttackSubject, btn.dataset.reportAttackTopic);
    });

    box.querySelectorAll('[data-report-fav]').forEach(btn => {
      btn.onclick = async () => {
        const id = btn.dataset.reportFav;
        const item = questions.find(q => String(q.id) === id);
        if (!item) return;
        try {
          const res = await post('civil-favorite', { questionId: item.id });
          item.isFavorite = Boolean(res.isFavorite);
          btn.textContent = item.isFavorite ? '★ 已收藏' : '☆ 收藏';
          loadStats();
        } catch (e) {
          toast(e.message);
        }
      };
    });

    box.querySelectorAll('[data-report-note-input]').forEach(input => {
      input.oninput = () => {
        reportNoteDrafts.set(String(input.dataset.reportNoteInput), input.value);
      };
    });

    box.querySelectorAll('[data-report-save-note]').forEach(btn => {
      btn.onclick = async () => {
        const id = btn.dataset.reportSaveNote;
        const item = questions.find(q => String(q.id) === id);
        if (!item) return;
        const input = box.querySelector(`[data-report-note-input="${CSS.escape(id)}"]`);
        const note = input ? input.value : '';
        try {
          const res = await post('civil-note', { questionId: item.id, note });
          item.note = res.note || '';
          reportNoteDrafts.delete(id);
          if (input) input.value = item.note;
          toast('笔记已保存');
        } catch (e) {
          toast(e.message);
        }
      };
    });
  }

  // -- 错题与收藏 -------------------------------------------------------

  function currentMistakeScope() {
    if (mistakeTab === 'favorites') return 'favorites';
    if (mistakeTab === 'notes') return 'notes';
    return 'mistakes';
  }

  function currentMistakeState() {
    if (mistakeTab === 'active') return 'active';
    if (mistakeTab === 'resolved') return 'resolved';
    return 'all';
  }

  function updateMistakeScopeUI() {
    const counts = {
      active: mistakeData?.activeCount ?? statsData?.activeMistakes ?? 0,
      resolved: mistakeData?.resolvedCount ?? statsData?.resolvedMistakes ?? 0,
      favorites: mistakeData?.favoriteCount ?? statsData?.favoriteCount ?? 0,
      notes: mistakeData?.notedCount ?? statsData?.notedCount ?? 0,
    };
    root.querySelectorAll('[data-cv-scope]').forEach(btn => {
      const key = btn.dataset.cvScope;
      btn.setAttribute('aria-pressed', String(key === mistakeTab));
      const countNode = btn.querySelector('em');
      if (countNode) countNode.textContent = String(num(counts[key], 0));
    });
    const scope = currentMistakeScope();
    const links = [
      ['cv-m-export-md', 'md'],
      ['cv-m-export-csv', 'csv'],
      ['cv-m-export-json', 'json'],
    ];
    links.forEach(([id, fmt]) => {
      const link = $(id);
      if (!link) return;
      const params = new URLSearchParams({ scope, format: fmt, subject: mistakeSubject });
      link.href = '/civil-export?' + params.toString();
    });
  }

  async function loadMistakes() {
    const epoch = ++mistakeEpoch;
    const scope = currentMistakeScope();
    const state = currentMistakeState();
    try {
      const data = await post('civil-mistakes', {
        subject: mistakeSubject,
        state,
        search: mistakeSearch.trim(),
        limit: MISTAKE_PAGE_SIZE,
        offset: mistakePage * MISTAKE_PAGE_SIZE,
        scope,
      });
      if (epoch !== mistakeEpoch) return;
      mistakeData = data;
      const total = num(data.total, 0);
      const pages = Math.max(1, Math.ceil(total / MISTAKE_PAGE_SIZE));
      if (!(data.items || []).length && mistakePage > 0 && total > 0) {
        mistakePage = Math.max(0, pages - 1);
        loadMistakes();
        return;
      }
      updateMistakeScopeUI();
      renderMistakeList();
      renderMistakePager();
    } catch (e) {
      if (epoch !== mistakeEpoch) return;
      toast('读取错题本失败：' + e.message);
    }
  }

  function renderMistakePager() {
    const pager = $('cv-mistake-pager');
    if (!pager) return;
    const total = num(mistakeData?.total, 0);
    const pages = Math.max(1, Math.ceil(total / MISTAKE_PAGE_SIZE));
    pager.innerHTML = `
      <button type="button" class="cv-btn ghost" id="cv-m-page-prev" ${mistakePage <= 0 ? 'disabled' : ''}>上一页</button>
      <span class="cv-page-text">第 ${mistakePage + 1} / ${pages} 页 · 共 ${total} 题</span>
      <button type="button" class="cv-btn ghost" id="cv-m-page-next" ${mistakePage >= pages - 1 ? 'disabled' : ''}>下一页</button>
    `;
    const prev = $('cv-m-page-prev');
    if (prev) prev.onclick = () => {
      if (mistakePage > 0) {
        mistakePage -= 1;
        loadMistakes();
      }
    };
    const next = $('cv-m-page-next');
    if (next) next.onclick = () => {
      if (mistakePage < pages - 1) {
        mistakePage += 1;
        loadMistakes();
      }
    };
  }

  function renderMistakeList() {
    const list = $('cv-mistake-list');
    if (!list) return;
    const items = Array.isArray(mistakeData?.items) ? mistakeData.items : [];
    if (!items.length) {
      const emptyText = mistakeTab === 'favorites'
        ? '还没有收藏题目。'
        : mistakeTab === 'notes'
          ? '还没有写过笔记的题目。'
          : mistakeTab === 'resolved'
            ? '还没有已掌握的错题。'
            : '暂无待巩固错题。';
      list.innerHTML = `<div class="cv-empty">${emptyText}</div>`;
      return;
    }
    const scope = currentMistakeScope();
    const isMistakeScope = scope === 'mistakes';
    list.innerHTML = items.map(item => {
      const id = String(item.id);
      const expanded = mistakeExpanded.has(id);
      const redo = mistakeRedo.get(id);
      const redoOpen = Boolean(redo?.open);
      const redoResult = redo?.result || null;
      const redoVisible = redoOpen && Boolean(redoResult);
      const showAnswer = expanded || redoVisible;
      const noteVal = mistakeNoteDrafts.has(id) ? mistakeNoteDrafts.get(id) : (item.note || '');
      const masteryState = redoResult?.mistake?.masteryState || item.masteryState;
      const wrongCount = redoResult?.mistake?.wrongCount ?? item.wrongCount;
      const statusBadge = masteryState === 'resolved'
        ? '<span class="cv-badge ok">已掌握</span>'
        : wrongCount > 0
          ? `<span class="cv-badge warn">错 ${esc(num(wrongCount, 0))} 次</span>`
          : '';
      const redoOptions = redoOpen
        ? `<div class="cv-options cv-redo-options">${optionButtons(item.options, {
            mode: 'redo',
            questionId: id,
            chosen: redoResult ? redoResult.chosen : null,
            correct: redoResult ? redoResult.correctAnswer : null,
            disabled: Boolean(redoResult) || Boolean(redo?.submitting),
          })}</div>`
        : '';
      let answerBox = '';
      if (showAnswer) {
        if (redoVisible) {
          answerBox = `<div class="cv-result ${redoResult.isCorrect ? 'is-correct' : 'is-wrong'}">
            <div class="cv-result-head">
              <strong>${redoResult.isCorrect ? '回答正确' : `回答错误 · 正确答案 ${esc(redoResult.correctAnswer)}`}</strong>
            </div>
            ${redoResult.keyPoint ? `<div class="cv-keypoint"><span class="cv-keypoint-label">秒杀切入点</span><p>${esc(redoResult.keyPoint)}</p></div>` : ''}
            <p class="cv-explain">${esc(redoResult.explanation || '暂无解析')}</p>
          </div>`;
        } else {
          answerBox = `<div class="cv-answer-box">
            <div class="cv-answer-line">正确答案：<b>${esc(item.answer || '')}</b></div>
            ${item.keyPoint ? `<div class="cv-keypoint"><span class="cv-keypoint-label">秒杀切入点</span><p>${esc(item.keyPoint)}</p></div>` : ''}
            <p class="cv-explain">${esc(item.explanation || '暂无解析')}</p>
          </div>`;
        }
      }
      const actionButtons = [
        `<button type="button" class="cv-btn" data-m-redo="${esc(id)}">${redoOpen ? '收起重做' : '原地重做'}</button>`,
      ];
      if (!redoVisible) {
        actionButtons.push(`<button type="button" class="cv-btn ghost" data-m-expand="${esc(id)}">${expanded ? '收起解析' : '展开解析'}</button>`);
      }
      if (isMistakeScope) {
        actionButtons.push(`<button type="button" class="cv-btn ghost" data-m-toggle="${esc(id)}" data-state="${esc(masteryState === 'resolved' ? 'resolved' : 'active')}">${masteryState === 'resolved' ? '重新巩固' : '标已掌握'}</button>`);
        actionButtons.push(`<button type="button" class="cv-btn danger" data-m-remove="${esc(id)}">移出</button>`);
      } else if (scope === 'favorites') {
        actionButtons.push(`<button type="button" class="cv-btn ghost" data-m-unfav="${esc(id)}">取消收藏</button>`);
      } else if (scope === 'notes') {
        actionButtons.push(`<button type="button" class="cv-btn danger" data-m-clear-note="${esc(id)}">清空笔记</button>`);
      }
      return `<article class="cv-item cv-mistake-card" data-mistake-id="${esc(id)}">
        <div class="cv-item-head">
          <div class="cv-badges">
            <span class="cv-badge">${esc(SUBJECT_MAP[item.subject] || item.subject || '行测')}</span>
            <span class="cv-badge soft">${esc(item.topic || '行测')}</span>
            <span class="cv-badge soft">${esc(DIFF_MAP[item.difficulty] || '中等')}</span>
            ${statusBadge}
            ${item.isFavorite ? '<span class="cv-badge ok">★ 收藏</span>' : ''}
          </div>
          <div class="cv-quick-bar">${actionButtons.join('')}</div>
        </div>
        ${item.material ? materialHtml(item.material, [], '') : ''}
        <p class="cv-item-stem">${esc(item.stem)}</p>
        ${redoOptions}
        ${answerBox}
        <div class="cv-note-row">
          <input type="text" data-m-note-input="${esc(id)}" value="${esc(noteVal)}" placeholder="记下错因或速记要点">
          <button type="button" class="cv-btn" data-m-save="${esc(id)}">保存笔记</button>
        </div>
      </article>`;
    }).join('');

    list.querySelectorAll('[data-m-redo]').forEach(btn => {
      btn.onclick = () => {
        const id = String(btn.dataset.mRedo);
        const state = mistakeRedo.get(id);
        if (state) {
          state.open = !state.open;
        } else {
          mistakeRedo.set(id, { open: true, submitting: false, result: null, startedAt: Date.now() });
        }
        renderMistakeList();
      };
    });

    list.querySelectorAll('[data-m-expand]').forEach(btn => {
      btn.onclick = () => {
        const id = String(btn.dataset.mExpand);
        if (mistakeExpanded.has(id)) mistakeExpanded.delete(id);
        else mistakeExpanded.add(id);
        renderMistakeList();
      };
    });

    list.querySelectorAll('[data-m-toggle]').forEach(btn => {
      btn.onclick = async () => {
        const next = btn.dataset.state === 'resolved' ? 'active' : 'resolved';
        try {
          await post('civil-mistake-update', { questionId: btn.dataset.mToggle, state: next });
          loadMistakes();
          loadStats();
        } catch (e) {
          toast(e.message);
        }
      };
    });

    list.querySelectorAll('[data-m-remove]').forEach(btn => {
      btn.onclick = async () => {
        try {
          await post('civil-mistake-remove', { questionId: btn.dataset.mRemove });
          toast('已移出错题本');
          loadMistakes();
          loadStats();
        } catch (e) {
          toast(e.message);
        }
      };
    });

    list.querySelectorAll('[data-m-unfav]').forEach(btn => {
      btn.onclick = async () => {
        try {
          await post('civil-favorite', { questionId: btn.dataset.mUnfav });
          toast('已取消收藏');
          loadMistakes();
          loadStats();
        } catch (e) {
          toast(e.message);
        }
      };
    });

    list.querySelectorAll('[data-m-clear-note]').forEach(btn => {
      btn.onclick = async () => {
        try {
          await post('civil-note', { questionId: btn.dataset.mClearNote, note: '' });
          toast('已清空笔记');
          loadMistakes();
          loadStats();
        } catch (e) {
          toast(e.message);
        }
      };
    });

    list.querySelectorAll('[data-m-note-input]').forEach(input => {
      input.oninput = () => {
        mistakeNoteDrafts.set(String(input.dataset.mNoteInput), input.value);
      };
    });

    list.querySelectorAll('[data-m-save]').forEach(btn => {
      btn.onclick = async () => {
        const id = String(btn.dataset.mSave);
        const input = list.querySelector(`[data-m-note-input="${CSS.escape(id)}"]`);
        const note = input ? input.value : '';
        try {
          const res = await post('civil-note', { questionId: id, note });
          const item = (mistakeData?.items || []).find(row => String(row.id) === id);
          if (item) item.note = res.note || '';
          mistakeNoteDrafts.delete(id);
          if (input) input.value = res.note || '';
          toast('笔记已保存');
          await loadStats();
        } catch (e) {
          toast(e.message);
        }
      };
    });

    list.querySelectorAll('[data-redo-choice]').forEach(btn => {
      btn.onclick = async () => {
        const id = String(btn.dataset.redoQid || '');
        const chosen = String(btn.dataset.redoChoice || '');
        const state = mistakeRedo.get(id);
        const item = (mistakeData?.items || []).find(row => String(row.id) === id);
        if (!state || !item || state.submitting || state.result) return;
        state.submitting = true;
        const elapsedMs = Math.max(1, Math.min(3600000, Date.now() - (state.startedAt || Date.now())));
        renderMistakeList();
        try {
          const res = await post('civil-submit', {
            questionId: item.id,
            chosen,
            elapsedMs,
            mode: 'mistakes',
          });
          state.submitting = false;
          state.open = true;
          state.result = { ...res, chosen };
          item.note = res.note ?? item.note ?? '';
          item.keyPoint = res.keyPoint ?? item.keyPoint ?? '';
          item.mistake = res.mistake ?? item.mistake;
          applyStats(res.stats);
          renderMistakeList();
          loadStats();
        } catch (e) {
          state.submitting = false;
          toast(e.message);
          renderMistakeList();
        }
      };
    });
  }

  // -- 题库工坊 ---------------------------------------------------------

  function updateBankExportLink() {
    const link = $('cv-b-export');
    if (!link) return;
    const params = new URLSearchParams({ scope: 'all', format: 'json', subject: bankSubject });
    link.href = '/civil-export?' + params.toString();
  }

  function populateBankTopics(topics) {
    const sel = $('cv-b-topic');
    if (!sel) return;
    const list = Array.isArray(topics) ? topics : [];
    if (bankTopic && !list.includes(bankTopic)) bankTopic = '';
    sel.innerHTML = `<option value="">全部考点</option>` + list.map(topic => `<option value="${esc(topic)}">${esc(topic)}</option>`).join('');
    sel.value = bankTopic;
  }

  async function loadBank() {
    const epoch = ++bankEpoch;
    try {
      const data = await post('civil-questions', {
        subject: bankSubject,
        topic: bankTopic || 'all',
        difficulty: 0,
        source: bankSource,
        favoriteOnly: bankFavOnly,
        search: bankSearch.trim(),
        limit: BANK_PAGE_SIZE,
        offset: bankPage * BANK_PAGE_SIZE,
      });
      if (epoch !== bankEpoch) return;
      bankData = data;
      const total = num(data.total, 0);
      const pages = Math.max(1, Math.ceil(total / BANK_PAGE_SIZE));
      if (!(data.items || []).length && bankPage > 0 && total > 0) {
        bankPage = Math.max(0, pages - 1);
        loadBank();
        return;
      }
      populateBankTopics(data.topics);
      renderBankList();
      renderBankPager();
    } catch (e) {
      if (epoch !== bankEpoch) return;
      toast('读取题库失败：' + e.message);
    }
  }

  function renderBankPager() {
    const pager = $('cv-bank-pager');
    if (!pager) return;
    const total = num(bankData?.total, 0);
    const pages = Math.max(1, Math.ceil(total / BANK_PAGE_SIZE));
    pager.innerHTML = `
      <button type="button" class="cv-btn ghost" id="cv-b-page-prev" ${bankPage <= 0 ? 'disabled' : ''}>上一页</button>
      <span class="cv-page-text">第 ${bankPage + 1} / ${pages} 页 · 共 ${total} 题</span>
      <button type="button" class="cv-btn ghost" id="cv-b-page-next" ${bankPage >= pages - 1 ? 'disabled' : ''}>下一页</button>
    `;
    const prev = $('cv-b-page-prev');
    if (prev) prev.onclick = () => {
      if (bankPage > 0) {
        bankPage -= 1;
        loadBank();
      }
    };
    const next = $('cv-b-page-next');
    if (next) next.onclick = () => {
      if (bankPage < pages - 1) {
        bankPage += 1;
        loadBank();
      }
    };
  }

  function renderBankList() {
    const list = $('cv-bank-list');
    if (!list) return;
    const items = Array.isArray(bankData?.items) ? bankData.items : [];
    if (!items.length) {
      list.innerHTML = '<div class="cv-empty">没有符合条件的题目。</div>';
      return;
    }
    list.innerHTML = items.map(item => {
      const id = String(item.id);
      const optionsText = (item.options || []).map(opt => `${esc(opt.key)}. ${esc(opt.text)}`).join(' / ');
      return `<article class="cv-item cv-bank-card" data-bank-id="${esc(id)}">
        <div class="cv-item-head">
          <div class="cv-badges">
            <span class="cv-badge">${esc(SUBJECT_MAP[item.subject] || item.subject || '行测')}</span>
            <span class="cv-badge soft">${esc(item.topic || '行测')}</span>
            <span class="cv-badge soft">${esc(DIFF_MAP[item.difficulty] || '中等')}</span>
            <span class="cv-badge soft">${item.source === 'custom' ? '自定义' : '内置'}</span>
            ${item.isFavorite ? '<span class="cv-badge ok">★ 收藏</span>' : ''}
          </div>
          <div class="cv-quick-bar">
            ${item.source === 'custom' ? `<button type="button" class="cv-btn ghost" data-b-edit="${esc(id)}">编辑</button><button type="button" class="cv-btn danger" data-b-del="${esc(id)}">删除</button>` : ''}
          </div>
        </div>
        <p class="cv-item-stem">${esc(item.stem)}</p>
        <p class="cv-item-meta">答案：<b>${esc(item.answer || '')}</b> · ${optionsText}</p>
        ${item.keyPoint ? `<p class="cv-item-kp">秒杀切入点：${esc(item.keyPoint)}</p>` : ''}
        ${item.explanation ? `<p class="cv-item-exp">${esc(item.explanation)}</p>` : ''}
      </article>`;
    }).join('');

    list.querySelectorAll('[data-b-edit]').forEach(btn => {
      btn.onclick = () => {
        const id = String(btn.dataset.bEdit);
        const item = (bankData?.items || []).find(row => String(row.id) === id);
        if (item) startEditBank(item);
      };
    });
    list.querySelectorAll('[data-b-del]').forEach(btn => {
      btn.onclick = async () => {
        if (!window.confirm('删除这道自定义题目？')) return;
        try {
          await post('civil-delete', { questionId: btn.dataset.bDel });
          toast('已删除自定义题目');
          loadBank();
          loadStats();
        } catch (e) {
          toast(e.message);
        }
      };
    });
  }

  function resetBankForm() {
    const form = $('cv-add-form');
    if (!form) return;
    form.reset();
    $('cv-f-diff').value = '2';
    $('cv-f-ans').value = 'A';
    $('cv-f-rec').value = '50';
    const title = $('cv-form-title');
    if (title) title.textContent = '单题录入';
    const submit = $('cv-f-submit');
    if (submit) submit.textContent = '保存题目';
  }

  function startEditBank(item) {
    editingId = String(item.id);
    showAddForm = true;
    const form = $('cv-add-form');
    if (!form) return;
    form.hidden = false;
    const title = $('cv-form-title');
    if (title) title.textContent = '编辑自定义题目';
    const submit = $('cv-f-submit');
    if (submit) submit.textContent = '保存修改';
    $('cv-f-subject').value = item.subject || 'commonsense';
    $('cv-f-topic').value = item.topic || '';
    $('cv-f-diff').value = String(item.difficulty || 2);
    $('cv-f-kp').value = item.keyPoint || '';
    $('cv-f-rec').value = String(item.recommendedSeconds || 50);
    $('cv-f-stem').value = item.stem || '';
    const options = {};
    (item.options || []).forEach(opt => { options[String(opt.key || '').toUpperCase()] = opt.text || ''; });
    $('cv-f-a').value = options.A || '';
    $('cv-f-b').value = options.B || '';
    $('cv-f-c').value = options.C || '';
    $('cv-f-d').value = options.D || '';
    $('cv-f-ans').value = item.answer || 'A';
    $('cv-f-exp').value = item.explanation || '';
    form.scrollIntoView({ block: 'nearest' });
  }

  function renderPastePreview() {
    const box = $('cv-paste-result');
    const importBtn = $('cv-paste-import');
    if (!box) return;
    const res = pastePreview;
    if (importBtn) importBtn.disabled = !(res && Array.isArray(res.items) && res.items.length) || pasteImporting;
    if (!res) {
      box.innerHTML = '';
      return;
    }
    const items = Array.isArray(res.items) ? res.items : [];
    const errors = Array.isArray(res.errors) ? res.errors : [];
    box.innerHTML = `
      <div class="cv-preview-head">
        <strong>识别出 ${items.length} 题</strong>
        ${errors.length ? `<span class="cv-badge warn">${errors.length} 条未识别</span>` : ''}
      </div>
      ${errors.length ? `<ul class="cv-preview-errors">${errors.slice(0, 20).map(err => `<li>${esc(err)}</li>`).join('')}</ul>` : ''}
      ${items.length ? `<div class="cv-preview-list">${items.map((item, idx) => `<div class="cv-preview-item">
        <div class="cv-preview-title"><strong>第 ${idx + 1} 题</strong><span>答案 ${esc(item.answer || '')}</span></div>
        <p>${esc(item.stem || '')}</p>
        <div class="cv-preview-opts">${(item.options || []).map(opt => `${esc(opt.key)}. ${esc(opt.text)}`).join(' / ')}</div>
      </div>`).join('')}</div>` : ''}
    `;
  }

  // -- 视图切换与事件绑定 -------------------------------------------------

  function bindStaticEvents() {
    all('[data-cv-tab]').forEach(btn => {
      btn.onclick = () => setTab(btn.dataset.cvTab);
    });

    // 速刷练习筛选
    $('cv-practice-subject').onchange = async e => {
      practiceSubject = e.target.value;
      practiceTopic = '';
      practiceDrill = null;
      refreshPracticeTopicOptions(practiceSubject, '');
      try { await post('civil-prefs', { subject: practiceSubject }); } catch { /* 本地筛选仍然生效 */ }
      loadNextQuestion();
    };
    $('cv-practice-topic').onchange = e => {
      practiceTopic = e.target.value;
      practiceDrill = null;
      loadNextQuestion();
    };
    $('cv-practice-difficulty').onchange = e => {
      practiceDifficulty = e.target.value;
      practiceDrill = null;
      loadNextQuestion();
    };
    $('cv-practice-mode').onchange = async e => {
      practiceMode = e.target.value;
      practiceDrill = null;
      try { await post('civil-prefs', { practiceMode }); } catch { /* 本地筛选仍然生效 */ }
      loadNextQuestion();
    };
    $('cv-skip').onclick = () => {
      if (practiceDrill) {
        advancePractice();
        return;
      }
      loadNextQuestion(currentQuestion?.id || null);
    };

    $('cv-shortcut-drill').onclick = () => {
      practiceDrill = null;
      practiceMode = 'mistakes';
      syncPracticeFilters();
      setTab('practice', true, { skipLoad: true });
      loadNextQuestion();
    };
    $('cv-shortcut-open').onclick = () => {
      mistakeTab = 'active';
      mistakePage = 0;
      updateMistakeScopeUI();
      setTab('mistakes');
    };

    // 模考交卷
    $('cv-mock-submit').onclick = () => submitMock(false);

    // 错题与收藏
    root.querySelectorAll('[data-cv-scope]').forEach(btn => {
      btn.onclick = () => {
        const next = btn.dataset.cvScope;
        if (next === mistakeTab) return;
        mistakeTab = next;
        mistakePage = 0;
        mistakeExpanded.clear();
        mistakeRedo.clear();
        mistakeNoteDrafts.clear();
        updateMistakeScopeUI();
        loadMistakes();
      };
    });
    $('cv-m-subject').onchange = e => {
      mistakeSubject = e.target.value;
      mistakePage = 0;
      updateMistakeScopeUI();
      loadMistakes();
    };
    $('cv-m-search').oninput = e => {
      mistakeSearch = e.target.value;
      mistakePage = 0;
      if (mistakeSearchTimer) clearTimeout(mistakeSearchTimer);
      mistakeSearchTimer = setTimeout(() => {
        mistakeSearchTimer = null;
        loadMistakes();
      }, 250);
    };
    $('cv-m-drill').onclick = async () => {
      try {
        const data = await post('civil-mistakes', {
          subject: mistakeSubject,
          state: currentMistakeState(),
          search: mistakeSearch.trim(),
          limit: 10,
          offset: 0,
          scope: currentMistakeScope(),
        });
        const ids = (data.items || []).map(item => item.id);
        if (!ids.length) {
          toast('当前范围没有可练的题目');
          return;
        }
        startDrill(ids);
      } catch (e) {
        toast('抽题失败：' + e.message);
      }
    };

    // 题库工坊
    $('cv-b-subject').onchange = e => {
      bankSubject = e.target.value;
      bankTopic = '';
      bankPage = 0;
      updateBankExportLink();
      loadBank();
    };
    $('cv-b-topic').onchange = e => {
      bankTopic = e.target.value;
      bankPage = 0;
      loadBank();
    };
    $('cv-b-source').onchange = e => {
      bankSource = e.target.value;
      bankPage = 0;
      loadBank();
    };
    $('cv-b-fav').onchange = e => {
      bankFavOnly = e.target.checked;
      bankPage = 0;
      loadBank();
    };
    $('cv-b-search').oninput = e => {
      bankSearch = e.target.value;
      bankPage = 0;
      if (bankSearchTimer) clearTimeout(bankSearchTimer);
      bankSearchTimer = setTimeout(() => {
        bankSearchTimer = null;
        loadBank();
      }, 250);
    };

    $('cv-toggle-paste').onclick = () => {
      showPaste = !showPaste;
      $('cv-paste-panel').hidden = !showPaste;
      if (showPaste) $('cv-paste-text').focus();
    };
    $('cv-paste-subject').onchange = e => { pasteSubject = e.target.value; };
    $('cv-paste-cancel').onclick = () => {
      showPaste = false;
      $('cv-paste-panel').hidden = true;
      pastePreview = null;
      renderPastePreview();
    };
    $('cv-paste-preview').onclick = async () => {
      if (pasteParsing) return;
      const text = $('cv-paste-text').value.trim();
      if (!text) {
        toast('请先粘贴真题文本');
        return;
      }
      pasteParsing = true;
      const btn = $('cv-paste-preview');
      if (btn) btn.disabled = true;
      try {
        const topic = $('cv-paste-topic').value.trim() || '真题导入';
        const res = await post('civil-parse-text', { text, subject: pasteSubject, topic });
        pastePreview = res;
        renderPastePreview();
      } catch (e) {
        toast('解析失败：' + e.message);
      } finally {
        pasteParsing = false;
        if (btn) btn.disabled = false;
      }
    };
    $('cv-paste-import').onclick = async () => {
      if (pasteImporting || !pastePreview || !Array.isArray(pastePreview.items) || !pastePreview.items.length) return;
      pasteImporting = true;
      renderPastePreview();
      try {
        const res = await post('civil-import', { items: pastePreview.items });
        toast(`已导入 ${num(res.imported, 0)} 题${num(res.skipped, 0) ? `，跳过 ${num(res.skipped, 0)} 题` : ''}`);
        pastePreview = null;
        showPaste = false;
        $('cv-paste-panel').hidden = true;
        $('cv-paste-text').value = '';
        renderPastePreview();
        loadBank();
        loadStats();
      } catch (e) {
        toast('入库失败：' + e.message);
      } finally {
        pasteImporting = false;
        renderPastePreview();
      }
    };

    $('cv-toggle-add').onclick = () => {
      showAddForm = !showAddForm;
      if (showAddForm) {
        editingId = null;
        resetBankForm();
      }
      $('cv-add-form').hidden = !showAddForm;
      if (showAddForm) $('cv-add-form').scrollIntoView({ block: 'nearest' });
    };
    $('cv-cancel-add').onclick = () => {
      showAddForm = false;
      editingId = null;
      $('cv-add-form').hidden = true;
      resetBankForm();
    };
    $('cv-add-form').onsubmit = async e => {
      e.preventDefault();
      const payload = {
        subject: $('cv-f-subject').value,
        topic: $('cv-f-topic').value.trim() || '自定义',
        difficulty: Number($('cv-f-diff').value) || 2,
        keyPoint: $('cv-f-kp').value.trim(),
        recommendedSeconds: Number($('cv-f-rec').value) || 50,
        stem: $('cv-f-stem').value.trim(),
        options: {
          A: $('cv-f-a').value.trim(),
          B: $('cv-f-b').value.trim(),
          C: $('cv-f-c').value.trim(),
          D: $('cv-f-d').value.trim(),
        },
        answer: $('cv-f-ans').value,
        explanation: $('cv-f-exp').value.trim(),
      };
      try {
        if (editingId) {
          await post('civil-update', { questionId: editingId, ...payload });
          toast('题目已更新');
        } else {
          await post('civil-add', payload);
          toast('题目已加入题库');
        }
        showAddForm = false;
        editingId = null;
        $('cv-add-form').hidden = true;
        resetBankForm();
        loadBank();
        loadStats();
      } catch (err) {
        toast(err.message);
      }
    };

    $('cv-import-btn').onclick = () => $('cv-import-file').click();
    $('cv-import-file').onchange = async e => {
      const file = e.target.files?.[0];
      e.target.value = '';
      if (!file) return;
      try {
        const parsed = JSON.parse(await file.text());
        const items = Array.isArray(parsed) ? parsed : parsed.items;
        const res = await post('civil-import', { items });
        toast(`已导入 ${num(res.imported, 0)} 题${num(res.skipped, 0) ? `，跳过 ${num(res.skipped, 0)} 题` : ''}`);
        loadBank();
        loadStats();
      } catch (err) {
        toast('导入失败：' + err.message);
      }
    };

    // 能力诊断
    $('cv-save-goal').onclick = async () => {
      const goal = Number($('cv-goal-input').value);
      if (!Number.isFinite(goal) || goal < 5 || goal > 200) {
        toast('每日目标请输入 5–200 的整数');
        return;
      }
      try {
        const res = await post('civil-prefs', { dailyGoal: Math.round(goal) });
        if (res.stats) applyStats(res.stats);
        else await loadStats();
        toast('每日目标已保存');
      } catch (err) {
        toast(err.message);
      }
    };
  }

  function renderPopupModeButton() {
    const btn = $('cv-popup-mode');
    if (!btn) return;
    const cfg = model?.bridge?.training;
    if (!cfg) {
      btn.hidden = true;
      return;
    }
    btn.hidden = false;
    const active = cfg.mode === 'civil';
    btn.textContent = active ? '自动弹窗：考公刷题（点击切回计划）' : '设为自动弹窗模式';
    btn.classList.toggle('primary', active);
  }

  function renderOffers() {
    const host = $('cv-offer-hosts');
    const message = $('cv-offer-msg');
    if (!host) return;
    if (!model) return;
    const agents = model.bridge?.agents || labels || {};
    const available = Object.keys(agents).filter(key => model.sources?.[key]?.state !== 'offline' || model.bridge?.request === key);
    if (!available.length) {
      host.innerHTML = '<span class="cv-offer-empty">请先打开 AGY / ZCode 等客户端</span>';
      return;
    }
    host.replaceChildren(...available.map(key => {
      const btn = document.createElement('button');
      btn.type = 'button';
      const pending = model.bridge?.request === key && model.bridge?.requestCivil;
      btn.textContent = (pending ? '取消 ' : '') + agents[key];
      btn.disabled = !model.bridge?.popupOwner || model.sources?.[key]?.state === 'offline';
      btn.onclick = async () => {
        try {
          await post('offer', { source: pending ? null : key, civil: !pending });
          if (message) message.textContent = pending ? '已取消' : '请在 2 分钟内切回 ' + agents[key] + ' 对话窗口。';
          await refresh();
        } catch (e) {
          if (message) message.textContent = e.message;
        }
      };
      return btn;
    }));
  }

  function setTab(nextTab, syncHash = true, opts = {}) {
    if (!TABS.includes(nextTab)) nextTab = 'practice';
    const prev = tab;
    if (prev !== nextTab) {
      if (prev === 'practice') pausePracticeTimer();
      if (prev === 'mock') stopMockTimer();
    }
    tab = nextTab;
    all('[data-cv-tab]').forEach(btn => {
      btn.setAttribute('aria-selected', String(btn.dataset.cvTab === tab));
    });
    for (const key of TABS) {
      const panel = $('cv-panel-' + key);
      if (panel) panel.hidden = key !== tab;
    }
    if (syncHash) {
      const targetHash = tab === 'practice' ? '#civil' : '#civil/' + tab;
      if (location.hash !== targetHash) history.replaceState(null, '', targetHash);
    }
    if (tab === 'practice') {
      renderOffers();
      if (!opts.skipLoad) {
        if (!currentQuestion && !practiceDrill) {
          loadNextQuestion();
        } else {
          renderPracticeQuestion();
          if (!currentResult) resumePracticeTimer();
        }
      }
    } else if (tab === 'mock') {
      renderMock();
    } else if (tab === 'mistakes') {
      if (prev !== 'mistakes' || !mistakeData) loadMistakes();
      else {
        updateMistakeScopeUI();
        renderMistakeList();
        renderMistakePager();
      }
    } else if (tab === 'bank') {
      if (prev !== 'bank' || !bankData) loadBank();
      else renderBankList();
    } else if (tab === 'stats') {
      if (prev !== 'stats' || !statsData) loadStats();
      else renderStatsWidgets();
    }
  }

  root.innerHTML = buildShell();
  bindStaticEvents();
  syncPracticeFilters();
  updateBankExportLink();
  updateMistakeScopeUI();
  renderPopupModeButton();
  renderOffers();

  const popupBtn = $('cv-popup-mode');
  if (popupBtn) {
    popupBtn.onclick = async () => {
      const cfg = model?.bridge?.training;
      if (!cfg) return;
      const nextMode = cfg.mode === 'civil' ? 'plan' : 'civil';
      try {
        const { frequency, perTask, gapSeconds, ...rest } = cfg;
        await post('game-config', { ...rest, mode: nextMode });
        await refresh();
        toast(nextMode === 'civil' ? '已设为自动弹出考公刷题' : '已切回按计划执行');
      } catch (e) {
        toast(e.message);
      }
    };
  }

  document.addEventListener('keydown', e => {
    if (!isCivilVisible() || tab !== 'practice') return;
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) return;
    if (e.key === 'Enter' && ['BUTTON', 'A'].includes(document.activeElement?.tagName)) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const key = e.key.toUpperCase();
    if (!currentResult && !practiceSubmitting && ['A', 'B', 'C', 'D'].includes(key)) {
      e.preventDefault();
      submitChoice(key);
    } else if (!currentResult && !practiceSubmitting && ['1', '2', '3', '4'].includes(key)) {
      e.preventDefault();
      submitChoice(['A', 'B', 'C', 'D'][Number(key) - 1]);
    } else if (currentResult && e.key === 'Enter') {
      e.preventDefault();
      advancePractice();
    }
  });

  document.addEventListener('visibilitychange', () => {
    if (!isCivilVisible()) {
      stopAllTimers();
      return;
    }
    if (tab === 'practice') resumePracticeTimer();
    else if (tab === 'mock' && mockSession && !mockReport) startMockTimer();
  });

  window.addEventListener('hashchange', () => {
    if (!isCivilVisible()) {
      stopAllTimers();
      return;
    }
    if (tab === 'practice') resumePracticeTimer();
    else if (tab === 'mock' && mockSession && !mockReport) startMockTimer();
  });

  window.refreshCivil = async () => {
    renderPopupModeButton();
    renderOffers();
    if (!isCivilVisible()) {
      stopAllTimers();
      return;
    }
    const parts = location.hash.slice(1).split('/');
    const raw = parts[0] === 'civil' ? (parts[1] || '') : tab;
    const sub = TABS.includes(raw) ? raw : 'practice';
    const active = document.activeElement;
    const typingInCivil = Boolean(active && root.contains(active) &&
      ['INPUT', 'TEXTAREA', 'SELECT'].includes(active.tagName));
    if (typingInCivil && sub === tab) return;
    if (!statsData) await loadStats();
    setTab(sub, false);
  };
})();
