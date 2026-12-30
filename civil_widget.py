"""Non-activating Windows popover card for civil-service exam practice."""
from __future__ import annotations

import sqlite3
import time
import webbrowser

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from civil_store import SUBJECT_NAMES, DEFAULT_RECOMMENDED_SECONDS
from watchers import LABELS

AUTO_CLOSE_SECONDS = 3
FEEDBACK_MAX_HEIGHT = 118
PANEL_TARGET_HEIGHT = 420
STEM_MAX_HEIGHT = 180
CLOCK_INTERVAL_MS = 500


def _format_material(material, siblings=None, order=None):
    """Render a reading-comprehension material (title + text + table) as plain text."""
    if not isinstance(material, dict):
        return ''
    parts = []
    title = str(material.get('title') or '').strip()
    head = '材料'
    if title:
        head += ' · ' + title
    if isinstance(siblings, list) and siblings:
        current = order if order is not None else material.get('order', 1)
        try:
            current = int(current)
        except (TypeError, ValueError):
            current = 1
        head += f'（第 {current}/{len(siblings)} 题）'
    parts.append(head)
    text = str(material.get('text') or '').strip()
    if text:
        parts.append(text)
    table = material.get('table')
    if isinstance(table, dict):
        headers = table.get('headers')
        rows = table.get('rows')
        if isinstance(headers, list) and headers:
            parts.append(' | '.join(str(cell) for cell in headers))
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, list) and row:
                    parts.append(' | '.join(str(cell) for cell in row))
    return '\n'.join(parts).strip()


class CivilPanel(QFrame):
    def __init__(self, ctrl):
        super().__init__()
        self.ctrl = ctrl
        self.entry = None
        self.auto_close_left = 0
        self._clock_started = time.monotonic()
        self._recommended = DEFAULT_RECOMMENDED_SECONDS
        self.setObjectName('paper')
        self.setMaximumHeight(424)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 12)
        layout.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.head = QLabel()
        self.head.setStyleSheet('font-size:13px;font-weight:600;color:#505bde')
        self.head.setTextFormat(Qt.PlainText)
        top.addWidget(self.head)
        top.addStretch()

        self.star = QPushButton('☆')
        self.star.setObjectName('star')
        self.star.setFixedSize(28, 28)
        self.star.setToolTip('收藏题目')
        self.star.clicked.connect(self.toggle_favorite)
        top.addWidget(self.star)

        self.open_btn = QPushButton('刷题页 ↗')
        self.open_btn.setObjectName('play')
        self.open_btn.clicked.connect(self.open_page)
        top.addWidget(self.open_btn)

        self.close_btn = QPushButton('×')
        self.close_btn.setObjectName('x')
        self.close_btn.setProperty('wordpauseCloseBtn', True)
        self.close_btn.setAccessibleName('关闭刷题卡')
        self.close_btn.setToolTip('收起，本次任务不再弹出')
        self.close_btn.setFixedSize(28, 28)
        self.close_btn.clicked.connect(ctrl.dismiss)
        top.addWidget(self.close_btn)
        layout.addLayout(top)

        sub = QHBoxLayout()
        sub.setSpacing(6)
        self.meta = QLabel()
        self.meta.setStyleSheet('color:#677392;font-size:12px')
        self.meta.setTextFormat(Qt.PlainText)
        self.meta.setWordWrap(False)
        self.meta.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        sub.addWidget(self.meta, 1)

        self.timer_label = QLabel()
        self.timer_label.setObjectName('civilTimer')
        self.timer_label.setStyleSheet(
            'color:#505bde;font-size:12px;font-weight:600;background:#f1f3ff;'
            'border-radius:7px;padding:1px 7px;'
        )
        self.timer_label.setTextFormat(Qt.PlainText)
        self.timer_label.setToolTip('本题用时 / 建议用时')
        self.timer_label.setWordWrap(False)
        sub.addWidget(self.timer_label)
        self.stopwatch_label = self.timer_label
        layout.addLayout(sub)

        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet('QScrollArea { background: transparent; }')
        stem_wrap = QWidget()
        stem_wrap.setStyleSheet('background: transparent;')
        stem_box = QVBoxLayout(stem_wrap)
        stem_box.setContentsMargins(0, 0, 4, 0)
        stem_box.setSpacing(4)
        self.material_label = QLabel()
        self.material_label.setWordWrap(True)
        self.material_label.setTextFormat(Qt.PlainText)
        self.material_label.setStyleSheet(
            'font-size:12px;color:#3d4770;background:#f5f6fd;border-radius:8px;'
            'padding:6px 8px;'
        )
        self.material_label.hide()
        stem_box.addWidget(self.material_label)
        self.stem = QLabel()
        self.stem.setWordWrap(True)
        self.stem.setTextFormat(Qt.PlainText)
        self.stem.setStyleSheet('font-size:14px;font-weight:600;color:#19254a;')
        stem_box.addWidget(self.stem)
        stem_box.addStretch()
        self.scroll.setWidget(stem_wrap)
        layout.addWidget(self.scroll)

        self.opt_box = QVBoxLayout()
        self.opt_box.setSpacing(5)
        self.option_buttons = {}
        for key in ('A', 'B', 'C', 'D'):
            btn = QPushButton()
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, k=key: self.choose(k))
            self.option_buttons[key] = btn
            self.opt_box.addWidget(btn)
        layout.addLayout(self.opt_box)

        self.feedback_scroll = QScrollArea()
        self.feedback_scroll.setFrameShape(QFrame.NoFrame)
        self.feedback_scroll.setWidgetResizable(True)
        self.feedback_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.feedback_scroll.setMaximumHeight(FEEDBACK_MAX_HEIGHT)
        self.feedback_scroll.setStyleSheet(
            'QScrollArea { background:#f7f8fe; border-radius:9px; }'
        )
        fb_wrap = QWidget()
        fb_wrap.setStyleSheet('background: transparent;')
        fb_box = QVBoxLayout(fb_wrap)
        fb_box.setContentsMargins(9, 7, 9, 7)
        fb_box.setSpacing(0)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.setTextFormat(Qt.PlainText)
        self.feedback.setStyleSheet('font-size:12px;color:#455273;background:transparent;')
        fb_box.addWidget(self.feedback)
        fb_box.addStretch()
        self.feedback_scroll.setWidget(fb_wrap)
        self.feedback_scroll.hide()
        self.feedback_box = self.feedback_scroll
        layout.addWidget(self.feedback_scroll)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.next_btn = QPushButton('下一题')
        self.next_btn.setObjectName('play')
        self.next_btn.clicked.connect(self.next_question)
        self.next_btn.hide()
        footer.addWidget(self.next_btn)

        self.action_btn = QPushButton('收起')
        self.action_btn.setObjectName('reveal')
        self.action_btn.clicked.connect(self.finish_action)
        self.action_btn.hide()
        footer.addWidget(self.action_btn, 1)
        layout.addLayout(footer)

        for btn in (self.star, self.open_btn, self.close_btn, self.next_btn, self.action_btn):
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setCursor(Qt.PointingHandCursor)

        self.auto_close_timer = QTimer(self)
        self.auto_close_timer.setInterval(1000)
        self.auto_close_timer.timeout.connect(self._tick_auto_close)

        self.clock_timer = QTimer(self)
        self.clock_timer.setInterval(CLOCK_INTERVAL_MS)
        self.clock_timer.timeout.connect(self._tick_clock)
        self.timer = self.clock_timer

    # ------------------------------------------------------------ stopwatch
    def _recommended_seconds(self, question=None):
        source = question if isinstance(question, dict) else {}
        try:
            return max(5, int(source.get('recommendedSeconds', DEFAULT_RECOMMENDED_SECONDS)))
        except (TypeError, ValueError):
            return DEFAULT_RECOMMENDED_SECONDS

    def _set_stopwatch_text(self, elapsed_seconds, recommended=None):
        rec = self._recommended if recommended is None else int(recommended)
        seconds = max(0, int(elapsed_seconds))
        self.timer_label.setText(f'{seconds}s / 建议{rec}s')

    def _start_clock(self, started_at, recommended):
        self.clock_timer.stop()
        self._clock_started = float(started_at)
        self._recommended = int(recommended)
        self._tick_clock()
        self.clock_timer.start()

    def _stop_clock(self):
        if self.clock_timer.isActive():
            self.clock_timer.stop()

    def _tick_clock(self):
        if not self.entry or 'result' in self.entry:
            self._stop_clock()
            return
        elapsed = max(0, int(time.monotonic() - self._clock_started))
        self._set_stopwatch_text(elapsed)

    # ---------------------------------------------------------- auto close
    def _stop_auto_close(self):
        self.auto_close_timer.stop()
        self.auto_close_left = 0

    def _start_auto_close(self, seconds=AUTO_CLOSE_SECONDS):
        self._stop_auto_close()
        self.auto_close_left = max(1, int(seconds))
        self.action_btn.setText(f'收起 ({self.auto_close_left}s)')
        self.auto_close_timer.start()

    def _complete(self):
        self._stop_auto_close()
        self._stop_clock()
        getattr(self.ctrl, 'civil_completed', self.ctrl.dismiss)()

    def _tick_auto_close(self):
        if not self.isVisible() or not self.entry or 'result' not in self.entry:
            self._stop_auto_close()
            return
        self.auto_close_left -= 1
        if self.auto_close_left <= 0:
            self._stop_auto_close()
            self._complete()
            return
        self.action_btn.setText(f'收起 ({self.auto_close_left}s)')

    def hideEvent(self, event):
        self._stop_auto_close()
        self._stop_clock()
        super().hideEvent(event)

    def _style_option(self, key, state='idle'):
        styles = {
            'idle': 'QPushButton { text-align:left; padding:5px 10px; border-radius:9px; background:#f5f7fd; color:#19254a; font-weight:500; } QPushButton:hover { background:#e8edff; }',
            'correct': 'QPushButton { text-align:left; padding:5px 10px; border-radius:9px; background:#def6ee; color:#14715c; font-weight:600; }',
            'wrong': 'QPushButton { text-align:left; padding:5px 10px; border-radius:9px; background:#ffedf1; color:#ac435b; font-weight:600; }',
            'muted': 'QPushButton { text-align:left; padding:5px 10px; border-radius:9px; background:#f7f8fc; color:#7a86a4; font-weight:500; }',
        }
        self.option_buttons[key].setStyleSheet(styles[state])

    # -------------------------------------------------------------- binding
    def bind(self, entry):
        self._stop_auto_close()
        self._stop_clock()
        self.entry = entry
        q = entry['question']
        source = entry.get('source') or getattr(self.ctrl, 'source', None) or 'agy'
        subject_name = SUBJECT_NAMES.get(q['subject'], q['subject'])
        self.head.setText(f"{LABELS.get(source, source)}   /   考公刷题")
        diff_label = {1: '基础', 2: '中等', 3: '进阶'}.get(int(q.get('difficulty', 2)), '中等')
        material = q.get('material')
        siblings = q.get('materialSiblings') or []
        meta = f"{subject_name} · {q.get('topic') or '行测'} · {diff_label}"
        if isinstance(material, dict) and siblings:
            meta += f" · 材料第 {material.get('order', 1)}/{len(siblings)} 题"
        self.meta.setText(meta)
        self.meta.setToolTip(meta)
        fav = bool(q.get('isFavorite'))
        self.star.setText('★' if fav else '☆')

        material_text = _format_material(material, siblings,
                                         material.get('order') if isinstance(material, dict) else None)
        if material_text:
            self.material_label.setText(material_text)
            self.material_label.show()
        else:
            self.material_label.hide()
            self.material_label.setText('')
        self.stem.setText(q['stem'])

        recommended = self._recommended_seconds(q)
        opt_map = {item['key']: item['text'] for item in q.get('options', [])}
        res = entry.get('result')
        for key in ('A', 'B', 'C', 'D'):
            text = opt_map.get(key, '')
            btn = self.option_buttons[key]
            btn.setVisible(bool(text))
            btn.setText(f"{key}.  {text}")
            btn.setEnabled(res is None)
            if res is None:
                self._style_option(key, 'idle')
            elif key == res['answer']:
                self._style_option(key, 'correct')
            elif key == res['chosen']:
                self._style_option(key, 'wrong')
            else:
                self._style_option(key, 'muted')

        if res is not None:
            rec = res.get('recommendedSeconds', recommended)
            try:
                rec = max(5, int(rec))
            except (TypeError, ValueError):
                rec = recommended
            verdict = '回答正确' if res['isCorrect'] else f"回答错误 · 正确答案 {res['answer']}"
            lines = [verdict]
            key_point = str(res.get('keyPoint') or q.get('keyPoint') or '').strip()
            if key_point:
                lines.append(f'技巧：{key_point}')
            exp = str(res.get('explanation') or '').strip()
            if exp:
                lines.append(f'解析：{exp}')
            self.feedback.setText('\n'.join(lines))
            self.feedback_scroll.show()
            self.next_btn.show()
            self.action_btn.show()
            elapsed_ms = res.get('elapsedMs')
            if elapsed_ms is None:
                started = entry.get('started_at', self._clock_started)
                elapsed_ms = max(0, int((time.monotonic() - float(started)) * 1000))
            self._recommended = rec
            self._set_stopwatch_text(max(0, int(elapsed_ms) // 1000), rec)
            if res.get('auto_close'):
                self._start_auto_close(AUTO_CLOSE_SECONDS)
            else:
                self.action_btn.setText(res.get('next_label') or '收起')
        else:
            self.feedback_scroll.hide()
            self.feedback.setText('')
            self.next_btn.hide()
            self.action_btn.hide()
            started = entry.get('started_at')
            if not isinstance(started, (int, float)):
                started = time.monotonic()
                entry['started_at'] = started
            self._start_clock(started, recommended)

        self._sync_heights()

    # --------------------------------------------------------------- layout
    def _sync_heights(self):
        fb_visible = not self.feedback_scroll.isHidden()
        if fb_visible:
            needed = self.feedback.heightForWidth(372) + 18
            fb_h = max(42, min(FEEDBACK_MAX_HEIGHT, needed))
        else:
            fb_h = 0

        # Measure everything except the two variable scroll panes.
        self.scroll.setFixedHeight(0)
        self.feedback_scroll.setFixedHeight(0)
        self.layout().invalidate()
        self.layout().activate()
        base = self.sizeHint().height()
        budget = max(56, PANEL_TARGET_HEIGHT - base)

        stem_needed = self.stem.heightForWidth(372) + 8
        if not self.material_label.isHidden():
            stem_needed += self.material_label.heightForWidth(356) + 12

        if fb_visible:
            fb_h = min(fb_h, max(42, budget - 44))
            self.feedback_scroll.setFixedHeight(fb_h)
            stem_h_budget = budget - fb_h
        else:
            self.feedback_scroll.setFixedHeight(0)
            stem_h_budget = budget
        stem_h = max(34, min(STEM_MAX_HEIGHT, stem_needed, stem_h_budget))
        self.scroll.setFixedHeight(stem_h)

        self.layout().invalidate()
        self.layout().activate()
        _ = fb_visible

    # ----------------------------------------------------------- interaction
    def choose(self, key):
        if not self.entry or 'result' in self.entry:
            return
        q = self.entry['question']
        started = self.entry.get('started_at')
        if not isinstance(started, (int, float)):
            started = self._clock_started
        elapsed_ms = max(1, int((time.monotonic() - float(started)) * 1000))
        self._stop_clock()
        try:
            res = self.ctrl.app.apply('/civil-submit', {
                'questionId': q['id'],
                'chosen': key,
                'elapsedMs': elapsed_ms,
            })
        except (ValueError, sqlite3.Error) as exc:
            self.feedback.setText(f'提交失败：{exc}')
            self.feedback_scroll.show()
            self._sync_heights()
            return
        auto = not getattr(self.ctrl, 'manual', True)
        res_view = dict(
            chosen=key,
            answer=res['correctAnswer'],
            isCorrect=bool(res['isCorrect']),
            explanation=res.get('explanation', ''),
            keyPoint=res.get('keyPoint') or q.get('keyPoint') or '',
            elapsedMs=res.get('elapsedMs', elapsed_ms),
            recommendedSeconds=res.get('recommendedSeconds', self._recommended_seconds(q)),
            paceState=res.get('paceState', ''),
            auto_close=auto,
            next_label='收起',
        )
        self.entry['result'] = res_view
        self.ctrl.app.log(
            self.entry.get('source') or getattr(self.ctrl, 'source', None) or 'agy',
            f"考公刷题 · {'正确' if res_view['isCorrect'] else '错题'} ({SUBJECT_NAMES.get(q['subject'], q['subject'])})",
        )
        self.bind(self.entry)
        self.resize_card()

    def next_question(self):
        self._stop_auto_close()
        self._stop_clock()
        entry = self.ctrl.pending.get(self.ctrl.target)
        if not entry or entry.card is not self.entry:
            self.ctrl.dismiss()
            return
        exclude_id = self.entry['question']['id'] if self.entry else None
        card = self.ctrl.civil_card(self.ctrl.source or 'agy', exclude_id=exclude_id)
        if not card:
            self.feedback.setText('当前筛选条件下暂无更多题目')
            self.feedback_scroll.show()
            self._sync_heights()
            return
        entry.due = 0.
        self.ctrl.replace_visible(entry, card)

    def finish_action(self):
        self._stop_auto_close()
        res = self.entry.get('result') if self.entry else None
        if res and res.get('auto_close'):
            self._complete()
            return
        slot = self.ctrl.pending.get(self.ctrl.target)
        if slot and slot.card is self.entry and slot.due:
            self.ctrl.skip_delay()
        else:
            self.ctrl.dismiss()

    def toggle_favorite(self):
        if not self.entry:
            return
        q = self.entry['question']
        try:
            res = self.ctrl.app.apply('/civil-favorite', {'questionId': q['id']})
        except (ValueError, sqlite3.Error):
            return
        q['isFavorite'] = bool(res.get('isFavorite'))
        self.star.setText('★' if q['isFavorite'] else '☆')

    def open_page(self):
        self._stop_auto_close()
        self._stop_clock()
        webbrowser.open(self.ctrl.app.url + '/#civil')
        self.ctrl.dismiss()

    def resize_card(self):
        self.layout().activate()
        self.ctrl.card.layout().invalidate()
        self.ctrl.card.layout().activate()
        self.ctrl.card.adjustSize()
        if not self.ctrl.position():
            self.ctrl.suspend()
