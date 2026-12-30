"""Non-activating popover panel for domain micro-tutor cards."""
from __future__ import annotations

import sqlite3
import time
import webbrowser

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from topic_store import format_interval

OPTION_MAX_PX = 368
KW_ROW_MAX_PX = 394
GRADE_LABELS = (('again', '再学'), ('hard', '有点绕'), ('known', '拿捏'))
GRADE_WORD = {'again': '再学', 'hard': '有点绕', 'known': '拿捏'}
OPTION_IDLE = ('QPushButton { text-align:left; padding:5px 10px; border-radius:9px; '
               'background:#f5f7fd; color:#19254a; font-weight:500; } '
               'QPushButton:hover { background:#e8edff; }')
OPTION_CORRECT = ('QPushButton { text-align:left; padding:5px 10px; border-radius:9px; '
                  'background:#def6ee; color:#14715c; font-weight:600; }')
OPTION_WRONG = ('QPushButton { text-align:left; padding:5px 10px; border-radius:9px; '
                'background:#ffedf1; color:#ac435b; font-weight:600; }')

PANEL_CSS = """
QLabel#tpHead { color:#505bde; font-size:12px; font-weight:600; }
QLabel#tpTitle { color:#19254a; font-size:16px; font-weight:700; }
QLabel#tpSummary { color:#333d5c; font-size:13px; }
QLabel#tpGotcha { color:#3d4770; background:#f5f5ff; border-left:3px solid #6b5ce7;
                  border-radius:6px; padding:6px 9px; font-size:12px; }
QLabel#tpDrawer { color:#3c466b; background:#f2f4ff; border-radius:8px; padding:6px 9px; font-size:12px; }
QLabel#tpBad { color:#8a3b52; background:#fff4f6; border-left:3px solid #e0788f; border-radius:6px;
               padding:5px 8px; font-size:12px; }
QLabel#tpGood { color:#146c5a; background:#eefaf5; border-left:3px solid #2aa88a; border-radius:6px;
                padding:5px 8px; font-size:12px; }
QLabel#tpStem { color:#19254a; font-size:14px; font-weight:600; }
QLabel#tpFeedback { color:#455273; background:#f7f8fe; border-radius:9px; padding:6px 9px; font-size:12px; }
QPushButton#tpKw { background:#f1f3ff; color:#434ec4; border-radius:10px; padding:2px 10px; font-size:12px; }
QPushButton#tpKw:hover { background:#e3e7ff; }
QPushButton#tpKw:checked { background:#505bde; color:#ffffff; }
QPushButton#tpPrimary { background:#505bde; color:#ffffff; padding:5px 12px; font-size:12px; }
QPushButton#tpPrimary:hover { background:#3c47c8; }
QPushButton#tpDomain { color:#434ec4; background:#f1f3ff; border-radius:8px; padding:4px 8px;
                       font-size:12px; font-weight:600; }
QPushButton#tpDomain:hover { background:#e0e5ff; }
QPushButton#tpMini { color:#434ec4; background:#f1f3ff; border-radius:8px; padding:4px 7px;
                     font-size:12px; font-weight:600; }
QPushButton#tpMini:hover { background:#e0e5ff; }
QPushButton#tpMini:disabled { color:#aab2c8; background:#f5f6fb; }
QPushButton#tpMini:checked { background:#505bde; color:#ffffff; }
QPushButton#tpRef { color:#505bde; background:transparent; text-align:left; padding:1px 0;
                    font-size:12px; font-weight:500; }
QPushButton#tpRef:hover { color:#3c47c8; }
QPushButton#again[tpMain="true"] { background:#ffd6df; border:1.5px solid #ac435b; }
QPushButton#hard[tpMain="true"] { background:#ffe6b3; border:1.5px solid #926324; }
QPushButton#known[tpMain="true"] { background:#bfeee0; border:1.5px solid #14715c; }
"""


def _wrap_text_px(font_metrics, text, max_px=OPTION_MAX_PX):
    """Wrap CJK/Latin text to a pixel width without breaking inside a glyph."""
    value = '' if text is None else str(text)
    lines = []
    for raw_line in value.split('\n'):
        if not raw_line:
            lines.append('')
            continue
        current = ''
        width = 0.0
        for ch in raw_line:
            advance = font_metrics.horizontalAdvance(ch)
            if current and width + advance > max_px:
                lines.append(current)
                current = ch
                width = advance
            else:
                current += ch
                width += advance
        lines.append(current)
    return '\n'.join(lines)


class TopicPanel(QFrame):
    def __init__(self, ctrl):
        super().__init__()
        self.ctrl = ctrl
        self.entry = None
        self.card = None
        self.stage = 'guide'
        self.active_kw = None
        self.chosen = None
        self.answered = False
        self.is_correct = False
        self.return_to_quiz = False
        self.rated = False
        self.example_open = False
        self.started_at = time.monotonic()
        self.kw_buttons = []
        self.option_buttons = {}
        self.option_keys = []
        self.done_remaining = 0
        self.setObjectName('paper')
        self.setStyleSheet(PANEL_CSS)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 11, 16, 14)
        layout.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.domain_btn = QPushButton('切换方向 ▾')
        self.domain_btn.setObjectName('tpDomain')
        self.domain_btn.setToolTip('切换导学方向')
        self.domain_btn.clicked.connect(self.show_domain_menu)
        top.addWidget(self.domain_btn)

        self.head = QLabel()
        self.head.setObjectName('tpHead')
        self.head.setTextFormat(Qt.PlainText)
        self.head.setWordWrap(False)
        self.head.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.head.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(self.head, 1)

        self.star = QPushButton('☆')
        self.star.setObjectName('star')
        self.star.setFixedSize(28, 28)
        self.star.setToolTip('收藏这一节')
        self.star.clicked.connect(self.toggle_star)
        top.addWidget(self.star)

        self.open_btn = QPushButton('导学台 ↗')
        self.open_btn.setObjectName('play')
        self.open_btn.setToolTip('打开网页版领域导学')
        self.open_btn.clicked.connect(self.open_page)
        top.addWidget(self.open_btn)

        self.close_btn = QPushButton('×')
        self.close_btn.setObjectName('x')
        self.close_btn.setFixedSize(28, 28)
        self.close_btn.setProperty('wordpauseCloseBtn', True)
        self.close_btn.setAccessibleName('关闭导学卡')
        self.close_btn.setToolTip('收起，本次任务不再弹出')
        self.close_btn.clicked.connect(ctrl.dismiss)
        top.addWidget(self.close_btn)
        layout.addLayout(top)

        self.domain_menu = QMenu(self)
        self.domain_menu.setWindowFlags(self.domain_menu.windowFlags() | Qt.WindowDoesNotAcceptFocus)
        self.domain_menu.setAttribute(Qt.WA_ShowWithoutActivating, True)

        option_font = QFont('Microsoft YaHei UI')
        option_font.setPixelSize(13)
        self.option_font = option_font
        self.option_metrics = QFontMetrics(option_font)

        # ---- Guide face -------------------------------------------------
        self.guide_box = QWidget()
        guide_layout = QVBoxLayout(self.guide_box)
        guide_layout.setContentsMargins(0, 0, 0, 0)
        guide_layout.setSpacing(6)

        self.title = QLabel()
        self.title.setObjectName('tpTitle')
        self.title.setTextFormat(Qt.PlainText)
        self.title.setWordWrap(True)
        guide_layout.addWidget(self.title)

        self.guide_scroll = QScrollArea()
        self.guide_scroll.setFrameShape(QFrame.NoFrame)
        self.guide_scroll.setWidgetResizable(True)
        self.guide_scroll.setMaximumHeight(154)
        self.guide_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.guide_scroll.setStyleSheet('QScrollArea { background: transparent; border: none; }')
        guide_content = QWidget()
        guide_content.setStyleSheet('background: transparent;')
        self.guide_content = guide_content
        guide_inner = QVBoxLayout(guide_content)
        guide_inner.setContentsMargins(0, 0, 4, 0)
        guide_inner.setSpacing(6)
        self.summary = QLabel()
        self.summary.setObjectName('tpSummary')
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setWordWrap(True)
        guide_inner.addWidget(self.summary)
        self.gotcha = QLabel()
        self.gotcha.setObjectName('tpGotcha')
        self.gotcha.setTextFormat(Qt.PlainText)
        self.gotcha.setWordWrap(True)
        guide_inner.addWidget(self.gotcha)
        self.example_box = QWidget()
        self.example_box.setObjectName('tpExampleBox')
        self.example_box.setStyleSheet('background: transparent;')
        example_layout = QVBoxLayout(self.example_box)
        example_layout.setContentsMargins(0, 0, 0, 0)
        example_layout.setSpacing(4)
        self.example_bad = QLabel()
        self.example_bad.setObjectName('tpBad')
        self.example_bad.setTextFormat(Qt.PlainText)
        self.example_bad.setWordWrap(True)
        example_layout.addWidget(self.example_bad)
        self.example_good = QLabel()
        self.example_good.setObjectName('tpGood')
        self.example_good.setTextFormat(Qt.PlainText)
        self.example_good.setWordWrap(True)
        example_layout.addWidget(self.example_good)
        self.example_box.hide()
        guide_inner.addWidget(self.example_box)
        guide_inner.addStretch()
        self.guide_scroll.setWidget(guide_content)
        guide_layout.addWidget(self.guide_scroll)

        # Keyword capsules wrap onto a second row instead of squeezing the card wide.
        self.kw_widget = QWidget()
        self.kw_widget.setFixedWidth(KW_ROW_MAX_PX)
        self.kw_outer = QVBoxLayout(self.kw_widget)
        self.kw_outer.setContentsMargins(0, 0, 0, 0)
        self.kw_outer.setSpacing(4)
        self.kw_row1 = QWidget()
        self.kw_layout = QHBoxLayout(self.kw_row1)
        self.kw_layout.setContentsMargins(0, 0, 0, 0)
        self.kw_layout.setSpacing(6)
        self.kw_row2 = QWidget()
        self.kw_layout2 = QHBoxLayout(self.kw_row2)
        self.kw_layout2.setContentsMargins(0, 0, 0, 0)
        self.kw_layout2.setSpacing(6)
        self.kw_outer.addWidget(self.kw_row1)
        self.kw_outer.addWidget(self.kw_row2)
        self.kw_row2.hide()
        guide_layout.addWidget(self.kw_widget)

        self.drawer = QLabel()
        self.drawer.setObjectName('tpDrawer')
        self.drawer.setTextFormat(Qt.PlainText)
        self.drawer.setWordWrap(True)
        self.drawer.hide()
        guide_layout.addWidget(self.drawer)

        self.ref_btn = QPushButton()
        self.ref_btn.setObjectName('tpRef')
        self.ref_btn.setFocusPolicy(Qt.NoFocus)
        self.ref_btn.setCursor(Qt.PointingHandCursor)
        self.ref_btn.setToolTip('打开开源教程章节')
        self.ref_btn.clicked.connect(self.open_ref)
        self.ref_btn.hide()
        guide_layout.addWidget(self.ref_btn, 0, Qt.AlignLeft)

        guide_footer = QHBoxLayout()
        guide_footer.setSpacing(4)
        self.prev_lesson_btn = QPushButton('‹ 上一节')
        self.prev_lesson_btn.setObjectName('tpMini')
        self.prev_lesson_btn.clicked.connect(self.jump_prev)
        guide_footer.addWidget(self.prev_lesson_btn)
        self.next_lesson_btn = QPushButton('下一节 ›')
        self.next_lesson_btn.setObjectName('tpMini')
        self.next_lesson_btn.clicked.connect(self.jump_next)
        guide_footer.addWidget(self.next_lesson_btn)
        self.shuffle_btn = QPushButton('换一节')
        self.shuffle_btn.setObjectName('tpMini')
        self.shuffle_btn.setToolTip('换一张可学卡片')
        self.shuffle_btn.clicked.connect(self.shuffle_next)
        guide_footer.addWidget(self.shuffle_btn)
        self.example_btn = QPushButton('看示例')
        self.example_btn.setObjectName('tpMini')
        self.example_btn.setCheckable(True)
        self.example_btn.setToolTip('展开或收起反例与正解')
        self.example_btn.clicked.connect(self.toggle_example)
        guide_footer.addWidget(self.example_btn)
        guide_footer.addStretch()
        self.master_btn = QPushButton('已熟跳过')
        self.master_btn.setObjectName('master')
        self.master_btn.setToolTip('已经掌握，跳过这一节')
        self.master_btn.clicked.connect(self.skip_mastered)
        guide_footer.addWidget(self.master_btn)
        self.quiz_btn = QPushButton('考我一下 →')
        self.quiz_btn.setObjectName('tpPrimary')
        self.quiz_btn.clicked.connect(self.enter_quiz)
        guide_footer.addWidget(self.quiz_btn)
        guide_layout.addLayout(guide_footer)
        layout.addWidget(self.guide_box)

        # ---- Quiz face --------------------------------------------------
        self.quiz_box = QWidget()
        quiz_layout = QVBoxLayout(self.quiz_box)
        quiz_layout.setContentsMargins(0, 0, 0, 0)
        quiz_layout.setSpacing(5)

        self.quiz_scroll = QScrollArea()
        self.quiz_scroll.setFrameShape(QFrame.NoFrame)
        self.quiz_scroll.setWidgetResizable(True)
        self.quiz_scroll.setMaximumHeight(115)
        self.quiz_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.quiz_scroll.setStyleSheet('QScrollArea { background: transparent; border: none; }')
        quiz_content = QWidget()
        quiz_content.setStyleSheet('background: transparent;')
        self.quiz_content = quiz_content
        quiz_inner = QVBoxLayout(quiz_content)
        quiz_inner.setContentsMargins(0, 0, 4, 0)
        quiz_inner.setSpacing(4)
        self.stem = QLabel()
        self.stem.setObjectName('tpStem')
        self.stem.setTextFormat(Qt.PlainText)
        self.stem.setWordWrap(True)
        quiz_inner.addWidget(self.stem)
        quiz_inner.addStretch()
        self.quiz_scroll.setWidget(quiz_content)
        quiz_layout.addWidget(self.quiz_scroll)

        self.options_layout = QVBoxLayout()
        self.options_layout.setContentsMargins(0, 0, 0, 0)
        self.options_layout.setSpacing(5)
        quiz_layout.addLayout(self.options_layout)

        self.feedback = QLabel()
        self.feedback.setObjectName('tpFeedback')
        self.feedback.setTextFormat(Qt.PlainText)
        self.feedback.setWordWrap(True)
        self.feedback.hide()
        quiz_layout.addWidget(self.feedback)

        self.fsrs_box = QWidget()
        fsrs_layout = QHBoxLayout(self.fsrs_box)
        fsrs_layout.setContentsMargins(0, 0, 0, 0)
        fsrs_layout.setSpacing(6)
        self.grade_buttons = {}
        for grade, label in GRADE_LABELS:
            btn = QPushButton(label)
            btn.setObjectName(grade)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, g=grade: self.rate(g))
            self.grade_buttons[grade] = btn
            fsrs_layout.addWidget(btn, 1)
        self.fsrs_box.hide()
        quiz_layout.addWidget(self.fsrs_box)

        # Compact completion bar shown after rating when another card is available.
        self.done_box = QWidget()
        done_layout = QHBoxLayout(self.done_box)
        done_layout.setContentsMargins(0, 0, 0, 0)
        done_layout.setSpacing(6)
        self.done_back_btn = QPushButton('← 回看导学')
        self.done_back_btn.setObjectName('tpMini')
        self.done_back_btn.clicked.connect(self.back_to_guide)
        done_layout.addWidget(self.done_back_btn)
        self.continue_btn = QPushButton('继续下一节 →')
        self.continue_btn.setObjectName('tpPrimary')
        self.continue_btn.clicked.connect(self.continue_next)
        done_layout.addWidget(self.continue_btn, 1)
        self.collapse_btn = QPushButton('收起 (3s)')
        self.collapse_btn.setObjectName('tpMini')
        self.collapse_btn.clicked.connect(self.collapse_now)
        done_layout.addWidget(self.collapse_btn)
        self.done_box.hide()
        quiz_layout.addWidget(self.done_box)

        self.done_timer = QTimer(self)
        self.done_timer.setInterval(1000)
        self.done_timer.timeout.connect(self._tick_done_countdown)

        quiz_footer = QHBoxLayout()
        quiz_footer.setSpacing(6)
        self.back_btn = QPushButton('← 回看导学')
        self.back_btn.setObjectName('play')
        self.back_btn.clicked.connect(self.back_to_guide)
        quiz_footer.addWidget(self.back_btn)
        quiz_footer.addStretch()
        quiz_layout.addLayout(quiz_footer)

        self.quiz_box.hide()
        layout.addWidget(self.quiz_box)

        buttons = [self.domain_btn, self.star, self.open_btn, self.close_btn,
                   self.prev_lesson_btn, self.next_lesson_btn, self.shuffle_btn,
                   self.example_btn, self.ref_btn, self.master_btn, self.quiz_btn, self.back_btn,
                   self.done_back_btn, self.continue_btn, self.collapse_btn,
                   *self.grade_buttons.values()]
        for btn in buttons:
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setCursor(Qt.PointingHandCursor)

    # ------------------------------------------------------------------ bind
    def bind(self, entry):
        self.entry = entry
        card = entry['item']
        self.card = card
        self.stage = 'guide'
        self.active_kw = None
        self.chosen = None
        self.answered = False
        self.is_correct = False
        self.return_to_quiz = False
        self.rated = False
        self.master_btn.show()
        self.example_open = False
        self.example_btn.setChecked(False)
        self.started_at = time.monotonic()
        self._stop_done_timer()
        self.done_box.hide()

        self.title.setText(card.get('title', ''))
        self.summary.setText(card.get('summary', ''))
        self.gotcha.setText('避坑：' + (card.get('gotcha') or ''))
        self.drawer.clear()
        self.drawer.hide()
        self._build_keywords(card)
        self._sync_example(card)
        self._sync_ref(card)
        self._sync_lesson_nav(card)
        self._sync_domain_btn(card)
        starred = bool(card.get('starred'))
        self.star.setText('★' if starred else '☆')
        self.star.setToolTip('取消收藏' if starred else '收藏这一节')

        quiz = card['activeQuiz']
        self.stem.setText(quiz.get('stem', ''))
        self._build_options(quiz)
        self.feedback.clear()
        self.feedback.hide()
        self.fsrs_box.hide()
        self.back_btn.show()
        self._update_grade_buttons(card)

        self.quiz_btn.setText('考我一下 →')
        self.return_to_quiz = False
        self.quiz_box.hide()
        self.guide_box.show()
        self._sync_head()
        self._style_grade_buttons(None)
        if card.get('stageMode') == 'review':
            self.stage = 'quiz'
            self.guide_box.hide()
            self.quiz_box.show()
            self.back_btn.show()
            self.return_to_quiz = True
            self.quiz_btn.setText('返回题目 →')
        else:
            self.stage = 'guide'
            self.return_to_quiz = False
            self.quiz_btn.setText('考我一下 →')
            self.quiz_box.hide()
            self.guide_box.show()
        self._sync_scroll_heights()

    def _sync_domain_btn(self, card):
        name = card.get('domainName') or '切换方向'
        metrics = QFontMetrics(self.domain_btn.font())
        short = metrics.elidedText(name, Qt.ElideRight, 74)
        self.domain_btn.setText(short + ' ▾')
        self.domain_btn.setToolTip('当前方向：' + name)

    def _sync_lesson_nav(self, card):
        prev_id = card.get('prevId') or ''
        next_id = card.get('nextId') or ''
        prev_title = card.get('prevTitle') or '无'
        next_title = card.get('nextTitle') or '无'
        self.prev_lesson_btn.setEnabled(bool(prev_id))
        self.prev_lesson_btn.setToolTip('上一节：' + prev_title)
        self.next_lesson_btn.setEnabled(bool(next_id))
        self.next_lesson_btn.setToolTip('下一节：' + next_title)

    def _sync_ref(self, card):
        # Repository links are permanently retired from the desktop popover.
        self.ref_btn.setText('')
        self.ref_btn.setToolTip('')
        self.ref_btn.hide()

    @staticmethod
    def _strip_example_prefix(text, prefix):
        value = str(text or '').strip()
        for sep in ('：', ':'):
            head = prefix + sep
            if value.startswith(head):
                return value[len(head):].strip()
        return value

    def _sync_example(self, card):
        example = card.get('example')
        if not isinstance(example, dict):
            example = {}
        bad = self._strip_example_prefix(example.get('bad'), '反例')
        good = self._strip_example_prefix(example.get('good'), '正解')
        has_example = bool(bad or good)
        self.example_bad.setText(('反例：' + bad) if bad else '')
        self.example_good.setText(('正解：' + good) if good else '')
        self.example_bad.setVisible(bool(bad))
        self.example_good.setVisible(bool(good))
        self.example_open = False
        self.example_btn.setChecked(False)
        self.example_btn.setVisible(has_example)
        self.example_box.setVisible(False)

    def toggle_example(self):
        if not self.card or not self.example_btn.isVisible():
            return
        self.ctrl.touch()
        self.example_open = not self.example_open
        self.example_btn.setChecked(self.example_open)
        self.example_box.setVisible(self.example_open)
        self._relayout()
        if self.example_open:
            self.guide_scroll.ensureWidgetVisible(self.example_box, 0, 8)
        else:
            self.guide_scroll.verticalScrollBar().setValue(0)

    def _sync_head(self):
        card = self.card
        if not card:
            return
        head_font = QFont('Microsoft YaHei UI')
        head_font.setPixelSize(12)
        head_font.setWeight(QFont.DemiBold)
        metrics = QFontMetrics(head_font)
        raw_mod = str(card.get('moduleShort', '')).strip()
        code = str(card.get('code', '')).strip()
        label = str(card.get('stageLabel') or '').strip()
        if not label:
            if card.get('mastered'):
                label = '已掌握'
            elif card.get('stageMode') == 'review':
                label = '提前巩固' if card.get('ahead') else '变式复习'
            else:
                label = '首次学习'
        avail_head = (402 - self.domain_btn.sizeHint().width()
                      - self.star.width()
                      - self.open_btn.sizeHint().width()
                      - self.close_btn.width() - 24)
        avail_fit = max(0, avail_head - 4)
        full_text = f'{raw_mod} {code} · {label}'.strip()
        if metrics.horizontalAdvance(full_text) <= avail_head:
            text = full_text
        else:
            text = f'{code} · {label}'.strip()
        px = 12
        fit_font = QFont(head_font)
        while px > 9 and QFontMetrics(fit_font).horizontalAdvance(text) > avail_fit:
            px -= 1
            fit_font.setPixelSize(px)
        self.head.setText(text)
        self.head.setStyleSheet(
            f'color:#505bde; font-size:{px}px; font-weight:600;' if px < 12 else '')
        self.head.setToolTip(f"{card.get('domainName', '')} · {card.get('moduleName', '')} "
                             f"{card.get('code', '')} · {label}")

    @staticmethod
    def _clear_row(layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def _build_keywords(self, card):
        self._clear_row(self.kw_layout)
        self._clear_row(self.kw_layout2)
        self.kw_buttons = []
        row1_width = 0
        has_row2 = False
        for index, kw in enumerate(card.get('keywords') or []):
            btn = QPushButton(kw.get('term', ''))
            btn.setObjectName('tpKw')
            btn.setCheckable(True)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(kw.get('term', ''))
            btn.clicked.connect(lambda checked=False, i=index: self.toggle_kw(i))
            btn.ensurePolished()
            width = max(btn.sizeHint().width(), self.fontMetrics().horizontalAdvance(kw.get('term', '')) + 24)
            if self.kw_buttons and row1_width + 6 + width > KW_ROW_MAX_PX:
                self.kw_layout2.addWidget(btn)
                has_row2 = True
            else:
                self.kw_layout.addWidget(btn)
                row1_width += width + (6 if self.kw_buttons else 0)
            self.kw_buttons.append(btn)
        self.kw_layout.addStretch()
        self.kw_layout2.addStretch()
        self.kw_row2.setVisible(has_row2)
        self.kw_widget.setVisible(bool(self.kw_buttons))

    def _render_keywords_state(self):
        for index, btn in enumerate(self.kw_buttons):
            btn.setChecked(index == self.active_kw)
        if self.active_kw is not None and self.card:
            keywords = self.card.get('keywords') or []
            if 0 <= self.active_kw < len(keywords):
                kw = keywords[self.active_kw]
                self.drawer.setText(f"{kw.get('term', '')}：{kw.get('def', '')}")
                self.drawer.show()
                return
        self.active_kw = None
        self.drawer.clear()
        self.drawer.hide()

    def toggle_kw(self, index):
        if not self.card:
            return
        self.ctrl.touch()
        if self.active_kw == index:
            self.active_kw = None
        else:
            self.active_kw = index
        self._render_keywords_state()
        self._relayout()

    def _build_options(self, quiz):
        while self.options_layout.count():
            item = self.options_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.option_buttons = {}
        self.option_keys = []
        for option in quiz.get('options') or []:
            key = str(option.get('key', '')).strip()
            text = str(option.get('text', ''))
            btn = QPushButton()
            btn.setObjectName('tpOption')
            btn.setFont(self.option_font)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setCursor(Qt.PointingHandCursor)
            wrapped = _wrap_text_px(self.option_metrics, f'{key}.  {text}', OPTION_MAX_PX)
            btn.setText(wrapped)
            btn.setStyleSheet(OPTION_IDLE)
            btn.clicked.connect(lambda checked=False, k=key: self.choose_option(k))
            self.options_layout.addWidget(btn)
            self.option_buttons[key] = btn
            self.option_keys.append(key)

    def _update_grade_buttons(self, card):
        intervals = card.get('intervals') or [600, 900, 86400]
        for (grade, label), seconds in zip(GRADE_LABELS, intervals):
            btn = self.grade_buttons[grade]
            span = format_interval(seconds)
            btn.setText(f'{label}\n{span}')
            btn.setToolTip(f'选「{label}」后，{span}再复习')

    # --------------------------------------------------------------- stages
    def enter_quiz(self):
        if not self.card:
            return
        if self.rated:
            self.continue_next()
            return
        self.ctrl.touch()
        self.stage = 'quiz'
        if self.answered:
            self.return_to_quiz = False
            self.quiz_btn.setText('考我一下 →')
            self._sync_head()
            self.guide_box.hide()
            self.quiz_box.show()
            self._relayout()
            return
        self.return_to_quiz = False
        self.quiz_btn.setText('考我一下 →')
        self._sync_head()
        self.guide_box.hide()
        self.quiz_box.show()
        self._relayout()

    def back_to_guide(self):
        if not self.card:
            return
        self.ctrl.touch()
        self._stop_done_timer()
        self.done_box.hide()
        self.stage = 'guide'
        self.return_to_quiz = not self.rated
        if self.rated:
            self.master_btn.hide()
            self.quiz_btn.setText('继续下一节 →')
        else:
            self.master_btn.show()
            self.quiz_btn.setText('返回评分 →' if self.answered else '返回题目 →')
        self._sync_head()
        self.quiz_box.hide()
        self.guide_box.show()
        self._relayout()

    def choose_option(self, key):
        if not self.card or self.answered:
            return
        key = str(key).strip()
        if key not in self.option_buttons:
            return
        self.ctrl.touch()
        self._record_answer(key)
        self._relayout()

    def _record_answer(self, key):
        quiz = self.card['activeQuiz']
        answer = str(quiz.get('answer', '')).strip()
        self.chosen = key
        self.answered = True
        self.is_correct = key.upper() == answer.upper()
        self.stage = 'quiz'
        for opt_key, btn in self.option_buttons.items():
            relevant = (opt_key.upper() == self.chosen.upper()
                        or opt_key.upper() == answer.upper())
            btn.setVisible(relevant)
            if not relevant:
                continue
            if opt_key.upper() == answer.upper():
                btn.setStyleSheet(OPTION_CORRECT)
            else:
                btn.setStyleSheet(OPTION_WRONG)
        explain = str(quiz.get('explain', '')).strip()
        if self.is_correct:
            verdict = '✓ 答对了'
            self.feedback.setStyleSheet(
                'color:#14715c; background:#eafaf4; border-radius:9px; padding:6px 9px; font-size:12px;')
        else:
            verdict = f'✗ 答错了 · 正确答案 {answer}'
            self.feedback.setStyleSheet(
                'color:#ac435b; background:#fff2f5; border-radius:9px; padding:6px 9px; font-size:12px;')
        self.feedback.setText(verdict + (f'\n{explain}' if explain else ''))
        self.feedback.show()
        self.quiz_btn.setText('考我一下 →')
        self.return_to_quiz = False
        self.back_btn.show()
        self.done_box.hide()
        self.fsrs_box.show()
        self.guide_box.hide()
        self.quiz_box.show()
        self._style_grade_buttons('known' if self.is_correct else 'again')

    def _style_grade_buttons(self, primary):
        for grade, btn in self.grade_buttons.items():
            btn.setProperty('tpMain', 'true' if grade == primary else 'false')
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            btn.update()

    # ------------------------------------------------------- done countdown
    def _stop_done_timer(self):
        if self.done_timer.isActive():
            self.done_timer.stop()
        self.done_remaining = 0

    def cancel_countdown(self):
        self._stop_done_timer()

    def _show_done_box(self):
        self.fsrs_box.hide()
        self.back_btn.hide()
        self.done_box.show()
        self.done_remaining = 3
        self.collapse_btn.setText('收起 (3s)')
        self.done_timer.start()
        self._relayout()

    def _tick_done_countdown(self):
        if self.done_remaining <= 0:
            self._stop_done_timer()
            return
        self.done_remaining -= 1
        if self.done_remaining <= 0:
            self._stop_done_timer()
            self.ctrl.dismiss()
        else:
            self.collapse_btn.setText(f'收起 ({self.done_remaining}s)')

    def collapse_now(self):
        self._stop_done_timer()
        self.ctrl.dismiss()

    def _has_next_available(self):
        if not self.card:
            return False
        reserved = set()
        for item in getattr(self.ctrl, 'pending', {}).values() or ():
            card = getattr(item, 'card', None)
            if card and card.get('id'):
                reserved.add(card['id'])
            paused = getattr(item, 'paused', None)
            if paused and paused.get('id'):
                reserved.add(paused['id'])
        topics = self.ctrl.app.topics
        with topics.lock:
            return topics.has_available(exclude_id=self.card['id'], reserved=reserved)

    def _current_source(self):
        if self.entry:
            return self.entry.get('source') or self.ctrl.source or 'agy'
        return self.ctrl.source or 'agy'

    def _apply_card(self, next_card):
        if not next_card:
            return False
        pending = getattr(self.ctrl, 'pending', None)
        target = getattr(self.ctrl, 'target', None)
        entry = pending.get(target) if isinstance(pending, dict) and target is not None else None
        if entry is not None:
            return bool(self.ctrl.replace_visible(entry, next_card))
        source = next_card.get('source') or self._current_source()
        self.entry = next_card
        self.ctrl.card.load(next_card, source, False)
        return True

    def _next_card_after_current(self):
        source = self._current_source()
        topics = getattr(getattr(self.ctrl, 'app', None), 'topics', None)
        if topics is None:
            return self.ctrl.topic_card(source, exclude_id=self.card['id'])
        with topics.lock:
            payload = topics.get_next_card(exclude_id=self.card['id'],
                                           auto_only=True,
                                           after_order=self.card.get('order'))
        card = payload.get('card')
        if not card:
            return None
        return dict(id='topic:' + card['id'], topic=True, item=card, source=source)

    def continue_next(self):
        if not self.card or not self.entry:
            return
        self._stop_done_timer()
        self.ctrl.touch()
        next_card = self._next_card_after_current()
        if not self._apply_card(next_card):
            self.ctrl.dismiss()

    def _jump_to(self, card_id):
        if not card_id or not self.entry:
            return
        self._stop_done_timer()
        self.ctrl.touch()
        next_card = self.ctrl.topic_card(self._current_source(), card_id=card_id, auto_only=False)
        if next_card:
            self._apply_card(next_card)

    def jump_prev(self):
        if not self.card:
            return
        self._jump_to(self.card.get('prevId'))

    def jump_next(self):
        if not self.card:
            return
        self._jump_to(self.card.get('nextId'))

    def shuffle_next(self):
        if not self.card or not self.entry:
            return
        self._stop_done_timer()
        self.ctrl.touch()
        next_card = self.ctrl.topic_card(self._current_source(), exclude_id=self.card['id'])
        if next_card:
            self._apply_card(next_card)

    def show_domain_menu(self):
        self._populate_domain_menu()
        pos = self.domain_btn.mapToGlobal(QPoint(0, self.domain_btn.height()))
        self.domain_menu.popup(pos)

    def _populate_domain_menu(self):
        self.domain_menu.clear()
        try:
            state = self.ctrl.app.apply('/topic-state', {})
        except (ValueError, sqlite3.Error, AttributeError):
            state = {}
        current = (self.card or {}).get('domain')
        for domain in state.get('domains', []):
            did = domain.get('id')
            action = self.domain_menu.addAction(domain.get('name') or str(did))
            action.setCheckable(True)
            action.setChecked(did == current)
            action.setData(did)
            action.triggered.connect(lambda checked=False, d=did: self.switch_domain(d))
        return self.domain_menu

    def switch_domain(self, domain_id):
        if not domain_id or not self.entry:
            return
        self._stop_done_timer()
        self.ctrl.touch()
        try:
            self.ctrl.app.apply('/topic-prefs', {'domain': domain_id})
        except (ValueError, sqlite3.Error):
            return
        next_card = self.ctrl.topic_card(self._current_source())
        if next_card:
            self._apply_card(next_card)

    def open_ref(self):
        # Outbound repository links are permanently disabled in the desktop popover.
        self.ref_btn.hide()

    def hideEvent(self, event):
        self._stop_done_timer()
        super().hideEvent(event)

    # ---------------------------------------------------------------- actions
    def rate(self, grade):
        if not self.card or not self.entry:
            return
        self.ctrl.touch()
        elapsed = 0
        if self.answered:
            elapsed = max(1, int((time.monotonic() - self.started_at) * 1000))
        try:
            self.ctrl.app.apply('/topic-review', {
                'cardId': self.card['id'],
                'grade': grade,
                'chosen': self.chosen or '',
                'variant': self.card.get('variant', 'A'),
                'elapsedMs': elapsed,
            })
        except (ValueError, sqlite3.Error) as exc:
            self.feedback.setText('保存失败：' + (str(exc) if isinstance(exc, ValueError)
                                                else '请检查磁盘空间'))
            self.feedback.show()
            self._relayout()
            return
        self.rated = True
        source = self.entry.get('source') or self.ctrl.source or 'agy'
        try:
            self.ctrl.app.log(source, '领域导学 · ' + self.card.get('title', '') +
                              ' · ' + GRADE_WORD.get(grade, grade))
        except (AttributeError, KeyError):
            pass
        if self.ctrl.app.study.settings.get('auto', True) and self.ctrl.schedule_more():
            self.ctrl.topic_completed()
            return
        if self._has_next_available():
            self._show_done_box()
        else:
            self.ctrl.dismiss()

    def skip_mastered(self):
        if not self.card or not self.entry:
            return
        self.ctrl.touch()
        self._stop_done_timer()
        try:
            self.ctrl.app.apply('/topic-master', {'cardId': self.card['id'], 'mastered': True})
        except (ValueError, sqlite3.Error) as exc:
            self.feedback.setText('保存失败：' + (str(exc) if isinstance(exc, ValueError)
                                                else '请检查磁盘空间'))
            self.feedback.show()
            self._relayout()
            return
        source = self.entry.get('source') or self.ctrl.source or 'agy'
        try:
            self.ctrl.app.log(source, '已标熟 · ' + self.card.get('title', ''))
        except (AttributeError, KeyError):
            pass
        self.ctrl.topic_completed()

    def toggle_star(self):
        if not self.card or not self.entry:
            return
        self.ctrl.touch()
        try:
            result = self.ctrl.app.apply('/topic-star', {'cardId': self.card['id']})
        except (ValueError, sqlite3.Error):
            return
        starred = bool(result.get('starred'))
        self.card['starred'] = starred
        self.star.setText('★' if starred else '☆')
        self.star.setToolTip('取消收藏' if starred else '收藏这一节')

    def open_page(self):
        webbrowser.open(self.ctrl.app.url + '/#topics')
        self.ctrl.dismiss()

    # ------------------------------------------------------------ state save
    def export_state(self):
        return dict(stage=self.stage, active_kw=self.active_kw, chosen=self.chosen)

    def restore_state(self, state):
        if not self.card or not isinstance(state, dict):
            return
        active = state.get('active_kw')
        keywords = self.card.get('keywords') or []
        if type(active) is int and 0 <= active < len(keywords):
            self.active_kw = active
        else:
            self.active_kw = None
        self._render_keywords_state()

        stage = state.get('stage')
        chosen = state.get('chosen')
        if stage == 'quiz':
            self.stage = 'quiz'
            self.guide_box.hide()
            self.quiz_box.show()
            self.return_to_quiz = False
            if chosen and chosen in self.option_buttons:
                self._record_answer(chosen)
            else:
                self.back_btn.show()
        else:
            self.stage = 'guide'
            self.return_to_quiz = False
            self.rated = False
            self.master_btn.show()
            self.quiz_btn.setText('考我一下 →')
            self.quiz_box.hide()
            self.guide_box.show()
        self._sync_head()
        self._relayout()

    # --------------------------------------------------------------- layout
    def _sync_scroll_heights(self):
        # Measure the guide body with the example box collapsed so toggling the
        # example never grows the outer popover; the example scrolls in place.
        self.example_box.setVisible(False)
        for content in (self.guide_content, self.quiz_content):
            content.setFixedWidth(394)
            content.layout().invalidate()
            content.layout().activate()
        gh = self.guide_content.heightForWidth(394)
        if gh <= 0:
            gh = self.guide_content.sizeHint().height()
        qh = self.quiz_content.heightForWidth(394)
        if qh <= 0:
            qh = self.quiz_content.sizeHint().height()
        self.guide_scroll.setFixedHeight(max(64, min(154, gh + 10)))
        self.quiz_scroll.setFixedHeight(max(36, min(115, qh + 4)))
        self.example_box.setVisible(self.example_open)
        self.guide_content.layout().invalidate()
        self.guide_content.layout().activate()

    def _relayout(self):
        self._sync_scroll_heights()
        self.layout().invalidate()
        self.layout().activate()
        self.adjustSize()
        card = self.ctrl.card
        card.layout().invalidate()
        card.layout().activate()
        card.adjustSize()
        try:
            if card.isVisible():
                self.ctrl.position()
        except (AttributeError, TypeError):
            pass
