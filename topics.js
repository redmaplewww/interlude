'use strict';
(() => {
  const root = $('topics');
  if (!root) return;

  const TABS = ['guide', 'tree', 'review', 'glossary', 'workshop'];
  const TAB_LABELS = {
    guide: '学习引导',
    tree: '进阶路线图',
    review: '复习与薄弱点',
    glossary: '术语词典',
    workshop: '导学包工坊',
  };
  const FILTERS = [
    ['all', '全部'],
    ['due', '待复习'],
    ['weak', '薄弱'],
    ['starred', '已收藏'],
    ['noted', '有笔记'],
    ['mastered', '已掌握'],
  ];
  const EXPORT_SCOPES = [
    ['all', '全部小节'],
    ['weak', '薄弱点'],
    ['starred', '已收藏'],
    ['noted', '有笔记'],
  ];
  const GRADES = [
    ['again', '再学'],
    ['hard', '有点绕'],
    ['known', '拿捏'],
  ];
  const STATE_TEXT = { working: '执行中', idle: '等待任务', unavailable: '状态不可用', offline: '未打开' };

  let stateData = null;
  let allCards = [];
  let summaryData = null;
  let currentCard = null;
  let stage = 'guide';
  let activeKw = null;
  let chosen = null;
  let answered = false;
  let isCorrect = false;
  let returnToQuiz = false;
  let tab = 'guide';
  let cardStartedAt = 0;
  let lastPrefsKey = '';
  let seq = 0;
  let busy = false;
  let skippedIds = [];
  let drillQueue = [];
  let drillIndex = 0;

  let noteDraft = '';
  let noteSavedText = '';
  let noteTimer = null;
  let noteInFlight = false;
  let notePending = false;
  let noteStatus = '';

  let moduleQuiz = null;

  let analyticsData = null;
  let reviewData = null;
  let reviewFilter = 'all';
  let reviewSearch = '';
  let reviewTimer = null;

  let glossaryScope = 'current';
  let glossarySearch = '';
  let glossaryItems = [];
  let glossaryLoaded = false;
  let glossaryTimer = null;

  let wsDomainForm = null;
  let wsCardForm = null;
  let wsImportText = '';
  let wsImportResult = null;
  let wsImportBusy = false;
  let wsValidateBusy = false;
  let wsStrictImport = false;
  let wsAgentTopic = '';
  let wsReport = null;
  let wsReportKind = '';
  let wsReloadSkipped = [];
  let wsSpecData = null;
  let wsSpecTopic = '';
  let wsSpecFetching = null;
  let wsSpecSeq = 0;
  let wsExportScope = 'all';

  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[ch]));

  const num = (value, fallback = 0) => {
    const n = Number(value);
    return Number.isFinite(n) ? n : fallback;
  };

  const fmtAccuracy = value => {
    const n = Number(value);
    if (!Number.isFinite(n)) return '0';
    return Number.isInteger(n) ? String(n) : n.toFixed(1);
  };

  const fmtInterval = seconds => {
    const sec = Math.max(0, Number(seconds) || 0);
    if (sec < 3600) return Math.max(1, Math.round(sec / 60)) + '分钟';
    if (sec < 86400) return Math.max(1, Math.round(sec / 3600)) + '小时';
    return Math.max(1, Math.round(sec / 86400)) + '天';
  };

  const fmtDate = stamp => {
    if (!stamp) return '—';
    const d = new Date(stamp * 1000);
    const hh = String(d.getHours()).padStart(2, '0');
    const mm = String(d.getMinutes()).padStart(2, '0');
    return (d.getMonth() + 1) + '月' + d.getDate() + '日 ' + hh + ':' + mm;
  };

  const deriveStatus = card => {
    if (card.mastered) return 'mastered';
    if (!card.reviews) return 'unseen';
    const now = Math.floor(Date.now() / 1000);
    return card.due <= now ? 'due' : 'learning';
  };

  const statusOf = card => card.status || deriveStatus(card);

  const visualState = card => {
    if (card.mastered) return 'mastered';
    if (card.isWeak) return 'weak';
    const status = statusOf(card);
    if (status === 'unseen') return 'unseen';
    if (status === 'due') return 'due';
    return 'learning';
  };

  const VISUAL_TEXT = {
    unseen: '未学',
    learning: '学习中',
    due: '待复习',
    weak: '薄弱',
    mastered: '已掌握',
  };

  const visualStateText = state => VISUAL_TEXT[state] || '未学';

  const agentNames = () => ({ ...labels, ...(model?.bridge?.agents || {}) });

  const onlineAgents = () => {
    const sources = model?.sources || {};
    return Object.keys(sources).filter(key => sources[key].state !== 'offline');
  };

  const isTypingTarget = node => {
    if (!node) return false;
    const tag = node.tagName;
    return tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || Boolean(node.isContentEditable);
  };

  root.innerHTML = `
    <div id="tp-tools" class="tp-tools"></div>
    <div id="tp-panel-guide" class="tp-panel"></div>
    <div id="tp-panel-tree" class="tp-panel" hidden></div>
    <div id="tp-panel-review" class="tp-panel" hidden></div>
    <div id="tp-panel-glossary" class="tp-panel" hidden></div>
    <div id="tp-panel-workshop" class="tp-panel" hidden></div>
  `;

  function prefs() {
    return stateData?.prefs || { domain: 'agent-dev', moduleFilter: 'all', dailyGoal: 5 };
  }

  function tabFromHash() {
    const id = String(location.hash || '').slice(1);
    if (!id.startsWith('topics')) return 'guide';
    const sub = id.split('/')[1] || '';
    return TABS.includes(sub) ? sub : 'guide';
  }

  function syncHash(name) {
    const target = name === 'guide' ? '#topics' : '#topics/' + name;
    if (location.hash !== target) history.replaceState(null, '', target);
  }

  function scrollTopicsTop() {
    const top = root.getBoundingClientRect().top + window.scrollY;
    const target = Math.max(0, top - 88);
    if (window.scrollY > target + 1) window.scrollTo({ top: target, behavior: 'smooth' });
  }

  // -- 数据加载 ----------------------------------------------------------

  async function loadState() {
    stateData = await post('topic-state', {});
    summaryData = stateData.summary;
    const key = stateData.prefs.domain + '|' + stateData.prefs.moduleFilter;
    if (lastPrefsKey && key !== lastPrefsKey) {
      setCard(null);
      skippedIds = [];
      drillQueue = [];
      drillIndex = 0;
      moduleQuiz = null;
      analyticsData = null;
      reviewData = null;
      glossaryLoaded = false;
      wsDomainForm = null;
      wsCardForm = null;
    }
    lastPrefsKey = key;
  }

  async function loadAllCards() {
    const p = prefs();
    const res = await post('topic-cards', { domain: p.domain, moduleId: 'all', filter: 'all' });
    allCards = Array.isArray(res?.items) ? res.items : [];
  }

  async function loadAnalytics() {
    if (!stateData) return;
    try {
      analyticsData = await post('topic-analytics', { domain: prefs().domain });
    } catch (err) {
      toast(err.message);
    }
  }

  async function loadReviewCards() {
    if (!stateData) return;
    const p = prefs();
    try {
      reviewData = await post('topic-cards', {
        domain: p.domain,
        moduleId: p.moduleFilter,
        filter: reviewFilter,
        search: reviewSearch,
      });
    } catch (err) {
      reviewData = { items: [], total: 0 };
      toast(err.message);
    }
  }

  async function loadGlossary() {
    if (!stateData) return;
    try {
      const res = await post('topic-glossary', {
        domain: glossaryScope === 'all' ? 'all' : prefs().domain,
        search: glossarySearch.trim(),
      });
      glossaryItems = Array.isArray(res) ? res : (res?.items || []);
      glossaryLoaded = true;
    } catch (err) {
      glossaryItems = [];
      toast(err.message);
    }
  }

  async function refreshData() {
    await loadState();
    await loadAllCards();
    if (tab === 'review') {
      await loadAnalytics();
      await loadReviewCards();
    } else if (tab === 'glossary') {
      await loadGlossary();
    }
  }

  async function loadTabData(name, prev, opts = {}) {
    if (name === 'tree') {
      if (!allCards.length || prev !== 'tree' || opts.force) await loadAllCards();
    } else if (name === 'review') {
      await loadAnalytics();
      await loadReviewCards();
    } else if (name === 'glossary') {
      if (!glossaryLoaded || opts.force) await loadGlossary();
    } else if (name === 'workshop') {
      if (!allCards.length || prev !== 'workshop') await loadAllCards();
    } else if (name === 'guide') {
      if (!currentCard) await loadNext({ autoOnly: false });
    }
  }

  // -- 卡片状态与操作 ----------------------------------------------------

  function setCard(card, forcedStage = '') {
    clearTimeout(noteTimer);
    if (currentCard && noteDraft !== noteSavedText) {
      const prevId = currentCard.id;
      const prevText = noteDraft;
      post('topic-note', { cardId: prevId, note: prevText }).then(res => {
        const saved = String(res?.note ?? prevText);
        const match = allCards.find(item => item.id === prevId);
        if (match) match.note = saved;
      }).catch(() => {});
    }
    currentCard = card || null;
    stage = forcedStage || (currentCard && currentCard.stageMode === 'review' ? 'quiz' : 'guide');
    activeKw = null;
    chosen = null;
    answered = false;
    isCorrect = false;
    returnToQuiz = false;
    cardStartedAt = Date.now();
    noteDraft = currentCard ? String(currentCard.note || '') : '';
    noteSavedText = noteDraft;
    noteStatus = noteDraft ? '已保存' : '';
    notePending = false;
  }

  async function fetchNext(payload) {
    const p = prefs();
    const body = { autoOnly: payload.autoOnly === true };
    body.domain = payload.domain ?? p.domain;
    body.moduleId = payload.moduleId ?? p.moduleFilter;
    if (payload.cardId) body.cardId = payload.cardId;
    if (payload.excludeId) body.excludeId = payload.excludeId;
    if (Array.isArray(payload.excludeIds)) body.excludeIds = payload.excludeIds;
    if (payload.afterOrder != null) body.afterOrder = payload.afterOrder;
    const res = await post('topic-next', body);
    if (res.summary) {
      summaryData = res.summary;
      if (stateData) stateData.summary = res.summary;
    }
    return res;
  }

  async function loadNext(payload = {}) {
    const res = await fetchNext(payload);
    setCard(res.card);
    return res.card;
  }

  function chooseOption(key) {
    if (!currentCard || answered || busy) return;
    const quiz = currentCard.activeQuiz || {};
    const chosenKey = String(key || '').trim();
    if (!chosenKey) return;
    const answer = String(quiz.answer || '').trim();
    chosen = chosenKey;
    answered = true;
    isCorrect = chosenKey.toUpperCase() === answer.toUpperCase();
    stage = 'quiz';
    renderGuide();
  }

  async function gradeCard(grade) {
    if (!currentCard || busy) return;
    busy = true;
    const afterOrder = currentCard.order;
    try {
      const res = await post('topic-review', {
        cardId: currentCard.id,
        grade,
        chosen: chosen || '',
        variant: currentCard.variant || 'A',
        elapsedMs: Math.max(1, Date.now() - cardStartedAt),
      });
      if (res.summary) {
        summaryData = res.summary;
        if (stateData) stateData.summary = res.summary;
      }
      toast(grade === 'again' ? '已记为再学' : grade === 'hard' ? '已记为有点绕' : '已记为拿捏');
      if (drillQueue.length) {
        if (drillIndex + 1 < drillQueue.length) {
          drillIndex += 1;
          const nextDrill = await fetchNext({ cardId: drillQueue[drillIndex], autoOnly: false });
          if (nextDrill.card) {
            setCard(nextDrill.card, 'quiz');
          } else {
            drillQueue = [];
            drillIndex = 0;
            const next = await fetchNext({ autoOnly: false, afterOrder });
            setCard(next.card);
          }
        } else {
          const done = drillQueue.length;
          drillQueue = [];
          drillIndex = 0;
          toast('薄弱点专练完成 · 共重测 ' + done + ' 节');
          const next = await fetchNext({ autoOnly: false, afterOrder });
          setCard(next.card);
        }
        await refreshData();
        render();
        return;
      }
      const next = await fetchNext({ autoOnly: false, afterOrder });
      setCard(next.card);
      await refreshData();
      render();
    } catch (err) {
      toast(err.message);
    } finally {
      busy = false;
    }
  }

  async function starCurrent() {
    if (!currentCard) return;
    try {
      const res = await post('topic-star', { cardId: currentCard.id });
      currentCard.starred = Boolean(res.starred);
      const match = allCards.find(card => card.id === currentCard.id);
      if (match) match.starred = currentCard.starred;
      await refreshData();
      render();
    } catch (err) {
      toast(err.message);
    }
  }

  async function masterCard(cardId, want) {
    if (!cardId) return;
    try {
      await post('topic-master', { cardId, mastered: want });
      toast(want ? '已标熟，跳过这一节' : '已恢复这一节');
      if (currentCard && currentCard.id === cardId && want && tab === 'guide') {
        setCard(null);
        const next = await fetchNext({ autoOnly: false });
        setCard(next.card);
        await refreshData();
        render();
        return;
      }
      if (currentCard && currentCard.id === cardId) {
        currentCard.mastered = want;
        currentCard.status = deriveStatus(currentCard);
        if (want) currentCard.stageLabel = '已掌握';
      }
      await refreshData();
      render();
    } catch (err) {
      toast(err.message);
    }
  }

  async function resetCard(cardId) {
    if (!cardId) return;
    if (!window.confirm('确定清空这一节的学习与记忆记录吗？')) return;
    try {
      await post('topic-reset', { cardId });
      toast('已重置这一节的学习进度');
      if (currentCard && currentCard.id === cardId) {
        const res = await fetchNext({ cardId, autoOnly: false });
        if (res.card) setCard(res.card);
      }
      await refreshData();
      render();
    } catch (err) {
      toast(err.message);
    }
  }

  async function nextCard() {
    if (!currentCard || busy) return;
    busy = true;
    drillQueue = [];
    drillIndex = 0;
    try {
      const currentId = currentCard.id;
      if (!skippedIds.includes(currentId)) skippedIds.push(currentId);
      if (skippedIds.length > 28) skippedIds = skippedIds.slice(-28);
      let res = await fetchNext({
        excludeId: currentId,
        excludeIds: skippedIds.slice(),
        autoOnly: false,
      });
      if (!res.card) {
        skippedIds = [];
        res = await fetchNext({
          excludeId: currentId,
          excludeIds: [currentId],
          autoOnly: false,
        });
      }
      if (res.card) {
        setCard(res.card);
        await refreshData();
        render();
      } else {
        toast('当前范围没有其他小节了');
      }
    } catch (err) {
      toast(err.message);
    } finally {
      busy = false;
    }
  }

  async function jumpToCard(cardId, targetDomain = '') {
    if (!cardId || busy) return;
    busy = true;
    try {
      if (targetDomain && stateData && targetDomain !== prefs().domain) {
        await post('topic-prefs', { domain: targetDomain });
        setCard(null);
        glossaryLoaded = false;
        await loadState();
        await loadAllCards();
      }
      const res = await fetchNext({ cardId, autoOnly: false });
      if (!res.card) {
        toast('未找到这一节');
        return;
      }
      drillQueue = [];
      drillIndex = 0;
      moduleQuiz = null;
      setCard(res.card, 'guide');
      returnToQuiz = false;
      tab = 'guide';
      syncHash('guide');
      render();
    } catch (err) {
      toast(err.message);
    } finally {
      busy = false;
    }
  }

  async function openCard(cardId, forcedStage = 'guide') {
    if (!cardId || busy) return;
    const fromOtherTab = tab !== 'guide';
    busy = true;
    try {
      const res = await fetchNext({ cardId, autoOnly: false });
      if (!res.card) {
        toast('未找到这一节');
        return;
      }
      drillQueue = [];
      drillIndex = 0;
      moduleQuiz = null;
      setCard(res.card, forcedStage === 'quiz' ? 'quiz' : 'guide');
      returnToQuiz = false;
      tab = 'guide';
      syncHash('guide');
      render();
      if (fromOtherTab) scrollTopicsTop();
    } catch (err) {
      toast(err.message);
    } finally {
      busy = false;
    }
  }

  async function pushOffer(source, cardId) {
    if (model?.bridge?.popupOwner === false) {
      toast('当前为纯网页模式，未开启桌面浮窗监听');
      return;
    }
    if (!source) return;
    try {
      const payload = { source, topic: true };
      if (cardId) payload.topicCardId = cardId;
      await post('offer', payload);
      const names = agentNames();
      toast('已推送到 ' + (names[source] || source) + '，切回该窗口即可看到导学卡');
      await refresh();
    } catch (err) {
      toast(err.message);
    }
  }

  async function togglePopupMode() {
    const config = model?.bridge?.training;
    if (!config) return;
    const target = config.mode === 'topic' ? 'plan' : 'topic';
    try {
      await post('game-config', {
        mode: target,
        pool: config.pool,
        adaptive: config.adaptive,
        level: config.level,
      });
      toast(target === 'topic' ? '已设为领域导学弹窗模式' : '已切回按计划执行');
      await refresh();
    } catch (err) {
      toast(err.message);
    }
  }

  async function changeScope(change) {
    try {
      const domainChanged = Object.prototype.hasOwnProperty.call(change, 'domain');
      skippedIds = [];
      drillQueue = [];
      drillIndex = 0;
      moduleQuiz = null;
      if (domainChanged) {
        wsDomainForm = null;
        wsCardForm = null;
        analyticsData = null;
        reviewData = null;
        glossaryLoaded = false;
        glossaryScope = 'current';
        glossarySearch = '';
        reviewFilter = 'all';
        reviewSearch = '';
      }
      await post('topic-prefs', change);
      setCard(null);
      await loadState();
      await loadAllCards();
      if (tab === 'review') {
        await loadAnalytics();
        await loadReviewCards();
      } else if (tab === 'glossary') {
        glossaryLoaded = false;
        await loadGlossary();
      } else if (tab === 'guide') {
        await loadNext({ autoOnly: false });
      }
      render();
    } catch (err) {
      toast(err.message);
    }
  }

  // -- 笔记 --------------------------------------------------------------

  function updateNoteStatus() {
    const node = $('tp-note-status');
    if (node) node.textContent = noteStatus;
  }

  async function saveNote(manual = false) {
    if (!currentCard) return;
    const input = $('tp-note-input');
    const text = input ? input.value : noteDraft;
    noteDraft = text;
    if (!manual && text === noteSavedText) {
      noteStatus = text ? '已保存' : '';
      updateNoteStatus();
      return;
    }
    if (noteInFlight) {
      notePending = true;
      return;
    }
    noteInFlight = true;
    const cardId = currentCard.id;
    try {
      const res = await post('topic-note', { cardId, note: text });
      const saved = String(res?.note ?? text);
      const sameCard = Boolean(currentCard && currentCard.id === cardId);
      if (sameCard) {
        noteSavedText = saved;
        currentCard.note = saved;
      }
      const match = allCards.find(card => card.id === cardId);
      if (match) match.note = saved;
      if (sameCard) {
        const liveInput = $('tp-note-input');
        noteStatus = (liveInput && liveInput.value !== text) ? '正在保存…' : '已保存';
        updateNoteStatus();
      }
      if (manual) toast('笔记已保存');
    } catch (err) {
      if (currentCard && currentCard.id === cardId) {
        noteStatus = '保存失败 · ' + err.message;
        updateNoteStatus();
      }
      if (manual) toast(err.message);
    } finally {
      noteInFlight = false;
      if (notePending) {
        notePending = false;
        saveNote(false);
      }
    }
  }

  // -- 工具：渲染 --------------------------------------------------------

  function render() {
    if (!stateData) return;
    renderToolbar();
    for (const name of TABS) {
      const panel = $('tp-panel-' + name);
      if (panel) panel.hidden = tab !== name;
    }
    if (tab === 'guide') renderGuide();
    else if (tab === 'tree') renderTree();
    else if (tab === 'review') renderReview();
    else if (tab === 'glossary') renderGlossary();
    else renderWorkshop();
  }

  function renderToolbar() {
    const host = $('tp-tools');
    if (!host || !stateData) return;
    const p = prefs();
    const domains = stateData.domains || [];
    const modules = stateData.modules || [];
    const mode = model?.bridge?.training?.mode;
    const popupText = mode === 'topic' ? '当前弹窗：领域导学' : '设为当前弹窗模式';
    host.innerHTML = `
      <div class="tp-filters">
        <select id="tp-domain" class="tp-select" aria-label="学习方向">
          ${domains.map(item => `<option value="${esc(item.id)}" ${item.id === p.domain ? 'selected' : ''}>${esc(item.name)}</option>`).join('')}
        </select>
        <select id="tp-module" class="tp-select" aria-label="模块筛选">
          <option value="all" ${p.moduleFilter === 'all' ? 'selected' : ''}>全部模块</option>
          ${modules.map(m => `<option value="${esc(m.id)}" ${m.id === p.moduleFilter ? 'selected' : ''}>${esc(m.name)}</option>`).join('')}
        </select>
      </div>
      <div class="tp-tabs" role="tablist" aria-label="领域导学子功能">
        ${TABS.map(name => `<button type="button" role="tab" data-tp-tab="${name}" aria-selected="${tab === name}">${TAB_LABELS[name]}</button>`).join('')}
      </div>
      <button type="button" class="tp-btn" data-tp-popup="1" title="${mode === 'topic' ? '点击切回按计划执行' : '在 Agent 思考间隙自动弹出导学卡'}">${popupText}</button>
    `;
  }

  // -- 视图 1：学习引导 --------------------------------------------------

  function guideCardHtml(card) {
    const stageLabel = card.stageLabel || (card.mastered
      ? '已掌握'
      : card.stageMode === 'review'
        ? (card.ahead ? '提前巩固' : '变式复习')
        : '首次学习');
    const quiz = card.activeQuiz || {};
    const answer = String(quiz.answer || '').trim();
    const weakTag = card.isWeak ? '<span class="tp-badge weak">薄弱</span>' : '';
    const meta = `${esc(card.domainName)} · ${esc(card.moduleName)} ${esc(card.code)} · ${esc(stageLabel)}`;
    const head = `
      <div class="tp-card-head">
        <div class="tp-meta">${meta} ${weakTag}</div>
        <div class="tp-actions">
          <button type="button" class="tp-mini" data-tp-star="1">${card.starred ? '★ 已收藏' : '☆ 收藏'}</button>
          <button type="button" class="tp-mini" data-tp-master="${card.mastered ? '0' : '1'}" data-tp-card="${esc(card.id)}">${card.mastered ? '恢复学习' : '已熟跳过'}</button>
          <button type="button" class="tp-mini" data-tp-next="1">换一张</button>
        </div>
      </div>`;

    if (stage === 'guide') {
      const keywords = card.keywords || [];
      const chips = keywords.map((kw, index) =>
        `<button type="button" class="tp-kw ${activeKw === index ? 'active' : ''}" data-tp-kw="${index}">${esc(kw.term)}</button>`
      ).join('');
      const active = activeKw != null ? keywords[activeKw] : null;
      const drawer = active
        ? `<div class="tp-drawer"><b>${esc(active.term)}</b><span>${esc(active.def)}</span></div>`
        : '';
      const examples = card.example || {};
      const bad = String(examples.bad || '').trim().replace(/^反例\s*[:：]\s*/, '');
      const good = String(examples.good || '').trim().replace(/^正解\s*[:：]\s*/, '');
      const exampleHtml = (bad || good) ? `
        <section class="tp-guide-block">
          <h3 class="tp-block-title">正误实战对照</h3>
          <div class="tp-examples">
            ${bad ? `<div class="tp-example bad"><b>反例</b><p>${esc(bad)}</p></div>` : ''}
            ${good ? `<div class="tp-example good"><b>正解</b><p>${esc(good)}</p></div>` : ''}
          </div>
        </section>` : '';
      const related = Array.isArray(card.relatedCards) ? card.relatedCards : [];
      const relatedHtml = related.length ? `
        <div class="tp-related">
          <span class="tp-related-label">关联小节</span>
          ${related.map(item => `<button type="button" class="tp-related-chip" data-tp-jump="${esc(item.id)}" title="跳转学习：${esc(item.title)}">${esc(item.code)} ${esc(item.title)}</button>`).join('')}
        </div>` : '';
      const prevTitle = card.prevTitle || '无';
      const nextTitle = card.nextTitle || '无';
      const prevBtn = `<button type="button" class="tp-mini" data-tp-jump="${esc(card.prevId || '')}" ${card.prevId ? '' : 'disabled'} title="上一节：${esc(prevTitle)}">‹ 上一节：${esc(prevTitle)}</button>`;
      const nextBtn = `<button type="button" class="tp-mini" data-tp-jump="${esc(card.nextId || '')}" ${card.nextId ? '' : 'disabled'} title="下一节：${esc(nextTitle)}">下一节：${esc(nextTitle)} ›</button>`;
      const guideBtnText = answered
        ? '返回评分 →'
        : (returnToQuiz && card.stageMode === 'review' ? '返回题目 →' : '考我一下 →');
      return head + `
        <div class="tp-title-row"><h2>${esc(card.title)}</h2></div>
        <section class="tp-guide-block">
          <h3 class="tp-block-title">核心原理</h3>
          <div class="tp-summary"><p>${esc(card.summary)}</p></div>
        </section>
        ${exampleHtml}
        <section class="tp-guide-block">
          <h3 class="tp-block-title">避坑要点</h3>
          <p class="tp-gotcha">${esc(card.gotcha)}</p>
        </section>
        ${chips ? `<div class="tp-kws">${chips}</div>${drawer}` : ''}
        ${relatedHtml}
        <section class="tp-note-box">
          <div class="tp-note-head">
            <label for="tp-note-input">本节笔记</label>
            <span id="tp-note-status" class="tp-note-status">${esc(noteStatus)}</span>
          </div>
          <textarea id="tp-note-input" class="tp-textarea" rows="3" maxlength="4000" placeholder="记下这节的要点、疑问或自己的例子，输入后会自动保存">${esc(noteDraft)}</textarea>
          <div class="tp-note-foot">
            <small>输入后自动保存，也可以按 Ctrl+Enter 立即保存</small>
            <button type="button" class="tp-mini" data-tp-note-save="1">保存笔记</button>
          </div>
        </section>
        <div class="tp-study-foot">
          <div class="tp-lesson-nav">${prevBtn}${nextBtn}</div>
          <button type="button" class="tp-btn primary" data-tp-action="quiz">${guideBtnText}</button>
        </div>
        <small class="tp-hotkeys">Enter 切换导学与自测 · A-D 选答案 · 1-3 评分 · ←/→ 切上下一节</small>`;
    }

    const options = (quiz.options || []).map(opt => {
      const key = String(opt.key || '').trim();
      const keyUpper = key.toUpperCase();
      const chosenUpper = String(chosen || '').toUpperCase();
      const answerUpper = String(answer || '').toUpperCase();
      let cls = '';
      if (answered) {
        if (keyUpper === answerUpper) cls = 'correct';
        else if (keyUpper === chosenUpper) cls = 'wrong';
      }
      return `<button type="button" class="tp-option ${cls}" data-tp-option="${esc(key)}">${esc(key)}. ${esc(opt.text)}</button>`;
    }).join('');

    let tail = '';
    if (answered) {
      const intervals = Array.isArray(card.intervals) && card.intervals.length ? card.intervals : [600, 900, 86400];
      const labels = Array.isArray(card.intervalLabels) && card.intervalLabels.length === intervals.length
        ? card.intervalLabels
        : intervals.map(fmtInterval);
      const primary = isCorrect ? 'known' : 'again';
      tail = `
        <div class="tp-feedback ${isCorrect ? 'ok' : 'bad'}">
          <b>${isCorrect ? '答对了' : '答错了 · 正确答案 ' + esc(answer)}</b>
          <p>${esc(quiz.explain || '')}</p>
        </div>
        <div class="tp-grades">
          ${GRADES.map(([grade, label], index) => `
            <button type="button" class="tp-grade ${grade} ${primary === grade ? 'primary' : ''}" data-tp-grade="${grade}">
              <b>${label}</b><small>${esc(labels[index] || fmtInterval(intervals[index]))}</small>
            </button>`).join('')}
        </div>
        <div class="tp-study-foot">
          <button type="button" class="tp-mini" data-tp-action="guide">← 回看导学</button>
          <button type="button" class="tp-btn primary" data-tp-grade="${primary}">选好了，评 ${GRADES.find(item => item[0] === primary)?.[1] || '拿捏'} →</button>
        </div>
        <small class="tp-hotkeys">1 再学 · 2 有点绕 · 3 拿捏 · ←/→ 切上下一节</small>`;
    } else {
      tail = `<div class="tp-study-foot">
        <button type="button" class="tp-mini" data-tp-action="guide">← 回看导学</button>
        <small class="tp-hotkeys">A-D 选答案 · Enter 回看导学 · ←/→ 切上下一节</small>
      </div>`;
    }

    return head + `
      <div class="tp-quiz">
        <h2 class="tp-quiz-title">${esc(card.title)}</h2>
        <h3 class="tp-block-title">场景自测</h3>
        <h4 class="tp-stem">${esc(quiz.stem || '')}</h4>
        <div class="tp-options">${options || '<p class="tp-empty">这道题暂时没有选项。</p>'}</div>
        ${tail}
      </div>`;
  }

  function renderGuide() {
    const panel = $('tp-panel-guide');
    if (!panel) return;
    if (!stateData) {
      panel.innerHTML = '<article class="tp-card"><p class="tp-empty">正在读取领域导学数据…</p></article>';
      return;
    }
    const summary = summaryData || stateData.summary || {};
    const p = prefs();
    const modules = stateData.modules || [];
    const activeModule = modules.find(m => m.id === p.moduleFilter);
    const scopeNote = '范围：' + (activeModule ? activeModule.name : '全部模块');
    const online = onlineAgents();
    const names = agentNames();
    const sources = model?.sources || {};
    const todayTotal = num(summary.todayTotal);
    const dailyGoal = Math.max(1, num(summary.dailyGoal, 5));
    const goalPct = Math.min(100, Math.round((todayTotal / dailyGoal) * 100));
    const goalMet = todayTotal >= dailyGoal;
    const drillBanner = drillQueue.length
      ? `<div class="tp-drill-banner"><span>薄弱点专练 · 第 ${Math.min(drillIndex + 1, drillQueue.length)} / ${drillQueue.length} 节</span><button type="button" class="tp-mini" data-tp-drill-exit="1">退出专练</button></div>`
      : '';
    const cardHtml = currentCard
      ? guideCardHtml(currentCard)
      : `<div class="tp-empty">
           <h2>当前范围暂无可学小节</h2>
           <p>这一方向的小节都已掌握，或当前筛选下没有可学内容。可以到进阶路线图恢复某一节，或换一个模块。</p>
           <div class="tp-row-actions">
             <button type="button" class="tp-btn" data-tp-tab="tree">打开进阶路线图</button>
           </div>
         </div>`;
    const popupOwner = model?.bridge?.popupOwner !== false;
    panel.innerHTML = `
      <div class="tp-grid">
        <article class="tp-card tp-study">${drillBanner}${cardHtml}</article>
        <aside class="tp-side">
          <article class="tp-card">
            <h2>学习进度</h2>
            <div class="tp-goal-card">
              <div class="tp-ring" role="img" aria-label="今日目标完成 ${goalPct}%" style="background: conic-gradient(var(--blue) ${goalPct}%, #e7ebf7 0)">
                <div class="tp-ring-inner"><b>${todayTotal}</b><span>/ ${dailyGoal} 节</span></div>
              </div>
              <div class="tp-goal-info">
                <b>今日目标</b>
                <p class="tp-note">${goalMet ? '今日目标已完成，继续保持。' : '再学 ' + (dailyGoal - todayTotal) + ' 节就完成今日目标。'}</p>
              </div>
            </div>
            <div class="tp-stats">
              <div><span>待复习</span><b>${num(summary.due)}</b></div>
              <div><span>未学</span><b>${num(summary.unseen)}</b></div>
              <div><span>已掌握</span><b>${num(summary.mastered)}</b></div>
              <div><span>已收藏</span><b>${num(summary.starred)}</b></div>
            </div>
            <div class="tp-goal-row">
              <label for="tp-daily-goal">每日目标</label>
              <input id="tp-daily-goal" class="tp-goal-input" type="number" min="1" max="50" step="1" inputmode="numeric" value="${dailyGoal}" aria-label="每日目标">
              <small>节 / 天</small>
            </div>
            <p class="tp-note">今日新学 ${num(summary.todayLearned)} 节 · 复习 ${num(summary.todayReviews)} 次 · ${esc(scopeNote)}</p>
            <div class="tp-row-actions">
              <button type="button" class="tp-mini" data-tp-tab="review">复习与薄弱点</button>
              <button type="button" class="tp-mini" data-tp-tab="tree">进阶路线图</button>
            </div>
          </article>
          <article class="tp-card">
            <h2>推送到 Agent 浮窗</h2>
            ${popupOwner
              ? `<p class="tp-note">${currentCard ? '把当前这张卡推到对应窗口的输入框旁。' : '选择在线窗口，推送下一张导学卡。'}</p>
                 <div class="tp-agent-list">
                   ${online.length
                     ? online.map(key => `<button type="button" class="tp-offer-btn" data-tp-offer="${esc(key)}">
                         <b>${esc(names[key] || key)}</b><span>${esc(STATE_TEXT[sources[key]?.state] || sources[key]?.state || '')}</span>
                       </button>`).join('')
                     : '<p class="tp-empty">暂未检测到打开的 Agent 窗口。</p>'}
                 </div>`
              : '<p class="tp-note tp-web-note">当前为纯网页模式，未开启桌面浮窗监听。</p>'}
          </article>
        </aside>
      </div>`;
  }

  // -- 视图 2：进阶路线图与模块通关测验 ----------------------------------

  function nodeHtml(card, popupOwner) {
    const vs = visualState(card);
    const tags = (card.keywords || []).slice(0, 6).map(kw => `<span class="tp-tag">${esc(kw.term)}</span>`).join('');
    const icons = [
      vs === 'weak' ? `<span class="tp-icon weak">${num(card.wrongCount) > 0 ? '错 ' + num(card.wrongCount) + ' 次' : '待巩固'}</span>` : '',
      String(card.note || '').trim() ? '<span class="tp-icon">有笔记</span>' : '',
      card.starred ? '<span class="tp-icon star">★ 收藏</span>' : '',
    ].filter(Boolean).join('');
    return `<div class="tp-node ${vs}">
      <div class="tp-node-top">
        <button type="button" class="tp-node-open" data-tp-open="${esc(card.id)}">
          <span class="tp-code">${esc(card.code)}</span><b>${esc(card.title)}</b>
        </button>
        <span class="tp-badge ${vs}">${visualStateText(vs)}</span>
      </div>
      ${tags ? `<div class="tp-kws">${tags}</div>` : ''}
      <div class="tp-node-meta">
        ${icons ? `<span class="tp-node-icons">${icons}</span>` : ''}
        <span class="tp-node-actions">
          <button type="button" class="tp-mini" data-tp-quiz="${esc(card.id)}">直接自测</button>
          ${popupOwner ? `<button type="button" class="tp-mini" data-tp-push="${esc(card.id)}">推送浮窗</button>` : ''}
        </span>
      </div>
    </div>`;
  }

  function moduleQuizResultHtml(res) {
    const passed = Boolean(res.passed ?? res.isPassed);
    const details = Array.isArray(res.details) ? res.details : (Array.isArray(res.items) ? res.items : []);
    const missed = Array.isArray(res.missed)
      ? res.missed
      : details.filter(item => !(item.correct ?? item.isCorrect));
    const total = num(res.total, details.length);
    const correct = num(res.correct, 0);
    const accuracy = num(res.accuracy, total ? Math.round(correct * 1000 / total) / 10 : 0);
    const elapsedSec = Math.round(num(res.elapsedMs, 0) / 1000);
    const timeText = elapsedSec >= 60
      ? Math.floor(elapsedSec / 60) + ' 分 ' + (elapsedSec % 60) + ' 秒'
      : elapsedSec + ' 秒';
    const passLine = num(res.passLine, moduleQuiz?.passLine ?? 80);
    const missedHtml = missed.length ? missed.map(item => {
      const chosenKey = String(item.chosen || '').trim() || '未作答';
      const answerKey = String(item.answer || item.correctAnswer || '').trim() || '—';
      return `<div class="tp-missed-item">
        <div class="tp-missed-head">
          <span class="tp-code">${esc(item.cardCode || '')}</span>
          <b>${esc(item.cardTitle || item.title || '')}</b>
          <span class="tp-missed-tag">你选 ${esc(chosenKey)} · 正确 ${esc(answerKey)}</span>
        </div>
        ${item.stem ? `<p class="tp-missed-stem">${esc(item.stem)}</p>` : ''}
        ${item.explain ? `<p class="tp-missed-explain">${esc(item.explain)}</p>` : ''}
        ${item.gotcha ? `<p class="tp-missed-gotcha">避坑：${esc(item.gotcha)}</p>` : ''}
        <div class="tp-row-actions">
          ${item.cardId ? `<button type="button" class="tp-mini" data-tp-open="${esc(item.cardId)}">回看导学</button>` : ''}
        </div>
      </div>`;
    }).join('') : '<p class="tp-empty">本模块全部题目都答对了。</p>';
    const detailRows = details.map((item, index) => {
      const ok = Boolean(item.correct ?? item.isCorrect);
      const chosenKey = String(item.chosen || '').trim() || '未作答';
      const answerKey = String(item.answer || item.correctAnswer || '').trim() || '—';
      return `<div class="tp-mq-detail ${ok ? 'ok' : 'bad'}">
        <span>${index + 1}</span>
        <b>${esc(item.cardCode || '')} ${esc(item.cardTitle || '')}</b>
        <span>你选 ${esc(chosenKey)} · 正确 ${esc(answerKey)}</span>
        <em>${ok ? '答对' : '答错'}</em>
      </div>`;
    }).join('');
    return `<article class="tp-card tp-mq">
      <div class="tp-section-head">
        <h2>${esc(res.moduleName || moduleQuiz?.moduleName || '')} · 通关报告</h2>
        <button type="button" class="tp-mini" data-tp-mq-back="1">← 返回路线图</button>
      </div>
      <div class="tp-mq-result ${passed ? 'pass' : 'fail'}">
        <div class="tp-mq-score"><b>${correct} / ${total}</b><span>答对题数</span></div>
        <div class="tp-mq-score"><b>${fmtAccuracy(accuracy)}%</b><span>正确率</span></div>
        <div class="tp-mq-score"><b>${timeText}</b><span>用时</span></div>
        <span class="tp-pass-badge ${passed ? 'pass' : 'fail'}">${passed ? '已通关' : '未通关'}</span>
      </div>
      <p class="tp-note">通关线 ${passLine}%${passed ? '，本模块已达标。' : '，建议先看下面的漏点复盘再重测一次。'}</p>
      <div class="tp-section-head">
        <h3>漏点复盘</h3>
        <small>${missed.length} 题</small>
      </div>
      <div class="tp-missed-list">${missedHtml}</div>
      ${details.length ? `<details class="tp-mq-all"><summary>查看全部作答明细</summary><div class="tp-mq-details">${detailRows}</div></details>` : ''}
      <div class="tp-study-foot">
        <button type="button" class="tp-mini" data-tp-mq-restart="1">重新测验</button>
        <button type="button" class="tp-btn primary" data-tp-mq-back="1">返回路线图</button>
      </div>
    </article>`;
  }

  function moduleQuizHtml() {
    const quiz = moduleQuiz;
    if (quiz.result) return moduleQuizResultHtml(quiz.result);
    const items = quiz.items || [];
    const item = items[quiz.index] || {};
    const total = quiz.total || items.length;
    const selected = String(quiz.answers[item.cardId] || '').trim().toUpperCase();
    const answeredCount = items.filter(it => quiz.answers[it.cardId]).length;
    const options = (item.options || []).map(opt => {
      const key = String(opt.key || '').trim();
      const active = selected && selected === key.toUpperCase();
      return `<button type="button" class="tp-option ${active ? 'selected' : ''}" data-tp-mq-option="${esc(key)}">${esc(key)}. ${esc(opt.text)}</button>`;
    }).join('');
    const pct = total ? Math.round(((quiz.index + 1) / total) * 100) : 0;
    const need = Math.ceil(total * num(quiz.passLine, 80) / 100);
    return `<article class="tp-card tp-mq">
      <div class="tp-section-head">
        <h2>${esc(quiz.moduleName || '')} · 模块通关测验</h2>
        <button type="button" class="tp-mini" data-tp-mq-back="1">← 返回路线图</button>
      </div>
      <div class="tp-mq-head">
        <span>第 ${quiz.index + 1} / ${total} 题</span>
        <small>共 ${total} 题，答对 ${need} 题及以上通关</small>
      </div>
      <div class="tp-module-bar" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${pct}%"></i></div>
      <div class="tp-mq-q">
        <div class="tp-meta">${esc(item.cardCode || '')} ${esc(item.cardTitle || '')}</div>
        <h3 class="tp-stem">${esc(item.stem || '')}</h3>
        <div class="tp-options">${options || '<p class="tp-empty">这道题暂无选项。</p>'}</div>
      </div>
      <div class="tp-mq-nav">
        <button type="button" class="tp-mini" data-tp-mq-nav="-1" ${quiz.index <= 0 ? 'disabled' : ''}>← 上一题</button>
        <button type="button" class="tp-mini" data-tp-mq-nav="1" ${quiz.index >= total - 1 ? 'disabled' : ''}>下一题 →</button>
        <button type="button" class="tp-btn primary" data-tp-mq-submit="1" ${answeredCount < total ? 'disabled' : ''}>提交（已答 ${answeredCount}/${total}）</button>
      </div>
    </article>`;
  }

  function renderTree() {
    const panel = $('tp-panel-tree');
    if (!panel || !stateData) return;
    if (moduleQuiz) {
      panel.innerHTML = moduleQuizHtml();
      return;
    }
    const p = prefs();
    const popupOwner = model?.bridge?.popupOwner !== false;
    const moduleStats = new Map((stateData.modules || []).map(m => [m.id, m]));
    const allModules = stateData.modules || [];
    const modules = p.moduleFilter === 'all'
      ? allModules
      : allModules.filter(m => m.id === p.moduleFilter);
    const visibleCards = p.moduleFilter === 'all'
      ? allCards
      : allCards.filter(card => card.moduleId === p.moduleFilter);
    const grouped = new Map();
    for (const card of visibleCards) {
      if (!grouped.has(card.moduleId)) grouped.set(card.moduleId, []);
      grouped.get(card.moduleId).push(card);
    }
    const sections = modules.map(module => {
      const stats = moduleStats.get(module.id) || module;
      const cards = (grouped.get(module.id) || []).slice().sort((a, b) => num(a.order) - num(b.order));
      const nodes = cards.map(card => nodeHtml(card, popupOwner)).join('');
      const pct = Math.max(0, Math.min(100, num(stats.completion)));
      const dueText = num(stats.due) ? ` · 待复习 ${num(stats.due)}` : '';
      const total = num(stats.total ?? cards.length);
      return `<section class="tp-module">
        <div class="tp-module-head">
          <div class="tp-module-head-main">
            <h3>${esc(module.name)}</h3>
            <small>已学 ${num(stats.learned)} / ${total} 节${dueText}</small>
          </div>
          <button type="button" class="tp-mini" data-tp-modquiz="${esc(module.id)}" ${total ? '' : 'disabled'}>模块通关测验</button>
        </div>
        <div class="tp-module-bar" role="progressbar" aria-label="${esc(module.name)} 学习进度" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${pct}%"></i></div>
        ${module.summary ? `<p class="tp-module-summary">${esc(module.summary)}</p>` : ''}
        <div class="tp-node-list">${nodes || '<p class="tp-empty">这个模块暂无小节。</p>'}</div>
      </section>`;
    }).join('');
    const filterBar = p.moduleFilter !== 'all'
      ? `<div class="tp-tree-bar"><span>当前仅显示：${esc(modules[0]?.name || p.moduleFilter)}</span><button type="button" class="tp-mini" data-tp-showall="1">显示全部模块</button></div>`
      : '';
    panel.innerHTML = `<article class="tp-card">${filterBar}${sections || '<p class="tp-empty">当前方向暂无课程。</p>'}</article>`;
  }

  async function startModuleQuiz(moduleId) {
    if (!moduleId || busy) return;
    busy = true;
    try {
      const res = await post('topic-module-quiz', { domain: prefs().domain, moduleId });
      const items = Array.isArray(res.items) ? res.items : [];
      if (!items.length) {
        toast('这个模块暂时没有可测验的小节');
        return;
      }
      moduleQuiz = {
        domain: res.domain || prefs().domain,
        domainName: res.domainName || '',
        moduleId: res.moduleId || moduleId,
        moduleName: res.moduleName || '',
        passLine: num(res.passLine, 80),
        total: num(res.total, items.length),
        items,
        index: 0,
        answers: {},
        startedAt: Date.now(),
        result: null,
      };
      renderTree();
      scrollTopicsTop();
    } catch (err) {
      toast(err.message);
    } finally {
      busy = false;
    }
  }

  function selectModuleQuizOption(key) {
    if (!moduleQuiz || moduleQuiz.result) return;
    const items = moduleQuiz.items || [];
    const item = items[moduleQuiz.index];
    if (!item) return;
    moduleQuiz.answers[item.cardId] = String(key || '').trim().toUpperCase();
    if (moduleQuiz.index < items.length - 1) moduleQuiz.index += 1;
    renderTree();
  }

  function moveModuleQuiz(delta) {
    if (!moduleQuiz || moduleQuiz.result) return;
    const max = Math.max(0, (moduleQuiz.items || []).length - 1);
    moduleQuiz.index = Math.max(0, Math.min(max, moduleQuiz.index + delta));
    renderTree();
  }

  async function submitModuleQuiz() {
    if (!moduleQuiz || moduleQuiz.result || busy) return;
    const items = moduleQuiz.items || [];
    const answeredCount = items.filter(item => moduleQuiz.answers[item.cardId]).length;
    if (answeredCount < items.length) {
      toast('还有 ' + (items.length - answeredCount) + ' 题未作答');
      return;
    }
    busy = true;
    try {
      const res = await post('topic-module-submit', {
        domain: moduleQuiz.domain,
        moduleId: moduleQuiz.moduleId,
        answers: { ...moduleQuiz.answers },
        elapsedMs: Math.max(1, Date.now() - moduleQuiz.startedAt),
      });
      moduleQuiz.result = res;
      moduleQuiz.index = 0;
      toast('已提交模块通关测验');
      await refreshData();
      render();
    } catch (err) {
      toast(err.message);
    } finally {
      busy = false;
    }
  }

  // -- 视图 3：复习与薄弱点 ----------------------------------------------

  function reviewRowsHtml(items) {
    if (!items.length) return '<p class="tp-empty">没有符合条件的小节。</p>';
    return items.map(card => {
      const vs = visualState(card);
      const tags = (card.keywords || []).slice(0, 4).map(kw => esc(kw.term)).join(' / ');
      const extras = [];
      if (String(card.note || '').trim()) extras.push('有笔记');
      if (card.starred) extras.push('已收藏');
      if (num(card.wrongCount) > 0) extras.push('错 ' + num(card.wrongCount) + ' 次');
      else if (card.isWeak) extras.push('待巩固');
      return `<div class="tp-row">
        <div class="tp-row-main">
          <span class="tp-code">${esc(card.code)}</span>
          <button type="button" class="tp-row-title-btn" data-tp-open="${esc(card.id)}"><b>${esc(card.title)}</b></button>
          <span class="tp-badge ${vs}">${visualStateText(vs)}</span>
        </div>
        <div class="tp-row-sub">${esc(card.moduleShort || card.moduleName || '')}${tags ? ' · ' + tags : ''}${extras.length ? ' · ' + extras.join(' · ') : ''}</div>
        <div class="tp-row-actions">
          <button type="button" class="tp-mini" data-tp-open="${esc(card.id)}">查看导学</button>
          <button type="button" class="tp-mini" data-tp-quiz="${esc(card.id)}">直接自测</button>
          <button type="button" class="tp-mini" data-tp-master="${card.mastered ? '0' : '1'}" data-tp-card="${esc(card.id)}">${card.mastered ? '取消标熟' : '标熟'}</button>
          ${(card.reviews || card.mastered) ? `<button type="button" class="tp-mini danger" data-tp-reset="${esc(card.id)}">重置进度</button>` : ''}
        </div>
      </div>`;
    }).join('');
  }

  function paintReviewList() {
    const list = $('tp-review-list');
    if (list) list.innerHTML = reviewRowsHtml(reviewData?.items || []);
    const count = $('tp-review-count');
    if (count) {
      const activeModule = (stateData?.modules || []).find(m => m.id === prefs().moduleFilter);
      const scope = activeModule ? activeModule.name : '全部模块';
      count.textContent = `${scope} · 共 ${num(reviewData?.total ?? (reviewData?.items || []).length)} 节`;
    }
  }

  function renderReview() {
    const panel = $('tp-panel-review');
    if (!panel || !stateData) return;
    if (!analyticsData) {
      panel.innerHTML = '<article class="tp-card"><p class="tp-empty">正在整理复习数据…</p></article>';
      return;
    }
    const data = analyticsData;
    const buckets = Array.isArray(data.stabilityBuckets)
      ? data.stabilityBuckets.map(value => num(value))
      : [0, 0, 0, 0];
    const labels = Array.isArray(data.stabilityLabels) && data.stabilityLabels.length === 4
      ? data.stabilityLabels
      : ['不足 1 天', '1 至不足 3 天', '3 至不足 7 天', '7 天及以上'];
    const bucketTotal = buckets.reduce((sum, value) => sum + value, 0);
    const forecast = Array.isArray(data.forecast7d) ? data.forecast7d : [];
    const maxForecast = Math.max(1, ...forecast.map(item => num(item.count)));
    const heat = Array.isArray(data.heatmap) ? data.heatmap : [];
    const maxHeat = heat.reduce((max, item) => Math.max(max, num(item.count)), 0);
    const heatLevel = count => {
      if (!count) return 0;
      if (maxHeat <= 4) return Math.min(4, count);
      const ratio = count / maxHeat;
      return ratio <= 0.25 ? 1 : ratio <= 0.5 ? 2 : ratio <= 0.75 ? 3 : 4;
    };
    const weak = Array.isArray(data.weakCards) ? data.weakCards : [];
    const activeModule = (stateData.modules || []).find(m => m.id === prefs().moduleFilter);
    const scope = activeModule ? activeModule.name : '全部模块';
    const todayDue = forecast.length ? num(forecast[0].count) : 0;

    const distHtml = `
      <div class="tp-dist-bar" role="img" aria-label="记忆稳定性分布">
        ${buckets.some(value => value > 0)
          ? buckets.map((count, index) => count > 0
            ? `<i class="tp-dist-seg s${index}" style="flex:${count}" title="${esc(labels[index])}：${count} 节"></i>`
            : '').join('')
          : '<i class="tp-dist-seg empty" style="flex:1"></i>'}
      </div>
      <div class="tp-dist-legend">
        ${labels.map((label, index) => `<div><i class="tp-dist-dot s${index}"></i><span>${esc(label)}</span><b>${buckets[index] || 0}</b></div>`).join('')}
      </div>`;

    const forecastHtml = forecast.length ? forecast.map(item => {
      const count = num(item.count);
      const height = count ? Math.max(6, Math.round((count / maxForecast) * 100)) : 0;
      return `<div class="tp-forecast-col" title="${esc(item.date || item.day || '')} 待复习 ${count} 节">
        <span class="tp-forecast-count">${count}</span>
        <div class="tp-forecast-track"><i style="height:${height}%"></i></div>
        <span class="tp-forecast-label">${esc(item.label || item.date || item.day || '')}</span>
      </div>`;
    }).join('') : '<p class="tp-empty">未来 7 天没有待复习安排。</p>';

    const heatHtml = heat.length ? heat.map(day => {
      const count = num(day.count);
      const correct = num(day.correct);
      return `<i class="tp-heat-cell is-l${heatLevel(count)}" title="${esc(day.date || day.day || '')}：学习 ${count} 次${count ? '，答对 ' + correct + ' 次' : ''}"></i>`;
    }).join('') : '<p class="tp-empty">最近还没有学习记录。</p>';

    const weakHtml = weak.length ? weak.map(card => `
      <div class="tp-weak-item">
        <div class="tp-weak-head">
          <span class="tp-code">${esc(card.code)}</span>
          <button type="button" class="tp-row-title-btn" data-tp-open="${esc(card.id)}">${esc(card.title)}</button>
          <span class="tp-badge weak">薄弱</span>
        </div>
        <div class="tp-row-sub">${esc(card.moduleName || card.moduleShort || '')} · ${num(card.wrongCount) > 0 ? '错 ' + num(card.wrongCount) + ' 次' : '待巩固'} · 遗忘 ${num(card.lapses)} 次${String(card.note || '').trim() ? ' · 有笔记' : ''}</div>
        <div class="tp-row-actions">
          <button type="button" class="tp-mini" data-tp-quiz="${esc(card.id)}">立即重测</button>
          <button type="button" class="tp-mini" data-tp-open="${esc(card.id)}">查看导学</button>
          <button type="button" class="tp-mini danger" data-tp-reset="${esc(card.id)}">重置进度</button>
        </div>
      </div>`).join('') : '<p class="tp-empty">还没有薄弱小节，继续保持。</p>';

    const items = reviewData?.items || [];
    panel.innerHTML = `
      <div class="tp-grid">
        <article class="tp-card tp-review-main">
          <div class="tp-section-head">
            <h2>薄弱概念清单</h2>
            <button type="button" class="tp-btn primary" data-tp-weakdrill="1" ${weak.length ? '' : 'disabled'}>薄弱点专练（${weak.length} 节）</button>
          </div>
          <p class="tp-note">通过薄弱点专练会连续重测下面这些小节，按自己真实回忆评分即可。</p>
          <div class="tp-weak-list">${weakHtml}</div>
        </article>
        <article class="tp-card tp-review-side">
          <h2>复习概览</h2>
          <div class="tp-kpis">
            <div class="tp-kpi"><span>累计作答</span><b>${num(data.totalAttempts)}</b></div>
            <div class="tp-kpi"><span>正确率</span><b>${fmtAccuracy(data.accuracy)}%</b></div>
            <div class="tp-kpi"><span>薄弱小节</span><b>${weak.length}</b></div>
            <div class="tp-kpi"><span>今天待复习</span><b>${todayDue}</b></div>
          </div>
          <h3 class="tp-chart-title">记忆稳定性分布</h3>
          ${distHtml}
          <p class="tp-note">${bucketTotal ? '共 ' + bucketTotal + ' 节已进入记忆调度。' : '学完并复习几节后，这里会显示记忆稳定性分布。'}</p>
          <h3 class="tp-chart-title">未来 7 天待复习</h3>
          <div class="tp-forecast">${forecastHtml}</div>
          <h3 class="tp-chart-title">近 12 周学习热力</h3>
          <div class="tp-heatmap">${heatHtml}</div>
          <div class="tp-heat-legend"><span>少</span><i class="tp-heat-cell is-l0"></i><i class="tp-heat-cell is-l1"></i><i class="tp-heat-cell is-l2"></i><i class="tp-heat-cell is-l3"></i><i class="tp-heat-cell is-l4"></i><span>多</span></div>
        </article>
      </div>
      <article class="tp-card">
        <div class="tp-section-head">
          <h2>全部小节</h2>
          <small id="tp-review-count">${esc(scope)} · 共 ${num(reviewData?.total ?? items.length)} 节</small>
        </div>
        <div class="tp-review-bar">
          <select id="tp-review-filter" class="tp-select" aria-label="按状态筛选">
            ${FILTERS.map(([key, label]) => `<option value="${key}" ${reviewFilter === key ? 'selected' : ''}>${label}</option>`).join('')}
          </select>
          <input id="tp-review-search" class="tp-search" type="search" maxlength="40" placeholder="搜索标题、关键词或正文" aria-label="搜索小节" value="${esc(reviewSearch)}">
        </div>
        <div id="tp-review-list">${reviewRowsHtml(items)}</div>
      </article>`;
  }

  async function startWeakDrill() {
    if (!analyticsData || busy) return;
    const weak = Array.isArray(analyticsData.weakCards) ? analyticsData.weakCards : [];
    const ids = weak.map(card => card.id).filter(Boolean);
    if (!ids.length) {
      toast('当前没有薄弱小节');
      return;
    }
    busy = true;
    try {
      drillQueue = ids;
      drillIndex = 0;
      moduleQuiz = null;
      const res = await fetchNext({ cardId: ids[0], autoOnly: false });
      if (!res.card) {
        drillQueue = [];
        drillIndex = 0;
        toast('未找到薄弱小节');
        return;
      }
      setCard(res.card, 'quiz');
      tab = 'guide';
      syncHash('guide');
      render();
      scrollTopicsTop();
    } catch (err) {
      drillQueue = [];
      drillIndex = 0;
      toast(err.message);
    } finally {
      busy = false;
    }
  }

  // -- 视图 4：术语词典 --------------------------------------------------

  function glossaryListHtml() {
    if (!glossaryItems.length) {
      return '<p class="tp-empty">没有找到匹配的术语。换个关键词，或切到「全部方向」试试。</p>';
    }
    return glossaryItems.map(item => `<div class="tp-glossary-item">
      <div class="tp-glossary-main">
        <button type="button" class="tp-row-title-btn tp-glossary-term" data-tp-jump="${esc(item.cardId || '')}" data-tp-domain="${esc(item.domainId || '')}" title="跳转到对应微课">${esc(item.term)}</button>
        <p class="tp-glossary-def">${esc(item.def)}</p>
      </div>
      <div class="tp-glossary-meta">
        <span>${esc(item.domainName || '')} · ${esc(item.moduleName || '')} · ${esc(item.cardCode || '')} ${esc(item.cardTitle || '')}</span>
        <button type="button" class="tp-mini" data-tp-jump="${esc(item.cardId || '')}" data-tp-domain="${esc(item.domainId || '')}">查看本节</button>
      </div>
    </div>`).join('');
  }

  function paintGlossaryList() {
    const list = $('tp-glossary-list');
    if (list) list.innerHTML = glossaryListHtml();
    const count = $('tp-glossary-count');
    if (count) count.textContent = '共 ' + glossaryItems.length + ' 条术语';
  }

  function renderGlossary() {
    const panel = $('tp-panel-glossary');
    if (!panel || !stateData) return;
    const active = stateData.activeDomain || {};
    const scopeLabel = glossaryScope === 'all' ? '全部方向' : (active.name || '当前方向');
    panel.innerHTML = `<article class="tp-card">
      <div class="tp-section-head">
        <h2>术语词典</h2>
        <small id="tp-glossary-count">共 ${glossaryItems.length} 条术语</small>
      </div>
      <p class="tp-note">当前范围：${esc(scopeLabel)}。点任意术语的「查看本节」可直接跳到对应微课。</p>
      <div class="tp-glossary-bar">
        <select id="tp-glossary-scope" class="tp-select" aria-label="术语范围">
          <option value="current" ${glossaryScope === 'current' ? 'selected' : ''}>当前方向</option>
          <option value="all" ${glossaryScope === 'all' ? 'selected' : ''}>全部方向</option>
        </select>
        <input id="tp-glossary-search" class="tp-search" type="search" maxlength="40" placeholder="搜索术语或释义" aria-label="搜索术语" value="${esc(glossarySearch)}">
      </div>
      <div id="tp-glossary-list">${glossaryListHtml()}</div>
    </article>`;
  }

  // -- 视图 5：导学包工坊 ------------------------------------------------

  function parseModulesText(text) {
    const lines = String(text || '').split(/\r?\n/).map(line => line.trim()).filter(Boolean);
    return lines.map((line, index) => {
      const parts = line.split(/[|｜]/).map(part => part.trim());
      let id = '';
      let name = '';
      let summary = '';
      if (parts.length >= 3) {
        id = parts[0];
        name = parts[1];
        summary = parts.slice(2).join(' | ');
      } else if (parts.length === 2) {
        name = parts[0];
        summary = parts[1];
      } else {
        name = parts[0];
      }
      const item = { name: name || '模块 ' + (index + 1), summary, order: index + 1 };
      if (id) item.id = id;
      return item;
    });
  }

  function defaultQuizForm(quiz) {
    const source = quiz || {};
    const map = {};
    for (const opt of source.options || []) {
      const key = String(opt.key || '').trim().toUpperCase();
      if (key) map[key] = String(opt.text || '');
    }
    return {
      stem: String(source.stem || ''),
      options: { A: map.A || '', B: map.B || '', C: map.C || '', D: map.D || '' },
      answer: String(source.answer || '').trim().toUpperCase() || 'A',
      explain: String(source.explain || ''),
    };
  }

  function blankQuizForm() {
    return { stem: '', options: { A: '', B: '', C: '', D: '' }, answer: 'A', explain: '' };
  }

  function quizEditorHtml(prefix, label, quiz) {
    const options = quiz.options || {};
    return `<div class="tp-quiz-editor">
      <h4>${label}</h4>
      <div class="tp-field">
        <label for="tp-ws-${prefix}-stem">题干</label>
        <input id="tp-ws-${prefix}-stem" class="tp-input" maxlength="200" value="${esc(quiz.stem || '')}" placeholder="给出一个具体场景或问题">
      </div>
      <div class="tp-option-grid">
        ${['A', 'B', 'C', 'D'].map(key => `<div class="tp-field">
          <label for="tp-ws-${prefix}-opt-${key}">选项 ${key}${key === 'C' || key === 'D' ? '（可留空）' : ''}</label>
          <input id="tp-ws-${prefix}-opt-${key}" class="tp-input" maxlength="160" value="${esc(options[key] || '')}" placeholder="选项内容">
        </div>`).join('')}
      </div>
      <div class="tp-form-grid">
        <div class="tp-field">
          <label for="tp-ws-${prefix}-answer">正确答案</label>
          <select id="tp-ws-${prefix}-answer" class="tp-select">
            ${['A', 'B', 'C', 'D'].map(key => `<option value="${key}" ${String(quiz.answer || 'A').toUpperCase() === key ? 'selected' : ''}>${key}</option>`).join('')}
          </select>
        </div>
        <div class="tp-field">
          <label for="tp-ws-${prefix}-explain">解析</label>
          <textarea id="tp-ws-${prefix}-explain" class="tp-textarea" rows="2" maxlength="400" placeholder="为什么这个答案对，其他选项错在哪">${esc(quiz.explain || '')}</textarea>
        </div>
      </div>
    </div>`;
  }

  function domainFormHtml() {
    const form = wsDomainForm;
    return `<div class="tp-form tp-card-form">
      <div class="tp-section-head">
        <h3>${form.id ? '编辑自定义方向' : '新建自定义方向'}</h3>
        <button type="button" class="tp-mini" data-tp-ws-domain-cancel="1">收起</button>
      </div>
      <div class="tp-form-grid">
        <div class="tp-field">
          <label for="tp-ws-domain-name">方向名称</label>
          <input id="tp-ws-domain-name" class="tp-input" maxlength="40" value="${esc(form.name || '')}" placeholder="例如：Rust 入门">
        </div>
        <div class="tp-field">
          <label for="tp-ws-domain-tagline">一句话简介</label>
          <input id="tp-ws-domain-tagline" class="tp-input" maxlength="120" value="${esc(form.tagline || '')}" placeholder="这个方向学什么、适合谁">
        </div>
      </div>
      <div class="tp-field">
        <label for="tp-ws-domain-modules">模块列表</label>
        <textarea id="tp-ws-domain-modules" class="tp-textarea" rows="4" placeholder="每行一个模块，格式：编号 | 名称 | 简介&#10;例如：m1 | 基础语法 | 变量、类型与函数">${esc(form.modules || '')}</textarea>
        <small>每行一个模块；新方向可省略编号（会自动分配），编辑已有方向时请保留编号。</small>
      </div>
      <div class="tp-form-actions">
        <button type="button" class="tp-mini" data-tp-ws-domain-cancel="1">取消</button>
        <button type="button" class="tp-btn primary" data-tp-ws-domain-save="1">${form.id ? '保存修改' : '创建方向'}</button>
      </div>
    </div>`;
  }

  function cardFormHtml() {
    const form = wsCardForm;
    const modules = stateData.modules || [];
    return `<div class="tp-form tp-card-form">
      <div class="tp-section-head">
        <h3>${form.id ? '编辑微课' : '新建微课'}</h3>
        <span class="tp-meta">${esc(stateData.activeDomain?.name || '')}</span>
      </div>
      <div class="tp-form-grid">
        <div class="tp-field">
          <label for="tp-ws-card-module">所属模块</label>
          <select id="tp-ws-card-module" class="tp-select">
            ${modules.map(m => `<option value="${esc(m.id)}" ${form.moduleId === m.id ? 'selected' : ''}>${esc(m.name)}</option>`).join('')}
          </select>
        </div>
        <div class="tp-field">
          <label for="tp-ws-card-code">小节编号（可留空）</label>
          <input id="tp-ws-card-code" class="tp-input" maxlength="12" value="${esc(form.code || '')}" placeholder="例如 01">
        </div>
      </div>
      <div class="tp-field">
        <label for="tp-ws-card-title">标题</label>
        <input id="tp-ws-card-title" class="tp-input" maxlength="60" value="${esc(form.title || '')}" placeholder="这一节讲什么">
      </div>
      <div class="tp-field">
        <label for="tp-ws-card-summary">核心原理</label>
        <textarea id="tp-ws-card-summary" class="tp-textarea" rows="2" maxlength="500" placeholder="用两三句话说清核心原理">${esc(form.summary || '')}</textarea>
      </div>
      <div class="tp-field">
        <label for="tp-ws-card-gotcha">避坑要点</label>
        <textarea id="tp-ws-card-gotcha" class="tp-textarea" rows="2" maxlength="400" placeholder="最容易踩的坑是什么">${esc(form.gotcha || '')}</textarea>
      </div>
      <div class="tp-form-grid">
        <div class="tp-field">
          <label for="tp-ws-card-bad">反例</label>
          <textarea id="tp-ws-card-bad" class="tp-textarea" rows="2" maxlength="400" placeholder="常见错误写法或做法">${esc(form.bad || '')}</textarea>
        </div>
        <div class="tp-field">
          <label for="tp-ws-card-good">正解</label>
          <textarea id="tp-ws-card-good" class="tp-textarea" rows="2" maxlength="400" placeholder="正确写法或做法">${esc(form.good || '')}</textarea>
        </div>
      </div>
      <div class="tp-field">
        <label for="tp-ws-card-keywords">关键词</label>
        <textarea id="tp-ws-card-keywords" class="tp-textarea" rows="3" maxlength="600" placeholder="每行一条，格式：术语 | 释义">${esc(form.keywords || '')}</textarea>
        <small>关键词会以胶囊形式出现在导学页，点击可展开释义。</small>
      </div>
      ${quizEditorHtml('qa', '自测题 A', form.quizA || blankQuizForm())}
      ${quizEditorHtml('qb', '自测题 B', form.quizB || blankQuizForm())}
      <small class="tp-form-hint">自测题 B 全部留空时，会自动复用自测题 A。</small>
      <div class="tp-form-actions">
        <button type="button" class="tp-mini" data-tp-ws-card-cancel="1">取消</button>
        <button type="button" class="tp-btn primary" data-tp-ws-card-save="1">${form.id ? '保存微课' : '创建微课'}</button>
      </div>
    </div>`;
  }

  function syncQuizField(quiz, id, value, prefix) {
    if (!quiz) return;
    const base = 'tp-ws-' + prefix + '-';
    if (!id.startsWith(base)) return;
    const rest = id.slice(base.length);
    if (rest === 'stem') {
      quiz.stem = value;
    } else if (rest === 'explain') {
      quiz.explain = value;
    } else if (rest === 'answer') {
      quiz.answer = String(value || 'A').toUpperCase();
    } else if (rest.startsWith('opt-')) {
      const key = rest.slice(4).toUpperCase();
      if (!quiz.options) quiz.options = { A: '', B: '', C: '', D: '' };
      quiz.options[key] = value;
    }
  }

  function syncWorkshopInput(target) {
    const id = target?.id || '';
    if (!id) return;
    if (wsDomainForm) {
      if (id === 'tp-ws-domain-name') { wsDomainForm.name = target.value; return; }
      if (id === 'tp-ws-domain-tagline') { wsDomainForm.tagline = target.value; return; }
      if (id === 'tp-ws-domain-modules') { wsDomainForm.modules = target.value; return; }
    }
    if (!wsCardForm) return;
    if (id === 'tp-ws-card-code') wsCardForm.code = target.value;
    else if (id === 'tp-ws-card-title') wsCardForm.title = target.value;
    else if (id === 'tp-ws-card-summary') wsCardForm.summary = target.value;
    else if (id === 'tp-ws-card-gotcha') wsCardForm.gotcha = target.value;
    else if (id === 'tp-ws-card-bad') wsCardForm.bad = target.value;
    else if (id === 'tp-ws-card-good') wsCardForm.good = target.value;
    else if (id === 'tp-ws-card-keywords') wsCardForm.keywords = target.value;
    else if (id === 'tp-ws-card-module') wsCardForm.moduleId = target.value;
    else if (id.startsWith('tp-ws-qa-')) syncQuizField(wsCardForm.quizA, id, target.value, 'qa');
    else if (id.startsWith('tp-ws-qb-')) syncQuizField(wsCardForm.quizB, id, target.value, 'qb');
  }

  function exportHref(format) {
    return '/topic-export?domain=' + encodeURIComponent(prefs().domain)
      + '&scope=' + encodeURIComponent(wsExportScope)
      + '&format=' + encodeURIComponent(format);
  }

  async function postTopicWithReport(action, data) {
    let response;
    if (typeof send === 'function') {
      response = await send(action, data);
    } else {
      response = await fetch('/' + action, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Word-Pause': '1' },
        body: JSON.stringify(data),
      });
    }
    let result = {};
    try {
      result = await response.json();
    } catch (err) {
      result = {};
    }
    if (!response.ok) {
      const error = new Error(result.error || '操作失败');
      error.report = result.report || null;
      error.status = response.status;
      throw error;
    }
    return result;
  }

  function wsOrigin() {
    return window.location.origin || '';
  }

  function wsTopicValue() {
    return String(wsAgentTopic || '').trim();
  }

  function wsTopicsDir() {
    return (wsSpecData && wsSpecData.topicsDir) || stateData?.topicsDir || '';
  }

  function localAgentBrief(topic) {
    const origin = wsOrigin();
    const dir = wsTopicsDir() || 'topics';
    const topicText = topic || '（请以用户指定主题为准，并自行给出小写 kebab-case 的 domain.id）';
    return [
      '你是本地 Coding Agent（Antigravity / Claude Code / Codex / ZCode 等），请为「幕间」领域导学生成并入库一个 V2 JSON 知识包。',
      '',
      '目标主题：' + topicText,
      '',
      '步骤 1：读取权威规范',
      '- 先请求 GET ' + origin + '/topic-spec?format=md 并完整阅读字数预算与字段契约。',
      '- 如需机器可读结构：GET ' + origin + '/topic-spec?format=json 或 ?format=schema。',
      '',
      '步骤 2：按 V2 规范编写知识包',
      '- 顶层为 {"version": 2, "domains": [...]}；domain.id 使用小写 kebab-case，不得占用内置只读方向。',
      '- 每个方向 2–10 个模块，每个模块 2–10 张卡片；card.id 以 {domain.id}: 开头。',
      '- 桌面 434px 浮窗纯文本（禁止 Markdown 标记与 URL）；首学题 quiz_a 与变式复习题 quiz_b 认知定位不同、题干相似度低于 0.72；每题固定 A/B/C 三选项，选项长度与答案分布均衡。',
      '- 严格遵守规范中的全部字数预算（方向简介、模块名称/简称/导语、卡片标题/原理/避坑、正反例、关键词、题目题干/选项/解析）。',
      '',
      '步骤 3：调用校验接口自检（必须 errors=0 且 warnings=0）',
      '- POST ' + origin + '/topic-validate',
      '- 请求头：X-Word-Pause: 1；Content-Type: application/json',
      '- 请求体：{"pack": <你的 V2 JSON 对象>, "strict": true}',
      '- 根据返回的 errors / warnings（含 domainId、cardId、field、code、message）逐条修改并重试，直到 ok=true。',
      '',
      '步骤 4：幂等导入',
      '- POST ' + origin + '/topic-import',
      '- 请求头：X-Word-Pause: 1；Content-Type: application/json',
      '- 请求体：{"pack": <你的 V2 JSON 对象>, "strict": true, "mode": "replace"}',
      '- 成功即完成更新；再次导入同一 domain.id 会保留用户已有的复习进度与个人笔记。',
      '',
      '若本地服务尚未启动：',
      '- 将已通过 strict 校验的 V2 JSON 写入 ' + dir + '/<domain-id>.json（确保目录存在），',
      '- 启动「幕间」后调用 POST ' + origin + '/topic-reload（请求头 X-Word-Pause: 1，请求体 {}）免重启加载。',
      '',
      '本地接口速查：',
      '- GET  ' + origin + '/topic-spec（?format=md / json / schema）',
      '- POST ' + origin + '/topic-validate（{content|pack, format, strict}）',
      '- POST ' + origin + '/topic-import（{content|pack, format, strict, mode}）',
      '- POST ' + origin + '/topic-reload（扫描 topics/*.json 免重启加载）',
    ].join('\n');
  }

  function normalizeAgentBrief(text, endpoint) {
    const origin = wsOrigin();
    return endpoint && origin
      ? String(text).split(endpoint).join(origin)
      : String(text);
  }

  function wsAgentBriefText(topic) {
    if (wsSpecData && wsSpecData.agentBrief && wsSpecTopic === topic) {
      return normalizeAgentBrief(wsSpecData.agentBrief, wsSpecData.endpointUrl || '');
    }
    return localAgentBrief(topic);
  }

  function wsPromptText(topic) {
    if (wsSpecData && wsSpecData.llmPrompt && wsSpecTopic === topic) {
      return String(wsSpecData.llmPrompt);
    }
    return '';
  }

  async function fetchWsSpec(topic) {
    const ticket = ++wsSpecSeq;
    let url = '/topic-spec?format=json';
    if (topic) url += '&topic=' + encodeURIComponent(topic);
    const res = await fetch(url, { headers: { 'Accept': 'application/json' } });
    if (!res.ok) throw new Error('读取外部 Agent 规范失败');
    const data = await res.json();
    if (ticket === wsSpecSeq) {
      wsSpecData = data;
      wsSpecTopic = topic;
    }
    return data;
  }

  async function ensureWsSpec(useTopic) {
    const topic = useTopic ? wsTopicValue() : '';
    if (!useTopic && wsSpecData) return wsSpecData;
    if (useTopic && wsSpecData && wsSpecTopic === topic) return wsSpecData;
    if (wsSpecFetching && wsSpecFetching.topic === topic) return wsSpecFetching.promise;
    const promise = fetchWsSpec(topic).finally(() => {
      if (wsSpecFetching && wsSpecFetching.promise === promise) wsSpecFetching = null;
      paintWsAgentPreview();
    });
    wsSpecFetching = { topic, promise };
    return promise;
  }

  function paintWsAgentPreview() {
    const preview = $('tp-ws-agent-preview');
    if (preview) preview.textContent = wsAgentBriefText(wsTopicValue());
  }

  async function copyAgentBrief() {
    const topic = wsTopicValue();
    let text = '';
    try {
      const data = await ensureWsSpec(true);
      const brief = data?.agentBrief || '';
      text = brief ? normalizeAgentBrief(brief, data?.endpointUrl || '') : localAgentBrief(topic);
    } catch (err) {
      text = localAgentBrief(topic);
    }
    const ok = await copyText(text);
    toast(ok ? '已复制本地 Agent 填充指令' : '复制失败，请展开下方预览手动复制');
  }

  async function copyPromptTemplate() {
    const topic = wsTopicValue();
    try {
      const data = await ensureWsSpec(true);
      const text = data?.llmPrompt || wsPromptText(topic) || '';
      if (!text) throw new Error('暂时无法读取提示词模板');
      const ok = await copyText(text);
      toast(ok ? '已复制 AI 制卡提示词模板，去粘贴给大模型吧' : '复制失败，请展开提示词手动复制');
    } catch (err) {
      toast(err.message);
    }
  }

  async function reloadWorkshopPacks() {
    if (busy) return;
    busy = true;
    const btn = root.querySelector('[data-tp-ws-reload]');
    if (btn) {
      btn.disabled = true;
      btn.textContent = '正在刷新…';
    }
    try {
      const res = await post('topic-reload', {});
      const total = num(res?.totalDomains ?? (res?.fileDomains || []).length, 0);
      wsReloadSkipped = Array.isArray(res?.skippedFiles) ? res.skippedFiles : [];
      toast('已刷新本地目录，加载 ' + total + ' 个方向');
      await loadState();
      await loadAllCards();
      glossaryLoaded = false;
      if (tab === 'workshop') render();
    } catch (err) {
      toast(err.message);
    } finally {
      busy = false;
      const liveBtn = root.querySelector('[data-tp-ws-reload]');
      if (liveBtn) {
        liveBtn.disabled = false;
        liveBtn.textContent = '刷新本地目录';
      }
    }
  }

  function currentWorkshopRaw() {
    const area = $('tp-ws-import-text');
    return String(area ? area.value : wsImportText).trim();
  }

  function wsFormatLabel(format) {
    const f = String(format || '').toLowerCase();
    if (f === 'json') return 'JSON';
    if (f === 'md' || f === 'markdown') return 'Markdown';
    return f ? f.toUpperCase() : '未知格式';
  }

  function wsAnswerDistribution(dist) {
    const data = dist || {};
    const keys = ['A', 'B', 'C'];
    if (num(data.D) > 0) keys.push('D');
    return keys.map(key => key + ' ' + num(data[key])).join(' / ');
  }

  function wsIssueItemHtml(item, kind) {
    const head = item?.cardId || item?.domainId || '整包';
    const field = item?.field || '—';
    return `<li class="tp-ws-issue ${kind}"><code>[${esc(head)} · ${esc(field)}]</code><span>${esc(item?.message || item?.code || '')}</span></li>`;
  }

  function wsIssueGroupHtml(items, kind, title) {
    if (!items.length) return '';
    const limit = 12;
    const first = items.slice(0, limit).map(item => wsIssueItemHtml(item, kind)).join('');
    const rest = items.slice(limit).map(item => wsIssueItemHtml(item, kind)).join('');
    return `<div class="tp-ws-issues ${kind}">
      <div class="tp-ws-issues-head"><b>${esc(title)}</b><span>共 ${items.length} 条</span></div>
      <ul class="tp-ws-issue-list">${first}</ul>
      ${rest ? `<details class="tp-ws-more"><summary>展开其余 ${items.length - limit} 条</summary><ul class="tp-ws-issue-list">${rest}</ul></details>` : ''}
    </div>`;
  }

  function wsReportHtml() {
    const report = wsReport;
    if (!report) return '';
    const errors = Array.isArray(report.errors) ? report.errors : [];
    const warnings = Array.isArray(report.warnings) ? report.warnings : [];
    const ok = Boolean(report.ok);
    let stateClass = 'ok';
    let stateText = '通过';
    if (!ok) {
      stateClass = 'bad';
      stateText = '存在需修复项';
    } else if (warnings.length && wsReportKind === 'import') {
      stateClass = 'warn';
      stateText = '已导入但含排版建议';
    }
    const stats = Array.isArray(report.stats?.domains)
      ? report.stats.domains
      : (Array.isArray(report.domains) ? report.domains : []);
    const domainsHtml = stats.length ? `<div class="tp-ws-report-domains">
      ${stats.map(item => `<span class="tp-ws-report-domain">
        <b>${esc(item.name || item.id || '')}</b>
        <em>${num(item.cardCount)} 节</em>
        ${item.answerDistribution ? `<em>${esc(wsAnswerDistribution(item.answerDistribution))}</em>` : ''}
      </span>`).join('')}
    </div>` : '';
    const metaBits = [
      '识别为 ' + wsFormatLabel(report.format),
      '方向 ' + num(report.domainCount ?? stats.length) + ' 个',
      '微课 ' + num(report.cardCount) + ' 节',
    ];
    if (report.strict) metaBits.push('严格标准');
    return `<section class="tp-ws-report">
      <div class="tp-ws-report-head">
        <b>${wsReportKind === 'import' ? '导入体检结果' : '一致性体检结果'}</b>
        <span class="tp-ws-report-badge ${stateClass}">${esc(stateText)}</span>
        <span class="tp-ws-report-meta">${esc(metaBits.join(' · '))}</span>
      </div>
      ${domainsHtml}
      ${wsIssueGroupHtml(errors, 'bad', '错误（需修复后才能导入）')}
      ${wsIssueGroupHtml(warnings, 'warn', '排版与一致性建议')}
    </section>`;
  }

  async function validateWorkshopPack() {
    if (wsValidateBusy) return;
    const raw = currentWorkshopRaw();
    if (!raw) {
      toast('请先粘贴或上传知识包内容');
      return;
    }
    wsImportText = raw;
    wsValidateBusy = true;
    const btn = root.querySelector('[data-tp-ws-validate]');
    if (btn) {
      btn.disabled = true;
      btn.textContent = '正在体检…';
    }
    try {
      const report = await postTopicWithReport('topic-validate', {
        content: raw,
        format: 'auto',
        strict: wsStrictImport,
      });
      wsReport = report;
      wsReportKind = 'validate';
      wsImportResult = null;
      toast(report.ok ? '一致性体检通过' : '体检发现需要修复的项目');
      if (tab === 'workshop') render();
    } catch (err) {
      if (err.report) {
        wsReport = err.report;
        wsReportKind = 'validate';
        wsImportResult = null;
        if (tab === 'workshop') render();
      }
      toast(err.message);
    } finally {
      wsValidateBusy = false;
      const liveBtn = root.querySelector('[data-tp-ws-validate]');
      if (liveBtn) {
        liveBtn.disabled = false;
        liveBtn.textContent = '一致性体检';
      }
    }
  }

  function renderWorkshop() {
    const panel = $('tp-panel-workshop');
    if (!panel || !stateData) return;
    const active = stateData.activeDomain || {};
    const domains = stateData.domains || [];
    const customDomains = domains.filter(item => item.isCustom);
    const fileDomains = domains.filter(item => item.source === 'file' && !item.isCustom);
    const cards = allCards || [];
    const topicsDir = stateData.topicsDir || (wsSpecData && wsSpecData.topicsDir) || '';
    const importResultHtml = wsImportResult ? `<div class="tp-ws-result">
      <div class="tp-ws-result-main">
        <b>导入完成</b>
        <span>识别为${wsImportResult.format === 'json' ? ' JSON' : ' Markdown'} · 共 ${wsImportResult.count} 节微课</span>
      </div>
      <div class="tp-row-actions">
        ${wsImportResult.domains.map(item => `<button type="button" class="tp-mini" data-tp-ws-goto-domain="${esc(item.id)}">去学「${esc(item.name)}」（${num(item.cardCount)} 节）</button>`).join('')}
      </div>
    </div>` : '';
    const reloadErrorsHtml = wsReloadSkipped.length ? `<div class="tp-ws-reload-errors">
      <b>有 ${wsReloadSkipped.length} 个本地文件未加载</b>
      <ul>${wsReloadSkipped.map(item => `<li><code>${esc(item.file || item.name || '')}</code>：${esc(item.error || '')}</li>`).join('')}</ul>
    </div>` : '';
    const domainRows = [
      ...customDomains.map(item => `<div class="tp-ws-item">
        <div class="tp-ws-item-main">
          <b>${esc(item.name)}</b>
          <small>${esc(item.tagline || '暂无简介')} · ${num(item.moduleCount)} 个模块 · ${num(item.cardCount)} 节微课</small>
        </div>
        <div class="tp-row-actions">
          <button type="button" class="tp-mini" data-tp-ws-goto-domain="${esc(item.id)}">去学习</button>
          <button type="button" class="tp-mini" data-tp-ws-domain-edit="${esc(item.id)}">编辑</button>
          <button type="button" class="tp-mini danger" data-tp-ws-domain-del="${esc(item.id)}">删除</button>
        </div>
      </div>`),
      ...fileDomains.map(item => `<div class="tp-ws-item">
        <div class="tp-ws-item-main">
          <b>${esc(item.name)}</b>
          <span class="tp-tag">本地文件</span>
          <small>${esc(item.tagline || '暂无简介')} · ${num(item.moduleCount)} 个模块 · ${num(item.cardCount)} 节微课</small>
        </div>
        <div class="tp-row-actions">
          <button type="button" class="tp-mini" data-tp-ws-goto-domain="${esc(item.id)}">去学习</button>
        </div>
      </div>`),
    ].join('');
    const topicValue = wsTopicValue();
    const previewText = wsAgentBriefText(topicValue);
    panel.innerHTML = `
      <article class="tp-card">
        <div class="tp-section-head">
          <h2>自定义学习方向</h2>
          <div class="tp-ws-head-actions">
            <button type="button" class="tp-mini" data-tp-ws-reload="1">刷新本地目录</button>
            <button type="button" class="tp-mini" data-tp-ws-domain-new="1">+ 新建方向</button>
          </div>
        </div>
        <p class="tp-note">当前工作方向：<b>${esc(active.name || prefs().domain)}</b>${active.isCustom ? '（自建）' : active.source === 'file' ? '（本地文件）' : '（内置）'}。内置方向不可改名或删除，可以在下方向其中新增微课。</p>
        ${topicsDir ? `<p class="tp-ws-dir">本地文件目录：<code>${esc(topicsDir)}</code></p>` : ''}
        ${reloadErrorsHtml}
        ${wsDomainForm ? domainFormHtml() : ''}
        <div class="tp-ws-list">
          ${domainRows || '<p class="tp-empty">还没有自建方向或本地文件方向，点右上角「+ 新建方向」，或把 JSON 文件放进上方本地文件目录。</p>'}
        </div>
      </article>

      <article class="tp-card">
        <div class="tp-section-head">
          <h2>外部 Agent 填充与知识包导入</h2>
        </div>
        <p class="tp-note">本机 Agent 可以按规范直接生成、体检并写入知识包；网页端大模型可复制离线提示词，生成后再粘贴导入。</p>
        <div class="tp-ws-agent">
          <div class="tp-field">
            <label for="tp-ws-agent-topic">想填充的新领域主题</label>
            <input id="tp-ws-agent-topic" class="tp-input" maxlength="40" value="${esc(wsAgentTopic)}" placeholder="想填充的新领域主题（选填，如 Kubernetes 排障、Rust 异步编程）">
          </div>
          <div class="tp-ws-agent-actions">
            <button type="button" class="tp-btn primary" data-tp-ws-copy-agent="1">复制本地 Agent 填充指令</button>
            <button type="button" class="tp-btn" data-tp-ws-copy-prompt="1">复制 AI 制卡提示词模板</button>
            <a class="tp-mini" href="/topic-spec?format=md&download=1">下载开发规范 (.md)</a>
            <a class="tp-mini" href="/topic-spec?format=schema&download=1">下载 JSON Schema</a>
          </div>
          <details class="tp-prompt-box">
            <summary>查看本地 Agent 接入指令与接口说明</summary>
            <pre id="tp-ws-agent-preview">${esc(previewText)}</pre>
          </details>
        </div>
        <div class="tp-ws-import">
          <div class="tp-ws-import-head">
            <label class="tp-btn tp-file-btn" for="tp-ws-file">选择文件（.md / .json）</label>
            <input id="tp-ws-file" type="file" accept=".md,.markdown,.json,.txt" hidden>
            <span class="tp-meta">也可以直接粘贴结构化 Markdown 或 JSON</span>
          </div>
          <textarea id="tp-ws-import-text" class="tp-textarea" rows="7" placeholder="粘贴结构化 Markdown 或 JSON 知识包…">${esc(wsImportText)}</textarea>
          <div class="tp-ws-import-foot">
            <label class="tp-check"><input id="tp-ws-strict" type="checkbox" ${wsStrictImport ? 'checked' : ''}><span>按 Agent 严格一致性标准拦截</span></label>
            <div class="tp-row-actions">
              <button type="button" class="tp-btn" data-tp-ws-validate="1">一致性体检</button>
              <button type="button" class="tp-btn primary" data-tp-ws-import="1">导入知识包</button>
            </div>
          </div>
        </div>
        ${wsReportHtml()}
        ${importResultHtml}
      </article>

      <article class="tp-card">
        <div class="tp-section-head">
          <h2>微课卡片 · ${esc(active.name || '')}</h2>
          <button type="button" class="tp-btn primary" data-tp-ws-card-new="1">+ 新建微课</button>
        </div>
        ${wsCardForm ? cardFormHtml() : ''}
        <div class="tp-ws-list">
          ${cards.length ? cards.map(card => `<div class="tp-ws-item">
            <div class="tp-ws-item-main">
              <span class="tp-code">${esc(card.code)}</span>
              <b>${esc(card.title)}</b>
              <span class="tp-badge ${visualState(card)}">${visualStateText(visualState(card))}</span>
              ${card.isCustom ? '<span class="tp-tag">自建</span>' : ''}
              <small>${esc(card.moduleName || card.moduleShort || '')}</small>
            </div>
            <div class="tp-row-actions">
              <button type="button" class="tp-mini" data-tp-open="${esc(card.id)}">查看</button>
              ${card.isCustom ? `<button type="button" class="tp-mini" data-tp-ws-card-edit="${esc(card.id)}">编辑</button>
              <button type="button" class="tp-mini danger" data-tp-ws-card-del="${esc(card.id)}">删除</button>` : ''}
            </div>
          </div>`).join('') : '<p class="tp-empty">当前方向还没有微课，点右上角「+ 新建微课」或在上方导入知识包。</p>'}
        </div>
      </article>

      <article class="tp-card">
        <div class="tp-section-head">
          <h2>导出复习资料</h2>
          <small>当前方向：${esc(active.name || '')}</small>
        </div>
        <div class="tp-export-bar">
          <label for="tp-ws-export-scope">导出范围</label>
          <select id="tp-ws-export-scope" class="tp-select" aria-label="导出范围">
            ${EXPORT_SCOPES.map(([key, label]) => `<option value="${key}" ${wsExportScope === key ? 'selected' : ''}>${label}</option>`).join('')}
          </select>
          <span class="tp-export-links">
            <a class="tp-btn" href="${exportHref('md')}">Markdown 复习手册</a>
            <a class="tp-btn" href="${exportHref('anki')}">Anki 制卡 TXT</a>
            <a class="tp-btn" href="${exportHref('json')}">JSON</a>
          </span>
        </div>
      </article>`;
    if (!wsSpecData && !wsSpecFetching) ensureWsSpec(false).catch(() => {});
  }

  function readQuizForm(prefix) {
    const stem = ($('tp-ws-' + prefix + '-stem')?.value || '').trim();
    const options = [];
    for (const key of ['A', 'B', 'C', 'D']) {
      const text = ($('tp-ws-' + prefix + '-opt-' + key)?.value || '').trim();
      if (text) options.push({ key, text });
    }
    const answer = ($('tp-ws-' + prefix + '-answer')?.value || 'A').trim().toUpperCase();
    const explain = ($('tp-ws-' + prefix + '-explain')?.value || '').trim();
    return { stem, options, answer, explain };
  }

  function validateQuizInput(quiz, label) {
    if (!quiz.stem) return label + '的题干不能为空';
    if (quiz.options.length < 2) return label + '至少填写两个选项';
    if (!quiz.options.some(opt => opt.key === quiz.answer)) return label + '的正确答案要选一个已填写的选项';
    if (!quiz.explain) return label + '的解析不能为空';
    return '';
  }

  function readCardForm() {
    const moduleId = $('tp-ws-card-module')?.value || '';
    const code = ($('tp-ws-card-code')?.value || '').trim();
    const title = ($('tp-ws-card-title')?.value || '').trim();
    const summary = ($('tp-ws-card-summary')?.value || '').trim();
    const gotcha = ($('tp-ws-card-gotcha')?.value || '').trim();
    const bad = ($('tp-ws-card-bad')?.value || '').trim();
    const good = ($('tp-ws-card-good')?.value || '').trim();
    const kwRaw = $('tp-ws-card-keywords')?.value || '';
    const keywords = [];
    for (const line of kwRaw.split(/\r?\n/)) {
      const trimmed = line.trim();
      if (!trimmed) continue;
      const parts = trimmed.split(/[|｜]/);
      const term = (parts.shift() || '').trim();
      const def = parts.join(' | ').trim();
      if (!term || !def) return { error: '关键词每行格式应为：术语 | 释义' };
      keywords.push({ term, def });
    }
    if (!moduleId) return { error: '请选择所属模块' };
    if (!title) return { error: '标题不能为空' };
    if (!summary) return { error: '核心原理不能为空' };
    if (!gotcha) return { error: '避坑要点不能为空' };
    const quizA = readQuizForm('qa');
    const quizB = readQuizForm('qb');
    const aErr = validateQuizInput(quizA, '自测题 A');
    if (aErr) return { error: aErr };
    const bEmpty = !quizB.stem && !quizB.options.length && !quizB.explain;
    const finalB = bEmpty ? quizA : quizB;
    if (!bEmpty) {
      const bErr = validateQuizInput(finalB, '自测题 B');
      if (bErr) return { error: bErr };
    }
    return {
      data: {
        id: wsCardForm?.id || undefined,
        domain: prefs().domain,
        moduleId,
        title,
        summary,
        gotcha,
        example: { bad, good },
        keywords,
        quizA,
        quizB: finalB,
      },
      code,
    };
  }

  async function saveDomainForm() {
    if (!wsDomainForm || busy) return;
    const name = ($('tp-ws-domain-name')?.value || '').trim();
    const tagline = ($('tp-ws-domain-tagline')?.value || '').trim();
    const modulesText = $('tp-ws-domain-modules')?.value || '';
    if (!name) {
      toast('方向名称不能为空');
      return;
    }
    const editing = Boolean(wsDomainForm.id);
    const payload = { name, tagline, modules: parseModulesText(modulesText) };
    if (editing) payload.domainId = wsDomainForm.id;
    busy = true;
    try {
      const res = await post('topic-domain-save', payload);
      const savedId = res.id || res.domainId || (res.domain && res.domain.id) || wsDomainForm.id || '';
      wsDomainForm = null;
      toast(editing ? '已保存方向修改' : '已创建自定义方向');
      if (savedId && savedId !== prefs().domain) {
        await post('topic-prefs', { domain: savedId });
        setCard(null);
      }
      await loadState();
      await loadAllCards();
      glossaryLoaded = false;
      render();
    } catch (err) {
      toast(err.message);
    } finally {
      busy = false;
    }
  }

  async function saveCardFromForm() {
    if (!wsCardForm || busy) return;
    const result = readCardForm();
    if (result.error) {
      toast(result.error);
      return;
    }
    if (result.code) result.data.code = result.code;
    busy = true;
    try {
      await post('topic-card-save', result.data);
      wsCardForm = null;
      toast('微课已保存');
      await loadState();
      await loadAllCards();
      glossaryLoaded = false;
      render();
    } catch (err) {
      toast(err.message);
    } finally {
      busy = false;
    }
  }

  async function openDomainForm(domainId) {
    if (!domainId || busy) return;
    busy = true;
    try {
      if (prefs().domain !== domainId) {
        drillQueue = [];
        drillIndex = 0;
        moduleQuiz = null;
        await post('topic-prefs', { domain: domainId });
        glossaryLoaded = false;
        setCard(null);
        await loadState();
        await loadAllCards();
      }
      const summary = (stateData.domains || []).find(item => item.id === domainId) || {};
      const modules = stateData.modules || [];
      wsCardForm = null;
      wsDomainForm = {
        id: domainId,
        name: summary.name || '',
        tagline: summary.tagline || '',
        modules: modules.map(m => [m.id, m.name, m.summary || ''].join(' | ')).join('\n'),
      };
      if (tab === 'workshop') render();
    } catch (err) {
      toast(err.message);
    } finally {
      busy = false;
    }
  }

  async function deleteCustomDomain(domainId) {
    if (!domainId) return;
    const info = (stateData.domains || []).find(item => item.id === domainId);
    const label = info?.name || '该方向';
    if (!window.confirm('确定删除自定义方向「' + label + '」及其全部自建微课吗？')) return;
    try {
      await post('topic-domain-delete', { domainId });
      toast('已删除自定义方向');
      if (wsDomainForm && wsDomainForm.id === domainId) wsDomainForm = null;
      wsCardForm = null;
      setCard(null);
      await loadState();
      await loadAllCards();
      glossaryLoaded = false;
      render();
    } catch (err) {
      toast(err.message);
    }
  }

  async function deleteCustomCard(cardId) {
    if (!cardId) return;
    const card = allCards.find(item => item.id === cardId);
    const label = card?.title || '这张微课';
    if (!window.confirm('确定删除自定义微课「' + label + '」吗？')) return;
    try {
      await post('topic-card-delete', { cardId });
      toast('已删除自定义微课');
      if (wsCardForm && wsCardForm.id === cardId) wsCardForm = null;
      if (currentCard && currentCard.id === cardId) {
        setCard(null);
        if (tab === 'guide') {
          const next = await fetchNext({ autoOnly: false });
          setCard(next.card);
        }
      }
      await loadState();
      await loadAllCards();
      glossaryLoaded = false;
      render();
    } catch (err) {
      toast(err.message);
    }
  }

  function startNewCardForm() {
    const modules = stateData.modules || [];
    const p = prefs();
    const moduleId = modules.some(m => m.id === p.moduleFilter) ? p.moduleFilter : (modules[0]?.id || '');
    wsDomainForm = null;
    wsCardForm = {
      id: '',
      code: '',
      moduleId,
      title: '',
      summary: '',
      gotcha: '',
      bad: '',
      good: '',
      keywords: '',
      quizA: blankQuizForm(),
      quizB: blankQuizForm(),
    };
    render();
  }

  function startEditCardForm(cardId) {
    const card = allCards.find(item => item.id === cardId);
    if (!card) {
      toast('未找到这张微课');
      return;
    }
    const example = card.example || {};
    wsDomainForm = null;
    wsCardForm = {
      id: card.id,
      code: card.code || '',
      moduleId: card.moduleId || (stateData.modules || [])[0]?.id || '',
      title: card.title || '',
      summary: card.summary || '',
      gotcha: card.gotcha || '',
      bad: example.bad || '',
      good: example.good || '',
      keywords: (card.keywords || []).map(kw => (kw.term || '') + ' | ' + (kw.def || '')).join('\n'),
      quizA: defaultQuizForm(card.quizA),
      quizB: defaultQuizForm(card.quizB),
    };
    render();
  }

  async function importWorkshopPack() {
    if (wsImportBusy) return;
    const raw = currentWorkshopRaw();
    if (!raw) {
      toast('请先粘贴或上传知识包内容');
      return;
    }
    wsImportText = raw;
    wsImportBusy = true;
    const btn = root.querySelector('[data-tp-ws-import]');
    if (btn) {
      btn.disabled = true;
      btn.textContent = '正在导入…';
    }
    try {
      const res = await postTopicWithReport('topic-import', {
        content: raw,
        format: 'auto',
        strict: wsStrictImport,
        mode: 'replace',
      });
      wsReport = res.report || null;
      wsReportKind = 'import';
      wsImportResult = {
        format: res.format || '',
        count: num(res.count ?? res.cards, 0),
        domains: Array.isArray(res.domains) ? res.domains : [],
      };
      wsImportText = '';
      toast('已导入 ' + wsImportResult.count + ' 节微课');
      await loadState();
      await loadAllCards();
      glossaryLoaded = false;
      if (tab === 'workshop') render();
    } catch (err) {
      if (err.report) {
        wsReport = err.report;
        wsReportKind = 'import';
        wsImportResult = null;
        if (tab === 'workshop') render();
      }
      toast(err.message);
    } finally {
      wsImportBusy = false;
      const liveBtn = root.querySelector('[data-tp-ws-import]');
      if (liveBtn) {
        liveBtn.disabled = false;
        liveBtn.textContent = '导入知识包';
      }
    }
  }

  async function switchDomainAndStudy(domainId) {
    if (!domainId || busy) return;
    busy = true;
    try {
      await post('topic-prefs', { domain: domainId });
      drillQueue = [];
      drillIndex = 0;
      moduleQuiz = null;
      wsCardForm = null;
      wsDomainForm = null;
      glossaryLoaded = false;
      setCard(null);
      await loadState();
      await loadAllCards();
      tab = 'guide';
      syncHash('guide');
      await loadNext({ autoOnly: false });
      render();
      scrollTopicsTop();
    } catch (err) {
      toast(err.message);
    } finally {
      busy = false;
    }
  }

  function readFileText(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ''));
      reader.onerror = () => reject(new Error('读取文件失败'));
      reader.readAsText(file, 'utf-8');
    });
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (err) {
      // 降级到下面的选中复制
    }
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try {
      ok = document.execCommand('copy');
    } catch (err) {
      ok = false;
    }
    area.remove();
    return ok;
  }

  // -- 标签页切换 --------------------------------------------------------

  async function switchTab(name, opts = {}) {
    if (!TABS.includes(name)) name = 'guide';
    const prev = tab;
    tab = name;
    if (opts.sync !== false) syncHash(name);
    if (name !== 'tree') moduleQuiz = null;
    try {
      await loadTabData(name, prev, opts);
    } catch (err) {
      toast(err.message);
    }
    render();
    if (opts.scroll) scrollTopicsTop();
  }

  // -- 事件绑定 ----------------------------------------------------------

  root.addEventListener('click', async event => {
    const node = event.target.closest(
      '[data-tp-tab],[data-tp-popup],[data-tp-action],[data-tp-option],[data-tp-kw],' +
      '[data-tp-grade],[data-tp-star],[data-tp-master],[data-tp-next],[data-tp-open],' +
      '[data-tp-push],[data-tp-offer],[data-tp-reset],[data-tp-jump],[data-tp-quiz],[data-tp-showall],' +
      '[data-tp-note-save],[data-tp-modquiz],[data-tp-mq-option],[data-tp-mq-nav],[data-tp-mq-submit],' +
      '[data-tp-mq-back],[data-tp-mq-restart],[data-tp-weakdrill],[data-tp-drill-exit],' +
      '[data-tp-ws-domain-new],[data-tp-ws-domain-edit],[data-tp-ws-domain-del],[data-tp-ws-domain-save],' +
      '[data-tp-ws-domain-cancel],[data-tp-ws-card-new],[data-tp-ws-card-edit],[data-tp-ws-card-del],' +
      '[data-tp-ws-card-save],[data-tp-ws-card-cancel],[data-tp-ws-import],[data-tp-ws-copy-prompt],' +
      '[data-tp-ws-copy-agent],[data-tp-ws-validate],[data-tp-ws-reload],[data-tp-ws-goto-domain]'
    );
    if (!node) return;
    const data = node.dataset;

    if (data.tpTab) return switchTab(data.tpTab, { scroll: true });
    if (data.tpPopup) return togglePopupMode();
    if (data.tpShowall) return changeScope({ moduleFilter: 'all' });
    if (data.tpOffer) return pushOffer(data.tpOffer, currentCard?.id || null);
    if (data.tpPush) {
      const source = model?.bridge?.popup || onlineAgents()[0] || '';
      if (!source) return toast('暂未检测到打开的 Agent 窗口');
      return pushOffer(source, data.tpPush);
    }
    if (data.tpJump) return jumpToCard(data.tpJump, data.tpDomain || '');
    if (data.tpQuiz) return openCard(data.tpQuiz, 'quiz');
    if (data.tpOpen) return openCard(data.tpOpen, 'guide');
    if (data.tpReset) return resetCard(data.tpReset);
    if (data.tpStar) return starCurrent();
    if (data.tpMaster) {
      const cardId = data.tpCard || currentCard?.id || null;
      return masterCard(cardId, data.tpMaster === '1');
    }
    if (data.tpNext) return nextCard();
    if (data.tpKw != null) {
      const index = Number(data.tpKw);
      activeKw = activeKw === index ? null : index;
      renderGuide();
      return;
    }
    if (data.tpAction === 'quiz') {
      stage = 'quiz';
      returnToQuiz = false;
      renderGuide();
      return;
    }
    if (data.tpAction === 'guide') {
      stage = 'guide';
      returnToQuiz = true;
      renderGuide();
      return;
    }
    if (data.tpOption) {
      chooseOption(data.tpOption);
      return;
    }
    if (data.tpGrade) {
      await gradeCard(data.tpGrade);
      return;
    }
    if (data.tpNoteSave) {
      clearTimeout(noteTimer);
      await saveNote(true);
      return;
    }
    if (data.tpModquiz) {
      await startModuleQuiz(data.tpModquiz);
      return;
    }
    if (data.tpMqOption) {
      selectModuleQuizOption(data.tpMqOption);
      return;
    }
    if (data.tpMqNav) {
      moveModuleQuiz(Number(data.tpMqNav) || 0);
      return;
    }
    if (data.tpMqSubmit) {
      await submitModuleQuiz();
      return;
    }
    if (data.tpMqBack) {
      moduleQuiz = null;
      renderTree();
      return;
    }
    if (data.tpMqRestart) {
      const moduleId = moduleQuiz?.moduleId || '';
      moduleQuiz = null;
      if (moduleId) await startModuleQuiz(moduleId);
      return;
    }
    if (data.tpWeakdrill) {
      await startWeakDrill();
      return;
    }
    if (data.tpDrillExit) {
      drillQueue = [];
      drillIndex = 0;
      toast('已退出薄弱点专练');
      renderGuide();
      return;
    }
    if (data.tpWsDomainNew) {
      wsDomainForm = { id: '', name: '', tagline: '', modules: '' };
      wsCardForm = null;
      render();
      return;
    }
    if (data.tpWsDomainCancel) {
      wsDomainForm = null;
      render();
      return;
    }
    if (data.tpWsDomainSave) {
      await saveDomainForm();
      return;
    }
    if (data.tpWsDomainEdit) {
      await openDomainForm(data.tpWsDomainEdit);
      return;
    }
    if (data.tpWsDomainDel) {
      await deleteCustomDomain(data.tpWsDomainDel);
      return;
    }
    if (data.tpWsCardNew) {
      startNewCardForm();
      return;
    }
    if (data.tpWsCardCancel) {
      wsCardForm = null;
      render();
      return;
    }
    if (data.tpWsCardSave) {
      await saveCardFromForm();
      return;
    }
    if (data.tpWsCardEdit) {
      startEditCardForm(data.tpWsCardEdit);
      return;
    }
    if (data.tpWsCardDel) {
      await deleteCustomCard(data.tpWsCardDel);
      return;
    }
    if (data.tpWsImport) {
      await importWorkshopPack();
      return;
    }
    if (data.tpWsValidate) {
      await validateWorkshopPack();
      return;
    }
    if (data.tpWsReload) {
      await reloadWorkshopPacks();
      return;
    }
    if (data.tpWsCopyAgent) {
      await copyAgentBrief();
      return;
    }
    if (data.tpWsCopyPrompt) {
      await copyPromptTemplate();
      return;
    }
    if (data.tpWsGotoDomain) {
      await switchDomainAndStudy(data.tpWsGotoDomain);
    }
  });

  root.addEventListener('change', async event => {
    const target = event.target;
    syncWorkshopInput(target);
    if (target.id === 'tp-domain') return changeScope({ domain: target.value });
    if (target.id === 'tp-module') return changeScope({ moduleFilter: target.value });
    if (target.id === 'tp-daily-goal') {
      const value = Number(target.value);
      if (!Number.isInteger(value) || value < 1 || value > 50) {
        toast('每日目标需为 1–50 的整数');
        target.value = Number(prefs().dailyGoal || 5);
        return;
      }
      try {
        await post('topic-prefs', { dailyGoal: value });
        toast('每日目标已设为 ' + value + ' 节');
        await refreshData();
        render();
      } catch (err) {
        toast(err.message);
      }
      return;
    }
    if (target.id === 'tp-review-filter') {
      reviewFilter = FILTERS.some(([key]) => key === target.value) ? target.value : 'all';
      await loadReviewCards();
      paintReviewList();
      return;
    }
    if (target.id === 'tp-glossary-scope') {
      glossaryScope = target.value === 'all' ? 'all' : 'current';
      glossaryLoaded = false;
      await loadGlossary();
      if (tab === 'glossary') renderGlossary();
      return;
    }
    if (target.id === 'tp-ws-export-scope') {
      wsExportScope = EXPORT_SCOPES.some(([key]) => key === target.value) ? target.value : 'all';
      const fmts = ['md', 'anki', 'json'];
      root.querySelectorAll('.tp-export-links a').forEach((link, index) => {
        if (fmts[index]) link.setAttribute('href', exportHref(fmts[index]));
      });
      return;
    }
    if (target.id === 'tp-ws-strict') {
      wsStrictImport = Boolean(target.checked);
      return;
    }
    if (target.id === 'tp-ws-file') {
      const file = target.files && target.files[0];
      if (!file) return;
      if (file.size > 2 * 1024 * 1024) {
        toast('文件不能超过 2 MB');
        target.value = '';
        return;
      }
      try {
        const text = await readFileText(file);
        wsImportText = text;
        const area = $('tp-ws-import-text');
        if (area) area.value = text;
        toast('已读取 ' + file.name + '，点「导入知识包」完成导入');
      } catch (err) {
        toast(err.message);
      }
      target.value = '';
    }
  });

  root.addEventListener('input', event => {
    const target = event.target;
    if (target.id === 'tp-review-search') {
      reviewSearch = target.value;
      clearTimeout(reviewTimer);
      reviewTimer = setTimeout(async () => {
        await loadReviewCards();
        if (tab === 'review') paintReviewList();
      }, 180);
      return;
    }
    if (target.id === 'tp-glossary-search') {
      glossarySearch = target.value;
      clearTimeout(glossaryTimer);
      glossaryTimer = setTimeout(async () => {
        await loadGlossary();
        if (tab === 'glossary') paintGlossaryList();
      }, 180);
      return;
    }
    if (target.id === 'tp-note-input') {
      noteDraft = target.value;
      noteStatus = '正在保存…';
      updateNoteStatus();
      clearTimeout(noteTimer);
      noteTimer = setTimeout(() => { saveNote(false); }, 800);
      return;
    }
    if (target.id === 'tp-ws-import-text') {
      wsImportText = target.value;
      return;
    }
    if (target.id === 'tp-ws-agent-topic') {
      wsAgentTopic = target.value;
      paintWsAgentPreview();
      return;
    }
    syncWorkshopInput(target);
  });

  root.addEventListener('focusout', event => {
    if (event.target?.id === 'tp-note-input') {
      clearTimeout(noteTimer);
      saveNote(false);
    } else if (event.target?.id === 'tp-ws-import-text') {
      wsImportText = event.target.value;
    } else if (event.target?.id === 'tp-ws-agent-topic') {
      wsAgentTopic = event.target.value;
    }
  });

  root.addEventListener('keydown', event => {
    if (event.target?.id === 'tp-note-input' && event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      clearTimeout(noteTimer);
      saveNote(true);
    }
  });

  document.addEventListener('keydown', event => {
    if (view() !== 'topics' || root.hidden) return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (isTypingTarget(document.activeElement) || isTypingTarget(event.target)) return;

    if (tab === 'tree' && moduleQuiz && !moduleQuiz.result) {
      const upper = String(event.key || '').toUpperCase();
      if (['A', 'B', 'C', 'D'].includes(upper)) {
        const item = (moduleQuiz.items || [])[moduleQuiz.index];
        const option = (item?.options || []).find(
          opt => String(opt.key || '').trim().toUpperCase() === upper
        );
        if (!option) return;
        event.preventDefault();
        selectModuleQuizOption(String(option.key).trim());
        return;
      }
      if (event.key === 'ArrowLeft') {
        event.preventDefault();
        moveModuleQuiz(-1);
      } else if (event.key === 'ArrowRight') {
        event.preventDefault();
        moveModuleQuiz(1);
      }
      return;
    }

    if (tab !== 'guide' || !currentCard) return;
    if (event.key === 'Enter') {
      const tag = event.target?.tagName;
      if (tag === 'BUTTON' || tag === 'A') return;
      event.preventDefault();
      if (stage === 'guide') {
        stage = 'quiz';
        returnToQuiz = false;
      } else {
        stage = 'guide';
        returnToQuiz = true;
      }
      renderGuide();
      return;
    }
    const upper = String(event.key || '').toUpperCase();
    if (['A', 'B', 'C', 'D'].includes(upper)) {
      if (stage !== 'quiz' || answered) return;
      const option = (currentCard.activeQuiz?.options || []).find(
        item => String(item.key || '').trim().toUpperCase() === upper
      );
      if (!option) return;
      event.preventDefault();
      chooseOption(String(option.key).trim());
      return;
    }
    if (['1', '2', '3'].includes(event.key)) {
      if (!answered || busy) return;
      event.preventDefault();
      const grade = { '1': 'again', '2': 'hard', '3': 'known' }[event.key];
      gradeCard(grade);
      return;
    }
    if (event.key === 'ArrowLeft') {
      if (!currentCard.prevId) return;
      event.preventDefault();
      jumpToCard(currentCard.prevId);
    } else if (event.key === 'ArrowRight') {
      if (!currentCard.nextId) return;
      event.preventDefault();
      jumpToCard(currentCard.nextId);
    }
  });

  window.refreshTopics = async () => {
    if (view() !== 'topics') return;
    const ticket = ++seq;
    const hashTab = tabFromHash();
    tab = hashTab;
    if (tab !== 'tree') moduleQuiz = null;
    try {
      await loadState();
      if (ticket !== seq) return;
      await loadAllCards();
      if (ticket !== seq) return;
      if (tab === 'guide' && !currentCard) {
        await loadNext({ autoOnly: false });
        if (ticket !== seq) return;
      } else if (tab === 'review') {
        if (!analyticsData) await loadAnalytics();
        if (ticket !== seq) return;
        if (!reviewData) await loadReviewCards();
        if (ticket !== seq) return;
      } else if (tab === 'glossary') {
        if (!glossaryLoaded) await loadGlossary();
        if (ticket !== seq) return;
      }
      const active = document.activeElement;
      if (active && root.contains(active) && isTypingTarget(active)) {
        if (active.id === 'tp-review-search') paintReviewList();
        else if (active.id === 'tp-glossary-search') paintGlossaryList();
        return;
      }
      render();
    } catch (err) {
      if (ticket === seq) toast('读取领域导学数据失败 · ' + err.message);
    }
  };

  if (model && view() === 'topics') window.refreshTopics();
})();
