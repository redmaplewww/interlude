"""A native non-activating game board. The game clock belongs to the visible session."""
import sqlite3
import webbrowser
import time
from pathlib import Path

import win32gui as gui
from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtQml import QJSEngine
from PySide6.QtWidgets import QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QWidget

from training import ACTIVITIES
from difficulty import LEVELS, SCHULTE
from growth_widget import GrowthCard
from watchers import LABELS

AUTO_CLOSE_SECONDS = 3


class Board(QWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setFixedSize(400,310)
        self.setMouseTracking(True)
        self.items = []
        self.layers = []
        self.sprites = {}
        self.hover = -1

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(self.width()/400, self.height()/310)
        if self.layers:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            for key,x,y,w,h,angle,opacity in self.layers:
                if key not in self.sprites:
                    self.sprites[key]=QPixmap(str(Path(__file__).with_name('art')/(key+'.png')))
                src=self.sprites[key]
                p.save()
                p.translate(x,y)
                p.rotate(angle*57.2957795)
                p.setOpacity(opacity)
                p.drawPixmap(QRectF(-w/2,-h/2,w,h),src,QRectF(src.rect()))
                p.restore()
            p.end()
            return
        for a in self.items:
            rect = QRectF(a['x'],a['y'],a['w'],a['h'])
            if a['bg']:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(a['bg']))
                p.drawRoundedRect(rect,a['r'],a['r'])
                if self.hover == a['id'] and self.hover>=0:
                    p.setBrush(QColor(68,79,180,26))
                    p.drawRoundedRect(rect,a['r'],a['r'])
            if a['text']:
                p.setPen(QColor(a['fg']))
                f = QFont('Microsoft YaHei UI')
                f.setPixelSize(round(a['size']))
                f.setWeight(QFont.DemiBold)
                p.setFont(f)
                metrics = p.fontMetrics()
                width = max(metrics.horizontalAdvance(s) for s in a['text'].splitlines())
                if width > a['w']-4:
                    f.setPixelSize(max(10,int(a['size']*(a['w']-4)/width)))
                    p.setFont(f)
                p.drawText(rect,Qt.AlignCenter,a['text'])
        p.end()

    def hit(self, pos):
        if self.layers:
            x,y=pos.x()*400/self.width(),pos.y()*310/self.height()
            for a in self.items:
                r=a['r']
                if not r or (a['x']+r-x)**2+(a['y']+r-y)**2 <= r*r:
                    return a['id']
            return -1
        for a in self.items:
            if a['id']>=0 and QRectF(a['x'],a['y'],a['w'],a['h']).contains(
                    pos.x()*400/self.width(), pos.y()*310/self.height()):
                return a['id']
        return -1

    def mouseMoveEvent(self, event):
        self.hover = self.hit(event.position())
        if (self.hover>=0 and event.buttons() & Qt.LeftButton and self.layers
                and self.panel.entry and 'run' in self.panel.entry
                and self.panel.entry['spec']['game'] in ('wrap','leaves')):
            self.panel.advance(self.hover)
        self.setCursor(Qt.PointingHandCursor if self.hover>=0 else Qt.ArrowCursor)
        self.update()

    def mousePressEvent(self, event):
        if event.button()==Qt.LeftButton:
            index = self.hit(event.position())
            if index>=0:
                pos=event.position()
                self.panel.advance(index,pos.x()*400/self.width(),pos.y()*310/self.height())


class GamePanel(QFrame):
    def __init__(self, ctrl):
        super().__init__()
        self.ctrl = ctrl
        self.entry = None
        if not hasattr(ctrl, 'game_engine'):
            ctrl.game_engine = QJSEngine()
            code = '\n'.join(Path(__file__).with_name(f).read_text(encoding='utf-8') for f in ('relax.js','round.js'))
            factory = ctrl.game_engine.evaluate(code+'\ncreateRound;', 'round.js')
            if not factory.isCallable():
                raise RuntimeError(factory.toString())
            ctrl.game_factory = factory
        self.engine = ctrl.game_engine
        self.factory = ctrl.game_factory
        self.setObjectName('paper')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16,12,16,16)
        layout.setSpacing(9)
        top = QHBoxLayout()
        layout.addLayout(top)
        self.head = QLabel()
        self.head.setStyleSheet('font-size:16px;font-weight:bold')
        top.addWidget(self.head)
        top.addStretch()
        self.level = QLabel()
        self.level.setStyleSheet('color:#505bde;font-weight:bold')
        top.addWidget(self.level)
        top.setSpacing(5)
        self.history=QPushButton('分数走势 ↗')
        self.history.clicked.connect(self.open_history)
        self.back=QPushButton('返回原卡')
        self.back.clicked.connect(ctrl.return_from_rest)
        self.break_btn=QPushButton('玩小游戏')
        self.break_btn.clicked.connect(ctrl.choose_rest)
        for action in (self.history,self.back,self.break_btn):
            action.setObjectName('play')
            action.setCursor(Qt.PointingHandCursor)
            action.setFocusPolicy(Qt.NoFocus)
            top.addWidget(action)
        close = QPushButton('×')
        close.setObjectName('x')
        close.setProperty('wordpauseCloseBtn', True)
        close.setAccessibleName('关闭游戏')
        close.setToolTip('收起，本次任务不再弹出')
        close.setFixedSize(28,28)
        close.clicked.connect(ctrl.dismiss)
        self.close_btn = close
        top.addWidget(close)
        self.board = Board(self)
        layout.addWidget(self.board,0,Qt.AlignCenter)
        self.receipt = GrowthCard(self)
        layout.addWidget(self.receipt,0,Qt.AlignCenter)
        self.desc = QLabel()
        self.desc.setFixedWidth(396)
        self.desc.setWordWrap(True)
        self.desc.setStyleSheet('color:#485575;font-size:15px;padding:6px 2px')
        layout.addWidget(self.desc)
        self.tuning=QWidget()
        self.tuning.setFixedWidth(396)
        self.tuning.setStyleSheet("""
            QPushButton {background:#f1f4fa;color:#485575;border-radius:7px;padding:5px 3px;font-size:13px}
            QPushButton:hover {background:#e1e7fd}
            QPushButton:checked {background:#505bde;color:white}
            QLabel {color:#5d6786;font-size:13px}
        """)
        levels=QVBoxLayout(self.tuning)
        levels.setContentsMargins(0,0,0,0)
        levels.setSpacing(6)
        self.option_rows={}
        self.options={}
        for key,title,choices in (
                ('level','本款难度',[(0,'默认')]+[(i,str(i)) for i in range(1,LEVELS+1)]),
                ('layout','布局',[('auto','随难度'),('regular','规则方格'),('irregular','不规则')]),
                ('mark','点过后',[('auto','随难度'),('tint','浅色标记'),('plain','原样保留')])):
            row=self.option_rows[key]=QWidget()
            line=QHBoxLayout(row)
            line.setContentsMargins(0,0,0,0)
            line.setSpacing(4)
            label=QLabel(title)
            label.setFixedWidth(62)
            line.addWidget(label)
            for value,text in choices:
                b=QPushButton(text)
                b.setCheckable(True)
                b.setAccessibleName(title+' '+text)
                b.setFocusPolicy(Qt.NoFocus)
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda checked,k=key,v=value:self.select_option(k,v))
                line.addWidget(b,1)
                self.options[key,value]=b
            levels.addWidget(row)
        self.summary=QLabel()
        self.summary.setStyleSheet('color:#4250bf;font-weight:600;padding:3px 1px')
        self.summary.setWordWrap(True)
        levels.addWidget(self.summary)
        layout.addWidget(self.tuning)
        self.info = QLabel()
        self.info.setFixedWidth(396)
        self.info.setWordWrap(True)
        self.info.setStyleSheet('color:#59678a;font-size:13px;padding:3px 1px')
        layout.addWidget(self.info)
        self.start = QPushButton('开始游戏')
        self.start.setObjectName('reveal')
        self.start.clicked.connect(self.begin)
        layout.addWidget(self.start)
        for btn in (close,self.start):
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setCursor(Qt.PointingHandCursor)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.advance)
        # The native popup can briefly lose its normal refresh tick while the
        # Agent window changes state. A tap still gets one independent wake-up
        # so feedback can never leave a question frozen on screen.
        self.tap_watchdog = QTimer(self)
        self.tap_watchdog.setSingleShot(True)
        self.tap_watchdog.timeout.connect(self.advance)
        self.auto_close_timer = QTimer(self)
        self.auto_close_timer.setInterval(1000)
        self.auto_close_timer.timeout.connect(self._tick_auto_close)
        self.auto_close_left = 0
        self.stamp = None
        self.play_fg = None

    def _foreground_hwnd(self):
        try:
            fg = gui.GetForegroundWindow()
            return self.ctrl.owner if fg == self.ctrl.hwnd else fg
        except (gui.error, OSError, AttributeError):
            return None

    def _clear_board(self):
        self.board.items = []
        self.board.layers = []
        self.board.hover = -1
        self.board.update()

    def _paint_state(self, state):
        self.board.items = state['items']
        self.board.layers = state.get('layers', [])
        self.board.update()
        if self.board.layers:
            self.info.setText(f"已完成  {state['hits']} / {state['total']}     ·    自由放松")
        else:
            part = f"第 {state['part']}/{state['parts']} 题   ·   " if state.get('parts') else ''
            self.info.setText(part + f"用时 {state['ms']/1000:.1f} 秒    ·    正确 {state['hits']}    ·    失误 {state['misses']}")

    def _stop_auto_close(self):
        self.auto_close_timer.stop()
        self.auto_close_left = 0

    def _start_auto_close(self, seconds=AUTO_CLOSE_SECONDS):
        self._stop_auto_close()
        self.auto_close_left = max(1, int(seconds))
        self.start.setText(f'收起 ({self.auto_close_left}s)')
        self.auto_close_timer.start()

    def _tick_auto_close(self):
        if not self.isVisible() or not self.entry or 'result' not in self.entry:
            self._stop_auto_close()
            return
        self.auto_close_left -= 1
        if self.auto_close_left <= 0:
            self._stop_auto_close()
            self.ctrl.dismiss()
            return
        self.start.setText(f'收起 ({self.auto_close_left}s)')

    def hideEvent(self, event):
        self.timer.stop()
        self.tap_watchdog.stop()
        self._stop_auto_close()
        self.stamp = None
        self.play_fg = None
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.entry and 'run' in self.entry:
            run = self.entry['run']
            frame = run.property('frame')
            if frame.isCallable():
                state = frame.call().toVariant()
                if isinstance(state, dict) and not state.get('done') and 'items' in state:
                    self._paint_state(state)
                    self.board.update()
            self.stamp = None
            self.timer.start(max(16, self.timer.interval()))

    def reset(self):
        self.timer.stop()
        self.tap_watchdog.stop()
        self._stop_auto_close()
        self.entry = None
        self.stamp = None
        self.play_fg = None
        self._clear_board()
        self.board.setFixedSize(400, 310)
        self.hide()

    def select_option(self,key,value):
        if not self.entry or 'run' in self.entry or 'result' in self.entry:
            return
        spec=self.entry['spec']
        if spec.get('task'):
            return
        training=self.ctrl.app.training
        try:
            with training.lock:
                training.set_difficulty({'game':spec['game'],key:value})
                new=training.start(spec['game'],spec['source'],free=True)
            self.entry.update(spec=new,id=new['token'])
            self.ctrl.app.notify()
        except (ValueError,sqlite3.Error):
            self.bind(self.entry)
            self.summary.setText('设置未保存，请重试')
            return
        self.bind(self.entry)
        self.resize_card()

    def bind(self, entry):
        self.entry = entry
        self.board.setFixedSize(400, 310)
        spec = entry['spec']
        meta = ACTIVITIES[spec['game']]
        task=spec.get('task')
        self.head.setText(LABELS[spec['source']]+'   /   '+meta['name'])
        progress=''
        if task:
            progress=f"{task['position']}/{task['total']} · "
        self.level.setText('自由放松' if spec.get('relax') else progress+'难度 '+str(spec['level']))
        self._clear_board()
        self.board.setVisible('run' in entry)
        award=entry.get('result',{}).get('award')
        self.history.setVisible(bool(award))
        self.level.setVisible(not award and not entry.get('freeplay'))
        self.back.setVisible(bool(entry.get('freeplay')) and 'result' not in entry)
        self.break_btn.setVisible('result' not in entry and not (spec.get('relax') and 'run' in entry))
        self.break_btn.setText('换一个' if spec.get('relax') else '玩小游戏')
        self.receipt.present(award,self.ctrl.app.study.settings['motion'])
        self.desc.setVisible('run' not in entry and not award)
        tuning=not spec.get('relax') and 'run' not in entry and 'result' not in entry
        self.tuning.setVisible(tuning)
        if tuning:
            self.option_rows['level'].setVisible(not task)
            for key in ('layout','mark'):
                self.option_rows[key].setVisible(not task and spec['game'] in SCHULTE)
            for (key,value),button in self.options.items():
                button.setChecked(value==spec['choice'][key])
            source='已固定' if spec['choice']['level'] else '跟随计划' if spec['base'] else '自动调整' if spec['adaptive'] else '默认固定'
            if task:
                source=task['stage']+(' · 巩固原档' if task['hold'] else '')
            self.summary.setText(source+'   ·   '+spec['rules']['info'])
        self.start.setVisible('run' not in entry)
        self.stamp = None
        self.timer.stop()
        self.tap_watchdog.stop()
        self._stop_auto_close()
        if 'run' in entry:
            slot = self.ctrl.pending.get(self.ctrl.target)
            if (self.ctrl.app.foreground == spec['source']
                    or (slot and slot.interacting_until > time.monotonic())):
                self.play_fg = self._foreground_hwnd()
            self.advance()
        elif 'result' in entry:
            self.play_fg = None
            self.show_result()
            if entry['result'].get('auto_close'):
                self._start_auto_close(AUTO_CLOSE_SECONDS)
        else:
            self.play_fg = None
            self.desc.setText(meta['rule'])
            if spec.get('relax'):
                self.info.setText('随时可以停下    ·    不计分，不影响训练进度')
            else:
                if task:
                    topic=task['name'] if task['name']==task['session'] else task['name']+' · '+task['session']
                    self.info.setText(f"{topic}   ·   第 {task['section']} / {task['sections']} 组   ·   {task['position']}/{task['total']} 局")
                else:
                    self.info.setText(meta['skill']+'    /    '+meta['region'])
            self.start.setText('放松一下' if spec.get('relax') else '开始游戏')

    def resize_card(self):
        self.layout().activate()
        self.ctrl.card.layout().activate()
        self.ctrl.card.adjustSize()
        if not self.ctrl.position():
            self.ctrl.suspend()

    def fit_board(self, available):
        if self.board.isHidden():
            return
        self.layout().activate()
        self.ctrl.card.layout().activate()
        chrome = max(80, self.ctrl.card.sizeHint().height() - self.board.height())
        height = min(310, max(194, int(available)-chrome-2))
        if self.board.height()!=height:
            self.board.setFixedSize(round(height*400/310),height)
            self.layout().activate()
            self.ctrl.card.layout().activate()
            self.ctrl.card.adjustSize()
            self.board.update()

    def begin(self):
        if not self.entry or 'run' in self.entry:
            return
        slot=self.ctrl.pending.get(self.ctrl.target)
        if 'result' in self.entry:
            self._stop_auto_close()
            if slot and slot.card is self.entry and slot.due:
                self.ctrl.skip_delay()
            else:
                self.ctrl.dismiss()
            return
        if not slot or slot.card is not self.entry:
            self.ctrl.dismiss()
            return
        self.ctrl.touch()
        spec = self.entry['spec']
        run = self.factory.call([self.engine.toScriptValue(spec)])
        if run.isError() or not run.property('frame').isCallable():
            self.info.setText('本局启动失败，请重试')
            return
        self.entry['run'] = run
        self.play_fg = self._foreground_hwnd()
        self.bind(self.entry)
        self.resize_card()

    def open_history(self):
        self._stop_auto_close()
        spec=self.entry['spec']
        webbrowser.open(self.ctrl.app.url+f"/#games/stats/{spec['game']}/{spec['level']}")
        self.ctrl.dismiss()

    def show_result(self):
        result = self.entry['result']
        self.desc.setText(result['label'])
        self.info.setText(result['stats'])
        self.start.setText(result.get('next') or '收起')

    def advance(self, index=-1, x=200, y=155):
        if not self.entry or 'run' not in self.entry:
            return
        run = self.entry['run']
        now = time.monotonic()
        fg = self._foreground_hwnd()
        source_focused = self.ctrl.app.foreground == self.entry['spec']['source']
        if index >= 0 or source_focused:
            self.play_fg = fg
        focused = source_focused or index >= 0 or (self.play_fg is not None and fg == self.play_fg)
        if not focused and self.isVisible():
            self.stamp = None
            state = run.property('frame').call([self.engine.toScriptValue(True)]).toVariant()
            if isinstance(state, dict) and not state.get('done'):
                self._paint_state(state)
            self.timer.start(120)
            return
        dt = min(max(0.0, (now-self.stamp)*1000.0), 100.0) if self.stamp else 0.0
        self.stamp = now
        run.property('tick').call([self.engine.toScriptValue(dt)])
        if index>=0:
            run.property('tap').call([self.engine.toScriptValue(v) for v in (index,x,y)])
            self.tap_watchdog.start(720)
        state = run.property('frame').call().toVariant()
        if not isinstance(state, dict):
            return
        if state.get('done'):
            self.tap_watchdog.stop()
            spec = self.entry['spec']
            following=award=None
            stats=f"用时 {state['ms']/1000:.1f} 秒    ·    正确 {state['hits']}    ·    失误 {state['misses']}"
            try:
                if state.get('summary'):
                    raise ValueError()
                result = self.ctrl.app.training.finish(spec,state)
                if spec.get('relax'):
                    label='收工，休息一下眼睛吧。'
                    stats=f"刚刚完成了 {state['hits']} 次互动"
                else:
                    award=result
                    label = f"{result['score']} 分    ·    +{result['exp']} EXP"
                    stats+=f"    ·    本局 {spec['level']} 档" if spec.get('task') else f"    ·    下局难度 {result['nextLevel']}"
                training=self.ctrl.app.training
                auto=not self.ctrl.manual
                auto_close=False
                if auto and self.ctrl.schedule_more():
                    slot=self.ctrl.pending[self.ctrl.target]
                    remaining=training.config['perTask']-slot.shown
                    hint=f'  ·  还可弹 {remaining} 次' if training.config['frequency']=='count' else ''
                    following=f"立即继续  ·  {training.config['gapSeconds']} 秒后自动弹出"+hint
                else:
                    following='收起'
                    auto_close=True
                self.ctrl.app.log(spec['source'], ACTIVITIES[spec['game']]['name']+' · '+label)
            except (ValueError,sqlite3.Error):
                label = '本局未保存，请检查本机存储或重新开始'
                auto_close = True
            self.entry.pop('run')
            self.entry['result'] = dict(label=label,stats=stats,next=following,award=award,auto_close=auto_close)
            self.bind(self.entry)
            self.resize_card()
            return
        self._paint_state(state)
        delay = (24 if self.board.layers else 16) if state['animated'] else 100
        if self.timer.interval()!=delay or not self.timer.isActive():
            self.timer.start(delay)

