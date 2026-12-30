"""Word Break. One local process for monitoring, the Windows popover and the study page."""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import sqlite3
import sys
import threading
import time
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from urllib.request import build_opener, ProxyHandler
from urllib.error import URLError

from watchers import LABELS, Antigravity, ZCode, Gate, read_source
from study import Study, preview
from playlist import MAX_REQUEST
from voice import StableVoice
from training import Training, ACTIVITIES
from civil_store import CivilStore
from topic_store import TopicStore
import topic_spec

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("LOCALAPPDATA", ROOT)) / "WordPause"
STATES = dict(working='执行中', idle='等待任务', offline='未打开', unavailable='状态不可用')
MUTEX_NAME = 'Local\\WordPause.PopupOwner'
ERROR_ALREADY_EXISTS = 183
IMPORT_MAX_REQUEST = 10 * 1024 * 1024
IMPORT_ROUTES = frozenset({
    '/civil-import', '/civil-parse-text', '/civil-add', '/civil-update', '/civil-note',
    '/civil-mock-submit', '/topic-import', '/topic-validate', '/topic-domain-save',
    '/topic-card-save', '/topic-note', '/topic-module-submit',
})


def acquire_popup_mutex(name=MUTEX_NAME):
    """Ensure only one process per Windows session can show Agent popup cards."""
    if sys.platform != 'win32':
        return None, True
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        return None, True
    already_exists = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    if already_exists:
        kernel32.CloseHandle(handle)
        return None, False
    return handle, True


def release_popup_mutex(handle):
    if sys.platform == 'win32' and handle:
        ctypes.WinDLL('kernel32').CloseHandle(handle)


def health_ok(url, timeout=1.0):
    try:
        with build_opener(ProxyHandler({})).open(url + "/health", timeout=timeout) as r:
            return json.loads(r.read(512)).get('service') == "word-pause"
    except (URLError, OSError, ValueError, AttributeError):
        return False


def wait_for_health(url, seconds=3.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if health_ok(url, timeout=0.6):
            return True
        time.sleep(0.2)
    return False


def notify_user(message, title='幕间'):
    if getattr(sys, 'frozen', False) and sys.platform == 'win32':
        ctypes.windll.user32.MessageBoxW(0, message, title, 48)
    else:
        print(f'{title}: {message}', file=sys.stderr)


class Bridge:
    def __init__(self, store, url, voice=None, popup_owner=True, civil=None, topics=None):
        self.study = store
        self.training = Training(store)
        if civil is None:
            db_file = ''
            try:
                row = store.db.execute("PRAGMA database_list").fetchone()
                db_file = row[2] if row else ''
            except sqlite3.Error:
                db_file = ''
            civil_path = (Path(db_file).with_name('civil.sqlite')
                          if db_file and db_file != ':memory:' else ':memory:')
            civil = CivilStore(civil_path)
        self.civil = civil
        if topics is None:
            db_file = ''
            try:
                row = store.db.execute("PRAGMA database_list").fetchone()
                db_file = row[2] if row else ''
            except sqlite3.Error:
                db_file = ''
            topics_path = (Path(db_file).with_name('topics.sqlite')
                           if db_file and db_file != ':memory:' else ':memory:')
            topics = TopicStore(topics_path)
        self.topics = topics
        self.request_game = None
        self.request_free = False
        self.request_civil = False
        self.request_topic = False
        self.request_topic_card = None
        self.popup_game = None
        self.popup_civil = False
        self.popup_topic = False
        self.voice = voice
        self.url = url
        self.port = urlsplit(url).port or 80
        self.popup_owner = popup_owner
        self.cond = threading.Condition()
        self.changed = 0
        self.closed = threading.Event()
        self.windows = {}
        self.surfaces = {}
        self.captions = {}
        self.turns = {s:set() for s in LABELS}
        self.sources = {s:dict(state="offline", count=0, kind="检测中") for s in LABELS}
        self.events = deque(maxlen=8)
        self.popup = None
        self.request = None
        self.request_until = 0
        self.foreground = None
        self.offer = None
        self.started = time.time()

    def notify(self):
        with self.cond:
            self.changed += 1
            self.cond.notify_all()

    def log(self, source, text):
        with self.cond:
            self.events.appendleft(dict(source=source, text=text, at=datetime.now().strftime('%H:%M:%S')))
            self.notify()

    def get_topic_spec(self, fmt='json', topic_hint=''):
        with self.topics.lock:
            topics_dir = str(self.topics.primary_topics_dir())
            builtin_ids = sorted(self.topics.builtin_domain_ids())
            state = self.topics.get_state()
        existing = [
            dict(id=item['id'], name=item['name'],
                 moduleCount=item.get('moduleCount', 0),
                 cardCount=item.get('cardCount', 0),
                 source=item.get('source', 'builtin'),
                 isCustom=bool(item.get('isCustom')))
            for item in state.get('domains', [])
        ]
        return dict(
            specVersion=topic_spec.SPEC_VERSION,
            endpointUrl=self.url,
            topicsDir=topics_dir,
            builtinDomainIds=builtin_ids,
            existingDomains=existing,
            schema=topic_spec.TOPIC_PACK_JSON_SCHEMA,
            budgets=topic_spec.BUDGETS,
            goldenExample=topic_spec.GOLDEN_PACK_EXAMPLE,
            agentBrief=topic_spec.render_agent_brief(self.url, topics_dir, topic_hint),
            llmPrompt=topic_spec.render_llm_prompt(topic_hint),
        )

    def monitor(self):
        from desktop import host_windows, gui
        from adapters import Adapters
        adapters=Adapters(self)
        gates = {s:Gate(self.started) for s in LABELS}
        hosts = {}
        scan = 0
        watchers = dict(agy=Antigravity(), zcode=ZCode())
        last_minute = -1
        while not self.closed.is_set():
            try:
                if time.monotonic() >= scan:
                    hosts = host_windows()
                    scan = time.monotonic() + 0.85
            except OSError:
                hosts = {}
            fg = gui.GetForegroundWindow()
            try:
                adapters.publish(hosts,fg)
            except (OSError,RuntimeError,ValueError,TypeError,AttributeError,KeyError,gui.error,sqlite3.Error):
                with self.cond:
                    self.windows={h:s for h,(s,_) in hosts.items() if s in LABELS}
            for key, watcher in watchers.items():
                windows = {h:t for h,(s,t) in hosts.items() if s == key}
                turns, kind, state = read_source(watcher, bool(windows), min(windows.values(), default=0))
                with self.cond:
                    settings = self.study.settings
                    submitted = gates[key].take(watcher.inputs, turns, fg in windows,
                                                settings['auto'] and settings[key], time.time())
                    if submitted and gui.GetForegroundWindow() == fg:
                        self.offer = (fg, submitted)
                        self.log(key, '当前窗口收到新一轮提交')
                    old = self.sources[key]
                    info = dict(state=state, kind=kind, count=len(turns))
                    if old != info or turns != self.turns[key]:
                        self.turns[key] = turns
                        self.sources[key] = info
                        self.log(key, STATES[state] + (f' · {len(turns)} 个任务' if turns else ''))
            with self.cond:
                if self.request and time.monotonic() >= self.request_until:
                    self.request = None
                    self.request_game = None
                    self.request_civil = False
                    self.request_topic = False
                    self.request_topic_card = None
                    self.notify()
                minute = int(time.time() // 60)
                if minute != last_minute:
                    last_minute = minute
                    self.notify()
            self.closed.wait(0.19 if fg in hosts else 0.65)

    def status(self, review=0, mistake=0):
        # Never hold the popup/event lock while building the study dashboard.
        with self.cond:
            status = dict(change=self.changed, bridge=dict(online=True, service='word-pause', mode='on-submit', popup=self.popup,
                        agents=LABELS, foreground=self.foreground, request=self.request, popupGame=self.popup_game,
                        popupCivil=self.popup_civil, popupTopic=self.popup_topic,
                        requestGame=self.request_game if self.request else None,
                        requestCivil=bool(self.request and self.request_civil),
                        requestTopic=bool(self.request_topic),
                        training=self.training.config,
                        pid=os.getpid(), port=self.port, popupOwner=self.popup_owner),
                        sources=self.sources.copy(), events=list(self.events))
        # Every summary is collected under its own lock, never nested with cond.
        with self.civil.lock:
            civil_summary = self.civil.quick_summary()
        with self.topics.lock:
            topic_summary = self.topics.quick_summary()
        status['study'] = self.study.snapshot(review=review, mistake=mistake)
        status['civilSummary'] = civil_summary
        status['topicSummary'] = topic_summary
        return status

    def apply(self, action, data):
        if not isinstance(data, dict):
            raise ValueError('数据格式不正确')
        if action == '/game-stats':
            # Collect each module's summary outside all other locks so the
            # training lock never nests with civil or topic locks.
            with self.civil.lock:
                civil_summary = self.civil.quick_summary()
            with self.topics.lock:
                topic_summary = self.topics.quick_summary()
            word_goal = self.training.goal_status()['goalMet']
            return self.training.stats(data.get('game',''), data.get('page',0),data.get('offset',0),
                                       data.get('trendLevel',0),data.get('trendPage',0),
                                       has_topic=bool(topic_summary.get('hasAvailable')),
                                       has_civil=bool(civil_summary.get('hasAvailable')),
                                       word_goal_met=word_goal,
                                       civil_goal_met=bool(civil_summary.get('goalMet')),
                                       topic_goal_met=bool(topic_summary.get('goalMet')))
        if action == '/popup-frequency':
            result=self.training.set_frequency(data)
            self.notify()
            return result
        if action == '/game-config':
            if data.get('mode')=='mix':
                data=dict(data,mode='plan')
            self.training.configure(data)
            self.notify()
            return dict(ok=True)
        if action == '/game-difficulty':
            result=self.training.set_difficulty(data)
            self.notify()
            return result
        if action == '/game-start':
            return self.training.start(data.get('game'),free=data.get('free') is True,expected=data.get('expected'))
        if action == '/game-finish':
            result = self.training.submit(data)
            self.notify()
            return result
        if action == '/preview':
            result = preview(data.get('book'), data.get('start'), data.get('end'),
                           data.get('query',''), data.get('offset',0), self.study.skip_below)
            for item in result.get('items', []):
                starred, tags = self.study._meta(item['id'])
                item.update(starred=starred, user_tags=tags)
            return result
        if action == '/master':
            result = self.study.master(data.get('word', data.get('id')), data.get('version'))
            self.notify()
            return result
        if action == '/unmaster':
            result = self.study.unmaster(data.get('word', data.get('id')))
            self.notify()
            return result
        if action == '/star':
            result = self.study.set_starred(data.get('word', data.get('id')), data.get('starred'))
            self.notify()
            return result
        if action == '/word-tags':
            result = self.study.set_user_tags(data.get('word', data.get('id')), data.get('tags'))
            self.notify()
            return result
        if action == '/extract-text':
            name = data.get('name', '')
            language = data.get('language', 'both')
            text = data.get('text')
            if (not isinstance(name, str) or len(name) > 80
                    or language not in ('both', 'ja', 'en')
                    or not isinstance(text, str) or not text.strip()
                    or len(text.encode('utf-8')) > 1024 * 1024):
                raise ValueError('请检查词书名称、语言和文本内容（文本上限 1 MB）')
            result = self.study.import_playlist(dict(
                name=name.strip() or '文本词书', language=language,
                files=[dict(name='extracted.txt', text=text)]))
            self.notify()
            return result
        if action == '/plan':
            self.study.choose(data.get('book'), data.get('start'), data.get('end'), data.get('shuffle'))
            self.notify()
            return dict(ok=True)
        if action == '/rate':
            seconds = self.study.rate(data.get('id', data.get('word')), data.get('version'), data.get('grade'))
            self.notify()
            return dict(seconds=seconds)
        if action == '/netease':
            result = self.study.import_netease(data)
            self.notify()
            return result
        if action == '/playlist':
            result = self.study.import_playlist(data)
            self.notify()
            return result
        if action == '/playlist-detail':
            return self.study.playlist_detail(data.get('book'))
        if action == '/playlist-delete':
            name = self.study.delete_playlist(data.get('book'))
            self.notify()
            return dict(ok=True, name=name)
        if action == '/priority':
            self.study.set_priority(data.get('book'))
            self.notify()
        elif action == '/priority-filter':
            self.study.set_playlist_filter(
                hide_low=data.get('hide_low'),
                ja=data.get('ja'),
                en=data.get('en'),
            )
            self.notify()
        elif action == '/settings':
            self.study.configure(data)
            self.notify()
        elif action == '/civil-next':
            with self.civil.lock:
                return self.civil.get_next_question(
                    subject=data.get('subject'),
                    mode=data.get('mode'),
                    exclude_id=data.get('excludeId', data.get('exclude_id')),
                    topic=data.get('topic'),
                    difficulty=data.get('difficulty'),
                    standalone_only=bool(data.get('standaloneOnly', False)),
                    question_id=data.get('questionId', data.get('question_id')),
                )
        elif action == '/civil-submit':
            with self.civil.lock:
                result = self.civil.submit_answer(
                    question_id=data.get('questionId', data.get('question_id')),
                    chosen=data.get('chosen'),
                    elapsed_ms=data.get('elapsedMs', data.get('elapsed_ms', 0)),
                    mode=data.get('mode'),
                )
            self.notify()
            return result
        elif action == '/civil-note':
            with self.civil.lock:
                result = self.civil.save_note(
                    question_id=data.get('questionId', data.get('question_id')),
                    note=data.get('note', ''),
                )
            self.notify()
            return result
        elif action == '/civil-favorite':
            with self.civil.lock:
                result = self.civil.toggle_favorite(data.get('questionId', data.get('question_id')))
            self.notify()
            return result
        elif action == '/civil-stats':
            with self.civil.lock:
                return self.civil.get_stats()
        elif action == '/civil-mistakes':
            with self.civil.lock:
                return self.civil.list_mistakes(
                    subject=data.get('subject', 'all'),
                    state=data.get('state', 'active'),
                    search=data.get('search', ''),
                    limit=data.get('limit', 20),
                    offset=data.get('offset', 0),
                    scope=data.get('scope', 'mistakes'),
                )
        elif action == '/civil-mistake-update':
            with self.civil.lock:
                result = self.civil.update_mistake(
                    question_id=data.get('questionId', data.get('question_id')),
                    note=data.get('note'),
                    state=data.get('state'),
                )
            self.notify()
            return result
        elif action == '/civil-mistake-remove':
            with self.civil.lock:
                result = self.civil.remove_mistake(data.get('questionId', data.get('question_id')))
            self.notify()
            return result
        elif action == '/civil-questions':
            with self.civil.lock:
                return self.civil.list_questions(
                    subject=data.get('subject', 'all'),
                    search=data.get('search', ''),
                    source=data.get('source', 'all'),
                    favorite_only=bool(data.get('favoriteOnly', data.get('favorite_only', False))),
                    limit=data.get('limit', 20),
                    offset=data.get('offset', 0),
                    topic=data.get('topic', 'all'),
                    difficulty=data.get('difficulty', 0),
                )
        elif action == '/civil-add':
            with self.civil.lock:
                result = self.civil.add_question(
                    subject=data.get('subject'),
                    stem=data.get('stem'),
                    options=data.get('options'),
                    answer=data.get('answer'),
                    explanation=data.get('explanation', ''),
                    topic=data.get('topic', '自定义'),
                    difficulty=data.get('difficulty', 2),
                    key_point=data.get('keyPoint', ''),
                    recommended_seconds=data.get('recommendedSeconds', 50),
                )
            self.notify()
            return result
        elif action == '/civil-update':
            with self.civil.lock:
                result = self.civil.update_question(
                    question_id=data.get('questionId', data.get('question_id')),
                    subject=data.get('subject'),
                    stem=data.get('stem'),
                    options=data.get('options'),
                    answer=data.get('answer'),
                    explanation=data.get('explanation'),
                    topic=data.get('topic'),
                    difficulty=data.get('difficulty'),
                    key_point=data.get('keyPoint'),
                    recommended_seconds=data.get('recommendedSeconds'),
                )
            self.notify()
            return result
        elif action == '/civil-delete':
            with self.civil.lock:
                result = self.civil.delete_question(data.get('questionId', data.get('question_id')))
            self.notify()
            return result
        elif action == '/civil-parse-text':
            with self.civil.lock:
                result = self.civil.parse_text_questions(
                    raw_text=data.get('text', ''),
                    default_subject=data.get('subject', 'commonsense'),
                    default_topic=data.get('topic', '真题导入'),
                )
            return result
        elif action == '/civil-import':
            with self.civil.lock:
                result = self.civil.import_questions(data.get('items'))
            self.notify()
            return result
        elif action == '/civil-mock-start':
            with self.civil.lock:
                return self.civil.start_mock(
                    preset=data.get('preset', 'mini20'),
                    subject=data.get('subject', 'all'),
                )
        elif action == '/civil-mock-submit':
            with self.civil.lock:
                result = self.civil.submit_mock(
                    session_id=data.get('sessionId', data.get('session_id')),
                    answers=data.get('answers') or {},
                    elapsed_ms=data.get('elapsedMs', 0),
                    flags=data.get('flags'),
                )
            self.notify()
            return result
        elif action == '/civil-prefs':
            with self.civil.lock:
                result = self.civil.update_prefs(
                    subject=data.get('subject'),
                    practice_mode=data.get('practiceMode', data.get('practice_mode', data.get('mode'))),
                    daily_goal=data.get('dailyGoal', data.get('daily_goal')),
                )
            self.notify()
            return result
        elif action == '/topic-state':
            with self.topics.lock:
                return self.topics.get_state()
        elif action == '/topic-next':
            raw_excludes = data.get('excludeIds', data.get('exclude_ids'))
            exclude_ids = None
            if isinstance(raw_excludes, list):
                exclude_ids = [item for item in raw_excludes if isinstance(item, str)][:60]
            with self.topics.lock:
                return self.topics.get_next_card(
                    domain=data.get('domain'),
                    module_id=data.get('moduleId', data.get('module_id')),
                    card_id=data.get('cardId', data.get('card_id')),
                    exclude_id=data.get('excludeId', data.get('exclude_id')),
                    exclude_ids=exclude_ids,
                    auto_only=data.get('autoOnly', data.get('auto_only', False)) is True,
                    after_order=data.get('afterOrder', data.get('after_order')),
                )
        elif action == '/topic-cards':
            with self.topics.lock:
                return self.topics.list_cards(
                    domain=data.get('domain'),
                    module_id=data.get('moduleId', data.get('module_id', 'all')),
                    status_filter=data.get('filter', 'all'),
                    search=data.get('search', ''),
                )
        elif action == '/topic-review':
            with self.topics.lock:
                result = self.topics.review_card(
                    card_id=data.get('cardId', data.get('card_id')),
                    grade=data.get('grade'),
                    chosen=data.get('chosen', ''),
                    variant=data.get('variant', 'A'),
                    elapsed_ms=data.get('elapsedMs', data.get('elapsed_ms', 0)),
                )
            self.notify()
            return result
        elif action == '/topic-master':
            with self.topics.lock:
                result = self.topics.set_mastered(
                    data.get('cardId', data.get('card_id')),
                    mastered=data.get('mastered', True) is not False,
                )
            self.notify()
            return result
        elif action == '/topic-star':
            with self.topics.lock:
                result = self.topics.toggle_star(data.get('cardId', data.get('card_id')))
            self.notify()
            return dict(cardId=result['card']['id'], starred=result['starred'])
        elif action == '/topic-reset':
            with self.topics.lock:
                result = self.topics.reset_card(data.get('cardId', data.get('card_id')))
            self.notify()
            return result
        elif action == '/topic-prefs':
            with self.topics.lock:
                prefs = self.topics.update_prefs(
                    domain=data.get('domain'),
                    module_filter=data.get('moduleFilter', data.get('module_filter')),
                    daily_goal=data.get('dailyGoal', data.get('daily_goal')),
                )
                state = self.topics.get_state()
            self.notify()
            return dict(prefs=prefs, state=state)
        elif action == '/topic-note':
            with self.topics.lock:
                result = self.topics.save_note(
                    card_id=data.get('cardId', data.get('card_id')),
                    note=data.get('note', ''),
                )
            self.notify()
            return result
        elif action == '/topic-analytics':
            with self.topics.lock:
                return self.topics.get_analytics(domain=data.get('domain'))
        elif action == '/topic-glossary':
            with self.topics.lock:
                return self.topics.get_glossary(
                    domain=data.get('domain', 'all'),
                    search=data.get('search', ''),
                )
        elif action == '/topic-module-quiz':
            with self.topics.lock:
                return self.topics.get_module_quiz(
                    domain=data.get('domain'),
                    module_id=data.get('moduleId', data.get('module_id')),
                )
        elif action == '/topic-module-submit':
            with self.topics.lock:
                result = self.topics.submit_module_quiz(
                    domain=data.get('domain'),
                    module_id=data.get('moduleId', data.get('module_id')),
                    answers=data.get('answers') or {},
                    elapsed_ms=data.get('elapsedMs', 0),
                )
            self.notify()
            return result
        elif action == '/topic-domain-save':
            with self.topics.lock:
                result = self.topics.save_custom_domain(
                    name=data.get('name'),
                    domain_id=data.get('domainId', data.get('id')),
                    tagline=data.get('tagline', ''),
                    modules=data.get('modules'),
                )
            self.notify()
            return result
        elif action == '/topic-domain-delete':
            with self.topics.lock:
                result = self.topics.delete_custom_domain(
                    domain_id=data.get('domainId', data.get('id')))
            self.notify()
            return result
        elif action == '/topic-card-save':
            with self.topics.lock:
                result = self.topics.save_custom_card(data)
            self.notify()
            return result
        elif action == '/topic-card-delete':
            with self.topics.lock:
                result = self.topics.delete_custom_card(
                    card_id=data.get('cardId', data.get('id')))
            self.notify()
            return result
        elif action == '/topic-validate':
            raw = (data['pack'] if data.get('pack') is not None
                   else data.get('content', data.get('text', '')))
            with self.topics.lock:
                return self.topics.validate_pack_input(
                    raw, fmt=data.get('format', 'auto'),
                    strict=bool(data.get('strict', False)),
                )
        elif action == '/topic-import':
            raw = (data['pack'] if data.get('pack') is not None
                   else data.get('content', data.get('text', '')))
            with self.topics.lock:
                result = self.topics.import_pack(
                    raw_text=raw,
                    fmt=data.get('format', 'auto'),
                    strict=bool(data.get('strict', False)),
                    mode=data.get('mode', 'replace'),
                )
            self.notify()
            return result
        elif action == '/topic-reload':
            with self.topics.lock:
                result = self.topics.reload_packs()
            self.notify()
            return result
        elif action == '/offer':
            key = data.get('source')
            if key is not None and not self.popup_owner:
                raise ValueError('当前为纯网页模式（未开启桌面浮窗监听），无法推送桌面浮窗')
            game = data.get('game')
            civil = data.get('civil') is True
            topic = data.get('topic') is True
            topic_card_id = data.get('topicCardId', data.get('topic_card_id'))
            if civil and game is not None:
                raise ValueError('不能同时指定游戏与考公刷题')
            if topic and (civil or game is not None):
                raise ValueError('不能同时指定领域导学与其他弹窗类型')
            if game is not None and (type(game) is not str or game not in ACTIVITIES):
                raise ValueError('请选择一款游戏')
            if key and civil:
                with self.civil.lock:
                    probe = self.civil.get_next_question()
                if not probe.get('question'):
                    raise ValueError('当前筛选条件下暂无考公题目')
            elif key and topic:
                with self.topics.lock:
                    probe = self.topics.get_next_card(card_id=topic_card_id, auto_only=False)
                if not probe.get('card'):
                    raise ValueError('当前方向暂无可弹出的导学卡片')
            elif key and not game and not self.study.next_card():
                raise ValueError('暂无新词或到期词')
            with self.cond:
                if key is not None and (key not in LABELS or self.sources[key]['state'] == 'offline'):
                    raise ValueError('请先打开对应的 Agent')
                self.request_game = game if (key and not civil and not topic) else None
                self.request_civil = bool(key and civil)
                self.request_topic = bool(key and topic)
                self.request_topic_card = topic_card_id if (key and topic) else None
                self.request_free = data.get('free') is True
                self.request = key
                self.request_until = time.monotonic()+120
                self.notify()
        else:
            raise ValueError('未知操作')
        return dict(ok=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    @property
    def app(self):
        return self.server.app

    def local(self, write=False):
        # The server is same-origin only. Do not accept a foreign Host or a simple cross-site POST.
        origin = self.headers.get('Origin')
        return ('http://' + self.headers.get('Host','') == self.app.url
                and origin in (None, self.app.url)
                and (not write or (self.headers.get('X-Word-Pause') == '1'
                     and self.headers.get_content_type() == 'application/json')))

    def headers_for(self, mime, size=None, status=200, extra=None):
        self.send_response(status)
        self.send_header('Content-Type',mime if mime.startswith('audio/') or 'charset=' in mime else mime+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'")
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        if size is not None:
            self.send_header('Content-Length',str(size))
        self.end_headers()

    def reply(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.headers_for('application/json',len(body),status)
        self.wfile.write(body)

    def do_GET(self):
        if not self.local():
            return self.reply({},403)
        path = urlsplit(self.path).path
        if path == '/health':
            return self.reply(dict(service="word-pause",ok=True,mode="on-submit",pid=os.getpid()))
        if path == '/status':
            try:
                query = parse_qs(urlsplit(self.path).query)
                return self.reply(self.app.status(int(query.get('review',[0])[0]),int(query.get('mistake',[0])[0])))
            except ValueError:
                return self.reply({},400)
        if path == '/events':
            return self.events()
        if path == '/mastered':
            try:
                query = parse_qs(urlsplit(self.path).query)
                page = int(query.get('page', ['0'])[0])
                return self.reply(self.app.study.mastered_page(page))
            except (ValueError, TypeError):
                return self.reply(dict(error='无效页码'), 400)
        if path == '/export':
            query = parse_qs(urlsplit(self.path).query)
            scope = (query.get('scope') or [''])[0]
            fmt = (query.get('format') or [''])[0]
            try:
                body = self.app.study.export(scope, fmt)
            except ValueError as exc:
                return self.reply(dict(error=str(exc)), 400)
            mime = {'csv': 'text/csv', 'anki': 'text/tab-separated-values', 'md': 'text/markdown'}[fmt]
            ext = {'csv': 'csv', 'anki': 'txt', 'md': 'md'}[fmt]
            safe_scope = re.sub(r'[^A-Za-z0-9_-]+', '-', scope).strip('-') or 'export'
            filename = f'wordpause-{safe_scope}-{datetime.now().strftime("%Y-%m-%d")}.{ext}'
            self.headers_for(mime, len(body), extra={
                'Content-Disposition': f'attachment; filename="{filename}"'})
            self.wfile.write(body)
            return
        if path == '/civil-export':
            query = parse_qs(urlsplit(self.path).query)
            subject = (query.get('subject') or ['all'])[0]
            source = (query.get('source') or ['all'])[0]
            mistakes_only = (query.get('mistakesOnly') or ['0'])[0] in ('1', 'true', 'True')
            scope = (query.get('scope') or [''])[0]
            fmt = (query.get('format') or [''])[0].lower()
            try:
                if fmt in ('csv', 'md') or scope:
                    with self.app.civil.lock:
                        body, mime, ext = self.app.civil.export_formatted(
                            scope=scope or ('mistakes' if mistakes_only else 'all'),
                            fmt=fmt or 'json', subject=subject, source=source)
                    safe_scope = re.sub(r'[^A-Za-z0-9_-]+', '-', scope or ('mistakes' if mistakes_only else 'all')).strip('-') or 'export'
                    filename = f'interlude-civil-{safe_scope}-{datetime.now().strftime("%Y-%m-%d")}.{ext}'
                    self.headers_for(mime, len(body), extra={
                        'Content-Disposition': f'attachment; filename="{filename}"'})
                    self.wfile.write(body)
                    return
                with self.app.civil.lock:
                    exported = self.app.civil.export_questions(
                        subject=subject, source=source, mistakes_only=mistakes_only)
            except ValueError as exc:
                return self.reply(dict(error=str(exc)), 400)
            body = json.dumps(exported, ensure_ascii=False, indent=2).encode('utf-8')
            filename = f'interlude-civil-{datetime.now().strftime("%Y-%m-%d")}.json'
            self.headers_for('application/json', len(body), extra={
                'Content-Disposition': f'attachment; filename="{filename}"'})
            self.wfile.write(body)
            return
        if path == '/topic-export':
            query = parse_qs(urlsplit(self.path).query)
            domain = (query.get('domain') or [''])[0]
            scope = (query.get('scope') or ['all'])[0]
            fmt = (query.get('format') or ['md'])[0].lower()
            try:
                with self.app.topics.lock:
                    body, mime, ext = self.app.topics.export_pack(
                        domain=domain or None, scope=scope or 'all', fmt=fmt or 'md')
            except ValueError as exc:
                return self.reply(dict(error=str(exc)), 400)
            safe_scope = re.sub(r'[^A-Za-z0-9_-]+', '-', scope or 'all').strip('-') or 'export'
            filename = f'interlude-topic-{safe_scope}-{datetime.now().strftime("%Y-%m-%d")}.{ext}'
            self.headers_for(mime, len(body), extra={
                'Content-Disposition': f'attachment; filename="{filename}"'})
            self.wfile.write(body)
            return
        if path == '/topic-spec':
            query = parse_qs(urlsplit(self.path).query)
            fmt = (query.get('format') or ['json'])[0].strip().lower()
            topic_hint = (query.get('topic') or [''])[0]
            download = (query.get('download') or ['0'])[0] in ('1', 'true', 'True')
            topics_dir = str(self.app.topics.primary_topics_dir())
            builtin_ids = tuple(sorted(self.app.topics.builtin_domain_ids()))
            if fmt in ('md', 'markdown'):
                body = topic_spec.render_spec_markdown(
                    self.app.url, topics_dir, builtin_ids).encode('utf-8')
                mime = 'text/markdown'
                filename = 'TOPIC_AGENT_SPEC.md'
            elif fmt == 'schema':
                body = json.dumps(
                    topic_spec.TOPIC_PACK_JSON_SCHEMA, ensure_ascii=False,
                    indent=2).encode('utf-8')
                mime = 'application/json'
                filename = 'topic-pack-schema.json'
            elif fmt == 'agent-brief':
                body = topic_spec.render_agent_brief(
                    self.app.url, topics_dir, topic_hint).encode('utf-8')
                mime = 'text/plain'
                filename = 'topic-agent-brief.txt'
            elif fmt == 'llm-prompt':
                body = topic_spec.render_llm_prompt(topic_hint).encode('utf-8')
                mime = 'text/plain'
                filename = 'topic-llm-prompt.txt'
            else:
                body = json.dumps(
                    self.app.get_topic_spec('json', topic_hint), ensure_ascii=False,
                    indent=2).encode('utf-8')
                mime = 'application/json'
                filename = 'topic-spec.json'
            extra = ({'Content-Disposition': f'attachment; filename="{filename}"'}
                     if download else None)
            self.headers_for(mime, len(body), extra=extra)
            self.wfile.write(body)
            return
        if path == '/':
            path = '/index.html'
        files = {'/index.html':'text/html','/app.js':'text/javascript','/style.css':'text/css','/mark.svg':'image/svg+xml','/sources.txt':'text/plain','/TOPIC_AGENT_SPEC.md':'text/markdown'}
        files.update({'/growth.js':'text/javascript','/growth.css':'text/css','/round.js':'text/javascript','/games.js':'text/javascript','/games.css':'text/css'})
        files.update({'/relax.js':'text/javascript','/plans.js':'text/javascript','/plans.css':'text/css'})
        files.update({'/civil.js':'text/javascript','/civil.css':'text/css'})
        files.update({'/topics.js':'text/javascript','/topics.css':'text/css'})
        if re.fullmatch(r'/art/[a-z0-9]+\.png',path) and (ROOT/path[1:]).is_file():
            files[path]='image/png'
        if path not in files:
            return self.reply({},404)
        body = (ROOT / path[1:]).read_bytes()
        self.headers_for(files[path], len(body))
        self.wfile.write(body)

    def events(self):
        self.headers_for("text/event-stream")
        current = -1
        try:
            while not self.app.closed.is_set():
                with self.app.cond:
                    self.app.cond.wait_for(lambda: self.app.changed != current, timeout=10)
                    version = self.app.changed
                if version != current:
                    self.wfile.write(f'data: {version}\n\n'.encode())
                    current = version
                else:
                    self.wfile.write(b': alive\n\n')
                self.wfile.flush()
        except OSError:
            return

    def do_POST(self):
        if not self.local(write=True):
            return self.reply({},403)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            path = urlsplit(self.path).path
            if path in IMPORT_ROUTES:
                limit = IMPORT_MAX_REQUEST
            elif path in ('/playlist', '/netease', '/extract-text'):
                limit = MAX_REQUEST
            elif path == '/topic-next':
                limit = 8192
            else:
                limit = 1024
            if not 0 < length <= limit:
                raise ValueError('请求大小不正确')
            data = json.loads(self.rfile.read(length))
            if self.path == '/pronounce':
                if not isinstance(data, dict):
                    raise ValueError('数据格式不正确')
                text, lang = self.app.study.pronunciation(
                    data.get('id'), data.get('mode', 'word'), data.get('exampleIndex', 0))
                try:
                    if not self.app.voice:
                        raise RuntimeError('发音服务暂时不可用')
                    mp3 = self.app.voice.mp3(text, lang)
                except (RuntimeError, OSError) as exc:
                    return self.reply(dict(error=str(exc) if isinstance(exc, RuntimeError)
                                           else '发音服务暂时不可用'), 503)
                self.headers_for('audio/mpeg', len(mp3))
                self.wfile.write(mp3)
                return
            result = self.app.apply(self.path, data)
        except topic_spec.PackValidationError as exc:
            return self.reply(dict(error=str(exc), report=exc.report), 400)
        except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
            return self.reply(dict(error=str(exc)),400)
        except sqlite3.Error:
            return self.reply(dict(error="进度写入失败，请检查磁盘空间"),503)
        self.reply(result)


class LocalServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        if not self.app.closed.is_set():
            self.app.log(None, '本地连接中断')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=4173)
    parser.add_argument('--data-dir',type=Path, default=DATA_DIR)
    parser.add_argument('--open',action='store_true')
    parser.add_argument('--background',action='store_true')
    parser.add_argument('--no-popup',action='store_true',
                        help='Run only the local web study server without Agent popup monitoring.')
    parser.add_argument('--allow-multi',action='store_true',
                        help='Allow multiple popup monitors (not recommended).')
    args = parser.parse_args()
    url = f'http://127.0.0.1:{args.port}'
    open_page = not args.background and (args.open or getattr(sys, 'frozen', False))
    if not args.no_popup and health_ok(url):
        if open_page:
            import webbrowser
            webbrowser.open(url)
        return
    mutex = None
    popup_owner = False
    if not args.no_popup:
        if args.allow_multi:
            popup_owner = True
        else:
            mutex, popup_owner = acquire_popup_mutex()
            if not popup_owner:
                # A previous instance may still be binding the port during startup.
                if wait_for_health(url, seconds=3.0):
                    if open_page:
                        import webbrowser
                        webbrowser.open(url)
                    return
                if not args.background:
                    notify_user(
                        '检测到本机已有另一个「幕间」进程在运行，已阻止重复启动桌面弹词窗口，避免重复弹窗。\n'
                        '请在任务栏右下角托盘退出旧进程，或在任务管理器结束多余的「幕间.exe」。'
                    )
                else:
                    print('WordPause: another popup owner is already running; skipping duplicate monitor.',
                          file=sys.stderr)
                return
    try:
        args.data_dir.mkdir(exist_ok=True,parents=True)
        voice = StableVoice(args.data_dir)
        with LocalServer(('127.0.0.1',args.port), Handler) as server:
            civil = CivilStore(args.data_dir/'civil.sqlite')
            app = Bridge(Study(args.data_dir/'study.sqlite'), url, voice, popup_owner=popup_owner, civil=civil)
            server.app = app
            threading.Thread(target=server.serve_forever, daemon=True).start()
            if popup_owner:
                threading.Thread(target=app.monitor, daemon=True).start()
            try:
                if args.no_popup:
                    if open_page:
                        import webbrowser
                        webbrowser.open(url)
                    print(f'WordPause web server running at {url} (no popup monitor)', flush=True)
                    while not app.closed.is_set():
                        time.sleep(0.5)
                else:
                    from desktop import run
                    run(app, open_page)
            except KeyboardInterrupt:
                pass
            finally:
                app.closed.set()
                voice.stop()
                civil.close()
                app.topics.close()
                app.notify()
                server.shutdown()
    finally:
        release_popup_mutex(mutex)


if __name__ == '__main__':
    try:
        main()
    except OSError as exc:
        if not getattr(sys, 'frozen', False):
            raise
        import ctypes
        msg = ('本地端口已被其他程序占用，请关闭占用程序或用 --port 指定端口。'
               if getattr(exc,'winerror',0) == 10048 else '无法启动，请检查本机文件和端口设置。')
        ctypes.windll.user32.MessageBoxW(0, msg, '幕间', 16)
        sys.exit(1)
