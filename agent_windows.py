"""Discover a chat composer and its send/generating controls using Windows UIA.
Never capture keystrokes, text values, terminal buffers, screenshots or the clipboard.
"""
import os,re,time,threading
from dataclasses import dataclass
import psutil,win32api,win32con as wc,win32gui as gui,win32process
import comtypes
from agent_catalog import IDE,TERMINALS,identify,terminal_source
from composer import Reader,Surface

STOP=re.compile(r"^(?:stop(?: generating| responding| response| generation| streaming| agent| running| task| request| executing)?|interrupt(?: agent| turn)?|cancel (?:generation|response|request)|停止(?:生成|回复|响应|运行|任务|执行|输出|回答|思考|代理)?|中断(?:生成|任务|运行|回复)?|取消(?:生成|请求|回答)|停止する|生成を停止)(?:$|[ （(\[·])",re.I)
SEND=re.compile(r"^(?:send(?: message| prompt| request| now| chat)?|submit(?: prompt)?|ask(?: agent| copilot)?|发送(?:消息|请求|提问)?|提交(?:消息)?|送信)(?:$|[ （(\[·])",re.I)
EDITOR=re.compile('prosemirror|chat[-_ ]?(?:input|composer|editor)|prompt[-_ ]?(?:input|editor)|composer|tiptap|lexical|slate[-_ ]?editor|monaco-editor.*chat|inputarea|ql-editor|contenteditable',re.I)

def is_terminal(h):
    return gui.GetClassName(h) in ('ConsoleWindowClass','CASCADIA_HOSTING_WINDOW_CLASS','org.wezfurlong.wezterm')

def host_windows():
    windows={}
    def visit(h,_):
        try:
            if not gui.IsWindowVisible(h) or gui.GetWindow(h,wc.GW_OWNER):return True
            proc=psutil.Process(win32process.GetWindowThreadProcessId(h)[1])
            name=proc.name().lower()
            key=identify(name,proc.exe() if name=='chatgpt.exe' else '')
            if name in TERMINALS or is_terminal(h):
                key=terminal_source(gui.GetWindowText(h)) or '_terminal'
            if key:
                l,t,r,b=gui.GetWindowRect(h)
                if gui.IsIconic(h) or (r-l>=340 and b-t>=250):
                    windows[h]=key,proc.create_time()
        except (psutil.Error,gui.error,OSError):pass
        return True
    try:gui.EnumWindows(visit,None)
    except (gui.error,OSError):pass
    return windows

def bounds(h):
    x,y=gui.ClientToScreen(h,(0,0))
    _,_,w,height=gui.GetClientRect(h)
    return x,y,x+w,y+height

def fallback(h,source,terminal=False):
    # For event-backed clients only. Keep the card clear of the last input lines.
    l,t,r,b=bounds(h)
    y=b-max(58,min(140,int((b-t)*(.1 if terminal else .16))))
    x=l+int((r-l)*(.10 if terminal else .23))
    return Surface((x,y,r-24,b-10),(h,),str(h),True)

def choose(source,rect,edits,buttons):
    """Pure geometry and control-name matching. Reject unrelated IDE run/stop tools."""
    l,t,r,b=rect
    w,h=r-l,b-t
    def inside(box):
        x,y,z,q=box
        return l-1<=(x+z)/2<=r and t+h*.36<=(y+q)/2<=b and z>x and q>y
    signals=[]
    for box,name in buttons:
        if not inside(box):continue
        name=' '.join(name.strip().split())
        busy=bool(STOP.match(name))
        if busy or SEND.match(name):signals.append((box,busy))
    candidates=[]
    for box,cls,ident in edits:
        x,y,z,q=box
        if not inside(box) or z-x<110 or q-y>h*.45 or q-y<9:continue
        if re.search('search|filter|rename|findwidget|addressbar',cls,re.I):continue
        marked=bool(EDITOR.search(cls))
        near=[(a,busy) for a,busy in signals if x-32<=(a[0]+a[2])/2<=z+170 and
              y-60<=(a[1]+a[3])/2<=q+105]
        if not marked and not near and (source in IDE or y<t+h*.53):continue
        if source in IDE and not near and cls.lower() in ('inputarea','textarea'):continue
        busy=any(v for a,v in near)
        rank=(int(busy),int(bool(near)),int(marked),q,z-x)
        candidates.append((rank,box,ident,busy,bool(near)))
    if candidates:
        _,box,ident,busy,buttons=max(candidates,key=lambda v:v[0])
        return box,ident,busy,buttons
    if source not in IDE and signals:
        box,busy=max(signals,key=lambda x:(x[1],x[0][1]))
        x,y,z,q=box
        if y<t+h*.5:return
        return (max(l+15,x-min(630,int(w*.59))),y-42,z+8,q+6),(),busy,True

@dataclass(frozen=True)
class Sample:
    view:Surface
    buttons:bool
    stamp:float
    terminal:bool=False

class Controls(Reader):
    def __init__(self):
        super().__init__()
        ui,u=self.ui,self.u
        def by_type(n):return ui.CreatePropertyCondition(u.UIA_ControlTypePropertyId,n)
        self.edits=ui.CreateOrCondition(by_type(u.UIA_EditControlTypeId),by_type(u.UIA_ComboBoxControlTypeId))
        for token in ['ProseMirror','chat-input','prompt-input','tiptap','ql-editor']:
            self.edits=ui.CreateOrCondition(self.edits,ui.CreatePropertyConditionEx(u.UIA_ClassNamePropertyId,token,2))
        self.buttons=by_type(u.UIA_ButtonControlTypeId)
        self.cache=ui.CreateCacheRequest()
        for prop in (u.UIA_BoundingRectanglePropertyId,u.UIA_IsOffscreenPropertyId,u.UIA_NamePropertyId):
            self.cache.AddProperty(prop)
        self.selected=ui.CreatePropertyCondition(u.UIA_SelectionItemIsSelectedPropertyId,True)

    def sample(self,h,source):
        rect=bounds(h)
        root=self.ui.ElementFromHandle(h)
        u=self.u
        edits,buttons=[],[]
        for kind,rule in (('editor',self.edits),('button',self.buttons)):
            nodes=(root.FindAllBuildCache(u.TreeScope_Descendants,rule,self.cache)
                   if kind=='button' else root.FindAll(u.TreeScope_Descendants,rule))
            for i in range(nodes.Length-1,max(-1,nodes.Length-(181 if kind=='button' else 51)),-1):
                node=nodes.GetElement(i)
                if kind=='button':
                    r=node.CachedBoundingRectangle
                    box=(r.left,r.top,r.right,r.bottom)
                    hidden=node.CachedIsOffscreen
                else:
                    box=self.rect(node)
                    hidden=node.CurrentIsOffscreen
                if box[3]<rect[1]+(rect[3]-rect[1])*.36 or box[2]<=box[0] or hidden:continue
                if kind=='editor':
                    edits.append((box,node.CurrentClassName or '',tuple(node.GetRuntimeId())))
                else:
                    name=node.CachedName or ''
                    if len(name)<110:buttons.append((box,name))
        result=choose(source,rect,edits,buttons)
        if not result:return
        box,ident,busy,has_buttons=result
        # Use selected navigation controls only as opaque window-local identities.
        selected=[]
        tabs=root.FindAll(u.TreeScope_Descendants,self.selected)
        for i in range(min(25,tabs.Length)):
            tab=tabs.GetElement(i)
            if tab.CurrentControlType in (u.UIA_TabItemControlTypeId,u.UIA_ListItemControlTypeId,u.UIA_TreeItemControlTypeId):
                if self.rect(tab)[2]<=box[0]+32:selected.append(tuple(tab.GetRuntimeId()))
        cid=str(hash((h,tuple(selected) or ident or (h,))))
        return Sample(Surface(box,(h,)+ident,cid,busy),has_buttons,time.monotonic())

def cc_host(pid,hosts,fg):
    """Bind an interactive Claude process to a single terminal or its IDE ancestor."""
    try:
        lineage={p.pid for p in psutil.Process(pid).parents()}
        matching=[h for h,(s,_) in hosts.items() if (s in IDE or s in ('cc','claude','_terminal'))
                  and win32process.GetWindowThreadProcessId(h)[1] in lineage]
        if fg in matching:return fg
        if len(matching)==1:return matching[0]
        if fg in hosts and hosts[fg][0] in ('cc','_terminal'):
            # Windows Terminal can start a shell through a separate pseudoconsole broker.
            if hosts[fg][0]=='cc' or sum(s=='_terminal' for s,_ in hosts.values())==1:return fg
    except (psutil.Error,OSError,gui.error):pass

class Observer:
    """Separate from the UI and AGY/ZCode threads so a slow provider cannot block them."""
    def __init__(self,closed):
        self.closed=closed
        self.wanted={}
        self.samples={}
        threading.Thread(target=self.run,daemon=True,name='wordpause-ui-status').start()

    def run(self):
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        reader=None
        while not self.closed.is_set():
            fg=gui.GetForegroundWindow()
            wanted=self.wanted.copy()
            for key in list(self.samples):
                if key not in wanted:self.samples.pop(key,None)
            for h in sorted(wanted,key=lambda k:k!=fg):
                try:
                    if not gui.IsWindow(h) or gui.IsIconic(h):continue
                    old=self.samples.get(h)
                    if h!=fg and old and time.monotonic()-old.stamp<1:continue
                    if reader is None:reader=Controls()
                    v=reader.sample(h,wanted[h])
                    if v:self.samples[h]=v
                    elif old and time.monotonic()-old.stamp>1.2:self.samples.pop(h,None)
                except (OSError,ValueError,RuntimeError,AttributeError,ImportError,comtypes.COMError,gui.error):
                    reader=None
            self.closed.wait(.22 if fg in wanted else .55)

