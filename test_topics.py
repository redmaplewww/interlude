"""Isolated tests for the domain micro-tutor (REQ-01..REQ-06 / TC-01..TC-08).

Every test uses :memory: or tempfile.TemporaryDirectory(). The real user data
directory under %LOCALAPPDATA%\\WordPause and port 4173 are never touched.
"""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack
from datetime import date
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication

from bridge import Bridge, Handler, LocalServer
from civil_store import CivilStore
from composer import Surface
from desktop import Desktop, gui
from study import Study
from topic_spec import (
    GOLDEN_PACK_EXAMPLE,
    PackValidationError,
    SPEC_VERSION,
    lint_topic_pack,
    render_spec_markdown,
)
from topic_store import TopicStore, format_interval, validate_pack
from topic_widget import OPTION_CORRECT, OPTION_WRONG
from watchers import Submission


def _mini_quiz(stem, answer):
    return {
        'stem': stem,
        'options': [
            {'key': 'A', 'text': '迷你选项甲'},
            {'key': 'B', 'text': '迷你选项乙'},
            {'key': 'C', 'text': '迷你选项丙'},
        ],
        'answer': answer,
        'explain': '解析：' + stem,
    }


def _mini_pack(domain_id='rag-mini', name='RAG 微课'):
    cards = []
    for order in (1, 2):
        cards.append({
            'id': f'{domain_id}:{order:02d}',
            'domain': domain_id,
            'module_id': 'r1',
            'order': order,
            'code': f'{order:02d}/02',
            'title': f'迷你卡 {order}',
            'summary': '迷你导学正文',
            'gotcha': '迷你避坑提醒',
            'keywords': [
                {'term': '检索', 'def': '召回相关文档'},
                {'term': '重排', 'def': '精排候选结果'},
            ],
            'quiz_a': _mini_quiz(f'A卷题干 {order}', 'A'),
            'quiz_b': _mini_quiz(f'B卷题干 {order}', 'B'),
        })
    return {
        'version': 1,
        'domains': [{
            'id': domain_id,
            'name': name,
            'tagline': '迷你扩展方向',
            'modules': [{
                'id': 'r1', 'name': '检索基础', 'short_name': '检索',
                'order': 1, 'summary': '迷你模块',
            }],
            'cards': cards,
        }],
    }


def _golden_for_domain(domain_id, name):
    pack = copy.deepcopy(GOLDEN_PACK_EXAMPLE)
    domain = pack['domains'][0]
    old_id = domain['id']
    domain['id'] = domain_id
    domain['name'] = name
    for card in domain['cards']:
        card['domain'] = domain_id
        card['id'] = card['id'].replace(old_id + ':', domain_id + ':')
        card['related_ids'] = [
            rid.replace(old_id + ':', domain_id + ':')
            for rid in card['related_ids']
        ]
    return pack


class _ProbeStub:
    caption = 'synthetic'

    def select(self, probe):
        self.job = probe
        if probe:
            view = Surface((100, 620, 850, 680), (1,), self.caption, True)
            self.result = probe, view, {j: self.caption for j in probe.jobs}, time.monotonic()
        return probe


class TopicStoreTests(unittest.TestCase):
    """TC-01..TC-04: pack loading, persistence, scheduling and edge cases."""

    def test_tc01_pack_loading_validation_and_extension_discovery(self):
        store = TopicStore(':memory:')
        self.addCleanup(store.close)

        self.assertIn('agent-dev', store.domains)
        domain = store.domains['agent-dev']
        self.assertEqual(len(domain['modules']), 6)
        self.assertEqual(len(domain['cards']), 24)
        self.assertEqual({did: len(item['cards']) for did, item in store.domains.items()},
                         {'agent-dev': 24, 'rag-systems': 16, 'prompt-context': 16})
        self.assertEqual(sum(len(item['cards']) for item in store.domains.values()), 56)
        for raw_domain in store.domains.values():
            for raw in raw_domain['cards']:
                example = raw.get('example') or {}
                self.assertTrue(example.get('bad'), raw['id'])
                self.assertTrue(example.get('good'), raw['id'])
                self.assertTrue(raw.get('related_ids'), raw['id'])
                for quiz in (raw['quiz_a'], raw['quiz_b']):
                    self.assertNotIn('A卷', quiz['stem'], raw['id'])
                    self.assertNotIn('B卷', quiz['stem'], raw['id'])
        for card in domain['cards']:
            quiz_a, quiz_b = card['quiz_a'], card['quiz_b']
            self.assertNotEqual(quiz_a['stem'], quiz_b['stem'], card['id'])
            for quiz in (quiz_a, quiz_b):
                self.assertTrue(2 <= len(quiz['options']) <= 4, card['id'])
                keys = [opt['key'] for opt in quiz['options']]
                self.assertIn(quiz['answer'], keys, card['id'])

        with self.assertRaises(ValueError):
            validate_pack({'domains': [{'id': 'bad', 'name': 'Bad'}]})
        with self.assertRaises(ValueError):
            validate_pack('not-a-pack')
        with self.assertRaises(ValueError):
            validate_pack({'domains': []})

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            extra = root / 'extra_topics'
            extra.mkdir()
            (extra / 'rag-mini.json').write_text(
                json.dumps(_mini_pack(), ensure_ascii=False), encoding='utf-8')
            (extra / 'broken.json').write_text('{"domains": [ broken', encoding='utf-8')

            store2 = TopicStore(root / 'topics.sqlite', extra_dirs=[extra])
            try:
                self.assertEqual(set(store2.domains),
                                 {'agent-dev', 'rag-mini', 'rag-systems', 'prompt-context'})
                self.assertEqual(len(store2.domains), 4)
                self.assertEqual(len(store2.domains['agent-dev']['cards']), 24)
                extra_cards = store2.list_cards(domain='rag-mini')['items']
                self.assertEqual(len(extra_cards), 2)
                self.assertEqual([c['id'] for c in extra_cards],
                                 ['rag-mini:01', 'rag-mini:02'])
            finally:
                store2.close()

    def test_tc02_sqlite_persistence_prefs_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            extra = root / 'extra_topics'
            extra.mkdir()
            (extra / 'rag-mini.json').write_text(
                json.dumps(_mini_pack(), ensure_ascii=False), encoding='utf-8')
            db_path = root / 'topics.sqlite'

            store1 = TopicStore(db_path, extra_dirs=[extra])
            try:
                self.assertEqual(store1.get_prefs(),
                                 {'domain': 'agent-dev', 'moduleFilter': 'all', 'dailyGoal': 5})
                mode = store1.db.execute('PRAGMA journal_mode').fetchone()[0]
                self.assertEqual(str(mode).lower(), 'wal')
                saved = store1.update_prefs(domain='agent-dev', module_filter='m2-tools',
                                            daily_goal=12)
                self.assertEqual(saved,
                                 {'domain': 'agent-dev', 'moduleFilter': 'm2-tools',
                                  'dailyGoal': 12})
                with self.assertRaises(ValueError):
                    store1.update_prefs(domain='non-existent')
                with self.assertRaises(ValueError):
                    store1.update_prefs(daily_goal=0)
                with self.assertRaises(ValueError):
                    store1.update_prefs(daily_goal=99)
                with self.assertRaises(ValueError):
                    store1.update_prefs(module_filter='no-such-module')
                self.assertEqual(store1.get_prefs(),
                                 {'domain': 'agent-dev', 'moduleFilter': 'm2-tools',
                                  'dailyGoal': 12})
            finally:
                store1.close()

            store2 = TopicStore(db_path, extra_dirs=[extra])
            try:
                self.assertEqual(store2.get_prefs(),
                                 {'domain': 'agent-dev', 'moduleFilter': 'm2-tools',
                                  'dailyGoal': 12})
                switched = store2.update_prefs(domain='rag-mini')
                self.assertEqual(switched,
                                 {'domain': 'rag-mini', 'moduleFilter': 'all',
                                  'dailyGoal': 12})
            finally:
                store2.close()

    def test_tc03_selection_priority_ab_variants_and_fsrs(self):
        store = TopicStore(':memory:')
        self.addCleanup(store.close)
        now = 1_700_000_000

        first = store.get_next_card(now=now)
        card = first['card']
        self.assertIsNotNone(card)
        self.assertEqual(card['id'], 'agent-dev:01')
        self.assertEqual(card['stageMode'], 'guide')
        self.assertEqual(card['variant'], 'A')
        self.assertFalse(card['ahead'])
        self.assertEqual(card['order'], 1)
        self.assertEqual(card['code'], '01/24')
        self.assertEqual(card['activeQuiz']['stem'], card['quizA']['stem'])
        self.assertEqual(len(card['intervals']), 3)
        self.assertEqual(len(card['intervalLabels']), 3)
        self.assertIn('summary', first)

        second = store.get_next_card(exclude_id=card['id'], now=now)['card']
        self.assertEqual(second['id'], 'agent-dev:02')
        self.assertEqual(second['stageMode'], 'guide')
        by_id = store.get_next_card(card_id='agent-dev:02', now=now)['card']
        self.assertEqual(by_id['id'], 'agent-dev:02')

        res = store.review_card(card['id'], 'known',
                                chosen=card['quizA']['answer'], variant='A', now=now)
        self.assertTrue(res['isCorrect'])
        self.assertGreaterEqual(res['delaySeconds'], 86400)
        self.assertEqual(res['card']['reviews'], 1)
        self.assertEqual(res['card']['quizCursor'], 1)
        self.assertEqual(res['card']['lapses'], 0)
        self.assertGreater(res['card']['due'], now)

        nxt = store.get_next_card(auto_only=True, now=now + 100)['card']
        self.assertEqual(nxt['id'], 'agent-dev:02')
        self.assertEqual(nxt['stageMode'], 'guide')

        due = now + res['delaySeconds']
        review = store.get_next_card(auto_only=True, now=due + 10)['card']
        self.assertEqual(review['id'], 'agent-dev:01')
        self.assertEqual(review['stageMode'], 'review')
        self.assertEqual(review['variant'], 'B')
        self.assertFalse(review['ahead'])
        self.assertEqual(review['activeQuiz']['stem'], card['quizB']['stem'])

        res2 = store.review_card('agent-dev:01', 'good',
                                 chosen=card['quizB']['answer'], variant='B', now=due + 10)
        self.assertTrue(res2['isCorrect'])
        self.assertEqual(res2['card']['reviews'], 2)
        self.assertEqual(res2['card']['quizCursor'], 2)
        due2 = due + 10 + res2['delaySeconds']
        third = store.get_next_card(auto_only=True, now=due2 + 10)['card']
        self.assertEqual(third['id'], 'agent-dev:01')
        self.assertEqual(third['stageMode'], 'review')
        self.assertEqual(third['variant'], 'A')
        self.assertEqual(third['activeQuiz']['stem'], card['quizA']['stem'])

        again = store.review_card('agent-dev:02', 'again',
                                  chosen=card['quizA']['answer'], variant='A', now=now)
        self.assertEqual(again['card']['reviews'], 1)
        self.assertEqual(again['card']['lapses'], 1)
        self.assertTrue(540 <= again['delaySeconds'] <= 660)
        again2 = store.review_card('agent-dev:02', 'again', chosen='', variant='A',
                                   now=now + again['delaySeconds'] + 5)
        self.assertEqual(again2['card']['reviews'], 2)
        self.assertEqual(again2['card']['lapses'], 2)
        self.assertTrue(540 <= again2['delaySeconds'] <= 1200)

        wrong = store.review_card('agent-dev:03', 'known', chosen='Z',
                                  variant='A', now=now)
        self.assertFalse(wrong['isCorrect'])
        with self.assertRaises(ValueError):
            store.review_card('agent-dev:01', 'excellent', now=now)

        self.assertEqual(format_interval(600), '10分钟')
        self.assertEqual(format_interval(3600), '1小时')
        self.assertEqual(format_interval(86400), '1天')

    def test_tc04_auto_only_reserved_mastered_and_reset(self):
        now = 1_700_000_000
        store = TopicStore(':memory:')
        self.addCleanup(store.close)

        reserved = store.get_next_card(
            reserved={'agent-dev:01', 'topic:agent-dev:02'}, now=now)['card']
        self.assertEqual(reserved['id'], 'agent-dev:03')
        blocked = store.get_next_card(
            card_id='agent-dev:01', reserved={'topic:agent-dev:01'}, now=now)['card']
        self.assertIsNone(blocked)

        store.set_mastered('agent-dev:01', True)
        self.assertEqual(store.get_next_card(auto_only=True, now=now)['card']['id'],
                         'agent-dev:02')
        for raw in store.domains['agent-dev']['cards']:
            store.set_mastered(raw['id'], True)
        self.assertIsNone(store.get_next_card(auto_only=True, now=now)['card'])
        self.assertIsNone(store.get_next_card(auto_only=False, now=now)['card'])
        self.assertFalse(store.has_available(now=now))

        restored = store.set_mastered('agent-dev:01', False)
        self.assertFalse(restored['card']['mastered'])
        nxt = store.get_next_card(auto_only=True, now=now)['card']
        self.assertEqual(nxt['id'], 'agent-dev:01')
        self.assertEqual(nxt['stageMode'], 'guide')
        self.assertEqual(nxt['variant'], 'A')

        store2 = TopicStore(':memory:')
        self.addCleanup(store2.close)
        for raw in store2.domains['agent-dev']['cards']:
            store2.review_card(raw['id'], 'known',
                               chosen=raw['quiz_a']['answer'], now=now)
        self.assertIsNone(store2.get_next_card(auto_only=True, now=now + 10)['card'])
        self.assertFalse(store2.has_available(now=now + 10))

        ahead = store2.get_next_card(auto_only=False, now=now + 10)['card']
        self.assertIsNotNone(ahead)
        self.assertTrue(ahead['ahead'])
        self.assertEqual(ahead['stageMode'], 'review')
        self.assertEqual(ahead['id'], 'agent-dev:01')

        starred = store2.toggle_star('agent-dev:01')
        self.assertTrue(starred['starred'])
        unstar = store2.toggle_star('agent-dev:01')
        self.assertFalse(unstar['starred'])

        reset = store2.reset_card('agent-dev:01')
        self.assertEqual(reset['card']['reviews'], 0)
        self.assertEqual(reset['card']['due'], 0)
        self.assertEqual(reset['card']['quizCursor'], 0)
        self.assertFalse(reset['card']['mastered'])
        self.assertEqual(reset['card']['stageMode'], 'guide')
        fresh = store2.get_next_card(auto_only=True, now=now + 20)['card']
        self.assertEqual(fresh['id'], 'agent-dev:01')
        self.assertEqual(fresh['stageMode'], 'guide')
        self.assertEqual(fresh['variant'], 'A')

    def test_tc_r1_01_builtin_domains_and_dedup_today_total(self):
        store = TopicStore(':memory:')
        self.addCleanup(store.close)
        counts = {did: len(domain['cards']) for did, domain in store.domains.items()}
        self.assertEqual(counts.get('agent-dev'), 24)
        self.assertEqual(counts.get('rag-systems'), 16)
        self.assertEqual(counts.get('prompt-context'), 16)
        self.assertEqual(sum(counts.values()), 56)

        now = 1_700_000_000
        card = store.get_next_card(now=now)['card']
        self.assertEqual(card['id'], 'agent-dev:01')
        for _ in range(5):
            res = store.review_card(card['id'], 'known',
                                    chosen=card['quizA']['answer'], now=now)
            self.assertEqual(res['summary']['todayTotal'], 1)
        state = store.get_state(now=now)
        self.assertEqual(state['summary']['todayTotal'], 1)
        self.assertEqual(state['summary']['todayLearned'], 1)
        self.assertEqual(state['summary']['todayReviews'], 4)


class TopicBridgeAndDesktopTests(unittest.TestCase):
    """TC-05..TC-08: training relay, HTTP API, GUI geometry and lifecycle."""

    def setUp(self):
        self.study = Study(':memory:')
        self.civil = CivilStore(':memory:')
        self.topics = TopicStore(':memory:')
        self.qt = QApplication.instance() or QApplication([])
        self.app = Bridge(self.study, 'http://127.0.0.1', civil=self.civil, topics=self.topics)
        self.host = 9123
        self.addCleanup(self.topics.close)
        self.addCleanup(self.civil.close)
        self.addCleanup(self.study.db.close)

    def _make_desktop(self):
        d = Desktop(self.app)
        d.timer.stop()
        d.card.move(-8000, -8000)
        self.addCleanup(d.tray.hide)
        self.addCleanup(d.card.hide)
        self.addCleanup(d.timer.stop)
        return d

    def _open_gui(self):
        stack = ExitStack()
        stack.enter_context(patch('desktop.Locator', _ProbeStub))
        stack.enter_context(patch('desktop.QSystemTrayIcon.show'))
        stack.enter_context(patch.object(gui, 'IsWindow', return_value=True))
        stack.enter_context(patch.object(gui, 'GetWindowLong', return_value=0))
        fg = stack.enter_context(
            patch.object(gui, 'GetForegroundWindow', return_value=self.host))
        stack.enter_context(patch.object(gui, 'IsIconic', return_value=False))
        stack.enter_context(patch.object(gui, 'SetWindowLong'))
        stack.enter_context(patch.object(gui, 'GetWindow', return_value=self.host))
        stack.enter_context(patch.object(Desktop, 'position', return_value=True))
        self.addCleanup(stack.close)
        return fg

    @staticmethod
    def _req(port, method, path, body=None):
        conn = HTTPConnection('127.0.0.1', port, timeout=5)
        headers = {'Host': f'127.0.0.1:{port}'}
        payload = None
        if body is not None:
            headers['Content-Type'] = 'application/json'
            headers['X-Word-Pause'] = '1'
            payload = json.dumps(body).encode('utf-8')
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp.status, raw

    def _clear_today_calendar(self):
        today = date.today().isoformat()
        content = json.dumps({'starts': {}, 'extra': []})
        with self.study.db:
            self.study.db.execute(
                'INSERT OR REPLACE INTO course_settings VALUES(?,?)', (today, content))
            self.study.db.execute(
                'UPDATE course_limits SET rounds=0 WHERE day=?', (today,))

    # ------------------------------------------------------------------ TC-05
    def test_tc05_training_topic_mode_and_topic_after_relay(self):
        t = self.app.training
        base = dict(t.config)

        t.configure(dict(base, mode='topic'))
        self.assertEqual(t.config['mode'], 'topic')
        self.assertIs(t.pick('agy', True), False)
        self.assertIs(t.pick('agy', False), False)

        t.configure(dict(base, mode='plan', wordsAfter=False, topicAfter=True,
                         relaxAfter=False, frequency='once'))
        self._clear_today_calendar()
        self.assertIsNone(t.calendar.current())
        self.assertEqual(t.after(False, has_topic=True), 'topic')
        self.assertEqual(t.after(True, has_topic=True), 'topic')
        self.assertIs(t.pick('agy', False, has_topic=True), False)
        self.assertIs(t.pick('agy', True, has_topic=True), False)
        self.assertEqual(t.after(False, has_topic=False), 'end')
        self.assertIs(t.pick('agy', False, has_topic=False), False)

        t.configure(dict(t.config, relaxAfter=True))
        self.assertEqual(t.after(False, has_topic=False), 'relax')

        t.configure(dict(t.config, wordsAfter=True, topicAfter=True, relaxAfter=False))
        self.assertEqual(t.after(True, has_topic=True), 'word')
        self.assertIsNone(t.pick('agy', True, has_topic=True))
        self.assertEqual(t.after(False, has_topic=True), 'topic')
        # Legacy two-argument calls keep their exact prior semantics.
        self.assertIsNone(t.pick('agy', True))
        self.assertIs(t.pick('agy', False), False)

        t.configure(dict(t.config, wordsAfter=False, topicAfter=False, relaxAfter=False))
        self.assertEqual(t.after(False, has_topic=True), 'end')
        self.assertIs(t.pick('agy', False, has_topic=True), False)
        stats = t.stats(has_topic=True)
        self.assertEqual(stats['after'], 'end')
        self.assertEqual(t.stats(has_topic=False)['after'], 'end')

        t.configure(dict(t.config, mode='words'))
        self.assertIsNone(t.pick('agy', False))
        t.configure(dict(t.config, mode='civil'))
        self.assertIs(t.pick('agy', False), False)
        t.configure(dict(t.config, mode='games', pool=['grid'], frequency='once'))
        spec = t.pick('agy', False)
        self.assertIsInstance(spec, dict)
        self.assertEqual(spec.get('game'), 'grid')

        t.configure(dict(base, mode='plan', wordsAfter=False, topicAfter=True,
                         relaxAfter=False, frequency='once'))
        self._clear_today_calendar()
        self.assertEqual(t.stats(has_topic=True)['after'], 'topic')
        self.assertEqual(t.stats(has_topic=False)['after'], 'end')

    # ------------------------------------------------------------------ TC-06
    def test_tc06_http_routes_offer_mutex_and_static_assets(self):
        server = LocalServer(('127.0.0.1', 0), Handler)
        port = server.server_address[1]
        old_url, old_port = self.app.url, self.app.port
        self.app.url = f'http://127.0.0.1:{port}'
        self.app.port = port
        server.app = self.app
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            st, raw = self._req(port, 'GET', '/status')
            self.assertEqual(st, 200)
            bridge = json.loads(raw)['bridge']
            self.assertIn('popupTopic', bridge)
            self.assertIn('requestTopic', bridge)
            self.assertFalse(bridge['popupTopic'])
            self.assertFalse(bridge['requestTopic'])

            st, raw = self._req(port, 'POST', '/topic-state', {})
            self.assertEqual(st, 200)
            state = json.loads(raw)
            self.assertEqual(state['prefs']['domain'], 'agent-dev')
            self.assertEqual(len(state['domains']), 3)
            self.assertEqual(len(state['modules']), 6)
            self.assertEqual(state['summary']['total'], 24)

            st, raw = self._req(port, 'POST', '/topic-next', {})
            self.assertEqual(st, 200)
            nxt = json.loads(raw)
            first = nxt['card']
            self.assertEqual(first['id'], 'agent-dev:01')
            self.assertEqual(first['stageMode'], 'guide')
            self.assertEqual(first['variant'], 'A')
            self.assertEqual(nxt['summary']['unseen'], 24)

            st, raw = self._req(port, 'POST', '/topic-cards', {'filter': 'all'})
            self.assertEqual(st, 200)
            cards = json.loads(raw)
            self.assertEqual(cards['total'], 24)
            self.assertEqual(len(cards['items']), 24)

            st, raw = self._req(port, 'POST', '/topic-review', {
                'cardId': 'agent-dev:01',
                'grade': 'good',
                'chosen': first['quizA']['answer'],
                'variant': 'A',
                'elapsedMs': 900,
            })
            self.assertEqual(st, 200)
            review = json.loads(raw)
            self.assertTrue(review['isCorrect'])
            self.assertEqual(review['card']['reviews'], 1)
            self.assertGreaterEqual(review['delaySeconds'], 600)
            self.assertGreaterEqual(review['summary']['todayTotal'], 1)

            st, raw = self._req(port, 'POST', '/topic-review', {
                'cardId': 'agent-dev:02', 'grade': 'excellent'})
            self.assertEqual(st, 400)

            st, raw = self._req(port, 'POST', '/topic-star', {'cardId': 'agent-dev:01'})
            self.assertEqual(st, 200)
            starred = json.loads(raw)
            self.assertEqual(starred['cardId'], 'agent-dev:01')
            self.assertTrue(starred['starred'])

            st, raw = self._req(port, 'POST', '/topic-master', {
                'cardId': 'agent-dev:01', 'mastered': True})
            self.assertEqual(st, 200)
            mastered = json.loads(raw)
            self.assertTrue(mastered['card']['mastered'])
            self.assertGreaterEqual(mastered['summary']['mastered'], 1)

            st, raw = self._req(port, 'POST', '/topic-prefs', {'dailyGoal': 7})
            self.assertEqual(st, 200)
            pref = json.loads(raw)
            self.assertEqual(pref['prefs']['dailyGoal'], 7)
            self.assertEqual(pref['state']['prefs']['dailyGoal'], 7)

            st, raw = self._req(port, 'POST', '/topic-cards', {'filter': 'mastered'})
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)['total'], 1)

            for asset in ('/topics.js', '/topics.css'):
                st, raw = self._req(port, 'GET', asset)
                self.assertEqual(st, 200, asset)
                self.assertGreater(len(raw), 0, asset)

            # /offer mutual exclusion: topic vs civil / game both rejected with 400.
            for body in (
                {'source': 'agy', 'topic': True, 'civil': True},
                {'source': 'agy', 'topic': True, 'game': 'grid'},
            ):
                st, raw = self._req(port, 'POST', '/offer', body)
                self.assertEqual(st, 400, body)
                self.assertIn('error', json.loads(raw))

            self.app.sources['agy'] = dict(state='working', count=1, kind='synthetic')
            st, raw = self._req(port, 'POST', '/offer', {
                'source': 'agy', 'topic': True, 'topicCardId': 'agent-dev:05'})
            self.assertEqual(st, 200)
            st, raw = self._req(port, 'GET', '/status')
            self.assertTrue(json.loads(raw)['bridge']['requestTopic'])
            self.assertTrue(self.app.request_topic)
            self.assertEqual(self.app.request_topic_card, 'agent-dev:05')

            st, raw = self._req(port, 'POST', '/offer', {'source': None, 'topic': False})
            self.assertEqual(st, 200)
            st, raw = self._req(port, 'GET', '/status')
            self.assertFalse(json.loads(raw)['bridge']['requestTopic'])
            self.assertIsNone(self.app.request_topic_card)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            self.app.url, self.app.port = old_url, old_port

    # ------------------------------------------------------------------ TC-07
    def test_tc07_topic_panel_geometry_and_interaction_all_24_cards(self):
        fg = self._open_gui()  # noqa: F841 - keeps GUI patches alive
        d = self._make_desktop()
        d.card.show()
        QApplication.processEvents()

        now = 1_700_000_000
        items = self.topics.list_cards(domain='agent-dev', now=now)['items']
        self.assertEqual(len(items), 24)

        for item in items:
            cid = item['id']
            d.card.load({'id': 'topic:' + cid, 'topic': True,
                         'item': item, 'source': 'agy'}, 'agy', False)
            QApplication.processEvents()
            panel = d.card.topic_panel
            self.assertIsNotNone(panel, cid)
            self.assertEqual(panel.objectName(), 'paper', cid)
            self.assertEqual(d.card.width(), 462, cid)
            self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
            self.assertLessEqual(panel.height(), 424, cid)
            self.assertTrue(panel.guide_box.isVisible(), cid)
            self.assertFalse(panel.quiz_box.isVisible(), cid)
            self.assertTrue(bool(panel.close_btn.property('wordpauseCloseBtn')), cid)

            buttons = [
                panel.star, panel.open_btn, panel.close_btn, panel.master_btn,
                panel.quiz_btn, panel.back_btn, *panel.grade_buttons.values(),
                *panel.kw_buttons, *panel.option_buttons.values(),
            ]
            self.assertGreaterEqual(len(panel.kw_buttons), 1, cid)
            self.assertGreaterEqual(len(panel.option_buttons), 2, cid)
            for btn in buttons:
                self.assertEqual(btn.focusPolicy(), Qt.NoFocus, cid)

            # Expand the first keyword capsule -> inline drawer stays inside the height line.
            panel.kw_buttons[0].click()
            QApplication.processEvents()
            self.assertTrue(panel.drawer.isVisible(), cid)
            self.assertFalse(panel.drawer.isHidden(), cid)
            self.assertIn('：', panel.drawer.text(), cid)
            self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
            self.assertLessEqual(panel.height(), 424, cid)

            # Switch to the quiz face inside the same frame.
            panel.quiz_btn.click()
            QApplication.processEvents()
            self.assertFalse(panel.guide_box.isVisible(), cid)
            self.assertTrue(panel.quiz_box.isVisible(), cid)
            self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
            self.assertLessEqual(panel.height(), 424, cid)

            # Review-mode cards can still peek back at the guide face before answering.
            if cid == 'agent-dev:01':
                panel.back_btn.click()
                QApplication.processEvents()
                self.assertTrue(panel.guide_box.isVisible(), cid)
                self.assertEqual(panel.quiz_btn.text(), '返回题目 →', cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                panel.quiz_btn.click()
                QApplication.processEvents()
                self.assertTrue(panel.quiz_box.isVisible(), cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)

            quiz = item['activeQuiz']
            self.assertEqual(len(quiz['options']), 3, cid)
            answer = str(quiz['answer']).strip()
            wrong = next(opt['key'] for opt in quiz['options']
                         if str(opt['key']).strip() != answer)
            panel.option_buttons[wrong].click()
            QApplication.processEvents()

            visible = [k for k, btn in panel.option_buttons.items() if btn.isVisible()]
            self.assertEqual(len(visible), 2, cid)
            self.assertEqual(set(visible), {wrong, answer}, cid)
            self.assertEqual(panel.option_buttons[answer].styleSheet(), OPTION_CORRECT)
            self.assertEqual(panel.option_buttons[wrong].styleSheet(), OPTION_WRONG)
            self.assertTrue(panel.feedback.isVisible(), cid)
            self.assertTrue(panel.fsrs_box.isVisible(), cid)
            self.assertEqual(len(panel.grade_buttons), 3, cid)
            for btn in panel.grade_buttons.values():
                self.assertTrue(btn.isVisible(), cid)
                self.assertIn('\n', btn.text(), cid)
            self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
            self.assertLessEqual(panel.height(), 424, cid)

    def test_tc07_review_card_opens_quiz_and_can_peek_guide(self):
        now = 1_700_000_000
        first = self.topics.get_next_card(now=now)['card']
        res = self.topics.review_card(first['id'], 'known',
                                      chosen=first['quizA']['answer'], now=now)
        review = self.topics.get_next_card(
            auto_only=True, now=now + res['delaySeconds'] + 10)['card']
        self.assertEqual(review['stageMode'], 'review')
        self.assertEqual(review['variant'], 'B')

        self._open_gui()
        d = self._make_desktop()
        d.card.show()
        QApplication.processEvents()
        d.card.load({'id': 'topic:' + review['id'], 'topic': True,
                     'item': review, 'source': 'agy'}, 'agy', False)
        QApplication.processEvents()
        panel = d.card.topic_panel
        self.assertIsNotNone(panel)
        self.assertEqual(panel.stage, 'quiz')
        self.assertFalse(panel.guide_box.isVisible())
        self.assertTrue(panel.quiz_box.isVisible())
        self.assertTrue(panel.back_btn.isVisible())
        self.assertTrue(panel.return_to_quiz)
        self.assertEqual(panel.quiz_btn.text(), '返回题目 →')
        self.assertEqual(panel.stem.text(), review['quizB']['stem'])
        self.assertLessEqual(d.card.sizeHint().height(), 455)
        self.assertLessEqual(panel.height(), 424)

        panel.back_btn.click()
        QApplication.processEvents()
        self.assertTrue(panel.guide_box.isVisible())
        self.assertFalse(panel.quiz_box.isVisible())
        self.assertEqual(panel.quiz_btn.text(), '返回题目 →')
        self.assertLessEqual(d.card.sizeHint().height(), 455)
        self.assertLessEqual(panel.height(), 424)

        panel.quiz_btn.click()
        QApplication.processEvents()
        self.assertTrue(panel.quiz_box.isVisible())
        self.assertFalse(panel.guide_box.isVisible())
        self.assertEqual(panel.stage, 'quiz')
        self.assertLessEqual(d.card.sizeHint().height(), 455)

    # ------------------------------------------------------------------ TC-08
    def test_tc08_desktop_topic_suspend_restore_and_rate_dismiss(self):
        self.app.training.configure(dict(self.app.training.config,
                                         mode='topic', frequency='once'))
        ev = Submission('agy', ('s1', 't1'), 's1', time.time())
        fg = self._open_gui()
        d = self._make_desktop()
        self.app.windows = {self.host: 'agy'}
        self.app.sources['agy'] = dict(state='working', count=2, kind='synthetic')
        self.app.turns['agy'] = {ev.key}
        self.app.offer = (self.host, ev)

        d.refresh()
        self.assertTrue(d.card.isVisible())
        panel = d.card.topic_panel
        self.assertIsNotNone(panel)
        self.assertTrue(panel.isVisible())
        self.assertTrue(self.app.popup_topic)
        self.assertEqual(panel.card['id'], 'agent-dev:01')

        panel.toggle_kw(0)
        panel.enter_quiz()
        self.assertEqual(panel.stage, 'quiz')
        self.assertEqual(panel.active_kw, 0)

        # Switch to another Agent window: Desktop.suspend() keeps the in-flight card state.
        self.app.windows = {self.host: 'agy', 7777: 'zcode'}
        self.app.sources['zcode'] = dict(state='working', count=1, kind='synthetic')
        fg.return_value = 7777
        d.refresh()
        self.assertIsNone(d.target)
        self.assertFalse(d.card.isVisible())
        self.assertFalse(self.app.popup_topic)
        self.assertEqual(len(d.pending), 1)
        stored = next(iter(d.pending.values()))
        self.assertEqual(stored.topic_state,
                         {'stage': 'quiz', 'active_kw': 0, 'chosen': None})

        # Switch back to the host window: state resumes on the quiz face with drawer index kept.
        fg.return_value = self.host
        d.refresh()
        self.assertTrue(d.card.isVisible())
        self.assertTrue(self.app.popup_topic)
        self.assertEqual(panel.stage, 'quiz')
        self.assertEqual(panel.active_kw, 0)
        self.assertFalse(panel.guide_box.isVisible())
        self.assertTrue(panel.quiz_box.isVisible())

        # Rating "拿捏" persists reviews=1 and, with frequency='once' plus more cards
        # available, stays open on the compact completion bar until collapsed.
        panel.grade_buttons['known'].click()
        QApplication.processEvents()
        self.assertTrue(d.card.isVisible())
        self.assertTrue(panel.done_box.isVisible())
        self.assertEqual(panel.continue_btn.text(), '继续下一节 →')
        self.assertEqual(panel.collapse_btn.text(), '收起 (3s)')
        panel.collapse_btn.click()
        QApplication.processEvents()
        self.assertFalse(d.card.isVisible())
        self.assertFalse(d.pending)
        self.assertFalse(self.app.popup_topic)
        items = self.topics.list_cards(domain='agent-dev')['items']
        card1 = next(c for c in items if c['id'] == 'agent-dev:01')
        self.assertEqual(card1['reviews'], 1)

    def test_tc08_plan_topic_after_relays_into_topic_panel(self):
        self.app.training.configure(dict(self.app.training.config,
                                         mode='plan', wordsAfter=False,
                                         topicAfter=True, relaxAfter=False,
                                         frequency='once'))
        self._clear_today_calendar()
        self.assertIsNone(self.app.training.calendar.current())

        ev = Submission('agy', ('s2', 't2'), 's2', time.time())
        self._open_gui()
        d = self._make_desktop()
        self.app.windows = {self.host: 'agy'}
        self.app.sources['agy'] = dict(state='working', count=1, kind='synthetic')
        self.app.turns['agy'] = {ev.key}
        self.app.offer = (self.host, ev)

        d.refresh()
        self.assertTrue(d.card.isVisible())
        self.assertIsNotNone(d.card.topic_panel)
        self.assertTrue(self.app.popup_topic)
        self.assertEqual(d.card.topic_panel.card['id'], 'agent-dev:01')
        self.assertEqual(self.app.training.after(bool(self.study.next_card()),
                                                 has_topic=True), 'topic')

    def test_tc08_plan_topic_count_continues_via_schedule_more(self):
        self.app.training.configure(dict(self.app.training.config,
                                         mode='plan', wordsAfter=False,
                                         topicAfter=True, relaxAfter=False,
                                         frequency='count', perTask=2, gapSeconds=2))
        self._clear_today_calendar()
        self.assertIsNone(self.app.training.calendar.current())

        ev = Submission('agy', ('s4', 't4'), 's4', time.time())
        self._open_gui()
        d = self._make_desktop()
        self.app.windows = {self.host: 'agy'}
        self.app.sources['agy'] = dict(state='working', count=1, kind='synthetic')
        self.app.turns['agy'] = {ev.key}
        self.app.offer = (self.host, ev)

        d.refresh()
        self.assertTrue(d.card.isVisible())
        panel = d.card.topic_panel
        self.assertIsNotNone(panel)
        self.assertEqual(panel.card['id'], 'agent-dev:01')
        self.assertTrue(self.app.training.more(1))

        panel.enter_quiz()
        quiz = panel.card['activeQuiz']
        panel.option_buttons[quiz['answer']].click()
        QApplication.processEvents()
        panel.grade_buttons['known'].click()
        QApplication.processEvents()

        # frequency='count' perTask=2: first rating schedules a follow-up via schedule_more().
        self.assertFalse(d.card.isVisible())
        self.assertFalse(self.app.popup_topic)
        self.assertEqual(len(d.pending), 1)
        entry = next(iter(d.pending.values()))
        self.assertIsNone(entry.card)
        self.assertEqual(entry.shown, 1)
        self.assertGreater(entry.due, time.monotonic() - 1)

        entry.due = time.monotonic() - 1.0
        d.refresh()
        QApplication.processEvents()
        self.assertTrue(d.card.isVisible())
        self.assertTrue(self.app.popup_topic)
        self.assertEqual(panel.card['id'], 'agent-dev:02')
        self.assertTrue(panel.guide_box.isVisible())
        items = self.topics.list_cards(domain='agent-dev')['items']
        card1 = next(c for c in items if c['id'] == 'agent-dev:01')
        self.assertEqual(card1['reviews'], 1)

    def test_tc08_manual_offer_pushes_requested_topic_card(self):
        self._open_gui()
        d = self._make_desktop()
        self.app.windows = {self.host: 'agy'}
        self.app.sources['agy'] = dict(state='working', count=1, kind='synthetic')
        self.app.turns['agy'] = set()

        self.app.apply('/offer', {
            'source': 'agy', 'topic': True, 'topicCardId': 'agent-dev:05'})
        self.assertTrue(self.app.request_topic)
        self.assertEqual(self.app.request_topic_card, 'agent-dev:05')

        d.refresh()
        self.assertTrue(d.card.isVisible())
        self.assertIsNotNone(d.card.topic_panel)
        self.assertTrue(self.app.popup_topic)
        self.assertEqual(d.card.topic_panel.card['id'], 'agent-dev:05')
        self.assertFalse(self.app.request_topic)
        self.assertIsNone(self.app.request_topic_card)

    # ------------------------------------------------------------------ TC-R1-02
    def test_tc_r1_02_topic_next_exclude_ids_prev_next_and_mastered_explicit(self):
        server = LocalServer(('127.0.0.1', 0), Handler)
        port = server.server_address[1]
        old_url, old_port = self.app.url, self.app.port
        self.app.url = f'http://127.0.0.1:{port}'
        self.app.port = port
        server.app = self.app
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            seen = []
            excludes = []
            for _ in range(24):
                st, raw = self._req(port, 'POST', '/topic-next', {'excludeIds': list(excludes)})
                self.assertEqual(st, 200)
                payload = json.loads(raw)
                card = payload['card']
                self.assertIsNotNone(card)
                seen.append(card['id'])
                number = int(card['id'].split(':')[1])
                self.assertEqual(card['prevId'], '' if number == 1 else f'agent-dev:{number - 1:02d}')
                self.assertEqual(card['nextId'], '' if number == 24 else f'agent-dev:{number + 1:02d}')
                excludes.append(card['id'])
            self.assertEqual(seen, [f'agent-dev:{i:02d}' for i in range(1, 25)])

            st, raw = self._req(port, 'POST', '/topic-next', {'excludeIds': excludes})
            self.assertEqual(st, 200)
            self.assertIsNone(json.loads(raw)['card'])

            # excludeIds is capped at 60 string entries and accepts explicit fields.
            st, raw = self._req(port, 'POST', '/topic-next', {
                'excludeIds': ['agent-dev:01'] + ['x'] * 80,
            })
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)['card']['id'], 'agent-dev:02')

            # A mastered card still returns when explicitly requested.
            st, raw = self._req(port, 'POST', '/topic-master', {
                'cardId': 'agent-dev:03', 'mastered': True,
            })
            self.assertEqual(st, 200)
            st, raw = self._req(port, 'POST', '/topic-next', {'cardId': 'agent-dev:03'})
            self.assertEqual(st, 200)
            mastered = json.loads(raw)['card']
            self.assertIsNotNone(mastered)
            self.assertEqual(mastered['id'], 'agent-dev:03')
            self.assertTrue(mastered['mastered'])
            self.assertEqual(mastered['prevId'], 'agent-dev:02')
            self.assertEqual(mastered['nextId'], 'agent-dev:04')

            # Automatic selection still skips the mastered card.
            st, raw = self._req(port, 'POST', '/topic-next', {
                'excludeIds': ['agent-dev:01', 'agent-dev:02'],
            })
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)['card']['id'], 'agent-dev:04')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            self.app.url, self.app.port = old_url, old_port

    # ------------------------------------------------------------------ TC-R1-03
    def test_tc_r1_03_topic_panel_all_56_cards_geometry_and_flow(self):
        self._open_gui()
        d = self._make_desktop()
        d.card.show()
        QApplication.processEvents()
        self.app.training.configure(dict(self.app.training.config,
                                         mode='topic', frequency='once'))
        now = 1_700_000_000
        domains = (('agent-dev', 24), ('rag-systems', 16), ('prompt-context', 16))
        checked = 0

        for domain_id, expected in domains:
            items = self.topics.list_cards(domain=domain_id, now=now)['items']
            self.assertEqual(len(items), expected, domain_id)
            for item in items:
                cid = item['id']
                self.topics.reset_card(cid)
                payload = self.topics.get_next_card(domain=domain_id, card_id=cid, now=now)['card']
                self.assertIsNotNone(payload, cid)
                self.assertIn(payload['stageLabel'], ('首次学习', '变式复习', '提前巩固', '已掌握'), cid)
                self.assertTrue(payload['example']['bad'], cid)
                self.assertTrue(payload['example']['good'], cid)
                d.card.load({'id': 'topic:' + cid, 'topic': True,
                             'item': payload, 'source': 'agy'}, 'agy', False)
                d.card.show()
                QApplication.processEvents()
                panel = d.card.topic_panel
                self.assertIsNotNone(panel, cid)
                self.assertEqual(d.card.width(), 462, cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                self.assertLessEqual(panel.height(), 424, cid)
                self.assertTrue(panel.guide_box.isVisible(), cid)
                self.assertFalse(panel.ref_btn.isVisible(), cid)
                self.assertTrue(panel.example_btn.isVisible(), cid)
                self.assertLessEqual(panel.kw_widget.width(), 394, cid)
                for btn in [panel.domain_btn, panel.star, panel.open_btn, panel.close_btn,
                            panel.prev_lesson_btn, panel.next_lesson_btn, panel.shuffle_btn,
                            panel.ref_btn, panel.master_btn, panel.quiz_btn, panel.back_btn,
                            panel.example_btn, panel.done_back_btn, panel.continue_btn,
                            panel.collapse_btn, *panel.kw_buttons, *panel.option_buttons.values()]:
                    self.assertEqual(btn.focusPolicy(), Qt.NoFocus, cid)

                # 看示例 folding stays inside the height line.
                panel.example_btn.click()
                QApplication.processEvents()
                self.assertTrue(panel.example_box.isVisible(), cid)
                self.assertTrue(panel.example_bad.isVisible() or panel.example_good.isVisible(), cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                self.assertLessEqual(panel.height(), 424, cid)
                panel.example_btn.click()
                QApplication.processEvents()
                self.assertFalse(panel.example_box.isVisible(), cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)

                # Expand the first keyword drawer -> inline drawer stays inside the height line.
                panel.kw_buttons[0].click()
                QApplication.processEvents()
                self.assertTrue(panel.drawer.isVisible(), cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                self.assertLessEqual(panel.height(), 424, cid)

                # Quiz face.
                panel.quiz_btn.click()
                QApplication.processEvents()
                self.assertTrue(panel.quiz_box.isVisible(), cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                self.assertLessEqual(panel.height(), 424, cid)

                quiz = payload['activeQuiz']
                answer = str(quiz['answer']).strip()
                wrong = next(opt['key'] for opt in quiz['options']
                             if str(opt['key']).strip() != answer)
                panel.option_buttons[wrong].click()
                QApplication.processEvents()
                self.assertTrue(panel.feedback.isVisible(), cid)
                self.assertTrue(panel.fsrs_box.isVisible(), cid)
                self.assertTrue(panel.back_btn.isVisible(), cid)
                self.assertEqual(panel.quiz_btn.text(), '考我一下 →', cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                self.assertLessEqual(panel.height(), 424, cid)

                # After answering the back button stays visible and toggles freely.
                panel.back_btn.click()
                QApplication.processEvents()
                self.assertTrue(panel.guide_box.isVisible(), cid)
                self.assertFalse(panel.quiz_box.isVisible(), cid)
                self.assertEqual(panel.quiz_btn.text(), '返回评分 →', cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                self.assertLessEqual(panel.height(), 424, cid)
                panel.quiz_btn.click()
                QApplication.processEvents()
                self.assertTrue(panel.quiz_box.isVisible(), cid)
                self.assertTrue(panel.feedback.isVisible(), cid)
                self.assertTrue(panel.fsrs_box.isVisible(), cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                self.assertLessEqual(panel.height(), 424, cid)

                # Rating with frequency='once' shows the compact continue bar.
                panel.grade_buttons['known'].click()
                QApplication.processEvents()
                self.assertTrue(panel.done_box.isVisible(), cid)
                self.assertFalse(panel.fsrs_box.isVisible(), cid)
                self.assertEqual(panel.continue_btn.text(), '继续下一节 →', cid)
                self.assertEqual(panel.collapse_btn.text(), '收起 (3s)', cid)
                self.assertTrue(panel.done_timer.isActive(), cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                self.assertLessEqual(panel.height(), 424, cid)
                panel.cancel_countdown()
                self.assertFalse(panel.done_timer.isActive(), cid)
                self.topics.reset_card(cid)
                checked += 1
        self.assertEqual(checked, 56)

        # continue_next switches in place to the next lesson.
        self.topics.reset_card('agent-dev:01')
        self.topics.reset_card('agent-dev:02')
        payload = self.topics.get_next_card(card_id='agent-dev:01', now=now)['card']
        d.card.load({'id': 'topic:agent-dev:01', 'topic': True,
                     'item': payload, 'source': 'agy'}, 'agy', False)
        d.card.show()
        QApplication.processEvents()
        panel = d.card.topic_panel
        panel.quiz_btn.click()
        panel.option_buttons[payload['activeQuiz']['answer']].click()
        QApplication.processEvents()
        panel.grade_buttons['known'].click()
        QApplication.processEvents()
        self.assertTrue(panel.done_box.isVisible())
        panel.continue_btn.click()
        QApplication.processEvents()
        self.assertEqual(panel.card['id'], 'agent-dev:02')
        self.assertTrue(panel.guide_box.isVisible())
        self.assertFalse(panel.done_box.isVisible())

        # Three countdown ticks dismiss the card automatically.
        self.topics.reset_card('agent-dev:03')
        payload = self.topics.get_next_card(card_id='agent-dev:03', now=now)['card']
        d.card.load({'id': 'topic:agent-dev:03', 'topic': True,
                     'item': payload, 'source': 'agy'}, 'agy', False)
        d.card.show()
        QApplication.processEvents()
        panel = d.card.topic_panel
        panel.quiz_btn.click()
        quiz = payload['activeQuiz']
        answer = str(quiz['answer']).strip()
        wrong = next(opt['key'] for opt in quiz['options']
                     if str(opt['key']).strip() != answer)
        panel.option_buttons[wrong].click()
        QApplication.processEvents()
        panel.grade_buttons['known'].click()
        QApplication.processEvents()
        self.assertTrue(panel.done_timer.isActive())
        panel._tick_done_countdown()
        self.assertEqual(panel.collapse_btn.text(), '收起 (2s)')
        panel._tick_done_countdown()
        self.assertEqual(panel.collapse_btn.text(), '收起 (1s)')
        panel._tick_done_countdown()
        QApplication.processEvents()
        self.assertFalse(panel.done_timer.isActive())
        self.assertFalse(d.card.isVisible())

        # Previous / next lesson navigation and domain switch replace in place.
        payload = self.topics.get_next_card(card_id='agent-dev:01', now=now)['card']
        d.card.load({'id': 'topic:agent-dev:01', 'topic': True,
                     'item': payload, 'source': 'agy'}, 'agy', False)
        d.card.show()
        QApplication.processEvents()
        panel = d.card.topic_panel
        self.assertFalse(panel.prev_lesson_btn.isEnabled())
        self.assertTrue(panel.next_lesson_btn.isEnabled())
        self.assertIn('下一节：', panel.next_lesson_btn.toolTip())
        panel.next_lesson_btn.click()
        QApplication.processEvents()
        self.assertEqual(panel.card['id'], 'agent-dev:02')
        self.assertTrue(panel.prev_lesson_btn.isEnabled())
        panel.prev_lesson_btn.click()
        QApplication.processEvents()
        self.assertEqual(panel.card['id'], 'agent-dev:01')

        payload = self.topics.get_next_card(card_id='agent-dev:24', now=now)['card']
        d.card.load({'id': 'topic:agent-dev:24', 'topic': True,
                     'item': payload, 'source': 'agy'}, 'agy', False)
        d.card.show()
        QApplication.processEvents()
        panel = d.card.topic_panel
        self.assertFalse(panel.next_lesson_btn.isEnabled())
        self.assertTrue(panel.prev_lesson_btn.isEnabled())
        panel.prev_lesson_btn.click()
        QApplication.processEvents()
        self.assertEqual(panel.card['id'], 'agent-dev:23')

        payload = self.topics.get_next_card(card_id='agent-dev:01', now=now)['card']
        d.card.load({'id': 'topic:agent-dev:24', 'topic': True,
                     'item': payload, 'source': 'agy'}, 'agy', False)
        d.card.show()
        QApplication.processEvents()
        panel = d.card.topic_panel
        panel._populate_domain_menu()
        labels = [action.text() for action in panel.domain_menu.actions()]
        self.assertIn('RAG 与检索引擎', labels)
        action = next(a for a in panel.domain_menu.actions() if a.data() == 'rag-systems')
        action.trigger()
        QApplication.processEvents()
        self.assertEqual(self.topics.get_prefs()['domain'], 'rag-systems')
        self.assertEqual(panel.card['id'], 'rag-systems:01')
        self.assertEqual(d.card.width(), 462)
        self.assertLessEqual(d.card.sizeHint().height(), 455)

    # ------------------------------------------------------------------ TC-R1-04
    def test_tc_r1_04_tray_menu_mode_switch_and_offer_popup_owner(self):
        self._open_gui()
        d = self._make_desktop()
        menu_texts = [action.text() for action in d.menu.actions()]
        self.assertIn('领域导学', menu_texts)
        self.assertIn('弹窗模式', menu_texts)
        self.assertEqual([action.text() for action in d.mode_menu.actions()],
                         ['按计划执行', '领域导学', '只背单词', '只刷考公题', '自由练习', '只玩放松游戏'])
        for action in d.mode_menu.actions():
            self.assertTrue(action.isCheckable())

        d.mode_actions['topic'].trigger()
        self.assertEqual(self.app.training.config['mode'], 'topic')
        self.assertTrue(d.mode_actions['topic'].isChecked())
        self.assertFalse(d.mode_actions['plan'].isChecked())

        self.app.apply('/game-config', dict(self.app.training.config, mode='words'))
        d._sync_tray_menu()
        self.assertTrue(d.mode_actions['words'].isChecked())
        self.assertFalse(d.mode_actions['topic'].isChecked())

        with patch('desktop.webbrowser.open') as opened:
            topic_action = next(a for a in d.menu.actions() if a.text() == '领域导学')
            topic_action.trigger()
            opened.assert_called_once_with(self.app.url + '/#topics')

        server = LocalServer(('127.0.0.1', 0), Handler)
        port = server.server_address[1]
        old_url, old_port = self.app.url, self.app.port
        old_owner = self.app.popup_owner
        self.app.url = f'http://127.0.0.1:{port}'
        self.app.port = port
        self.app.popup_owner = False
        server.app = self.app
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.app.sources['agy'] = dict(state='working', count=1, kind='synthetic')
            st, raw = self._req(port, 'POST', '/offer', {'source': 'agy', 'topic': True})
            self.assertEqual(st, 400)
            self.assertIn('纯网页模式', json.loads(raw)['error'])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            self.app.url, self.app.port = old_url, old_port
            self.app.popup_owner = old_owner

    # ------------------------------------------------------------------ TC-R1-05
    def test_tc_r1_05_settings_markup_and_script_syntax(self):
        root = Path(__file__).resolve().parent
        html = (root / 'index.html').read_text(encoding='utf-8')
        self.assertIn('id="st-popup-modes"', html)
        self.assertIn('id="st-mode-link"', html)
        app_js = (root / 'app.js').read_text(encoding='utf-8')
        for mode in ('plan', 'topic', 'words', 'civil', 'games', 'relax'):
            self.assertIn(f"['{mode}',", app_js)
        self.assertIn('推导学卡', app_js)
        self.assertIn('刷一题', app_js)
        topics_js = (root / 'topics.js').read_text(encoding='utf-8')
        self.assertIn('skippedIds', topics_js)
        plans_js = (root / 'plans.js').read_text(encoding='utf-8')
        self.assertIn('data-after="civilAfter"', plans_js)
        self.assertIn('考公刷题（今日 ${civil.todayDone} / ${civil.dailyGoal} 题）', plans_js)
        self.assertIn('领域导学（今日 ${topic.todayTotal} / ${topic.dailyGoal} 节）', plans_js)
        node = shutil.which('node')
        self.assertIsNotNone(node, 'node is required for --check')
        for name in ('app.js', 'games.js', 'plans.js', 'civil.js', 'topics.js'):
            result = subprocess.run([node, '--check', name], cwd=str(root),
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, name + ': ' + result.stderr)


    # ------------------------------------------------------------------ TC-R2-03
    def test_tc_r2_03_frontend_zero_dev_terms_and_five_views(self):
        root = Path(__file__).resolve().parent
        topics_js = (root / 'topics.js').read_text(encoding='utf-8')
        topics_css = (root / 'topics.css').read_text(encoding='utf-8')
        app_js = (root / 'app.js').read_text(encoding='utf-8')
        plans_js = (root / 'plans.js').read_text(encoding='utf-8')
        civil_js = (root / 'civil.js').read_text(encoding='utf-8')

        banned = ('#tp-overview', '.tp-source-pill', '.tp-domain-bar', 'renderOverview',
                  'microsoft/', 'huggingface/', 'MIT', 'Apache-2.0', '延伸阅读',
                  'A卷', 'B卷', 'A/B 卷', 'refUrl', 'refLabel')
        for name, text in (('topics.js', topics_js), ('topics.css', topics_css),
                           ('app.js', app_js)):
            for token in banned:
                self.assertNotIn(token, text, f'{name} contains {token}')
        for name, text in (('plans.js', plans_js), ('civil.js', civil_js)):
            self.assertNotIn('A卷', text, name)
            self.assertNotIn('B卷', text, name)

        self.assertIn("const TABS = ['guide', 'tree', 'review', 'glossary', 'workshop'];",
                      topics_js)
        for marker in (
            'tp-panel-guide', 'tp-panel-tree', 'tp-panel-review',
            'tp-panel-glossary', 'tp-panel-workshop', 'data-tp-tab="${name}"',
            'tp-examples', 'tp-example bad', 'tp-example good', 'relatedCards',
            'data-tp-jump', 'data-tp-note-save', 'topic-note',
            'topic-analytics', 'stabilityBuckets', 'forecast7d', 'heatmap',
            'weakCards', 'topic-glossary', 'topic-module-quiz', 'topic-module-submit',
            'data-tp-modquiz', 'data-tp-mq-submit', 'data-tp-weakdrill',
            'topic-domain-save', 'topic-domain-delete', 'topic-card-save',
            'topic-card-delete', 'topic-import', 'topic-export',
            'data-tp-ws-domain-save', 'data-tp-ws-card-save', 'data-tp-ws-import',
            'data-tp-ws-copy-prompt', '复制 AI 制卡提示词模板',
            'Markdown 复习手册', 'Anki 制卡 TXT',
        ):
            self.assertIn(marker, topics_js, marker)

        # plans.js: four relay items in execution order + real summaries.
        self.assertIn('data-after="wordsAfter"', plans_js)
        self.assertIn('data-after="civilAfter"', plans_js)
        self.assertIn('data-after="topicAfter"', plans_js)
        self.assertIn('data-after="relaxAfter"', plans_js)
        self.assertLess(plans_js.index('data-after="wordsAfter"'),
                        plans_js.index('data-after="civilAfter"'))
        self.assertLess(plans_js.index('data-after="civilAfter"'),
                        plans_js.index('data-after="topicAfter"'))
        self.assertLess(plans_js.index('data-after="topicAfter"'),
                        plans_js.index('data-after="relaxAfter"'))
        for marker in (
            'model.civilSummary', 'model.topicSummary', 'civilAfter',
            'data-after="civilAfter"', "data.after==='civil'", "location.hash='civil'",
            '背单词　当天训练完成后开始，达成今日目标后自动接力下一项',
            '考公刷题　背单词达标后自动接力，达成今日刷题目标后自动接力下一项',
            '领域导学　考公刷题达标后自动接力，达成今日导学目标后自动接力下一项',
            '放松游戏　前面各项达标后接力弹出',
            '考公刷题（今日 ${civil.todayDone} / ${civil.dailyGoal} 题）',
            '领域导学（今日 ${topic.todayTotal} / ${topic.dailyGoal} 节）',
            'href="#civil"', 'href="#topics"',
        ):
            self.assertIn(marker, plans_js, marker)

        # app.js: clean copy and #civil/* / #topics/* sub-route compatibility.
        self.assertIn("if (id.startsWith('civil/')) return 'civil';", app_js)
        self.assertIn("if (id.startsWith('topics/')) return 'topics';", app_js)
        self.assertNotIn('按模块读一节，再用 A/B 卷巩固', app_js)
        self.assertIn('按模块读一节，再用变式题巩固', app_js)
        self.assertIn('window.refreshCivil?.();', app_js)
        self.assertIn('window.refreshTopics?.();', app_js)


    # ------------------------------------------------------------------ TC-R2-04
    def test_tc_r2_04_http_notes_analytics_glossary_and_module_quiz(self):
        server = LocalServer(('127.0.0.1', 0), Handler)
        port = server.server_address[1]
        old_url, old_port = self.app.url, self.app.port
        self.app.url = f'http://127.0.0.1:{port}'
        self.app.port = port
        server.app = self.app
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            st, raw = self._req(port, 'POST', '/topic-state', {})
            self.assertEqual(st, 200)
            state = json.loads(raw)
            self.assertEqual(len(state['domains']), 3)
            self.assertEqual(len(state['modules']), 6)
            self.assertEqual(state['summary']['total'], 24)
            card_counts = {item['id']: item['cardCount'] for item in state['domains']}
            self.assertEqual(card_counts,
                             {'agent-dev': 24, 'rag-systems': 16, 'prompt-context': 16})

            st, raw = self._req(port, 'POST', '/topic-cards', {'filter': 'all'})
            self.assertEqual(st, 200)
            cards = json.loads(raw)
            self.assertEqual(cards['total'], 24)
            first = cards['items'][0]
            for key in ('stageLabel', 'example', 'relatedCards', 'note',
                        'wrongCount', 'isWeak'):
                self.assertIn(key, first)
            self.assertTrue(first['example']['bad'])
            self.assertTrue(first['example']['good'])
            self.assertTrue(first['relatedCards'])

            # Wrong answer marks the card weak; a note can be saved any time.
            st, raw = self._req(port, 'POST', '/topic-review', {
                'cardId': 'agent-dev:01', 'grade': 'again', 'chosen': 'Z',
                'variant': 'A', 'elapsedMs': 800})
            self.assertEqual(st, 200)
            wrong_review = json.loads(raw)
            self.assertFalse(wrong_review['isCorrect'])
            self.assertIn('stageLabel', wrong_review['card'])
            st, raw = self._req(port, 'POST', '/topic-note', {
                'cardId': 'agent-dev:01', 'note': '我的导学笔记'})
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)['note'], '我的导学笔记')

            st, raw = self._req(port, 'POST', '/topic-cards', {'filter': 'noted'})
            self.assertEqual(st, 200)
            noted = json.loads(raw)
            self.assertEqual(noted['total'], 1)
            self.assertEqual(noted['items'][0]['id'], 'agent-dev:01')
            self.assertEqual(noted['items'][0]['note'], '我的导学笔记')

            st, raw = self._req(port, 'POST', '/topic-cards', {'filter': 'weak'})
            self.assertEqual(st, 200)
            weak = json.loads(raw)
            self.assertEqual(weak['total'], 1)
            self.assertEqual(weak['items'][0]['id'], 'agent-dev:01')
            self.assertTrue(weak['items'][0]['isWeak'])
            self.assertGreaterEqual(weak['items'][0]['wrongCount'], 1)

            # Analytics: 4 stability buckets, 7-day forecast, 12-week heatmap.
            st, raw = self._req(port, 'POST', '/topic-analytics', {'domain': 'agent-dev'})
            self.assertEqual(st, 200)
            analytics = json.loads(raw)
            self.assertEqual(analytics['domain'], 'agent-dev')
            self.assertEqual(len(analytics['stabilityBuckets']), 4)
            self.assertTrue(all(isinstance(v, int) for v in analytics['stabilityBuckets']))
            self.assertEqual(sum(analytics['stabilityBuckets']), 1)
            self.assertEqual(len(analytics['stabilityLabels']), 4)
            self.assertEqual(len(analytics['forecast7d']), 7)
            for item in analytics['forecast7d']:
                for key in ('day', 'date', 'label', 'count'):
                    self.assertIn(key, item)
            self.assertEqual(len(analytics['heatmap']), 84)
            self.assertTrue(any(item['count'] >= 1 for item in analytics['heatmap']))
            for item in analytics['heatmap']:
                for key in ('day', 'date', 'count', 'correct'):
                    self.assertIn(key, item)
            self.assertEqual(analytics['totalAttempts'], 1)
            self.assertEqual(analytics['accuracy'], 0.0)
            self.assertEqual(len(analytics['weakCards']), 1)
            self.assertEqual(analytics['weakCards'][0]['id'], 'agent-dev:01')

            # Glossary: array response with term/def and jump targets.
            st, raw = self._req(port, 'POST', '/topic-glossary', {})
            self.assertEqual(st, 200)
            glossary = json.loads(raw)
            self.assertIsInstance(glossary, list)
            self.assertGreater(len(glossary), 50)
            for key in ('term', 'def', 'cardId', 'cardCode', 'cardTitle',
                        'domainId', 'domainName', 'moduleName'):
                self.assertIn(key, glossary[0])
            first_term = glossary[0]['term']
            st, raw = self._req(port, 'POST', '/topic-glossary', {'search': first_term})
            self.assertEqual(st, 200)
            filtered = json.loads(raw)
            self.assertTrue(filtered)
            self.assertTrue(any(item['term'] == first_term for item in filtered))
            self.assertLessEqual(len(filtered), len(glossary))
            st, raw = self._req(port, 'POST', '/topic-glossary', {'domain': 'rag-systems'})
            self.assertEqual(st, 200)
            rag_terms = json.loads(raw)
            self.assertTrue(rag_terms)
            self.assertTrue(all(item['domainId'] == 'rag-systems' for item in rag_terms))

            # Module quiz: pass and fail paths.
            st, raw = self._req(port, 'POST', '/topic-module-quiz', {
                'domain': 'agent-dev', 'moduleId': 'm1-loop'})
            self.assertEqual(st, 200)
            quiz = json.loads(raw)
            self.assertEqual(quiz['moduleId'], 'm1-loop')
            self.assertEqual(quiz['total'], 4)
            self.assertEqual(len(quiz['items']), 4)
            self.assertGreater(quiz['passLine'], 0)
            correct_answers = {}
            for item in quiz['items']:
                for key in ('cardId', 'cardCode', 'cardTitle', 'id', 'index',
                            'moduleId', 'moduleName', 'stem', 'options', 'variant'):
                    self.assertIn(key, item)
                self.assertNotIn('answer', item)
                card = self.topics.get_next_card(card_id=item['cardId'])['card']
                correct_answers[item['cardId']] = card['quizA']['answer']
            st, raw = self._req(port, 'POST', '/topic-module-submit', {
                'domain': 'agent-dev', 'moduleId': 'm1-loop',
                'answers': correct_answers, 'elapsedMs': 4000})
            self.assertEqual(st, 200)
            passed = json.loads(raw)
            self.assertEqual(passed['total'], 4)
            self.assertEqual(passed['correct'], 4)
            self.assertEqual(passed['score'], 4)
            self.assertEqual(passed['accuracy'], 100.0)
            self.assertTrue(passed['passed'])
            self.assertTrue(passed['isPassed'])
            self.assertEqual(passed['missed'], [])
            self.assertEqual(len(passed['details']), 4)
            self.assertTrue(all(row['correct'] for row in passed['details']))

            wrong_answers = {}
            for item in quiz['items']:
                answer = correct_answers[item['cardId']]
                wrong_answers[item['cardId']] = next(
                    opt['key'] for opt in item['options'] if opt['key'] != answer)
            st, raw = self._req(port, 'POST', '/topic-module-submit', {
                'domain': 'agent-dev', 'moduleId': 'm1-loop',
                'answers': wrong_answers, 'elapsedMs': 3000})
            self.assertEqual(st, 200)
            failed = json.loads(raw)
            self.assertEqual(failed['correct'], 0)
            self.assertEqual(failed['accuracy'], 0.0)
            self.assertFalse(failed['passed'])
            self.assertFalse(failed['isPassed'])
            self.assertEqual(len(failed['missed']), 4)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            self.app.url, self.app.port = old_url, old_port


    # ------------------------------------------------------------------ TC-R2-05
    def test_tc_r2_05_http_custom_workshop_import_and_export(self):
        server = LocalServer(('127.0.0.1', 0), Handler)
        port = server.server_address[1]
        old_url, old_port = self.app.url, self.app.port
        self.app.url = f'http://127.0.0.1:{port}'
        self.app.port = port
        server.app = self.app
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            # Custom domain + custom card create, edit, note, star and delete.
            st, raw = self._req(port, 'POST', '/topic-domain-save', {
                'name': 'Rust 入门',
                'tagline': '所有权与借用',
                'modules': [{'id': 'm1', 'name': '基础语法', 'order': 1,
                             'short_name': '语法', 'summary': '打基础'}],
            })
            self.assertEqual(st, 200)
            domain_res = json.loads(raw)
            self.assertEqual(domain_res['name'], 'Rust 入门')
            self.assertTrue(domain_res['isCustom'])
            custom_id = domain_res['domainId']
            self.assertTrue(custom_id.startswith('custom-'))

            card_payload = {
                'domain': custom_id,
                'moduleId': 'm1',
                'title': '所有权规则',
                'summary': '每个值有唯一所有者。',
                'gotcha': '不要同时持有可变与不可变借用。',
                'example': {'bad': '同一作用域两次可变借用。',
                            'good': '用块作用域错开借用。'},
                'keywords': [
                    {'term': '所有权', 'def': '值的归属'},
                    {'term': '借用', 'def': '临时引用'},
                ],
                'quizA': {
                    'stem': '谁负责释放值？',
                    'options': [
                        {'key': 'A', 'text': '所有者'},
                        {'key': 'B', 'text': 'GC'},
                        {'key': 'C', 'text': '借用者'},
                    ],
                    'answer': 'A',
                    'explain': '所有者离开作用域时释放。',
                },
                'quizB': {
                    'stem': '可变借用同时最多几个？',
                    'options': [
                        {'key': 'A', 'text': '任意个'},
                        {'key': 'B', 'text': '一个'},
                        {'key': 'C', 'text': '两个'},
                    ],
                    'answer': 'B',
                    'explain': '同一时刻只能有一个可变借用。',
                },
            }
            st, raw = self._req(port, 'POST', '/topic-card-save', card_payload)
            self.assertEqual(st, 200)
            saved = json.loads(raw)
            self.assertTrue(saved['saved'])
            card_id = saved['id']
            self.assertEqual(saved['domain'], custom_id)
            self.assertEqual(saved['title'], '所有权规则')

            updated_payload = dict(card_payload, id=card_id, title='所有权三条规则',
                                   summary='更新后的原理。')
            st, raw = self._req(port, 'POST', '/topic-card-save', updated_payload)
            self.assertEqual(st, 200)
            updated_res = json.loads(raw)
            self.assertEqual(updated_res['card']['title'], '所有权三条规则')
            self.assertEqual(updated_res['card']['summary'], '更新后的原理。')

            st, raw = self._req(port, 'POST', '/topic-next', {'domain': custom_id})
            self.assertEqual(st, 200)
            custom_card = json.loads(raw)['card']
            self.assertEqual(custom_card['id'], card_id)
            self.assertEqual(custom_card['example']['good'], '用块作用域错开借用。')
            self.assertEqual([kw['term'] for kw in custom_card['keywords']],
                             ['所有权', '借用'])
            self.assertEqual(custom_card['relatedCards'], [])

            st, raw = self._req(port, 'POST', '/topic-state', {})
            domains = json.loads(raw)['domains']
            custom_entry = next(item for item in domains if item['id'] == custom_id)
            self.assertEqual(custom_entry['cardCount'], 1)
            self.assertTrue(custom_entry['isCustom'])

            st, raw = self._req(port, 'POST', '/topic-glossary', {'domain': custom_id})
            self.assertEqual(st, 200)
            self.assertEqual({item['term'] for item in json.loads(raw)}, {'所有权', '借用'})

            st, raw = self._req(port, 'POST', '/topic-note', {
                'cardId': card_id, 'note': '导出笔记内容'})
            self.assertEqual(st, 200)
            st, raw = self._req(port, 'POST', '/topic-star', {'cardId': card_id})
            self.assertEqual(st, 200)
            self.assertTrue(json.loads(raw)['starred'])

            # Export Markdown / Anki / JSON and scope filters.
            st, raw = self._req(
                port, 'GET', '/topic-export?domain=' + custom_id + '&scope=all&format=md')
            self.assertEqual(st, 200)
            md_body = raw.decode('utf-8')
            self.assertIn('# 方向：Rust 入门', md_body)
            self.assertIn('### 所有权三条规则', md_body)
            self.assertIn('- 反例：同一作用域两次可变借用。', md_body)
            self.assertIn('- 正解：用块作用域错开借用。', md_body)
            self.assertIn('- 笔记：导出笔记内容', md_body)

            st, raw = self._req(
                port, 'GET', '/topic-export?domain=' + custom_id + '&scope=all&format=anki')
            self.assertEqual(st, 200)
            anki_body = raw.decode('utf-8')
            self.assertIn('#separator:tab', anki_body)
            self.assertIn('所有权三条规则\t', anki_body)
            self.assertIn('反例：同一作用域两次可变借用。', anki_body)

            st, raw = self._req(
                port, 'GET', '/topic-export?domain=' + custom_id + '&scope=all&format=json')
            self.assertEqual(st, 200)
            exported_json = json.loads(raw)
            self.assertEqual(exported_json['format'], 'json')
            self.assertEqual(len(exported_json['domains']), 1)
            exported_card = exported_json['domains'][0]['cards'][0]
            self.assertEqual(exported_card['id'], card_id)
            self.assertEqual(exported_card['note'], '导出笔记内容')
            self.assertEqual(exported_card['example']['bad'], '同一作用域两次可变借用。')

            st, raw = self._req(
                port, 'GET', '/topic-export?domain=' + custom_id + '&scope=noted&format=json')
            self.assertEqual(st, 200)
            self.assertEqual(len(json.loads(raw)['domains'][0]['cards']), 1)

            st, raw = self._req(
                port, 'GET', '/topic-export?domain=' + custom_id + '&scope=starred&format=md')
            self.assertEqual(st, 200)
            self.assertIn('### 所有权三条规则', raw.decode('utf-8'))

            # Delete custom card and custom domain.
            st, raw = self._req(port, 'POST', '/topic-card-delete', {'cardId': card_id})
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)['deleted'], card_id)
            st, raw = self._req(port, 'POST', '/topic-domain-delete', {'domainId': custom_id})
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)['deleted'], custom_id)
            st, raw = self._req(port, 'POST', '/topic-state', {})
            self.assertNotIn(custom_id, [item['id'] for item in json.loads(raw)['domains']])

            # Structured Markdown import.
            md_pack = """# 方向：Kubernetes 入门

> 简介：从 Pod 到 Service 的最小知识包

## 模块：核心对象

### Pod 与容器

原理：Pod 是最小调度单元，可包含一个或多个共享网络命名空间的容器。
避坑：不要把同一 Pod 内进程当成跨节点通信。
反例：把前端和后端拆成两个 Pod 却希望用 localhost 互通。
正解：需要同机共享网络时放进同一 Pod。
关键词：Pod：最小调度单元；Service：稳定访问入口

提问A：Kubernetes 中最小的调度单元是什么？
A. Pod
B. Deployment
C. Service
D. Node
答案：A
解析：Pod 是最小调度单元。

提问B：同一 Pod 内的容器共享什么？
A. 独立网络
B. 网络命名空间
C. 宿主机端口
D. 存储卷必须不同
答案：B
解析：同一 Pod 内共享网络命名空间。
"""
            st, raw = self._req(port, 'POST', '/topic-import', {
                'content': md_pack, 'format': 'auto'})
            self.assertEqual(st, 200)
            md_import = json.loads(raw)
            self.assertEqual(md_import['format'], 'markdown')
            self.assertEqual(md_import['count'], 1)
            self.assertEqual(len(md_import['domains']), 1)
            md_domain = md_import['domainIds'][0]
            self.assertEqual(md_import['domains'][0]['name'], 'Kubernetes 入门')

            st, raw = self._req(port, 'POST', '/topic-cards', {'domain': md_domain})
            self.assertEqual(st, 200)
            md_cards = json.loads(raw)
            self.assertEqual(md_cards['total'], 1)
            md_card = md_cards['items'][0]
            self.assertEqual(md_card['title'], 'Pod 与容器')
            self.assertEqual(md_card['example']['bad'],
                             '把前端和后端拆成两个 Pod 却希望用 localhost 互通。')
            self.assertEqual(md_card['example']['good'],
                             '需要同机共享网络时放进同一 Pod。')
            self.assertEqual([kw['term'] for kw in md_card['keywords']],
                             ['Pod', 'Service'])
            self.assertEqual(md_card['quizA']['answer'], 'A')
            self.assertEqual(md_card['quizB']['answer'], 'B')
            self.assertIn('Pod 是最小调度单元', md_card['quizA']['explain'])

            # JSON pack import.
            json_pack = _mini_pack('rust-mini', 'Rust 微课')
            st, raw = self._req(port, 'POST', '/topic-import', {
                'content': json.dumps(json_pack, ensure_ascii=False), 'format': 'json'})
            self.assertEqual(st, 200)
            json_import = json.loads(raw)
            self.assertEqual(json_import['format'], 'json')
            self.assertEqual(json_import['count'], 2)
            self.assertIn('rust-mini', json_import['domainIds'])
            st, raw = self._req(port, 'POST', '/topic-cards', {'domain': 'rust-mini'})
            self.assertEqual(json.loads(raw)['total'], 2)

            # Weak-scope export from the built-in domain.
            st, raw = self._req(port, 'POST', '/topic-cards', {'filter': 'all'})
            all_cards = json.loads(raw)['items']
            builtin_weak = all_cards[0]
            other_title = all_cards[1]['title']
            st, raw = self._req(port, 'POST', '/topic-review', {
                'cardId': builtin_weak['id'], 'grade': 'again', 'chosen': 'Z',
                'variant': 'A', 'elapsedMs': 700})
            self.assertEqual(st, 200)
            st, raw = self._req(
                port, 'GET', '/topic-export?domain=agent-dev&scope=weak&format=md')
            self.assertEqual(st, 200)
            weak_body = raw.decode('utf-8')
            self.assertIn('### ' + builtin_weak['title'], weak_body)
            self.assertNotIn('### ' + other_title, weak_body)

            st, raw = self._req(
                port, 'GET', '/topic-export?domain=agent-dev&scope=all&format=json')
            self.assertEqual(st, 200)
            agent_export = json.loads(raw)
            self.assertEqual(len(agent_export['domains'][0]['cards']), 24)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            self.app.url, self.app.port = old_url, old_port


    # ------------------------------------------------------------------ TC-R2-01
    def test_tc_r2_01_after_order_continues_and_wraps(self):
        now = int(time.time())
        card15 = self.topics.get_next_card(card_id='agent-dev:15', now=now)['card']
        self.assertIsNotNone(card15)
        self.topics.review_card('agent-dev:15', 'known',
                                chosen=card15['activeQuiz']['answer'],
                                variant=card15['variant'], now=now)

        nxt = self.topics.get_next_card(after_order=15, now=now)['card']
        self.assertIsNotNone(nxt)
        self.assertEqual(nxt['id'], 'agent-dev:16')
        self.assertEqual(nxt['stageMode'], 'guide')
        wrapped = self.topics.get_next_card(after_order=24, now=now)['card']
        self.assertIsNotNone(wrapped)
        self.assertEqual(wrapped['id'], 'agent-dev:01')
        default = self.topics.get_next_card(now=now)['card']
        self.assertEqual(default['id'], 'agent-dev:01')

        server = LocalServer(('127.0.0.1', 0), Handler)
        port = server.server_address[1]
        old_url, old_port = self.app.url, self.app.port
        self.app.url = f'http://127.0.0.1:{port}'
        self.app.port = port
        server.app = self.app
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            st, raw = self._req(port, 'POST', '/topic-next', {'afterOrder': 15})
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)['card']['id'], 'agent-dev:16')
            st, raw = self._req(port, 'POST', '/topic-next', {'afterOrder': 24})
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)['card']['id'], 'agent-dev:01')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            self.app.url, self.app.port = old_url, old_port

    # ------------------------------------------------------------------ TC-R2-02
    def test_tc_r2_02_topic_panel_header_rated_back_and_56_card_bounds(self):
        self._open_gui()
        d = self._make_desktop()
        d.card.show()
        QApplication.processEvents()
        self.app.training.configure(dict(self.app.training.config,
                                         mode='topic', frequency='once'))
        now = 1_700_000_000

        self.topics.reset_card('agent-dev:02')
        item = self.topics.get_next_card(card_id='agent-dev:02', now=now)['card']
        self.assertIsNotNone(item)
        self.assertEqual(item['stageMode'], 'guide')
        d.card.load({'id': 'topic:agent-dev:02', 'topic': True,
                     'item': item, 'source': 'agy'}, 'agy', False)
        d.card.show()
        QApplication.processEvents()
        panel = d.card.topic_panel
        self.assertIsNotNone(panel)
        head_text = panel.head.text()
        self.assertIn('首次学习', head_text)
        self.assertNotIn('A卷', head_text)
        self.assertNotIn('B卷', head_text)
        self.assertNotIn('...', head_text)
        self.assertNotIn('…', head_text)
        self.assertEqual(panel.open_btn.text(), '导学台 ↗')

        panel.quiz_btn.click()
        QApplication.processEvents()
        answer = str(item['activeQuiz']['answer']).strip()
        panel.option_buttons[answer].click()
        QApplication.processEvents()
        panel.grade_buttons['known'].click()
        QApplication.processEvents()
        self.assertTrue(panel.done_box.isVisible())
        self.assertTrue(panel.done_timer.isActive())
        panel.back_btn.click()
        QApplication.processEvents()
        self.assertTrue(panel.guide_box.isVisible())
        self.assertFalse(panel.quiz_box.isVisible())
        self.assertFalse(panel.done_box.isVisible())
        self.assertFalse(panel.master_btn.isVisible())
        self.assertEqual(panel.quiz_btn.text(), '继续下一节 →')
        self.assertLessEqual(d.card.sizeHint().height(), 455)
        panel.quiz_btn.click()
        QApplication.processEvents()
        self.assertEqual(panel.card['id'], 'agent-dev:03')
        self.assertTrue(panel.guide_box.isVisible())
        self.assertFalse(panel.done_box.isVisible())
        self.assertFalse(panel.done_timer.isActive())

        domains = (('agent-dev', 24), ('rag-systems', 16), ('prompt-context', 16))
        checked = 0
        for domain_id, expected in domains:
            items = self.topics.list_cards(domain=domain_id, now=now)['items']
            self.assertEqual(len(items), expected, domain_id)
            for listed in items:
                cid = listed['id']
                self.topics.reset_card(cid)
                payload = self.topics.get_next_card(domain=domain_id, card_id=cid, now=now)['card']
                self.assertIsNotNone(payload, cid)
                d.card.load({'id': 'topic:' + cid, 'topic': True,
                             'item': payload, 'source': 'agy'}, 'agy', False)
                d.card.show()
                QApplication.processEvents()
                panel = d.card.topic_panel
                self.assertIsNotNone(panel, cid)
                self.assertEqual(d.card.width(), 462, cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)

                panel.example_btn.click()
                QApplication.processEvents()
                self.assertTrue(panel.example_box.isVisible(), cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                panel.example_btn.click()
                QApplication.processEvents()

                panel.kw_buttons[0].click()
                QApplication.processEvents()
                self.assertTrue(panel.drawer.isVisible(), cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                panel.kw_buttons[0].click()
                QApplication.processEvents()

                panel.quiz_btn.click()
                QApplication.processEvents()
                self.assertTrue(panel.quiz_box.isVisible(), cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)

                quiz = payload['activeQuiz']
                answer = str(quiz['answer']).strip()
                wrong = next(opt['key'] for opt in quiz['options']
                             if str(opt['key']).strip() != answer)
                panel.option_buttons[wrong].click()
                QApplication.processEvents()
                self.assertTrue(panel.fsrs_box.isVisible(), cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)

                panel.grade_buttons['known'].click()
                QApplication.processEvents()
                self.assertTrue(panel.done_box.isVisible(), cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                panel.cancel_countdown()
                self.topics.reset_card(cid)
                checked += 1
        self.assertEqual(checked, 56)

    # ------------------------------------------------------------------ TC-SPEC-01
    def test_tc_spec01_builtin_golden_baseline_and_spec_doc_truth(self):
        root = Path(__file__).resolve().parent
        raw = json.loads((root / 'topic_packs.json').read_text(encoding='utf-8'))
        report = lint_topic_pack(raw, fmt='json', strict=True)
        self.assertTrue(report['ok'], report['errors'][:3])
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['warnings'], [])
        self.assertEqual(report['domainCount'], 3)
        self.assertEqual(report['cardCount'], 56)
        self.assertEqual(
            {item['id']: item['cardCount'] for item in report['stats']['domains']},
            {'agent-dev': 24, 'rag-systems': 16, 'prompt-context': 16})

        golden = lint_topic_pack(GOLDEN_PACK_EXAMPLE, fmt='json', strict=True)
        self.assertTrue(golden['ok'], golden['errors'][:3])
        self.assertEqual(golden['errors'], [])
        self.assertEqual(golden['warnings'], [])
        self.assertEqual(golden['domainCount'], 1)
        self.assertEqual(golden['cardCount'], 4)
        self.assertEqual(
            golden['stats']['domains'][0]['answerDistribution'],
            {'A': 4, 'B': 2, 'C': 2, 'D': 0})

        doc_path = root / 'TOPIC_AGENT_SPEC.md'
        self.assertTrue(doc_path.is_file())
        doc = doc_path.read_text(encoding='utf-8')
        self.assertTrue(doc.strip())
        rendered = render_spec_markdown()
        self.assertEqual(doc, rendered)
        for marker in (
            f'# 幕间 · 领域导学外部 Agent 填充规范（v{SPEC_VERSION}）',
            '## 1. 架构定位与能力边界',
            '## 3. V2 JSON 字段契约',
            '## 4. 字数预算表',
            '## 7. 本地 HTTP 直连三步闭环',
            '## 9. 完整黄金示例',
        ):
            self.assertIn(marker, doc)
            self.assertIn(marker, rendered)
        self.assertNotIn('A卷', doc)
        self.assertNotIn('B卷', doc)

    # ------------------------------------------------------------------ TC-SPEC-02
    def test_tc_spec02_dual_level_consistency_checker_positives_and_negatives(self):
        store = TopicStore(':memory:')
        self.addCleanup(store.close)
        builtin_ids = store.builtin_domain_ids()

        def lint(pack, strict=False):
            return lint_topic_pack(pack, fmt='json', strict=strict,
                                   builtin_ids=builtin_ids)

        # Structural hard errors: missing field, answer out of options,
        # duplicate id and built-in override.
        missing = copy.deepcopy(GOLDEN_PACK_EXAMPLE)
        del missing['domains'][0]['cards'][0]['title']
        rep = lint(missing)
        self.assertFalse(rep['ok'])
        self.assertIn('MISSING_FIELD', {e['code'] for e in rep['errors']})
        self.assertTrue(any(
            e['code'] == 'MISSING_FIELD' and e['field'] == 'title'
            and e['cardId'] == 'k8s-ops:01' for e in rep['errors']))

        bad_answer = copy.deepcopy(GOLDEN_PACK_EXAMPLE)
        bad_answer['domains'][0]['cards'][0]['quiz_a']['answer'] = 'D'
        rep = lint(bad_answer)
        self.assertFalse(rep['ok'])
        self.assertIn('ANSWER_NOT_IN_OPTIONS', {e['code'] for e in rep['errors']})

        duplicate = copy.deepcopy(GOLDEN_PACK_EXAMPLE)
        duplicate['domains'][0]['cards'][1]['id'] = duplicate['domains'][0]['cards'][0]['id']
        rep = lint(duplicate)
        self.assertFalse(rep['ok'])
        self.assertIn('DUPLICATE_CARD_ID', {e['code'] for e in rep['errors']})

        override = copy.deepcopy(GOLDEN_PACK_EXAMPLE)
        override['domains'][0]['id'] = 'agent-dev'
        rep = lint(override)
        self.assertFalse(rep['ok'])
        self.assertIn('BUILTIN_PROTECTED', {e['code'] for e in rep['errors']})
        store_rep = store.validate_pack_input(override, fmt='json', strict=False)
        self.assertFalse(store_rep['ok'])
        self.assertIn('BUILTIN_PROTECTED', {e['code'] for e in store_rep['errors']})

        def gate_variant(mutator, expected_code):
            pack = copy.deepcopy(GOLDEN_PACK_EXAMPLE)
            mutator(pack)
            loose = lint(pack, strict=False)
            loose_codes = {w['code'] for w in loose['warnings']}
            self.assertEqual(loose['errors'], [], expected_code)
            self.assertTrue(loose['ok'], expected_code)
            self.assertTrue(loose['warnings'], expected_code)
            self.assertIn(expected_code, loose_codes)
            strict_rep = lint(pack, strict=True)
            self.assertFalse(strict_rep['ok'], expected_code)
            self.assertIn(expected_code, {w['code'] for w in strict_rep['warnings']})
            before_ids = set(store.domains)
            with self.assertRaises(PackValidationError) as ctx:
                store.import_pack(pack, fmt='json', strict=True)
            self.assertIn(
                expected_code,
                {w['code'] for w in ctx.exception.report.get('warnings', [])})
            self.assertEqual(set(store.domains), before_ids)
            self.assertNotIn('k8s-ops', store.domains)

        def over_budget(pack):
            card = pack['domains'][0]['cards'][0]
            card['summary'] = card['summary'] + '额外补充说明' * 12
        gate_variant(over_budget, 'CARD_SUMMARY_LENGTH')

        def markdown_markup(pack):
            pack['domains'][0]['cards'][0]['summary'] += '**粗体**'
        gate_variant(markdown_markup, 'MARKDOWN_MARKUP')

        def raw_url(pack):
            pack['domains'][0]['cards'][0]['summary'] += ' https://example.com'
        gate_variant(raw_url, 'RAW_URL')

        def similar_stems(pack):
            card = pack['domains'][0]['cards'][0]
            card['quiz_b']['stem'] = card['quiz_a']['stem']
        gate_variant(similar_stems, 'QUIZ_STEM_TOO_SIMILAR')

        def answer_length_bias(pack):
            quiz = pack['domains'][0]['cards'][0]['quiz_a']
            quiz['answer'] = 'A'
            for opt in quiz['options']:
                if opt['key'] == 'A':
                    opt['text'] = '完整配置资源请求与资源限制并保持两者数值一致，避免节点超卖'
                else:
                    opt['text'] = '只填写限制字段即可'
        gate_variant(answer_length_bias, 'QUIZ_ANSWER_LENGTH_BIAS')

        def answer_imbalance(pack):
            for card in pack['domains'][0]['cards']:
                card['quiz_a']['answer'] = 'A'
                card['quiz_b']['answer'] = 'A'
        gate_variant(answer_imbalance, 'QUIZ_ANSWER_IMBALANCE')

        def dangling_related(pack):
            pack['domains'][0]['cards'][0]['related_ids'].append('k8s-ops:99')
        gate_variant(dangling_related, 'DANGLING_RELATED_ID')

    # ------------------------------------------------------------------ TC-SPEC-03
    def test_tc_spec03_idempotent_replace_merge_and_fsrs_note_preservation(self):
        store = TopicStore(':memory:')
        self.addCleanup(store.close)
        now = 1_700_000_000

        res = store.import_pack(GOLDEN_PACK_EXAMPLE, fmt='json', strict=True,
                                mode='replace')
        self.assertEqual(res['count'], 4)
        self.assertEqual([item['id'] for item in res['domains']], ['k8s-ops'])

        first_card = store.get_next_card(
            domain='k8s-ops', card_id='k8s-ops:01', now=now)['card']
        self.assertEqual(first_card['id'], 'k8s-ops:01')
        reviewed = store.review_card(
            'k8s-ops:01', 'known', chosen=first_card['quizA']['answer'],
            variant='A', now=now)
        self.assertTrue(reviewed['isCorrect'])
        starred = store.toggle_star('k8s-ops:01')
        self.assertTrue(starred['starred'])
        store.save_note('k8s-ops:01', '我的保留笔记')
        before_row = store.db.execute(
            'SELECT reviews, stability, starred, due FROM topic_progress WHERE card_id=?',
            ('k8s-ops:01',)).fetchone()
        self.assertEqual(before_row['reviews'], 1)
        self.assertGreater(before_row['stability'], 0)
        self.assertEqual(before_row['starred'], 1)

        # Revised pack: update card 1, drop card 4, add card 5.
        revised = copy.deepcopy(GOLDEN_PACK_EXAMPLE)
        cards = revised['domains'][0]['cards']
        cards[0]['title'] = 'Pod 资源请求与限制（修订）'
        cards[0]['summary'] = '修订版原理：' + cards[0]['summary'][5:]
        cards[0]['related_ids'] = ['k8s-ops:02', 'k8s-ops:03']
        cards[2]['related_ids'] = ['k8s-ops:05']
        replacement = copy.deepcopy(cards[3])
        replacement['id'] = 'k8s-ops:05'
        replacement['order'] = 4
        replacement['code'] = '04/04'
        replacement['title'] = '探针与优雅终止（新版）'
        replacement['related_ids'] = ['k8s-ops:03']
        revised['domains'][0]['cards'] = [cards[0], cards[1], cards[2], replacement]

        replaced = store.import_pack(revised, fmt='json', strict=True, mode='replace')
        self.assertEqual(replaced['count'], 4)
        items = store.list_cards(domain='k8s-ops', now=now)['items']
        self.assertEqual([item['id'] for item in items],
                         ['k8s-ops:01', 'k8s-ops:02', 'k8s-ops:03', 'k8s-ops:05'])
        self.assertNotIn('k8s-ops:04', [item['id'] for item in items])
        card1 = next(item for item in items if item['id'] == 'k8s-ops:01')
        self.assertEqual(card1['title'], 'Pod 资源请求与限制（修订）')
        self.assertTrue(card1['summary'].startswith('修订版原理：'))
        self.assertEqual(card1['reviews'], 1)
        self.assertTrue(card1['starred'])
        self.assertEqual(card1['note'], '我的保留笔记')
        new_card = next(item for item in items if item['id'] == 'k8s-ops:05')
        self.assertEqual(new_card['title'], '探针与优雅终止（新版）')
        self.assertEqual(new_card['reviews'], 0)
        after_row = store.db.execute(
            'SELECT reviews, stability, starred, due FROM topic_progress WHERE card_id=?',
            ('k8s-ops:01',)).fetchone()
        self.assertEqual(after_row['reviews'], before_row['reviews'])
        self.assertEqual(after_row['stability'], before_row['stability'])
        self.assertEqual(after_row['starred'], before_row['starred'])
        self.assertEqual(after_row['due'], before_row['due'])

        # Merge pack: add card 6 without deleting existing cards.
        merged_pack = copy.deepcopy(revised)
        extra = copy.deepcopy(replacement)
        extra['id'] = 'k8s-ops:06'
        extra['order'] = 5
        extra['code'] = '05/05'
        extra['title'] = '排空与连接复用（补充）'
        extra['related_ids'] = ['k8s-ops:05']
        extra['quiz_a'] = copy.deepcopy(extra['quiz_a'])
        extra['quiz_a']['answer'] = 'C'
        merged_pack['domains'][0]['cards'].append(extra)

        merged = store.import_pack(merged_pack, fmt='json', strict=True, mode='merge')
        self.assertEqual(merged['count'], 5)
        merged_items = store.list_cards(domain='k8s-ops', now=now)['items']
        self.assertEqual({item['id'] for item in merged_items},
                         {'k8s-ops:01', 'k8s-ops:02', 'k8s-ops:03',
                          'k8s-ops:05', 'k8s-ops:06'})
        merged_card1 = next(item for item in merged_items if item['id'] == 'k8s-ops:01')
        self.assertEqual(merged_card1['reviews'], 1)
        self.assertTrue(merged_card1['starred'])
        self.assertEqual(merged_card1['note'], '我的保留笔记')
        merged_row = store.db.execute(
            'SELECT reviews, stability, starred, due FROM topic_progress WHERE card_id=?',
            ('k8s-ops:01',)).fetchone()
        self.assertEqual(merged_row['stability'], before_row['stability'])

    # ------------------------------------------------------------------ TC-SPEC-04
    def test_tc_spec04_local_topics_file_delivery_and_hot_reload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            topics_dir = root / 'topics'
            topics_dir.mkdir()
            study = Study(':memory:')
            civil = CivilStore(':memory:')
            topics = TopicStore(root / 'topics.sqlite')
            app = Bridge(study, 'http://127.0.0.1', civil=civil, topics=topics)
            self.assertEqual(Path(topics.primary_topics_dir()), topics_dir)
            self.assertEqual(Path(app.get_topic_spec()['topicsDir']), topics_dir)

            server = LocalServer(('127.0.0.1', 0), Handler)
            port = server.server_address[1]
            app.url = f'http://127.0.0.1:{port}'
            app.port = port
            server.app = app
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                st, raw = self._req(port, 'POST', '/topic-state', {})
                self.assertEqual(st, 200)
                self.assertEqual(len(json.loads(raw)['domains']), 3)

                (topics_dir / 'k8s-ops.json').write_text(
                    json.dumps(GOLDEN_PACK_EXAMPLE, ensure_ascii=False),
                    encoding='utf-8')
                (topics_dir / 'broken.json').write_text(
                    '{"domains": [ broken', encoding='utf-8')

                st, raw = self._req(port, 'POST', '/topic-reload', {})
                self.assertEqual(st, 200)
                reloaded = json.loads(raw)
                self.assertTrue(reloaded['ok'])
                self.assertTrue(reloaded['reloaded'])
                self.assertEqual(
                    [{'id': item['id'], 'name': item['name'],
                      'cardCount': item['cardCount']}
                     for item in reloaded['fileDomains']],
                    [{'id': 'k8s-ops', 'name': 'Kubernetes 运维', 'cardCount': 4}])
                self.assertEqual([item['file'] for item in reloaded['skippedFiles']],
                                 ['broken.json'])
                self.assertTrue(reloaded['skippedFiles'][0]['error'])
                self.assertEqual(reloaded['totalDomains'], 4)
                self.assertEqual(Path(reloaded['topicsDir']), topics_dir)

                st, raw = self._req(port, 'POST', '/topic-state', {})
                self.assertEqual(st, 200)
                state = json.loads(raw)
                file_entry = next(d for d in state['domains'] if d['id'] == 'k8s-ops')
                self.assertEqual(file_entry['source'], 'file')
                self.assertFalse(file_entry['isCustom'])
                self.assertEqual(file_entry['cardCount'], 4)

                st, raw = self._req(port, 'POST', '/topic-next', {'domain': 'k8s-ops'})
                self.assertEqual(st, 200)
                nxt = json.loads(raw)
                self.assertEqual(nxt['card']['id'], 'k8s-ops:01')
                self.assertEqual(nxt['card']['domainName'], 'Kubernetes 运维')

                (topics_dir / 'k8s-ops.json').unlink()
                st, raw = self._req(port, 'POST', '/topic-reload', {})
                self.assertEqual(st, 200)
                reloaded2 = json.loads(raw)
                self.assertEqual(reloaded2['fileDomains'], [])
                self.assertEqual(reloaded2['totalDomains'], 3)
                self.assertEqual([item['file'] for item in reloaded2['skippedFiles']],
                                 ['broken.json'])

                st, raw = self._req(port, 'POST', '/topic-state', {})
                self.assertEqual(st, 200)
                self.assertNotIn('k8s-ops',
                                 [d['id'] for d in json.loads(raw)['domains']])
                st, raw = self._req(port, 'POST', '/topic-next', {'domain': 'k8s-ops'})
                self.assertEqual(st, 400)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
                topics.close()
                civil.close()
                study.db.close()

    # ------------------------------------------------------------------ TC-SPEC-05
    def test_tc_spec05_external_agent_http_loop_and_popup_geometry(self):
        server = LocalServer(('127.0.0.1', 0), Handler)
        port = server.server_address[1]
        old_url, old_port = self.app.url, self.app.port
        self.app.url = f'http://127.0.0.1:{port}'
        self.app.port = port
        server.app = self.app
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            st, raw = self._req(port, 'GET', '/topic-spec')
            self.assertEqual(st, 200)
            spec = json.loads(raw)
            for key in ('specVersion', 'endpointUrl', 'topicsDir', 'builtinDomainIds',
                        'existingDomains', 'schema', 'budgets', 'goldenExample',
                        'agentBrief', 'llmPrompt'):
                self.assertIn(key, spec)
            self.assertEqual(spec['endpointUrl'], f'http://127.0.0.1:{port}')
            self.assertIn('agent-dev', spec['builtinDomainIds'])
            self.assertIn('/topic-spec?format=md', spec['agentBrief'])

            st, raw = self._req(port, 'GET', '/topic-spec?format=md')
            self.assertEqual(st, 200)
            md_spec = raw.decode('utf-8')
            self.assertIn('# 幕间 · 领域导学外部 Agent 填充规范', md_spec)
            self.assertIn('## 7. 本地 HTTP 直连三步闭环', md_spec)

            st, raw = self._req(port, 'GET', '/topic-spec?format=schema')
            self.assertEqual(st, 200)
            schema = json.loads(raw)
            self.assertEqual(schema['properties']['version']['const'], 2)

            st, raw = self._req(port, 'GET', '/topic-spec?format=json&topic=Kubernetes')
            self.assertEqual(st, 200)
            spec_topic = json.loads(raw)
            self.assertIn('目标主题：Kubernetes', spec_topic['agentBrief'])
            self.assertIn('目标主题：Kubernetes', spec_topic['llmPrompt'])

            flawed = copy.deepcopy(GOLDEN_PACK_EXAMPLE)
            flawed['domains'][0]['cards'][0]['summary'] += ' https://example.com'
            st, raw = self._req(port, 'POST', '/topic-validate', {
                'pack': flawed, 'strict': True})
            self.assertEqual(st, 200)
            flawed_report = json.loads(raw)
            self.assertFalse(flawed_report['ok'])
            self.assertTrue(flawed_report['warnings'])
            hit = next(w for w in flawed_report['warnings'] if w['code'] == 'RAW_URL')
            self.assertEqual(hit['domainId'], 'k8s-ops')
            self.assertEqual(hit['cardId'], 'k8s-ops:01')
            self.assertEqual(hit['field'], 'summary')
            self.assertTrue(hit['message'])
            self.assertTrue(flawed_report['strict'])
            self.assertEqual(flawed_report['format'], 'json')
            self.assertEqual(flawed_report['domainCount'], 1)
            self.assertEqual(flawed_report['cardCount'], 4)
            self.assertEqual(
                flawed_report['stats']['domains'][0]['answerDistribution'],
                {'A': 4, 'B': 2, 'C': 2, 'D': 0})

            st, raw = self._req(port, 'POST', '/topic-validate', {
                'pack': GOLDEN_PACK_EXAMPLE, 'strict': True})
            self.assertEqual(st, 200)
            clean_report = json.loads(raw)
            self.assertTrue(clean_report['ok'])
            self.assertEqual(clean_report['errors'], [])
            self.assertEqual(clean_report['warnings'], [])

            # HTTP 400 carries the structured report for the workshop panel.
            st, raw = self._req(port, 'POST', '/topic-import', {
                'pack': flawed, 'strict': True, 'mode': 'replace'})
            self.assertEqual(st, 400)
            rejected = json.loads(raw)
            self.assertIn('error', rejected)
            self.assertIn('report', rejected)
            self.assertFalse(rejected['report']['ok'])
            self.assertIn('RAW_URL',
                          {w['code'] for w in rejected['report']['warnings']})
            self.assertNotIn('k8s-ops', self.topics.domains)

            st, raw = self._req(port, 'POST', '/topic-import', {
                'pack': GOLDEN_PACK_EXAMPLE, 'strict': True, 'mode': 'replace'})
            self.assertEqual(st, 200)
            imported = json.loads(raw)
            self.assertEqual(imported['format'], 'json')
            self.assertEqual(imported['count'], 4)
            self.assertEqual(imported['domainIds'], ['k8s-ops'])
            self.assertEqual(imported['mode'], 'replace')
            self.assertTrue(imported['strict'])
            self.assertTrue(imported['report']['ok'])
            self.assertEqual(imported['warnings'], [])

            self._open_gui()
            d = self._make_desktop()
            d.card.show()
            QApplication.processEvents()
            self.app.training.configure(dict(self.app.training.config,
                                             mode='topic', frequency='once'))
            now = 1_700_000_000
            imported_items = self.topics.list_cards(domain='k8s-ops', now=now)['items']
            self.assertEqual(len(imported_items), 4)
            checked = 0
            for listed in imported_items:
                cid = listed['id']
                self.topics.reset_card(cid)
                payload = self.topics.get_next_card(
                    domain='k8s-ops', card_id=cid, now=now)['card']
                self.assertIsNotNone(payload, cid)
                d.card.load({'id': 'topic:' + cid, 'topic': True,
                             'item': payload, 'source': 'agy'}, 'agy', False)
                d.card.show()
                QApplication.processEvents()
                panel = d.card.topic_panel
                self.assertIsNotNone(panel, cid)
                self.assertTrue(panel.guide_box.isVisible(), cid)
                self.assertEqual(d.card.width(), 462, cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)

                panel.example_btn.click()
                QApplication.processEvents()
                self.assertTrue(panel.example_box.isVisible(), cid)
                self.assertEqual(d.card.width(), 462, cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                panel.example_btn.click()
                QApplication.processEvents()
                self.assertEqual(d.card.width(), 462, cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)

                panel.kw_buttons[0].click()
                QApplication.processEvents()
                self.assertTrue(panel.drawer.isVisible(), cid)
                self.assertIn('：', panel.drawer.text(), cid)
                self.assertEqual(d.card.width(), 462, cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                panel.kw_buttons[0].click()
                QApplication.processEvents()

                panel.quiz_btn.click()
                QApplication.processEvents()
                self.assertTrue(panel.quiz_box.isVisible(), cid)
                self.assertEqual(d.card.width(), 462, cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)

                quiz = payload['activeQuiz']
                answer = str(quiz['answer']).strip()
                wrong = next(opt['key'] for opt in quiz['options']
                             if str(opt['key']).strip() != answer)
                panel.option_buttons[wrong].click()
                QApplication.processEvents()
                self.assertTrue(panel.feedback.isVisible(), cid)
                self.assertTrue(panel.fsrs_box.isVisible(), cid)
                self.assertEqual(d.card.width(), 462, cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)

                panel.grade_buttons['known'].click()
                QApplication.processEvents()
                self.assertTrue(panel.done_box.isVisible(), cid)
                self.assertEqual(d.card.width(), 462, cid)
                self.assertLessEqual(d.card.sizeHint().height(), 455, cid)
                panel.cancel_countdown()
                self.topics.reset_card(cid)
                checked += 1
            self.assertEqual(checked, 4)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            self.app.url, self.app.port = old_url, old_port

    # ------------------------------------------------------------------ TC-SPEC-06
    def test_tc_spec06_frontend_static_contract_and_zero_noise_gate(self):
        root = Path(__file__).resolve().parent
        topics_js = (root / 'topics.js').read_text(encoding='utf-8')
        topics_css = (root / 'topics.css').read_text(encoding='utf-8')
        for marker in (
            '/topic-spec', 'topic-validate', 'topic-reload',
            'data-tp-ws-copy-agent', 'data-tp-ws-validate', 'data-tp-ws-reload',
            'tp-ws-strict', 'data-tp-ws-copy-prompt', '复制 AI 制卡提示词模板',
            'data-tp-ws-domain-save', 'data-tp-ws-card-save', 'data-tp-ws-import',
            'Markdown 复习手册', 'Anki 制卡 TXT', 'tp-ws-agent-topic',
            'tp-ws-report', 'postTopicWithReport', 'wsStrictImport',
            'window.location.origin', '复制本地 Agent 填充指令',
            '下载开发规范 (.md)', '下载 JSON Schema', '刷新本地目录',
            '按 Agent 严格一致性标准拦截', '本地文件',
        ):
            self.assertIn(marker, topics_js, marker)

        banned = ('#tp-overview', '.tp-source-pill', '.tp-domain-bar', 'renderOverview',
                  'microsoft/', 'huggingface/', 'MIT', 'Apache-2.0', '延伸阅读',
                  'A卷', 'B卷', 'A/B 卷', 'refUrl', 'refLabel')
        for name, text in (('topics.js', topics_js), ('topics.css', topics_css)):
            for token in banned:
                self.assertNotIn(token, text, f'{name} contains {token}')

        self.assertIn('.tp-btn.primary', topics_css)
        self.assertIn('width: auto', topics_css)
        self.assertIn('margin-top: 0', topics_css)

        node = shutil.which('node')
        self.assertIsNotNone(node, 'node is required for --check')
        result = subprocess.run([node, '--check', 'topics.js'], cwd=str(root),
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    # ------------------------------------------------------------------ TC-SPEC-07
    def test_tc_spec07_card_id_conflict_cross_domain_hard_block(self):
        store = TopicStore(':memory:')
        self.addCleanup(store.close)
        dom_a = _golden_for_domain('dom-a', '方向甲微课')
        stored = store.import_pack(dom_a, fmt='json', strict=True, mode='replace')
        self.assertEqual(stored['domainIds'], ['dom-a'])
        self.assertEqual(store._cards['dom-a:01'][0], 'dom-a')

        dom_b = _golden_for_domain('dom-b', '方向乙微课')
        cards = dom_b['domains'][0]['cards']
        cards[0]['id'] = 'agent-dev:01'
        cards[1]['id'] = 'dom-a:01'

        report = store.validate_pack_input(dom_b, fmt='json', strict=False)
        self.assertFalse(report['ok'])
        error_pairs = {(item['code'], item['cardId']) for item in report['errors']}
        self.assertIn(('CARD_ID_CONFLICT', 'agent-dev:01'), error_pairs)
        self.assertIn(('CARD_ID_CONFLICT', 'dom-a:01'), error_pairs)

        strict_report = store.validate_pack_input(dom_b, fmt='json', strict=True)
        self.assertFalse(strict_report['ok'])
        self.assertIn('CARD_ID_CONFLICT',
                      {item['code'] for item in strict_report['errors']})

        before = {
            did: {card['id'] for card in domain['cards']}
            for did, domain in store.domains.items()
        }
        with self.assertRaises(PackValidationError) as ctx:
            store.import_pack(dom_b, fmt='json', strict=False)
        self.assertIn('CARD_ID_CONFLICT',
                      {item['code'] for item in ctx.exception.report['errors']})
        after = {
            did: {card['id'] for card in domain['cards']}
            for did, domain in store.domains.items()
        }
        self.assertEqual(after, before)
        self.assertNotIn('dom-b', store.domains)
        self.assertEqual(store._cards['agent-dev:01'][0], 'agent-dev')
        self.assertEqual(store._cards['dom-a:01'][0], 'dom-a')

        # Same pack, cross-direction duplicate card id must also be a hard error.
        clean_b = _golden_for_domain('dom-b', '方向乙微课')
        clean_c = _golden_for_domain('dom-c', '方向丙微课')
        clean_c['domains'][0]['cards'][0]['id'] = clean_b['domains'][0]['cards'][0]['id']
        cross_pack = {
            'version': 2,
            'domains': [clean_b['domains'][0], clean_c['domains'][0]],
        }
        cross_report = store.validate_pack_input(cross_pack, fmt='json', strict=False)
        self.assertFalse(cross_report['ok'])
        self.assertIn('CARD_ID_CONFLICT',
                      {item['code'] for item in cross_report['errors']})
        with self.assertRaises(PackValidationError):
            store.import_pack(cross_pack, fmt='json', strict=False)
        self.assertNotIn('dom-b', store.domains)
        self.assertNotIn('dom-c', store.domains)

    def test_tc_spec07_replace_vs_merge_related_ids(self):
        store = TopicStore(':memory:')
        self.addCleanup(store.close)
        initial = store.import_pack(GOLDEN_PACK_EXAMPLE, fmt='json', strict=True,
                                    mode='replace')
        self.assertEqual(initial['count'], 4)

        update = copy.deepcopy(GOLDEN_PACK_EXAMPLE)
        cards = update['domains'][0]['cards']
        replacement = copy.deepcopy(cards[3])
        replacement['id'] = 'k8s-ops:05'
        replacement['order'] = 4
        replacement['code'] = '04/04'
        replacement['title'] = '探针与优雅终止（新版）'
        replacement['related_ids'] = ['k8s-ops:03']
        update['domains'][0]['cards'] = [cards[0], cards[1], cards[2], replacement]
        self.assertIn('k8s-ops:04', cards[0]['related_ids'])
        self.assertIn('k8s-ops:04', cards[2]['related_ids'])

        replace_report = store.validate_pack_input(
            update, fmt='json', strict=True, sync_mode='replace')
        self.assertFalse(replace_report['ok'])
        self.assertEqual(replace_report['errors'], [])
        dangling = [w for w in replace_report['warnings']
                    if w['code'] == 'DANGLING_RELATED_ID']
        self.assertEqual({(w['cardId'], w['field']) for w in dangling},
                         {('k8s-ops:01', 'related_ids'),
                          ('k8s-ops:03', 'related_ids')})
        self.assertTrue(all('k8s-ops:04' in w['message'] for w in dangling))

        with self.assertRaises(PackValidationError) as ctx:
            store.import_pack(update, fmt='json', strict=True, mode='replace')
        self.assertFalse(ctx.exception.report['ok'])
        self.assertIn('DANGLING_RELATED_ID',
                      {w['code'] for w in ctx.exception.report['warnings']})
        self.assertEqual({c['id'] for c in store.domains['k8s-ops']['cards']},
                         {'k8s-ops:01', 'k8s-ops:02',
                          'k8s-ops:03', 'k8s-ops:04'})

        merge_report = store.validate_pack_input(
            update, fmt='json', strict=True, sync_mode='merge')
        self.assertTrue(merge_report['ok'], merge_report)
        self.assertEqual(merge_report['warnings'], [])

        merged = store.import_pack(update, fmt='json', strict=True, mode='merge')
        self.assertEqual(merged['mode'], 'merge')
        self.assertEqual({c['id'] for c in store.domains['k8s-ops']['cards']},
                         {'k8s-ops:01', 'k8s-ops:02', 'k8s-ops:03',
                          'k8s-ops:04', 'k8s-ops:05'})

    def test_tc_spec07_module_summary_trim_and_shadowed_domains(self):
        store = TopicStore(':memory:')
        self.addCleanup(store.close)
        blank = copy.deepcopy(GOLDEN_PACK_EXAMPLE)
        blank['domains'][0]['modules'][0]['summary'] = '            '
        strict_report = store.validate_pack_input(blank, fmt='json', strict=True)
        self.assertFalse(strict_report['ok'])
        blank_warnings = [w for w in strict_report['warnings']
                          if w['code'] == 'MODULE_SUMMARY_LENGTH']
        self.assertTrue(blank_warnings)
        self.assertEqual(blank_warnings[0]['domainId'], 'k8s-ops')
        self.assertEqual(blank_warnings[0]['field'], 'module.summary')
        self.assertIn('当前 0 字', blank_warnings[0]['message'])
        loose_report = store.validate_pack_input(blank, fmt='json', strict=False)
        self.assertTrue(loose_report['ok'])
        self.assertIn('MODULE_SUMMARY_LENGTH',
                      {w['code'] for w in loose_report['warnings']})

        edge = copy.deepcopy(GOLDEN_PACK_EXAMPLE)
        edge['domains'][0]['modules'][0]['summary'] = ('测' * 60) + '   '
        edge_report = store.validate_pack_input(edge, fmt='json', strict=False)
        self.assertTrue(edge_report['ok'])
        self.assertNotIn('MODULE_SUMMARY_LENGTH',
                         {w['code'] for w in edge_report['warnings']})

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            topics_dir = root / 'topics'
            topics_dir.mkdir()
            shadow_store = TopicStore(root / 'topics.sqlite')
            try:
                shadow_store.import_pack(
                    GOLDEN_PACK_EXAMPLE, fmt='json', strict=True, mode='replace')
                (topics_dir / 'k8s-ops.json').write_text(
                    json.dumps(GOLDEN_PACK_EXAMPLE, ensure_ascii=False),
                    encoding='utf-8')
                reloaded = shadow_store.reload_packs()
                self.assertEqual(
                    [item['id'] for item in reloaded['fileDomains']], ['k8s-ops'])
                self.assertEqual(reloaded['shadowedDomains'], ['k8s-ops'])
                self.assertEqual(shadow_store.domains['k8s-ops']['source'], 'custom')
            finally:
                shadow_store.close()

    def test_tc_spec07_popup_head_long_domain_name_zero_clipping(self):
        self.topics.import_pack(GOLDEN_PACK_EXAMPLE, fmt='json', strict=True,
                                mode='replace')
        self._open_gui()
        d = self._make_desktop()
        d.card.show()
        QApplication.processEvents()
        self.app.training.configure(dict(self.app.training.config,
                                         mode='topic', frequency='once'))
        now = 1_700_000_000
        payload = self.topics.get_next_card(
            domain='k8s-ops', card_id='k8s-ops:01', now=now)['card']
        self.assertIsNotNone(payload)
        self.assertEqual(payload['domainName'], 'Kubernetes 运维')
        d.card.load({'id': 'topic:k8s-ops:01', 'topic': True,
                     'item': payload, 'source': 'agy'}, 'agy', False)
        d.card.show()
        QApplication.processEvents()
        panel = d.card.topic_panel
        self.assertIsNotNone(panel)
        head_text = panel.head.text()
        self.assertTrue(head_text.endswith('首次学习'), head_text)
        self.assertNotIn('...', head_text)
        self.assertNotIn('…', head_text)
        metrics = QFontMetrics(panel.head.font())
        self.assertLessEqual(metrics.horizontalAdvance(head_text),
                             panel.head.width(), head_text)
        self.assertEqual(panel.domain_btn.toolTip(), '当前方向：Kubernetes 运维')
        self.assertEqual(d.card.width(), 462)

    def test_tc_spec07_static_polish_contract(self):
        root = Path(__file__).resolve().parent
        topics_js = (root / 'topics.js').read_text(encoding='utf-8')
        topics_css = (root / 'topics.css').read_text(encoding='utf-8')
        self.assertNotIn('或在下载入知识包', topics_js)
        self.assertIn('或在上方导入知识包', topics_js)
        edit_idx = topics_js.index('data-tp-ws-domain-edit="${esc(item.id)}"')
        self.assertLess(topics_js.rindex('去学习</button>', 0, edit_idx), edit_idx)
        primary_block = topics_css[topics_css.index('.tp-btn.primary {'):]
        primary_block = primary_block[:primary_block.index('}') + 1]
        for decl in ('width: auto;', 'margin-top: 0;', 'padding: 8px 14px;',
                     'border-radius: 10px;', 'font-size: 13px;',
                     'line-height: inherit;'):
            self.assertIn(decl, primary_block)
        banned = ('A卷', 'B卷', 'MIT', 'Apache-2.0', 'refUrl', 'refLabel')
        for name, text in (('topics.js', topics_js), ('topics.css', topics_css)):
            for token in banned:
                self.assertNotIn(token, text, f'{name} contains {token}')
        spec_doc = (root / 'TOPIC_AGENT_SPEC.md').read_text(encoding='utf-8')
        self.assertIn('CARD_ID_CONFLICT', spec_doc)


if __name__ == '__main__':
    unittest.main()
