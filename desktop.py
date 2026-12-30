"""Non-activating Windows owned popover. No browser or host modification required."""
from __future__ import annotations

import ctypes
import html
import random
import re
import sqlite3
import sys
import threading
import time
import webbrowser
from datetime import date
from pathlib import Path

import win32api
import win32con as wc
import win32gui as gui
from PySide6.QtCore import Qt, QTimer, QPoint, QVariantAnimation, QEasingCurve, Signal, QEvent
from PySide6.QtGui import QIcon, QPainter, QPolygon, QColor
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsDropShadowEffect, QHBoxLayout,
                               QLabel, QLineEdit, QMenu, QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget)

from watchers import LABELS
from composer import Locator, Target, Probe, Pending, placement, resolve
from study import answer_correct, cloze_sentence, card_examples
from game_widget import GamePanel
from civil_widget import CivilPanel
from topic_widget import TopicPanel
from rest_picker import RestPicker
from training import ACTIVITIES

from agent_windows import host_windows
from agent_catalog import NATIVE
ICON = str(Path(__file__).with_name('mark.svg'))


def motion_allowed():
    enabled = ctypes.c_int(1)
    # SPI_GETCLIENTAREAANIMATION follows the Windows accessibility preference.
    ctypes.windll.user32.SystemParametersInfoW(0x1042,0,ctypes.byref(enabled),0)
    return bool(enabled.value)


def say(word, lang, report):
    import pythoncom
    pythoncom.CoInitialize()
    try:
        from win32com.client import Dispatch
        speaker = Dispatch("SAPI.SpVoice")
        voices = speaker.GetVoices("Language="+("411" if lang=="ja" else "409"))
        if not voices.Count:
            report.emit(lang, '缺少日语语音包' if lang=='ja' else '缺少英语语音包')
            return
        speaker.Voice = voices.Item(0)
        speaker.Speak(word)
    except Exception:
        report.emit(lang,'发音不可用')
    finally:
        pythoncom.CoUninitialize()


CSS = """
QFrame#paper { background:#ffffff; border:1px solid #d9e0ee; border-radius:18px; }
QLabel, QPushButton { color:#19254a; font-family:'Microsoft YaHei UI'; font-size:13px; background:transparent; }
QLabel#byline { color:#505bde; font-size:12px; font-weight:600; }
QLabel#term { font-family:Georgia; font-weight:bold; font-size:32px; }
QLabel#ipa { color:#677392; font-family:'Segoe UI'; font-size:16px; }
QLabel#sample { color:#455273; font-family:'Segoe UI'; font-size:15px; }
QLabel#translation {font-size:16px; font-weight:600; }
QPushButton { border:0; border-radius:9px; padding:7px 6px; font-weight:600; }
QPushButton:hover {background:#edf1ff;}
QPushButton#x { font:20px 'Segoe UI'; color:#737f9c; padding:0px; }
QPushButton#play {font-size:12px;color:#505bde; padding:4px 8px;background:#f1f3ff;}
QPushButton#reveal { background:#505bde; color:#fff; padding:8px; }
QPushButton#reveal:hover { background:#3c47c8; }
QPushButton#again { color:#ac435b; background:#ffedf1; }
QPushButton#hard { color:#926324; background:#fff4db; }
QPushButton#known { color:#14715c; background:#def6ee; }
QPushButton#again:hover { background:#ffdbe3; }
QPushButton#hard:hover { background:#ffe9b6; }
QPushButton#known:hover { background:#c2efdf; }
QPushButton#master { color:#434ec4; background:#eceeff; font-size:12px; padding:5px 10px; border-radius:8px; }
QPushButton#master:hover { background:#dfe3ff; }
QPushButton#star { font:22px 'Segoe UI'; color:#b68a2c; padding:0px; border-radius:8px; }
QPushButton#star:hover { background:#fff5d9; color:#d49400; }
QPushButton#mode { font-size:12px; color:#677392; padding:4px 10px; min-height:22px; border-radius:7px; }
QPushButton#mode:hover { background:#edf1ff; }
QPushButton#mode:checked { background:#eff1ff; color:#505bde; }
QPushButton#exBtn { font-size:14px; color:#505bde; background:#f1f3ff; padding:1px 7px; }
QPushButton#exBtn:hover { background:#dfe3ff; }
QPushButton#readEx { font-size:12px; color:#505bde; padding:2px 7px; background:#f1f3ff; }
QPushButton#check { background:#505bde; color:#fff; padding:5px 12px; }
QPushButton#check:hover { background:#3c47c8; }
QPushButton#reveal { background:#505bde; color:#fff; padding:8px; }
QLineEdit#answer { background:#f7f8fe; border:1px solid #d9e0ee; border-radius:8px; padding:5px 8px;
                   color:#19254a; font-family:'Segoe UI'; font-size:14px; }
QLineEdit#answer:focus { border-color:#505bde; }
QLabel#verdict { font-size:13px; font-weight:600; }
QLabel#translation { font-size:16px; font-weight:600; }
"""

MODE_LABELS = dict(normal='看', spell='拼', dictation='听', cloze='填')
MODE_TITLES = dict(normal='看词', spell='拼写', dictation='听写', cloze='例句填空')
POPUP_MODE_LABELS = (
    ('plan', '按计划执行'),
    ('topic', '领域导学'),
    ('words', '只背单词'),
    ('civil', '只刷考公题'),
    ('games', '自由练习'),
    ('relax', '只玩放松游戏'),
)
UNTOUCHED_GAME_TIMEOUT = 30.0
UNTOUCHED_CARD_TIMEOUT = 45.0
UNFOCUSED_GAME_TIMEOUT = 60.0
IDLE_GAME_TIMEOUT = 180.0
STALE_TURN_UNTOUCHED_EXTRA = 5.0


class Card(QWidget):
    voice_error = Signal(str,str)

    def __init__(self, controller):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus
                         | Qt.NoDropShadowWindowHint)
        self.ctrl = controller
        self.below = False
        self.mode = 'normal'
        self.checked = False
        self.revealed = False
        self.example_index = 0
        self.input_active = False
        self.examples = []
        self.stacked = False
        self.voice_error.connect(self.speech_hint)
        self.setWindowTitle('幕间')
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet(CSS)
        self.setFixedWidth(462)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14,14,14,17)
        frame = QFrame(self)
        self.word_panel = frame
        self.game_panel = None
        self.civil_panel = None
        self.topic_panel = None
        self.topic_card = None
        self.picker = None
        frame.setObjectName("paper")
        outer.addWidget(frame)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(25)
        shadow.setOffset(0,4)
        from PySide6.QtGui import QColor
        shadow.setColor(QColor(17,28,70,55))
        frame.setGraphicsEffect(shadow)
        stack = QVBoxLayout(frame)
        stack.setContentsMargins(18,10,18,15)
        stack.setSpacing(6)

        def label(parent, name, wrap=False):
            item = QLabel()
            item.setObjectName(name)
            item.setWordWrap(wrap)
            item.setTextFormat(Qt.PlainText)
            parent.addWidget(item)
            return item

        def button(parent, name, text, handler):
            b = QPushButton(text)
            b.setObjectName(name)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(handler)
            parent.addWidget(b)
            return b

        top = QHBoxLayout()
        top.setSpacing(6)
        stack.addLayout(top)
        label(top,'logo').setPixmap(QIcon(ICON).pixmap(22,22))
        self.byline = label(top,'byline')
        top.addStretch()
        self.master_btn = button(top,'master','熟词',self.master)
        self.master_btn.setToolTip('太简单 / 已掌握，直接标记为熟词')
        self.master_btn.setAccessibleName("标记为熟词")
        self.star = button(top,'star','☆',self.toggle_star)
        self.star.setFixedSize(34,34)
        self.star.setToolTip('收藏 / 取消收藏')
        self.star.setAccessibleName("收藏单词")
        self.close_btn = button(top,'x','×',controller.dismiss)
        self.close_btn.setProperty('wordpauseCloseBtn', True)
        self.close_btn.setFixedSize(30,30)
        self.close_btn.setAccessibleName("收起词卡")
        self.close_btn.setToolTip("收起，本次任务不再弹出")

        modes = QHBoxLayout()
        modes.setSpacing(4)
        stack.addLayout(modes)
        self.mode_buttons = {}
        for key in ('normal', 'spell', 'dictation', 'cloze'):
            b = QPushButton(MODE_LABELS[key])
            b.setObjectName('mode')
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.setToolTip(MODE_TITLES[key])
            b.setAccessibleName(MODE_TITLES[key])
            b.clicked.connect(lambda _, m=key: self.set_mode(m, persist=True))
            modes.addWidget(b)
            self.mode_buttons[key] = b
        modes.addStretch()
        self.break_btn=button(modes,'play','玩小游戏',lambda:controller.choose_rest())
        self.break_btn.setToolTip('切换到放松游戏，完成后计入本次任务的上限')
        ipa = QHBoxLayout()
        stack.addLayout(ipa)
        self.term = label(ipa,'term')
        ipa.addSpacing(5)
        self.ipa = label(ipa,'ipa')
        ipa.addStretch()
        self.play = button(ipa,'play','听发音',self.pronounce)
        self.reading = label(stack,'ipa',True)
        self.tags_row = QWidget()
        self.tags_layout = QHBoxLayout(self.tags_row)
        self.tags_layout.setContentsMargins(0, 0, 0, 0)
        self.tags_layout.setSpacing(5)
        self.tags_layout.addStretch()
        stack.addWidget(self.tags_row)
        stack.addSpacing(3)
        self.sample = label(stack,'sample',True)
        self.sample.setTextFormat(Qt.RichText)
        self.example_bar = QWidget()
        exbar = QHBoxLayout(self.example_bar)
        exbar.setContentsMargins(0, 0, 0, 0)
        exbar.setSpacing(4)
        exbar.addStretch()
        self.ex_prev = QPushButton('‹')
        self.ex_prev.setObjectName('exBtn')
        self.ex_prev.setFocusPolicy(Qt.NoFocus)
        self.ex_prev.setCursor(Qt.PointingHandCursor)
        self.ex_prev.setToolTip('上一条例句')
        self.ex_prev.setAccessibleName('上一条例句')
        self.ex_prev.clicked.connect(lambda: self.step_example(-1))
        self.ex_count = QLabel()
        self.ex_count.setObjectName('ipa')
        self.ex_count.setTextFormat(Qt.PlainText)
        self.ex_next = QPushButton('›')
        self.ex_next.setObjectName('exBtn')
        self.ex_next.setFocusPolicy(Qt.NoFocus)
        self.ex_next.setCursor(Qt.PointingHandCursor)
        self.ex_next.setToolTip('下一条例句')
        self.ex_next.setAccessibleName('下一条例句')
        self.ex_next.clicked.connect(lambda: self.step_example(1))
        self.ex_read = QPushButton('读句')
        self.ex_read.setObjectName('readEx')
        self.ex_read.setFocusPolicy(Qt.NoFocus)
        self.ex_read.setCursor(Qt.PointingHandCursor)
        self.ex_read.setToolTip('朗读整句例句')
        self.ex_read.setAccessibleName('朗读例句')
        self.ex_read.clicked.connect(self.pronounce_example)
        exbar.addWidget(self.ex_prev)
        exbar.addWidget(self.ex_count)
        exbar.addWidget(self.ex_next)
        exbar.addWidget(self.ex_read)
        stack.addWidget(self.example_bar)
        self.ruby_box = QWidget()
        ruby_layout = QVBoxLayout(self.ruby_box)
        ruby_layout.setContentsMargins(0, 2, 0, 2)
        ruby_layout.setSpacing(0)
        self.ruby_rt = QLabel()
        self.ruby_rt.setTextFormat(Qt.PlainText)
        self.ruby_rt.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.ruby_rt.setStyleSheet("color:#505bde;font-family:'Yu Gothic UI';font-size:11px;font-weight:600;")
        self.ruby_base = QLabel()
        self.ruby_base.setTextFormat(Qt.PlainText)
        self.ruby_base.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.ruby_base.setStyleSheet("color:#19254a;font-family:'Yu Gothic UI';font-size:18px;font-weight:700;")
        ruby_layout.addWidget(self.ruby_rt)
        ruby_layout.addWidget(self.ruby_base)
        self.ruby_box.hide()
        stack.addWidget(self.ruby_box)
        self.translation = label(stack,'translation',True)
        self.gloss = label(stack,'gloss',True)
        self.gloss.setStyleSheet("color:#64708c; font-size:13px;")

        self.practice = QWidget()
        practice_layout = QVBoxLayout(self.practice)
        practice_layout.setContentsMargins(0, 4, 0, 0)
        practice_layout.setSpacing(6)
        answer_row = QHBoxLayout()
        answer_row.setSpacing(6)
        self.answer = QLineEdit()
        self.answer.setObjectName('answer')
        self.answer.setPlaceholderText('输入答案后按 Enter 检查')
        self.answer.setClearButtonEnabled(True)
        self.answer.setFocusPolicy(Qt.StrongFocus)
        self.answer.returnPressed.connect(self.check_answer)
        self.answer.installEventFilter(self)
        answer_row.addWidget(self.answer, 1)
        self.check_btn = QPushButton('检查')
        self.check_btn.setObjectName('check')
        self.check_btn.setFocusPolicy(Qt.NoFocus)
        self.check_btn.setCursor(Qt.PointingHandCursor)
        self.check_btn.clicked.connect(self.check_answer)
        answer_row.addWidget(self.check_btn)
        self.show_answer = QPushButton('查看答案')
        self.show_answer.setObjectName('readEx')
        self.show_answer.setFocusPolicy(Qt.NoFocus)
        self.show_answer.setCursor(Qt.PointingHandCursor)
        self.show_answer.clicked.connect(self.reveal_answer)
        answer_row.addWidget(self.show_answer)
        practice_layout.addLayout(answer_row)
        self.verdict = QLabel()
        self.verdict.setObjectName('verdict')
        self.verdict.setWordWrap(True)
        self.verdict.setTextFormat(Qt.PlainText)
        self.verdict.hide()
        practice_layout.addWidget(self.verdict)
        stack.addWidget(self.practice)
        stack.addSpacing(3)
        self.reveal = button(stack,'reveal','查看释义',self.flip)
        self.grades = QWidget()
        layout = QHBoxLayout(self.grades)
        layout.setSpacing(6)
        layout.setContentsMargins(0,0,0,0)
        self.buttons = []
        for grade in ('again','hard','known'):
            self.buttons.append(button(layout,grade,'',lambda _, g=grade:self.grade(g)))
        stack.addWidget(self.grades)
        self._watch_interactions()

    def _watch_interactions(self):
        """Route child input events to the popup debounce marker once."""
        for child in self.findChildren(QWidget):
            if child.property('wordpauseInteractionFilter'):
                continue
            child.installEventFilter(self)
            child.setProperty('wordpauseInteractionFilter', True)

    def load(self, card, source, manual):
        game = 'spec' in card
        civil = card.get('civil', False)
        picker = card.get('picker',False)
        topic = card.get('topic', False)
        self.topic_card = None
        self.word_panel.setVisible(not game and not civil and not picker and not topic)
        if picker:
            if self.game_panel:
                self.game_panel.hide()
                self.game_panel.entry = None
            if self.civil_panel:
                self.civil_panel.hide()
                self.civil_panel.entry = None
            if self.topic_panel:
                self.topic_panel.hide()
                self.topic_panel.entry = None
            if self.picker is None:
                self.picker=RestPicker(self.ctrl)
                self.layout().addWidget(self.picker)
                self._watch_interactions()
            self.picker.show()
            self.layout().activate()
            self.adjustSize()
            return
        if self.picker:
            self.picker.hide()
        if civil:
            if self.game_panel is not None:
                self.game_panel.hide()
                self.game_panel.entry = None
            if self.topic_panel is not None:
                self.topic_panel.hide()
                self.topic_panel.entry = None
            if self.civil_panel is None:
                self.civil_panel = CivilPanel(self.ctrl)
                self.layout().addWidget(self.civil_panel)
                self._watch_interactions()
            self.civil_panel.bind(card)
            self.civil_panel.show()
            self.civil_panel.layout().invalidate()
            self.civil_panel.layout().activate()
            self.layout().invalidate()
            self.layout().activate()
            self.adjustSize()
            return
        if self.civil_panel is not None:
            self.civil_panel.hide()
            self.civil_panel.entry = None
        if game:
            if self.topic_panel is not None:
                self.topic_panel.hide()
                self.topic_panel.entry = None
            if self.game_panel is None:
                self.game_panel = GamePanel(self.ctrl)
                self.layout().addWidget(self.game_panel)
                self._watch_interactions()
            self.game_panel.bind(card)
            self.game_panel.show()
            self.game_panel.layout().invalidate()
            self.game_panel.layout().activate()
            self.layout().invalidate()
            self.layout().activate()
            self.adjustSize()
            return
        if self.game_panel is not None:
            self.game_panel.hide()
            self.game_panel.entry = None
        if topic:
            if self.topic_panel is None:
                self.topic_panel = TopicPanel(self.ctrl)
                self.layout().addWidget(self.topic_panel)
                self._watch_interactions()
            self.topic_card = card
            self.topic_panel.bind(card)
            self.topic_panel.show()
            self.topic_panel.layout().invalidate()
            self.topic_panel.layout().activate()
            self.layout().invalidate()
            self.layout().activate()
            self.adjustSize()
            return
        if self.topic_panel is not None:
            self.topic_panel.hide()
            self.topic_panel.entry = None
        self.card = card
        self.byline.setText(LABELS[source] + ('  ·  随手背' if manual else ' 正在工作') +
                            '   /   '+card['book']+('  ·  复习' if card['version'] or card.get('memory') else '  ·  新词'))
        ja = card['lang']=='ja'
        family = 'Yu Gothic UI' if ja else 'Georgia'
        self.play.setText('听发音')
        self.play.setToolTip('播放单词发音')
        self.term.setText(card['word'])
        for size in (32,28,25,22,19,16):
            self.term.setStyleSheet(f"font-family:'{family}';font-size:{size}px;font-weight:bold;")
            self.term.ensurePolished()
            if self.term.sizeHint().width()<=292:
                break
        reading = card.get('ipa') or ''
        if reading == card.get('word'):
            reading = ''
        self.ipa.setText(reading)
        self.reading.setText(reading)
        for label in (self.ipa,self.reading):
            label.setStyleSheet("font-family:'Yu Gothic UI';font-size:16px;" if ja else "")
        self.stacked = self.ipa.sizeHint().width()+self.term.sizeHint().width()>285
        while self.tags_layout.count():
            item = self.tags_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        tag_colors = {
            'N5': ('#e3f7f0', '#126d57'), 'CET-4': ('#e3f7f0', '#126d57'),
            'N4': ('#e5f1ff', '#215a96'), 'CET-6': ('#e5f1ff', '#215a96'),
            'N3': ('#eceeff', '#434ec4'), '考研': ('#eceeff', '#434ec4'),
            'N2': ('#fff3da', '#8c5a18'), '专四': ('#fff3da', '#8c5a18'),
            '雅思': ('#fff3da', '#8c5a18'), '托福': ('#fff3da', '#8c5a18'),
            'N1': ('#ffebf0', '#a33350'), '专八': ('#ffebf0', '#a33350'),
            'GRE': ('#ffebf0', '#a33350'),
            '高频': ('#f4ecff', '#6741a6'), '错题': ('#ffe6eb', '#a82d48'),
        }
        pills = [t for t in (card.get('level_tags') or []) if t != 'JLPT'][:4]
        if card.get('songs', 0) >= 3 or card.get('occurrences', 0) >= 5:
            pills.append('高频')
        if card.get('trouble'):
            pills.append('错题')
        for text_tag in pills:
            bg, fg = tag_colors.get(text_tag, ('#f0f2f8', '#5b6680'))
            chip = QLabel(text_tag)
            chip.setStyleSheet(
                f"background:{bg};color:{fg};border-radius:5px;padding:1px 6px;"
                "font-family:'Microsoft YaHei UI';font-size:11px;font-weight:600;"
            )
            self.tags_layout.addWidget(chip)
        user_tags = [t for t in (card.get('user_tags') or []) if isinstance(t, str) and t][:8]
        for text_tag in user_tags:
            chip = QLabel(text_tag)
            chip.setStyleSheet(
                "background:transparent;color:#4b5675;border:1px solid #c9d1e4;border-radius:5px;"
                "padding:0px 5px;font-family:'Microsoft YaHei UI';font-size:11px;font-weight:500;"
            )
            self.tags_layout.addWidget(chip)
        self.tags_layout.addStretch()
        self.tags_row.setVisible(bool(pills) or bool(user_tags))
        starred = bool(card.get('starred'))
        self.star.setText('★' if starred else '☆')
        self.star.setToolTip('取消收藏' if starred else '收藏单词')
        self.star.setAccessibleName('取消收藏' if starred else '收藏单词')
        self.examples = card_examples(card)
        if not self.examples:
            self.examples = [dict(text=card.get('example') or '',
                                  match=card.get('match'), track=card.get('track'))]
        self.example_index = 0
        self.checked = False
        self.revealed = False
        self.input_active = False
        self.answer.clear()
        self.verdict.clear()
        self.verdict.hide()
        self._apply_noactivate(True)
        self.sample.setStyleSheet("font-family:'Yu Gothic UI';font-size:16px;" if ja else "")
        self.translation.setText((card['pos']+'  '+card['meaning']).strip())
        if ja and reading:
            self.ruby_rt.setText(reading)
            self.ruby_base.setText(card['word'])
        else:
            self.ruby_rt.clear()
            self.ruby_base.clear()
        self.gloss.setText(card['gloss'])
        self.reveal.setText('查看释义')
        for btn,name,secs in zip(self.buttons,['再看','模糊','记住了'],card['intervals']):
            interval = f'{secs//86400} 天后' if secs>=86400 else f'{max(1, round(secs/60))} 分钟后'
            btn.setText(name + '\n' + interval)
            btn.setToolTip(f'FSRS · 选「{name}」后，{interval}复习')
        try:
            preferred = self.ctrl.app.study.study_mode
        except AttributeError:
            preferred = 'normal'
        if preferred not in MODE_LABELS:
            preferred = 'normal'
        self.set_mode(preferred, persist=False, reset=False)
        self.adjustSize()
        if preferred == 'dictation':
            QTimer.singleShot(180, self.pronounce)

    # --- Mode logic shared by popover card ---
    def current_example(self):
        if not self.examples:
            return dict(text=self.card.get('example') or '',
                        match=self.card.get('match'), track=self.card.get('track'))
        self.example_index = max(0, min(self.example_index, len(self.examples) - 1))
        return self.examples[self.example_index]

    def cloze_for(self, example):
        temp = dict(self.card)
        temp['example'] = example.get('text') or ''
        temp['match'] = example.get('match')
        return cloze_sentence(temp, temp['example'], example.get('match'))

    def effective_mode(self):
        if self.mode == 'cloze':
            example = self.current_example()
            if not self.cloze_for(example):
                return 'spell'
        return self.mode

    def _sample_html(self, example):
        sample = example.get('text') or ''
        if not sample:
            return ''
        ja = self.card['lang'] == 'ja'
        term = html.escape((self.card.get('word') or '').strip('〜～'))
        text = html.escape(sample)
        match = example.get('match')
        if (isinstance(match, (list, tuple)) and len(match) == 2
                and all(type(v) is int for v in match)
                and 0 <= match[0] < match[1] <= len(sample)):
            first, last = match
            text = (html.escape(sample[:first]) + '<b style="color:#505bde">' +
                    html.escape(sample[first:last]) + '</b>' + html.escape(sample[last:]))
        elif term:
            pattern = re.escape(term) if ja else r'\b' + re.escape(term) + r'\b'
            text = re.sub(pattern, lambda m: '<b style="color:#505bde">' + m[0] + '</b>', text, flags=re.I)
        return text

    def render_sample(self):
        if not hasattr(self, 'card'):
            return
        example = self.current_example()
        eff = self.effective_mode()
        show_sentence = eff in ('normal', 'cloze')
        if show_sentence:
            if eff == 'cloze' and not self.checked:
                masked = self.cloze_for(example) or ''
                text = html.escape(masked).replace('______', '<b style="color:#505bde">______</b>')
            else:
                text = self._sample_html(example)
            self.sample.setToolTip(example.get('track') or self.card.get('track') or '')
            self.sample.setText(text)
            self.sample.setVisible(bool(text))
        else:
            self.sample.setVisible(False)
        show_bar = bool(self.examples) and show_sentence
        self.example_bar.setVisible(show_bar)
        if show_bar:
            multi = len(self.examples) > 1
            self.ex_prev.setVisible(multi)
            self.ex_next.setVisible(multi)
            self.ex_count.setVisible(multi)
            self.ex_count.setText(f'{self.example_index + 1} / {len(self.examples)}')
            sentence = (example.get('text') or '').strip()
            self.ex_read.setVisible(bool(sentence) and (eff != 'cloze' or self.checked))

    def step_example(self, delta):
        if len(self.examples) < 2:
            return
        self.example_index = (self.example_index + delta) % len(self.examples)
        self.ctrl.touch()
        self.render_sample()
        self.adjustSize()
        self.ctrl.position()

    def set_mode(self, mode, persist=False, reset=True):
        if mode not in MODE_LABELS:
            return
        if reset and mode != self.mode:
            self.checked = False
            self.revealed = False
            self.answer.clear()
            self.verdict.clear()
            self.verdict.hide()
            self.restore_noactivate()
        self.mode = mode
        for key, btn in self.mode_buttons.items():
            btn.setChecked(key == mode)
        if hasattr(self, 'card'):
            self.render_mode()
            self.adjustSize()
            try:
                self.ctrl.position()
            except (AttributeError, TypeError):
                pass
        if persist:
            try:
                self.ctrl.app.apply('/settings', {'study_mode': mode})
            except (AttributeError, ValueError, sqlite3.Error):
                pass
            if mode == 'dictation':
                QTimer.singleShot(140, self.pronounce)

    def render_mode(self):
        if not hasattr(self, 'card'):
            return
        eff = self.effective_mode()
        reading = self.card.get('ipa') or ''
        is_ja = self.card.get('lang') == 'ja'
        has_ruby = is_ja and bool(reading) and reading != self.card.get('word')
        normal = eff == 'normal'
        self.term.setVisible(normal or self.checked)
        # Never show Japanese kana by default on the front; display it above the word in the revealed meaning.
        show_reading = (not is_ja) and bool(reading) and (normal or eff == 'spell' or self.checked)
        self.ipa.setVisible(show_reading and not self.stacked)
        self.reading.setVisible(show_reading and self.stacked)
        self.play.setText('重听发音' if eff == 'dictation' and not self.checked else '听发音')
        self.play.show()
        self.render_sample()
        if normal:
            self.practice.hide()
            self.reveal.setText('查看释义')
            self.reveal.setVisible(not self.revealed)
            self.ruby_box.setVisible(self.revealed and has_ruby)
            self.translation.setVisible(self.revealed)
            self.gloss.setVisible(self.revealed and bool(self.card.get('gloss')))
            self.grades.setVisible(self.revealed)
            self.verdict.hide()
        else:
            self.reveal.hide()
            self.practice.show()
            self.answer.setVisible(not self.checked)
            self.check_btn.setVisible(not self.checked)
            self.show_answer.setVisible(not self.checked and eff == 'cloze')
            self.ruby_box.setVisible(self.checked and has_ruby)
            self.translation.setVisible(eff in ('spell', 'cloze') or self.checked)
            self.gloss.setVisible(self.checked and bool(self.card.get('gloss')))
            self.grades.setVisible(self.checked)
            if self.checked:
                self.verdict.show()

    def toggle_star(self):
        if not hasattr(self, 'card'):
            return
        self.ctrl.touch()
        target = not bool(self.card.get('starred'))
        try:
            self.ctrl.app.apply('/star', {'word': self.card['id'], 'starred': target})
        except (ValueError, sqlite3.Error):
            self.byline.setText('收藏失败，请稍后重试')
            return
        self.card['starred'] = target
        self.star.setText('★' if target else '☆')
        self.star.setToolTip('取消收藏' if target else '收藏单词')
        try:
            self.ctrl.app.log(self.ctrl.source, ('已收藏 · ' if target else '已取消收藏 · ') + self.card['word'])
        except (AttributeError, KeyError):
            pass

    def master(self):
        if not self.isVisible() or self.ctrl.owner is None:
            return
        try:
            self.ctrl.app.apply('/master', dict(word=self.card['id'], version=self.card['version']))
        except (ValueError, sqlite3.Error) as exc:
            self.verdict.setText(str(exc) if isinstance(exc, ValueError) else '写入失败，请检查磁盘空间')
            self.verdict.show()
            self.adjustSize()
            return
        self.ctrl.app.log(self.ctrl.source, '已标熟 · ' + self.card['word'])
        self.ctrl.word_completed()

    def check_answer(self):
        if not hasattr(self, 'card') or self.mode == 'normal' or not self.isVisible():
            return
        self.ctrl.touch()
        text = self.answer.text()
        if not text.strip():
            self.verdict.setText('请输入答案')
            self.verdict.setStyleSheet('color:#8c5a18;')
            self.verdict.show()
            self.adjustSize()
            self.ctrl.position()
            return
        ok = answer_correct(self.card, text)
        word = self.card['word']
        self.checked = True
        self.restore_noactivate()
        self.verdict.setText(('✓ 回答正确 · ' if ok else '✗ 正确答案：') + word)
        self.verdict.setStyleSheet('color:#14715c;' if ok else 'color:#a83c54;')
        self.verdict.show()
        self.render_mode()
        self.adjustSize()
        self.ctrl.position()

    def reveal_answer(self):
        if not hasattr(self, 'card') or self.effective_mode() != 'cloze' or self.checked:
            return
        if not self.isVisible():
            return
        self.ctrl.touch()
        self.checked = True
        self.restore_noactivate()
        self.verdict.setText('答案：' + self.card['word'])
        self.verdict.setStyleSheet('color:#434ec4;')
        self.verdict.show()
        self.render_mode()
        self.adjustSize()
        self.ctrl.position()

    def pronounce_example(self):
        if not hasattr(self, 'card'):
            return
        self.ctrl.touch()
        example = self.current_example()
        text = (example.get('text') or '').strip()
        if not text:
            return
        threading.Thread(target=self._speak, args=(text, self.card['lang']), daemon=True).start()

    def _card_hwnd(self):
        try:
            return int(getattr(self.ctrl, 'hwnd', None) or self.winId())
        except (TypeError, ValueError, RuntimeError):
            return 0

    def _apply_noactivate(self, enabled):
        if sys.platform != 'win32':
            return
        try:
            hwnd = self._card_hwnd()
            if not hwnd or not gui.IsWindow(hwnd):
                return
            style = gui.GetWindowLong(hwnd, wc.GWL_EXSTYLE)
            style = (style | wc.WS_EX_NOACTIVATE) if enabled else (style & ~wc.WS_EX_NOACTIVATE)
            gui.SetWindowLong(hwnd, wc.GWL_EXSTYLE, style)
        except (gui.error, OSError, AttributeError):
            pass

    def engage_input(self):
        if (not hasattr(self, 'card') or self.mode == 'normal' or self.checked
                or not self.isVisible()):
            return
        self.input_active = True
        self._apply_noactivate(False)
        self.activateWindow()
        self.raise_()
        self.answer.setFocus(Qt.MouseFocusReason)
        self.ctrl.touch()

    def restore_noactivate(self):
        self.input_active = False
        self._apply_noactivate(True)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.MouseButtonPress, QEvent.KeyPress, QEvent.FocusIn):
            # Child widgets, including the game board, do not bubble every
            # input event to Card.event(). Mark them here so active interaction
            # gets the same close debounce as the dedicated word handlers.
            if obj is not getattr(self, 'close_btn', None) and not bool(obj.property('wordpauseCloseBtn')):
                self.ctrl.touch()
        if obj is getattr(self, 'answer', None) and event.type() in (
                QEvent.MouseButtonPress, QEvent.FocusIn):
            if self.mode != 'normal' and self.isVisible():
                QTimer.singleShot(0, self.engage_input)
        return super().eventFilter(obj, event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.ActivationChange and self.input_active and not self.isActiveWindow():
            self.restore_noactivate()

    def hideEvent(self, event):
        self.restore_noactivate()
        super().hideEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor('#ffffff'))
        x,y = self.width()//2, self.height()-17
        if self.below:
            painter.drawPolygon(QPolygon([QPoint(x-10,15),QPoint(x+10,15),QPoint(x,5)]))
        else:
            painter.drawPolygon(QPolygon([QPoint(x-10,y-1),QPoint(x+10,y-1),QPoint(x,y+9)]))
        painter.end()

    def pronounce(self):
        if not self.word_panel.isVisible():return
        self.ctrl.touch()
        lang = self.card['lang']
        text = (self.card['ipa'] or self.card['word']).strip('〜～') if lang == 'ja' else self.card['word']
        threading.Thread(target=self._speak, args=(text, lang), daemon=True).start()

    def _speak(self, word, lang):
        from voice import play_mp3_file
        try:
            voice = self.ctrl.app.voice
            if voice:
                path = voice.mp3_file(word, lang)
                if play_mp3_file(path):
                    return
        except (OSError, RuntimeError, ValueError):
            pass
        say(word, lang, self.voice_error)

    def speech_hint(self, lang, message):
        if self.word_panel.isVisible() and self.card['lang']==lang:
            self.play.setText(message)
            self.adjustSize()
            self.ctrl.position()

    def flip(self):
        if not hasattr(self, 'card') or self.mode != 'normal':
            return
        self.ctrl.touch()
        self.revealed = True
        self.render_mode()
        self.adjustSize()
        self.ctrl.position()

    def grade(self, grade):
        if not self.isVisible() or self.ctrl.owner is None:
            return
        try:
            self.ctrl.app.apply('/rate',dict(word=self.card['id'], version=self.card['version'],grade=grade))
        except (ValueError,sqlite3.Error) as exc:
            self.translation.setText(str(exc) if isinstance(exc,ValueError) else '写入失败，请检查磁盘空间')
            return
        self.ctrl.app.log(self.ctrl.source,'已评分 · '+self.card['word'])
        self.ctrl.word_completed()


class Desktop:
    def __init__(self, app):
        self.app = app
        self.locator = Locator()
        self.pending = {}
        self.accepted_turns = set()
        self.target = self.anchor = None
        self.owner = self.source = None
        self.manual = False
        self.card = Card(self)
        self.hwnd = int(self.card.winId())
        self.geometry = None
        self.progress = 1.
        self.animation = QVariantAnimation()
        self.animation.setStartValue(0.)
        self.animation.setEndValue(1.)
        self.animation.setDuration(220)
        self.animation.setEasingCurve(QEasingCurve.OutCubic)
        self.animation.valueChanged.connect(self.animate)
        self.timer = QTimer()
        self.timer.setInterval(65)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.tray = QSystemTrayIcon(QIcon(ICON))
        self.tray.setToolTip("幕间 · 打开学习页")
        self.menu = QMenu()
        self.menu.addAction("打开幕间",self.open_page)
        self.menu.addAction("脑力训练",lambda:webbrowser.open(app.url+'/#games'))
        self.menu.addAction("考公刷题",lambda:webbrowser.open(app.url+'/#civil'))
        self.menu.addAction("领域导学",lambda:webbrowser.open(app.url+'/#topics'))
        self.menu.addAction("玩小游戏",lambda:webbrowser.open(app.url+'/#games/rest'))
        self.toggle = self.menu.addAction("自动弹窗")
        self.toggle.setCheckable(True)
        self.toggle.triggered.connect(lambda enabled:app.apply('/settings',{'auto':enabled}))
        self.mode_menu = QMenu("弹窗模式", self.menu)
        self.mode_actions = {}
        for mode_key, mode_label in POPUP_MODE_LABELS:
            action = self.mode_menu.addAction(mode_label)
            action.setCheckable(True)
            action.triggered.connect(
                lambda checked=False, m=mode_key: self.apply_popup_mode(m))
            self.mode_actions[mode_key] = action
        self.menu.addMenu(self.mode_menu)
        self.menu.aboutToShow.connect(self._sync_tray_menu)
        self.menu.addSeparator()
        self.menu.addAction("退出幕间",QApplication.quit)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.tray_click)
        self.tray.show()
        self._sync_tray_menu()

    @staticmethod
    def _release_entry(entry):
        if not entry:
            return
        for card in (entry.card, entry.paused, entry.rest_card):
            if isinstance(card, dict):
                card.pop('run', None)

    def _flush_card_paint(self):
        if not self.card.isVisible():
            return

        def flush():
            if not self.card.isVisible():
                return
            self.card.update()
            if self.card.word_panel.isVisible():
                self.card.word_panel.update()
            for name in ('game_panel', 'civil_panel', 'topic_panel', 'picker'):
                panel = getattr(self.card, name, None)
                if panel is None or not panel.isVisible():
                    continue
                panel.update()
                if name == 'game_panel':
                    if panel.board.isVisible():
                        panel.board.update()
                    if panel.receipt.isVisible():
                        panel.receipt.update()

        flush()
        self.card.repaint()
        QTimer.singleShot(0, flush)

    def _sync_tray_menu(self):
        self.toggle.setChecked(bool(self.app.study.settings['auto']))
        mode = self.app.training.config.get('mode')
        for key, action in self.mode_actions.items():
            action.setChecked(key == mode)

    def apply_popup_mode(self, mode_key):
        config = dict(self.app.training.config, mode=mode_key)
        self.app.apply('/game-config', config)
        self._sync_tray_menu()

    def tray_click(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.open_page()

    def open_page(self):
        webbrowser.open(self.app.url)

    def animate(self, value):
        if not self.owner or not self.card.isVisible():
            return
        try:
            self.progress = value
            if not self.position():
                # UIA bounds can move for one frame while the host reflows.
                # Keep the already visible card in place instead of turning
                # that transient geometry miss into a dismiss/reopen loop.
                self.animation.stop()
                self.progress = 1.
                self.card.setWindowOpacity(1.)
                return
            self.card.setWindowOpacity(value)
        except (gui.error,win32api.error,OSError):
            # A moving/reparenting window can throw for one animation frame.
            # Keep the pending session and retry on the next timer tick.
            self.suspend()

    def touch(self):
        if self.target in self.pending:
            entry = self.pending[self.target]
            entry.touched = True
            now = time.monotonic()
            entry.last_activity_at = now
            # Keep the card alive briefly after every interaction. The
            # explicit close button still dismisses immediately.
            entry.interacting_until = max(entry.interacting_until, now + 5.)

    def dismiss(self):
        # The close button silences this submission, including delayed follow-ups.
        owner = self.owner
        if self.target in self.pending:
            self._release_entry(self.pending[self.target])
        self.pending.pop(self.target,None)
        if owner is not None:
            for old, item in list(self.pending.items()):
                if old.window == owner and item.card and 'result' in item.card and not item.due:
                    self._release_entry(item)
                    self.pending.pop(old, None)
        self.suspend()

    def replace_visible(self,entry,card):
        if self.card.topic_panel is not None:
            self.card.topic_panel.cancel_countdown()
        self.animation.stop()
        self.progress = 1.
        self.card.setWindowOpacity(1.)
        self.geometry = None
        entry.card=card
        entry.topic_state=None
        entry.touched=False
        entry.validated=None
        now = time.monotonic()
        entry.shown_at = now
        entry.last_activity_at = now
        self.card.restore_noactivate()
        self.card.load(card,self.source,self.manual)
        if not self.position():
            self.suspend()
            return False
        self._flush_card_paint()
        with self.app.cond:
            self.app.popup_game=card.get('spec',{}).get('game')
            self.app.popup_civil=bool(card.get('civil'))
            self.app.popup_topic=bool(card.get('topic'))
            self.app.notify()
        return True

    def choose_rest(self):
        entry=self.pending.get(self.target)
        if (not entry or not entry.card or not self.owner or entry.paused or entry.due
                or 'result' in entry.card or entry.card.get('picker') or entry.card.get('civil')
                or ('run' in entry.card and entry.card['spec'].get('relax'))):
            return
        entry.paused=entry.card
        if 'spec' not in entry.card:
            c=self.card
            entry.word_state=dict(mode=c.mode,checked=c.checked,revealed=c.revealed,
                                  answer=c.answer.text(),index=c.example_index,
                                  verdict=c.verdict.text(),style=c.verdict.styleSheet())
        if entry.rest_card:
            rest,entry.rest_card=entry.rest_card,None
            self.replace_visible(entry,rest)
            return
        self.replace_visible(entry,dict(picker=True,id=entry.paused['id']))

    def start_rest(self,game):
        entry=self.pending.get(self.target)
        if not entry or not entry.paused or not entry.card or not entry.card.get('picker') or entry.due:return
        if game=='random':
            game=random.choice(self.app.training.config['rest'])
        card=self.game_card(self.app.training.start(game,self.source))
        card['freeplay']=True
        if self.replace_visible(entry,card):
            self.card.game_panel.begin()

    def return_from_rest(self):
        entry=self.pending.get(self.target)
        if not entry or not entry.paused or not entry.card or 'result' in entry.card:return
        original=entry.paused
        word='spec' not in original
        if word:
            t=self.app.training
            with t.lock:
                blocked=(self.target.event and t.config['mode']!='words'
                         and (t.config['mode']!='plan' or t.after(True)!='word'))
                if blocked or not self.app.study.still_valid(original):
                    self.dismiss()
                    return
        if entry.card.get('freeplay'):
            entry.rest_card=entry.card
        entry.paused=None
        if self.replace_visible(entry,original) and word:
            self.restore_word_state(entry)

    def restore_word_state(self,entry):
        if entry.word_state:
            c,state=self.card,entry.word_state
            c.answer.setText(state['answer'])
            c.verdict.setText(state['verdict'])
            c.verdict.setStyleSheet(state['style'])
            c.checked,c.revealed=state['checked'],state['revealed']
            c.example_index=max(0,min(state['index'],len(c.examples)-1))
            c.set_mode(state['mode'],reset=False)
            entry.word_state=None

    def schedule_more(self):
        entry=self.pending.get(self.target)
        training=self.app.training
        if not entry or not self.target.event or not training.more(entry.shown):
            return False
        reserved = {p.card['id'] for p in self.pending.values() if p.card}
        reserved.update(p.paused['id'] for p in self.pending.values() if p.paused)
        # Collect each module summary under its own lock, never nested.
        with self.app.civil.lock:
            civil_summary = self.app.civil.quick_summary()
        with self.app.topics.lock:
            topic_summary = self.app.topics.quick_summary(reserved=reserved)
        has_civil = bool(civil_summary.get('hasAvailable'))
        has_topic = bool(topic_summary.get('hasAvailable'))
        word_goal_met = training.goal_status()['goalMet']
        with training.lock:
            mode = training.config['mode']
            if mode=='civil' and not has_civil:
                return False
            if mode=='topic' and not has_topic:
                return False
            if (mode=='plan' and training.after(
                    bool(self.app.study.next_card()), has_topic=has_topic, has_civil=has_civil,
                    word_goal_met=word_goal_met,
                    civil_goal_met=bool(civil_summary.get('goalMet')),
                    topic_goal_met=bool(topic_summary.get('goalMet')))=='end'):
                return False
        entry.touched=False
        entry.due=time.monotonic()+training.config['gapSeconds']
        return True

    def word_completed(self):
        if self.schedule_more():
            entry=self.pending[self.target]
            entry.card=None
            entry.first_shown=False
            self.suspend()
        else:
            self.dismiss()

    def civil_completed(self):
        if self.schedule_more():
            entry=self.pending.get(self.target)
            if entry:
                entry.card=None
                entry.first_shown=False
            self.suspend()
        else:
            self.dismiss()

    def topic_completed(self):
        if self.schedule_more():
            entry=self.pending.get(self.target)
            if entry:
                entry.card=None
                entry.topic_state=None
                entry.first_shown=False
            self.suspend()
        else:
            self.dismiss()

    def skip_delay(self):
        entry=self.pending.get(self.target)
        if entry and entry.due and self.app.training.more(entry.shown):
            # Only refresh() may dispatch, after a live turn and composer check.
            entry.due=time.monotonic()
        else:
            self.dismiss()

    def suspend(self):
        entry = self.pending.get(self.target)
        finished_card = bool(entry and entry.card and 'result' in entry.card and not entry.due)
        keep_pending = bool(entry and entry.keep and not finished_card)
        if not keep_pending:
            self._release_entry(entry)
            if entry:
                self.pending.pop(self.target,None)
        elif (entry and entry.card and 'spec' not in entry.card
              and not entry.card.get('picker') and not entry.card.get('civil')
              and not entry.card.get('topic')
              and self.card.word_panel.isVisible()
              and getattr(self.card, 'card', None) is entry.card):
            c = self.card
            entry.word_state = dict(mode=c.mode, checked=c.checked, revealed=c.revealed,
                                    answer=c.answer.text(), index=c.example_index,
                                    verdict=c.verdict.text(), style=c.verdict.styleSheet())
        elif (entry and entry.card and entry.card.get('topic')
              and self.card.topic_panel is not None
              and self.card.topic_panel.entry is entry.card):
            entry.topic_state = self.card.topic_panel.export_state()
        if entry:
            entry.mismatch_since = 0.
        game_panel = self.card.game_panel
        if game_panel is not None:
            game_panel._stop_auto_close()
            game_panel.timer.stop()
            game_panel.tap_watchdog.stop()
        civil_panel = self.card.civil_panel
        if civil_panel is not None:
            civil_panel._stop_auto_close()
            civil_panel._stop_clock()
        topic_panel = self.card.topic_panel
        if topic_panel is not None:
            topic_panel.cancel_countdown()
        if not keep_pending:
            if game_panel is not None:
                game_panel.reset()
            if civil_panel is not None:
                civil_panel._stop_auto_close()
                civil_panel._stop_clock()
                civil_panel.entry = None
                civil_panel.hide()
            if topic_panel is not None:
                topic_panel.cancel_countdown()
                topic_panel.entry = None
                topic_panel.hide()
            if self.card.picker is not None:
                self.card.picker.hide()
        self.animation.stop()
        self.progress = 1.
        self.target = self.anchor = None
        self.card.restore_noactivate()
        if not self.pending:
            self.locator.select(None)
        if gui.IsWindow(self.hwnd):
            self.card.hide()
            self.card.setWindowOpacity(1.)
            gui.SetWindowLong(self.hwnd, wc.GWL_HWNDPARENT, 0)
        else:
            # Windows can destroy owned windows when the Agent exits.
            self.card = Card(self)
            self.hwnd = int(self.card.winId())
        self.owner = self.source = self.geometry = None
        with self.app.cond:
            self.app.popup = None
            self.app.popup_game = None
            self.app.popup_civil = False
            self.app.popup_topic = False
            self.app.notify()

    def position(self):
        if not self.owner or self.anchor is None:
            return False
        left,top = gui.ClientToScreen(self.owner,(0,0))
        _,_,w,h = gui.GetClientRect(self.owner)
        screen = win32api.GetMonitorInfo(win32api.MonitorFromWindow(self.owner,2))['Work']
        l,t,r,b = max(left,screen[0]),max(top,screen[1]),min(left+w,screen[2]),min(top+h,screen[3])
        dpi = self.card.devicePixelRatioF()
        if self.card.game_panel and not self.card.game_panel.isHidden():
            room = max(self.anchor[1]-t, b-self.anchor[3]-round(2*dpi))
            self.card.game_panel.fit_board(room/dpi)
        width, height = round(self.card.width()*dpi),round(self.card.height()*dpi)
        if r-l < width or b-t < height:
            return False
        geom = placement((l,t,r,b), self.anchor, width, height, dpi)
        if not geom:
            return False
        x,y,width,height = geom
        below = y >= self.anchor[3]
        if below != self.card.below:
            self.card.below = below
            self.card.update()
        offset = round(10*dpi*(1-self.progress))
        geom = (x, y-offset if below else y+offset, width, height)
        if geom != self.geometry:
            gui.SetWindowPos(self.hwnd,wc.HWND_TOP,*geom,wc.SWP_NOACTIVATE | wc.SWP_NOOWNERZORDER)
            self.geometry = geom
        return True

    def show_card(self, source, owner, card, manual, resumed=False):
        self.owner, self.source, self.manual = owner, source, manual
        self.animation.stop()
        motion = not resumed and self.app.study.settings['motion'] and motion_allowed()
        self.progress = 0. if motion else 1.
        self.card.setWindowOpacity(self.progress)
        self.card.load(card,source,manual)
        self.card.restore_noactivate()
        if not self.position() or gui.GetForegroundWindow() != owner:
            self.suspend()
            return
        style = gui.GetWindowLong(self.hwnd,wc.GWL_EXSTYLE)
        gui.SetWindowLong(self.hwnd,wc.GWL_EXSTYLE,style | wc.WS_EX_NOACTIVATE | wc.WS_EX_TOOLWINDOW)
        gui.SetWindowLong(self.hwnd,wc.GWL_HWNDPARENT,owner)
        self.card.show()
        self.card.adjustSize()
        self.geometry = None
        self.position()
        if gui.GetWindow(self.hwnd,wc.GW_OWNER) != owner:
            gui.SetWindowLong(self.hwnd,wc.GWL_HWNDPARENT,owner)
        if motion:
            self.animation.start()
        entry=self.pending.get(self.target)
        if (entry and 'spec' not in card and not card.get('picker') and not card.get('civil')
                and not card.get('topic') and entry.word_state):
            self.restore_word_state(entry)
        if entry and card.get('topic') and getattr(entry, 'topic_state', None) and self.card.topic_panel is not None:
            self.card.topic_panel.restore_state(entry.topic_state)
            entry.topic_state = None
        if entry and not manual and not entry.first_shown:
            entry.shown+=1
            entry.first_shown=True
        if entry:
            now = time.monotonic()
            if not entry.shown_at:
                entry.shown_at = now
                entry.last_activity_at = max(entry.last_activity_at, now)
        with self.app.cond:
            if manual:
                self.app.request = None
                self.app.request_game = None
                self.app.request_civil = False
                self.app.request_topic = False
                self.app.request_topic_card = None
            self.app.popup = source
            if card.get('picker'):
                self.app.popup_game=None
                self.app.popup_civil=False
                self.app.popup_topic=False
                self.app.notify()
            elif card.get('civil'):
                self.app.popup_game = None
                self.app.popup_civil = True
                self.app.popup_topic = False
                self.app.log(source, '已恢复考公刷题' if resumed else '已在输入框旁打开 · 考公刷题')
            elif card.get('topic'):
                self.app.popup_game = None
                self.app.popup_civil = False
                self.app.popup_topic = True
                item = card.get('item') or {}
                label = (item.get('title') or '领域导学')
                self.app.log(source, ('已恢复领域导学 · ' if resumed else '已在输入框旁打开 · ') + label)
            elif 'spec' in card:
                self.app.popup_game = card['spec']['game']
                self.app.popup_civil = False
                self.app.popup_topic = False
                self.app.log(source, ('已恢复游戏 · ' if resumed else '已在输入框旁打开 · ')+ACTIVITIES[self.app.popup_game]['name'])
            else:
                self.app.popup_civil = False
                self.app.popup_topic = False
                self.app.log(source,'已恢复当前会话的词卡' if resumed else
                             '新一轮对话 · 已在输入框旁弹词' if not manual else '已在输入框旁打开随手背')
        self._flush_card_paint()

    def tick(self):
        try:
            self.refresh()
        except (gui.error,win32api.error,OSError):
            # UIA and Win32 can briefly fail while an Agent reflows or changes
            # tabs.  Treat that as a transient observation failure, not as a
            # user dismissal.  Untouched event cards remain pending in
            # suspend() and can be shown again when the owner is readable.
            self.suspend()

    def refresh(self):
        if not gui.IsWindow(self.hwnd):
            self.dismiss()
            return
        self._sync_tray_menu()
        fg = gui.GetForegroundWindow()
        if fg == self.hwnd:
            fg = self.owner
        now = time.monotonic()
        with self.app.cond:
            windows = self.app.windows.copy()
            source = windows.get(fg)
            if source != self.app.foreground:
                self.app.foreground = source
                self.app.notify()
            turns = self.app.turns.copy()
            views = self.app.surfaces.copy()
            bindings = self.app.captions.copy()
            source_states = {key: info.get('state') for key, info in self.app.sources.items()}
            unavailable = {s for s,info in self.app.sources.items() if info['state']=='unavailable'}
            manual = bool(source and self.app.request == source and now < self.app.request_until)
            requested_game = self.app.request_game if manual else None
            requested_civil = self.app.request_civil if manual else False
            requested_topic = bool(manual and self.app.request_topic)
            requested_topic_card = self.app.request_topic_card if requested_topic else None
            requested_free = self.app.request_free
            offer, self.app.offer = self.app.offer, None
        prefs = self.app.study.settings

        def enabled(key):
            return prefs['auto'] and prefs.get(key,False)

        # Reap completed turns even when their original window is in the background.
        for job,entry in list(self.pending.items()):
            if job.event:
                present = job.event.key in turns.get(job.source,())
                source_state = source_states.get(job.source)
                if present or source_state == 'working':
                    entry.working_seen = True
                if present or job.source in unavailable:
                    entry.missing_since = 0.
                elif not entry.missing_since:
                    entry.missing_since = now
                # A single empty lifecycle snapshot is common while an Agent
                # commits its result.  Never close while the source still says
                # working.  Require a stable idle observation before closing
                # the card so a missed UIA/DB poll cannot interrupt a session.
                missing_for = now - entry.missing_since if entry.missing_since else 0.
                lifecycle_grace = job.source in ('agy', 'zcode')
                grace = (3.0 if lifecycle_grace else 2.0)
                finished = (job.source not in unavailable and source_state == 'idle'
                            and not present and missing_for >= grace)
                stale_untouched = (job.source not in unavailable and not entry.touched
                                   and not present
                                   and missing_for >= grace + STALE_TURN_UNTOUCHED_EXTRA)
                expired = (finished or stale_untouched or not enabled(job.source)
                           or windows.get(job.window)!=job.source)
            else:
                expired = job.window!=fg or source!=job.source or (not entry.card and not manual)
            if entry.due:
                expired |= not self.app.training.more(entry.shown)
            elif entry.card:
                if ('spec' not in entry.card and not entry.card.get('picker')
                        and not entry.card.get('civil') and not entry.card.get('topic')):
                    expired |= not self.app.study.still_valid(entry.card)
                    if job.event and not expired:
                        # Recheck idle word cards across midnight, plan edits and
                        # grades in other windows. Manual study is independent.
                        training=self.app.training
                        key=(date.today(),id(training.config),self.app.study.revision)
                        if entry.validated!=key:
                            with training.lock:
                                mode=training.config['mode']
                                expired |= mode!='words' and (mode!='plan' or training.after(True)!='word')
                            entry.validated=key
            elif now-job.created>4:
                expired = True
                self.app.log(job.source,'未确认当前对话的输入框，已跳过')
                if not job.event:
                    self.app.request = None
            if entry.card and not expired:
                card = entry.card
                shown_at = entry.shown_at
                idle_from = entry.last_activity_at or shown_at
                if shown_at:
                    game_intro = (('spec' in card and 'run' not in card
                                   and 'result' not in card)
                                  or bool(card.get('picker')))
                    running_game = 'spec' in card and 'run' in card
                    if game_intro:
                        if not entry.touched and now - shown_at >= UNTOUCHED_GAME_TIMEOUT:
                            expired = True
                    elif running_game:
                        if idle_from and now - idle_from >= IDLE_GAME_TIMEOUT:
                            expired = True
                        else:
                            detached = (fg != job.window
                                        or windows.get(job.window) != job.source
                                        or self.target != job
                                        or not self.card.isVisible())
                            if (detached and idle_from
                                    and now - idle_from >= UNFOCUSED_GAME_TIMEOUT):
                                expired = True
                    elif 'result' not in card:
                        if not entry.touched and now - shown_at >= UNTOUCHED_CARD_TIMEOUT:
                            expired = True
            if entry.interacting_until > now:
                expired = False
            if expired:
                self._release_entry(entry)
                del self.pending[job]

        # Repeated observations of the same turn must never create a new budget,
        # including after its last receipt was closed.
        self.accepted_turns={key for key in self.accepted_turns if key[1] in turns.get(key[0],())}
        if (offer and enabled(source) and fg == offer[0] and offer[1].source == source
                and (source,offer[1].key) not in self.accepted_turns
                and offer[1].key in turns.get(source,()) and time.time()-offer[1].at < 10):
            event = offer[1]
            self.accepted_turns.add((source,event.key))
            for old, item in list(self.pending.items()):
                done_card = bool(item.card and 'result' in item.card and not item.due)
                if (old.source==source and (not old.event or old.event.session==event.session)) or (old.window == fg and done_card):
                    self._release_entry(item)
                    del self.pending[old]
            job = Target(fg,source,event,now)
            entry = Pending(job)
            entry.working_seen = (source_states.get(source) == 'working'
                                  or event.key in turns.get(source, ()))
            self.pending[job] = entry
        elif manual:
            # Clear stale manual or already-finished result cards on this window
            # so starting a new game/practice never re-enters an old result screen.
            for old, item in list(self.pending.items()):
                done_card = bool(item.card and 'result' in item.card and not item.due)
                if old.window == fg and (not old.event or done_card):
                    self._release_entry(item)
                    del self.pending[old]
            job = Target(fg,source,None,now)
            self.pending[job] = Pending(job)

        # An unrelated foreground app, such as Edge opened from AGY, does not
        # invalidate the submitted session. Keep its untouched card visible
        # above the original owner while the Agent is still running. A real
        # Agent window in the foreground is different because it may show a
        # different session in the same host window.
        agent_focus = fg in windows
        visible = source and source not in unavailable and not gui.IsIconic(fg)
        if (self.target and (self.target not in self.pending
                or (agent_focus and (self.target.window != fg or source != self.target.source))
                or (self.owner and gui.IsIconic(self.owner)))):
            self.suspend()
        candidates = {j:e for j,e in self.pending.items() if visible and j.window==fg and j.source==source}
        if not candidates:
            self.locator.select(None)
            return

        if source in NATIVE:
            probe = self.locator.select(Probe(fg,source,tuple(candidates)))
            result = self.locator.result
        else:
            self.locator.select(None)
            probe=None
            titles={j:bindings.get(j.event.key,'') if j.event else '' for j in candidates}
            result=(probe,views.get(fg),titles,now)
        if not result or result[0] is not probe:
            if self.target and not self.owner:
                self.suspend()
            return
        _, view, titles, captured = result
        if now-captured > (2.5 if self.owner else 1.2):
            view = None
        job = resolve(candidates,view,titles)
        if self.target and self.target in self.pending:
            active_entry = self.pending[self.target]
            if job == self.target:
                active_entry.mismatch_since = 0.
            elif view is None:
                # Transient UIA miss or slow Chromium scan: keep the visible
                # card anchored in place instead of flickering off and back on.
                active_entry.mismatch_since = 0.
                return
            elif job is not None:
                active_entry.mismatch_since = 0.
                self.suspend()
            else:
                # Non-None view no longer matches this card (tab switch or
                # transient DOM/caption flicker). Debounce before hiding.
                if not active_entry.mismatch_since:
                    active_entry.mismatch_since = now
                if (now - active_entry.mismatch_since < 1.0
                        or active_entry.interacting_until > now):
                    return
                active_entry.mismatch_since = 0.
                self.suspend()
                return
        elif self.target:
            self.suspend()
        if not job:
            return
        entry = self.pending[job]
        if entry.due and now>=entry.due:
            if self.locator.job is not probe or fg!=gui.GetForegroundWindow():
                return
            if self.target==job:
                self.suspend()
            # A completed break spends this slot. Restore the paused original
            # only as the next counted card, after all turn checks have passed.
            paused=entry.paused
            entry.paused=entry.rest_card=None
            entry.card=None
            if paused:
                t=self.app.training
                with t.lock:
                    if 'spec' not in paused:
                        if self.app.study.still_valid(paused) and (t.config['mode']=='words' or
                                (t.config['mode']=='plan' and t.after(True)=='word')):
                            entry.card=paused
                    else:
                        task=paused['spec'].get('task')
                        if (task and t.config['mode']=='plan' and task==t.calendar.current()) or (
                                not task and t.config['mode']=='games' and paused['spec']['game'] in t.config['pool']):
                            entry.card=paused
            if not entry.card:
                entry.word_state=None
                entry.topic_state=None
            entry.first_shown=False
            entry.validated=None
        elif entry.due and not entry.card:
            return
        if self.owner:
            self.anchor = view.box
            entry.last = view
            if not self.position():
                # Keep an already shown card visible when the composer moves
                # briefly.  The next refresh will try the new bounds.
                return
            return
        # Never let an old observation reactivate the previous chat after switching tabs.
        if self.locator.job is not probe or fg != gui.GetForegroundWindow():
            return
        resumed = entry.card is not None
        if not resumed:
            entry.shown_at = 0.
            entry.last_activity_at = 0.
            reserved = {p.card['id'] for p in self.pending.values() if p.card}
            reserved.update(p.paused['id'] for p in self.pending.values() if p.paused)
            mode = self.app.training.config['mode']
            civil_summary = topic_summary = None
            # Collect summaries under each module's lock without nesting them.
            if mode in ('civil', 'plan'):
                with self.app.civil.lock:
                    civil_summary = self.app.civil.quick_summary()
            if mode in ('topic', 'plan'):
                with self.app.topics.lock:
                    topic_summary = self.app.topics.quick_summary(reserved=reserved)
            civil_available = bool(civil_summary and civil_summary.get('hasAvailable'))
            topic_available = bool(topic_summary and topic_summary.get('hasAvailable'))
            word_goal_met = self.app.training.goal_status()['goalMet'] if mode == 'plan' else False
            civil_goal_met = bool(civil_summary and civil_summary.get('goalMet'))
            topic_goal_met = bool(topic_summary and topic_summary.get('goalMet'))
            if not job.event and requested_topic:
                entry.card = self.topic_card(source, card_id=requested_topic_card, auto_only=False)
            elif not job.event and requested_civil:
                entry.card = self.civil_card(source)
            elif not job.event and requested_game:
                entry.card = self.game_card(self.app.training.start(requested_game,source,free=requested_free))
            elif job.event and mode == 'civil':
                entry.card = self.civil_card(source)
            elif job.event and mode == 'topic':
                entry.card = self.topic_card(source, reserved=reserved)
            else:
                after_mode = None
                with self.app.training.lock:
                    word = self.app.study.next_card(reserved=reserved)
                    spec = self.app.training.pick(
                        source, bool(word), has_topic=topic_available, has_civil=civil_available,
                        word_goal_met=word_goal_met, civil_goal_met=civil_goal_met,
                        topic_goal_met=topic_goal_met) if job.event else None
                    if spec is None:
                        entry.card = word
                    elif isinstance(spec, dict):
                        entry.card = self.game_card(spec)
                    elif job.event and mode == 'plan':
                        after_mode = self.app.training.after(
                            bool(word), has_topic=topic_available, has_civil=civil_available,
                            word_goal_met=word_goal_met, civil_goal_met=civil_goal_met,
                            topic_goal_met=topic_goal_met)
                if after_mode == 'civil':
                    entry.card = self.civil_card(source)
                elif after_mode == 'topic':
                    entry.card = self.topic_card(source, reserved=reserved)
            if not entry.card:
                self._release_entry(entry)
                self.pending.pop(job,None)
                if not job.event:
                    self.app.request = None
                    self.app.request_civil = False
                    self.app.request_topic = False
                    self.app.request_topic_card = None
                elif mode == 'civil':
                    self.app.log(source,'当前筛选条件下暂无考公题目')
                elif mode == 'topic':
                    self.app.log(source,'当前方向今日导学与到期复习已完成')
                elif mode == 'plan' and not self.app.training.config['wordsAfter']:
                    if self.app.training.config.get('topicAfter', False):
                        self.app.log(source,'今日训练已完成，今日导学也已完成')
                    else:
                        self.app.log(source,'今日训练已完成，未启用自动背词')
                else:
                    self.app.log(source,'当前范围暂无新词或到期复习词')
                return
        entry.due=0.
        self.target, self.anchor, entry.last = job, view.box, view
        self.show_card(source,fg,entry.card,job.event is None,resumed)

    def civil_card(self, source, exclude_id=None, standalone_only=True):
        with self.app.civil.lock:
            payload = self.app.civil.get_next_question(
                exclude_id=exclude_id, standalone_only=standalone_only)
            if not payload.get('question') and standalone_only:
                # Fall back to material questions when no standalone item is left.
                payload = self.app.civil.get_next_question(exclude_id=exclude_id)
        question = payload.get('question')
        if not question:
            return None
        return dict(
            id='civil:' + question['id'],
            civil=True,
            question=question,
            source=source,
            started_at=time.monotonic(),
        )

    def topic_card(self, source, card_id=None, exclude_id=None, exclude_ids=None,
                   reserved=None, auto_only=True):
        with self.app.topics.lock:
            payload = self.app.topics.get_next_card(
                card_id=card_id, exclude_id=exclude_id, exclude_ids=exclude_ids,
                reserved=reserved, auto_only=auto_only)
        card = payload.get('card')
        if not card:
            return None
        return dict(
            id='topic:' + card['id'],
            topic=True,
            item=card,
            source=source,
        )

    @staticmethod
    def game_card(spec):
        return dict(id=spec['token'],spec=spec)


def run(app, open_page=False):
    qt = QApplication(sys.argv[:1])
    qt.setApplicationName('幕间')
    qt.setQuitOnLastWindowClosed(False)
    desktop = Desktop(app)
    if open_page:
        desktop.open_page()
    qt.exec()
    desktop.dismiss()
    desktop.tray.hide()
