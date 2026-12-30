"""Offline procedural game sprite compiler. No external assets or input images."""
import math, random
from pathlib import Path
import numpy as np
from scipy.ndimage import gaussian_filter
from scipy.spatial import cKDTree
from PIL import Image,ImageDraw
out=Path(__file__).with_name('art')
out.mkdir(exist_ok=True)
rng=np.random.default_rng(17)
random.seed(9)
u=random.uniform
def field(w,h):
    global X,Y,W,H
    W,H=w,h
    Y,X=np.mgrid[0:h,0:w].astype('f')
    X=(X-w/2)/(h/2)
    Y=(Y-h/2)/(h/2)
def noise(s):
    a=gaussian_filter(rng.standard_normal(X.shape).astype('f'),s)
    return a/a.std()
def mix(a,b,k):
    t=np.clip(k,0,1)[...,None]
    return np.asarray(a)*(1-t)+np.asarray(b)*t
def bump(h,strength):
    dy,dx=np.gradient(h)
    dx*=strength;dy*=strength
    return ((.43*dx+.64*dy+.68)/np.sqrt(1+dx*dx+dy*dy)-.68)
def gauss(x,y,r,s=None):
    return np.exp(-(((X-x)/r)**2+((Y-y)/(s or r))**2))
def pixels(a,alpha=None):
    if alpha is not None:a=np.dstack((a,255*np.clip(alpha,0,1)))
    return Image.fromarray(np.clip(a,0,255).astype('uint8')).convert('RGBA')
def save(name,a,alpha=None):
    im=pixels(a,alpha);im.save(out/(name+'.png'));return im

# A ridged biscuit, with a noise-displaced outline and caramelized cracks.
field(760,760)
r=np.hypot(X,Y)
fine=noise(.45);mid=noise(3);large=noise(13)
rough=r+.012*large+.004*mid+.002*fine
coords=rng.uniform(-1.25,1.25,(200,2))
ds=cKDTree(coords).query(np.stack((X+.017*large+.006*mid,Y+.026*noise(9)+.005*fine),axis=-1),2)[0]
crack=np.exp(-((ds[:,:,1]-ds[:,:,0])/.014)**2)*np.clip(noise(21)+.42,0,1)
sugar=np.maximum(0,-fine-1.4)
h=np.minimum((.927-rough)*2,.22)+.014*large+.006*mid+.002*fine-.013*crack-.004*sugar
shade=bump(h,135)
base=mix([237,174,94],[131,57,14],.18+np.clip((rough-.71)*3.3,0,1)+.18*crack+.12*mid-.16*large)
base+=(shade*109+fine*11-22*crack-18*sugar)[...,None]
save('biscuit',base,(.924-rough)*140)
field(164,164)
r=np.hypot(X,Y)
rr=r+.046*noise(7)+.023*noise(1.9)
hole=1/(1+np.exp(15*(rr-.657)))
h=-.10*hole+.012*noise(4)+.005*noise(.9)
save('dent',mix([93,39,12],[225,166,90],np.clip(.68-Y*.7-.25*hole,0,1))+
     (88*bump(h,53)-70*gauss(-.24,-.24,.54))[...,None],np.clip((.94-rr)*4.5,0,1))
for i in range(5):
    angle=np.arctan2(Y,X)
    radius=r+.033*np.cos(4*angle+i)+.065*np.sin(3*angle+i*.7)+.025*noise(10)
    h=np.sqrt(np.clip(1-(radius/.784)**3,0,1))*.24+.014*noise(12)+.002*noise(2)+.028*np.sin(angle*3)*r
    light=bump(h,100)
    gloss=np.maximum(0,light-.12)**1.65
    color=np.array([78,42,31])+ (light*65+gloss*780+9*noise(10)+2*noise(1)+
        38*gauss(-.32,-.42,.19,.095)-18*Y)[...,None]
    save('choc'+str(i),color,(.79-radius)*55)
field(310,310)
r=np.hypot(X,Y)
ceramic=mix([143,114,83],[253,239,209],.66+.29*Y+.21*X-.22*r)
ceramic=mix(ceramic,[255,250,231],np.exp(-((r-.906)/.043)**2))
ceramic+=(noise(.7)*4-np.maximum(noise(.9)-2,0)*96-45*np.clip((r-.925)*18,0,1))[...,None]
save('bowl',ceramic,(.95-r)*136)
field(184,184)
r=np.hypot(X,Y)
a=np.arctan2(Y,X)
rim=np.exp(-((r-.83)/.033)**2)
sheen=np.exp(-((r-.715)/.078)**2)
glass=mix([111,163,200],[197,230,255],.52-.36*X-.5*Y+.16*noise(6))
glass=mix(glass,[249,197,246],sheen*np.clip(np.sin(4*a),0,.84))
spec=gauss(-.38,-.45,.31,.19)+gauss(-.63,-.06,.079,.14)+.89*gauss(.47,.46,.19,.1)
glass=mix(glass,[255,255,255],rim*.87+sheen*(.41-.36*Y)+spec*1.59+.09*noise(13))
glass-=np.exp(-((r-.875)/.027)**2)[...,None]*60
save('bubble',glass,(.906-r)*70)
flat=r+.042*np.sin(8*a)+.015*noise(5)
h=.016*noise(8)*np.sin(10*a)*r+.024*np.exp(-((flat-.772)/.056)**2)
save('popped',mix([132,174,209],[242,250,255],.35+.35*r+bump(h,83)+.04*noise(3)),(.86-flat)*39)
field(900,698)
for name,col in [('night',[27,26,31]),('paper',[187,216,234]),('water',[14,110,124]),('wood',[230,179,121]),('dusk',[18,26,64])]:
    top=np.array(col,dtype=float)
    s=noise(17)*.023+noise(.5)*.02
    K=top+np.zeros((*X.shape,1))
    if name=='night': K+=((1-Y-X)*6-12*np.hypot(X,Y)+s*43)[...,None]
    if name=='paper':K+=(s*120-12*X-16*Y+9*np.sin(X*4+Y*3))[...,None]
    if name=='water':
        z=X+.016*noise(22)
        v=Y+.031*noise(22)
        f=np.abs(np.sin(z*12+v*20)+np.sin(z*6-v*13)+.43*np.cos(23*z+v*41))
        K=mix([11,54,79],[49,168,161],.5-.29*Y-.22*X+noise(44)*.1)
        K+=(np.exp(-f*10)*27+noise(6)*2+s*60)[...,None]
    if name=='wood':
        f=(Y+.013*np.sin(X*3)+.02*np.cos(X*6+Y*8)+.006*noise(11))
        K+=(np.sin(132*f)*2.5+np.sin(352*f)*2+6*noise(23)+s*120-12*Y-9*X-
            37*np.exp(-((Y*1.1+X*.14+.24)% .54/.009)**2))[...,None]
    if name=='dusk':
        K=mix([10,13,46],[98,55,111],(Y+1)**2*.21)
        K+=np.array([14,32,48])*gauss(.72,.26,.85)[...,None]+s[...,None]*35
    im=pixels(K)
    d=ImageDraw.Draw(im)
    if name=='dusk':
        for i in range(230):
            x,y=u(0,W),u(0,H*.9);sz=u(.5,2.3)
            d.ellipse((x-sz,y-sz,x+sz,y+sz),fill=random.choice(['#61618c','#b1afd1','#f3dec1']))
        for j in range(2):
            for x in range(0,W,24):
                y=H-u(42,104)+j*34
                d.rectangle((x,y,x+26,H),['#24234a','#131a37'][j])
                for k in range(5):
                    if u(0,1)<.37:d.rectangle((x+7,y+k*15+6,x+10,y+k*15+10),'#ffc784')
    if name=='night':
        for i in range(190):
            a=u(0,6.28);r=u(255,303);x,y=302+r*math.cos(a),342+r*math.sin(a)
            sz=u(1.5,4.3);d.ellipse((x-sz,y-sz,x+sz,y+sz),fill=random.choice(['#b06731','#96522b','#df9547']))
    im.save(out/(name+'.png'))
field(240,240)
r=np.hypot(X,Y);a=np.arctan2(Y,X)
save('shade',np.zeros((H,W,3)),np.exp(-r**5*3)*.52)
save('wave',np.ones((H,W,3))*255,np.exp(-((r-.92)/.017)**2)*.87+np.exp(-((r-.88)/.03)**2)*.3)
for i,col in enumerate([[255,199,103],[255,127,182],[89,232,245],[231,217,255],[160,159,255]]):
    save('spark'+str(i),mix(col,[255,255,255],np.exp(-r**2*21)),.59*np.exp(-r**2*6)+np.exp(-r**2*31))
for i,col in enumerate([[178,49,22],[227,116,13],[242,187,37],[138,79,30],[138,146,48],[58,145,87]]):
    a=np.arctan2(Y,X)
    if i==5:
        edge=(.898-r+.019*noise(8))*100
        edge[np.abs(a+.8)<.18]=0
        veins=np.abs(np.sin(12*a))
    else:
        edge=(.71+.15*np.cos(a*5+1.56)+.047*np.sin(a*15+3)+.016*noise(5)-r)*110
        veins=np.abs(np.sin(5*a+math.pi*.5))
    base=np.array(col)+(np.sin(a*4)*7-22*Y-14*X+6*noise(3)+np.exp(-veins*10)*56)[...,None]
    im=pixels(base,edge);d=ImageDraw.Draw(im)
    if i<5:
        d.line((118,35,120,185,108,230),fill='#9d5626',width=4)
        d.line((119,33,121,186),fill='#f5bd68',width=2)
    im.save(out/('leaf'+str(i)+'.png'))
for i in range(3):
    im=Image.new('RGBA',(240,240))
    d=ImageDraw.Draw(im)
    d.polygon([(150,120),(232,82),(217,119),(232,156)],fill='#edbb98')
    for s in (1,-1):
        d.polygon([(72,120),(98,120+s*51),(128,120+s*58),(110,120)],fill='#ffd7ad')
    body=((X+.215)/.68)**2+(Y/.258)**2
    b=mix([255,245,201],[224,66,21],np.clip(noise(14)+.54,0,1)*1.96)
    b+=(-np.abs(Y)*210+noise(1)*3)[...,None]
    im.alpha_composite(pixels(b,(1-body)*24))
    d=ImageDraw.Draw(im)
    for y in (105,135):d.ellipse((34,y-5,44,y+5),fill='#232133')
    im.save(out/('koi'+str(i)+'.png'))

