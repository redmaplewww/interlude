"""In-card, non-activating break selector. No preference writes."""
from pathlib import Path

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QFrame, QVBoxLayout, QHBoxLayout, QGridLayout, QPushButton, QLabel

from course import REST

class RestPicker(QFrame):
    def __init__(self,ctrl):
        super().__init__()
        self.setObjectName('paper')
        layout=QVBoxLayout(self)
        layout.setContentsMargins(17,12,17,16)
        layout.setSpacing(11)
        header=QHBoxLayout()
        title=QLabel('玩小游戏')
        title.setStyleSheet('font-size:17px;font-weight:bold')
        header.addWidget(title)
        header.addStretch()
        def button(text,slot,style):
            b=QPushButton(text)
            b.setObjectName(style)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(slot)
            return b
        self.back=button('返回原卡',ctrl.return_from_rest,'play')
        header.addWidget(self.back)
        close=button('×',ctrl.dismiss,'x')
        close.setProperty('wordpauseCloseBtn', True)
        close.setAccessibleName('收起，本次任务不再弹出')
        close.setFixedSize(28,28)
        header.addWidget(close)
        layout.addLayout(header)
        hint=QLabel('玩完算一次提醒。中途可返回原卡，再进来会接着玩。')
        hint.setStyleSheet('color:#64718b;font-size:13px')
        layout.addWidget(hint)
        grid=QGridLayout()
        grid.setSpacing(9)
        self.options={}
        art=Path(__file__).with_name('art')
        choices=REST+[dict(id='random',name='随机玩一个',rule='从你勾选的放松游戏中随机挑一款')]
        for i,item in enumerate(choices):
            g=item['id']
            b=button(item['name'],lambda checked=False,key=g:ctrl.start_rest(key),'breakGame')
            b.setToolTip(item['rule'])
            sprite=['biscuit','bubble','koi1','spark2','leaf3',None][i]
            if sprite:
                b.setIcon(QIcon(str(art/(sprite+'.png'))))
                b.setIconSize(QSize(32,32))
            else:
                b.setText('↝  随机玩一个')
            bg,fg=[('#fff2dc','#86460e'),('#e8f4ff','#246282'),('#ddf7ef','#186556'),
                   ('#313663','#f4f2ff'),('#ffefe6','#954526'),('#edeefe','#454ebc')][i]
            b.setFixedHeight(58)
            b.setStyleSheet(f'QPushButton{{background:{bg};color:{fg};font-size:14px;border:2px solid transparent;border-radius:12px}} QPushButton:hover{{border-color:#7d8bec}}')
            self.options[g]=b
            grid.addWidget(b,i//2,i%2)
        layout.addLayout(grid)

