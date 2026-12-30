"""Small animated EXP receipt for the non-activating Agent popup."""
import math
from PySide6.QtCore import QPointF, QRectF, Qt, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

class GrowthCard(QWidget):
    def __init__(self,parent):
        super().__init__(parent)
        self.setFixedSize(396,226)
        self.award=None
        self.anim=QVariantAnimation(self)
        self.anim.setDuration(820)
        self.anim.setStartValue(0.)
        self.anim.setEndValue(1.)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(self.change)
        self.hide()

    def change(self,n):
        self.fraction=n
        self.update()

    def present(self,award,motion):
        self.anim.stop()
        self.award=award
        self.setVisible(bool(award))
        if not award:return
        self.setAccessibleName(f"本局 {award['score']} 分，获得 {award['exp']} EXP")
        self.change(1.)
        if motion:
            self.change(0.)
            self.anim.start()

    def paintEvent(self,event):
        r=self.award
        if not r:return
        a,b=r['before'],r['profile']
        t=self.fraction
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        grad=QLinearGradient(0,0,396,184)
        grad.setColorAt(0,QColor('#1c244b'))
        grad.setColorAt(1,QColor('#41357c'))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawRoundedRect(QRectF(self.rect()),16,16)
        def text(x,y,w,s,size,color='#ffffff',center=False):
            f=QFont('Microsoft YaHei UI')
            f.setPixelSize(size)
            f.setBold(size>=15)
            p.setFont(f)
            p.setPen(QColor(color))
            p.drawText(QRectF(x,y,w,size+9),Qt.AlignCenter if center else Qt.AlignVCenter|Qt.AlignLeft,s)
        ice='#83f4df'
        diff=r['scoreDiff']
        change='同档首局' if diff is None else ('与上次持平' if not diff else f"较上次 {diff:+d} 分")
        text(16,5,120,f"{r['score']} 分",24)
        text(126,10,140,change,13,ice if diff and diff>0 else '#ffe4b5')
        scores=r['recent']
        if len(scores)>1:
            lo,hi=min(scores),max(scores)
            pts=QPolygonF([QPointF(273+104*i/(len(scores)-1),22 if hi==lo else 32-19*(v-lo)/(hi-lo))
                           for i,v in enumerate(scores)])
            p.setPen(QPen(QColor(ice),2))
            p.drawPolyline(pts)
            p.setBrush(QColor('#ffffff'))
            p.drawEllipse(pts[-1],3,3)
        p.setPen(QPen(QColor(255,255,255,42),1))
        p.drawLine(16,44,379,44)
        p.translate(0,44)
        text(17,10,176,('升级！ ' if r['levelUp'] else '')+f"Lv. {b['level']}  {b['title']}",14,'#ffe7a0' if r['levelUp'] else '#d9deff')
        text(16,37,184,f"+{round(r['exp']*t)} EXP",30,ice)
        line='    '.join(f'{k} +{v}' for k,v in zip(b['labels'],r['delta']) if v)
        text(17,81,185,line,13)
        progress=a['progress']+t*r['exp']
        stage=a
        if progress>=a['need']:
            progress-=a['need']
            stage=b
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#535783'))
        p.drawRoundedRect(QRectF(17,118,163,7),3,3)
        p.setBrush(QColor(ice))
        p.drawRoundedRect(QRectF(17,118,163*progress/stage['need'],7),3,3)
        text(17,134,175,f"{b['progress']} / {b['need']}   ·   累计 {b['total']}",12,'#d9deff')
        def point(i,radius):
            angle=math.pi*i/3
            return QPointF(286+radius*math.sin(angle),92-radius*math.cos(angle))
        p.setPen(QPen(QColor('#605f95'),1))
        p.setBrush(Qt.NoBrush)
        for radius in [14,28,42,56]:
            p.drawPolygon(QPolygonF([point(i,radius) for i in range(6)]))
        for i in range(6):p.drawLine(point(i,0),point(i,56))
        def shape(values):
            return QPolygonF([point(i,56*math.sqrt(v/(v+100))) for i,v in enumerate(values)])
        p.setPen(QPen(QColor('#c5c7ff'),1,Qt.DashLine))
        p.drawPolygon(shape(a['axes']))
        p.setBrush(QColor(106,241,219,78))
        p.setPen(QPen(QColor(ice),2))
        shape_now=shape([v+d*t for v,d in zip(a['axes'],r['delta'])])
        p.drawPolygon(shape_now)
        for i,name in enumerate(b['labels']):
            hot=r['delta'][i]>0
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(ice if hot else '#babdf4'))
            p.drawEllipse(shape_now[i],3,3)
            q=point(i,74)
            text(q.x()-32,q.y()-10,64,name,12,ice if hot else '#d9deff',True)
        p.end()

