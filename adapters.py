"""Combine window-local generating edges and native lifecycle events once per turn."""
from dataclasses import dataclass
import time
import win32gui as gui

from agent_catalog import LABELS,NATIVE
from agent_windows import Observer,cc_host,fallback,is_terminal
from runtime_events import RuntimeEvents
from watchers import Submission

@dataclass
class Run:
    event:Submission
    window:int
    caption:str
    session:str
    seen_busy:bool
    idle_at:float=0.

class Turns:
    def __init__(self):
        self.active={}
        self.last={}
        self.seq=0
        self.suppressed=set()

    def start(self,h,source,caption,session,at,busy):
        for key,run in list(self.active.items()):
            if run.event.source!=source or run.window!=h:continue
            if run.caption!=caption and (not session or run.session!=session):continue
            # The event and the accessibility edge may arrive in either order.
            if not session or not run.session or (run.session==session and abs(at-run.event.at)<2):
                run.session=session or run.session
                run.seen_busy |= busy
                run.idle_at=0.
                return
            del self.active[key]
        self.seq+=1
        ev=Submission(source,(h,self.seq),caption,at)
        self.active[ev.key]=Run(ev,h,caption,session,busy)
        return ev

    def finish(self,signal):
        for k,r in list(self.active.items()):
            if r.event.source==signal.source and r.session==signal.session and signal.at>=r.event.at:
                self.suppressed.add((r.window,r.caption))
                del self.active[k]

    def observe(self,h,source,sample,now,foreground):
        v=sample.view
        old=self.last.get(h)
        self.last[h]=(v.caption,v.busy)
        key=(h,v.caption)
        if not v.busy:self.suppressed.discard(key)
        for k,r in list(self.active.items()):
            if r.window!=h or r.event.source!=source:continue
            if r.caption==str(h):r.caption=v.caption
            if r.caption!=v.caption:continue
            if v.busy:
                r.seen_busy=True
                r.idle_at=0.
            elif r.seen_busy or (sample.buttons and now-r.event.at>2):
                if not r.idle_at:r.idle_at=now
                if now-r.idle_at>=.85:del self.active[k]
        if foreground and old and not old[1] and v.busy and key not in self.suppressed:
            return self.start(h,source,v.caption,'',now,True)

class Adapters:
    def __init__(self,app):
        self.app=app
        self.runtime=RuntimeEvents(started=app.started)
        self.observer=Observer(app.closed)
        self.state=Turns()
        self.cc_bindings={}

    def update(self,raw,fg):
        now=time.time()
        hosts=dict(raw)
        signals=self.runtime.poll({s for s,_ in raw.values()},now)
        state=self.state
        # Resolve terminal and IDE windows by live Claude Code process ancestry.
        for sid,(pid,busy,stamp) in self.runtime.cc.items():
            h=self.cc_bindings.get(sid)
            if h not in raw or (busy and any(s.session==sid and s.active for s in signals)):
                h=cc_host(pid,raw,fg)
            if h in raw:self.cc_bindings[sid]=h
        for sid,h in list(self.cc_bindings.items()):
            if sid not in self.runtime.cc or h not in raw:
                del self.cc_bindings[sid]
            elif raw[h][0] in ('cc','_terminal') or self.runtime.cc[sid][1]:
                hosts[h]='cc',raw[h][1]
        hosts={h:(s,stamp) for h,(s,stamp) in hosts.items() if s in LABELS}
        extra={h:s for h,(s,_) in hosts.items() if s not in NATIVE}
        for k,r in list(state.active.items()):
            if extra.get(r.window)!=r.event.source or now-r.event.at>21600:del state.active[k]
        state.last={h:v for h,v in state.last.items() if h in extra}
        state.suppressed={k for k in state.suppressed if k[0] in extra}
        live={r.window for r in state.active.values()}
        terminals={h for h,s in extra.items() if s=='cc' or is_terminal(h)}
        self.observer.wanted={h:s for h,s in extra.items() if h not in terminals and
                              (h==fg or h in live or s==self.app.request or s==self.app.popup)}
        samples={h:v for h,v in self.observer.samples.copy().items()
                 if h in extra and h not in terminals and time.monotonic()-v.stamp<1.8}
        submitted=None
        for signal in signals:
            if not signal.active:
                state.finish(signal)
                continue
            if extra.get(fg)!=signal.source:continue
            if signal.source=='cc' and self.cc_bindings.get(signal.session)!=fg:continue
            v=samples[fg].view if fg in samples else None
            ev=state.start(fg,signal.source,v.caption if v else str(fg),signal.session,
                           signal.at,bool(v and v.busy))
            if ev:submitted=ev
        for h,sample in samples.items():
            ev=state.observe(h,extra[h],sample,now,h==fg)
            if ev:submitted=ev
        views={h:s.view for h,s in samples.items()}
        for h,source in extra.items():
            if h in samples:continue
            runs=[r for r in state.active.values() if r.window==h]
            if h!=fg or not (runs or self.app.request==source or self.app.popup==source):continue
            if runs and all(r.seen_busy for r in runs) and h not in terminals:continue
            v=fallback(h,source,h in terminals)
            views[h]=v
        turns={s:set() for s in LABELS if s not in NATIVE}
        for k,r in state.active.items():turns[r.event.source].add(k)
        return hosts,views,{k:r.caption for k,r in state.active.items()},turns,submitted

    def publish(self,raw,fg):
        app=self.app
        hosts,views,captions,turns,ev=self.update(raw,fg)
        with app.cond:
            app.windows={h:s for h,(s,_) in hosts.items()}
            app.surfaces=views
            app.captions=captions
            for source,active in turns.items():
                opened=source in app.windows.values()
                state='working' if active else 'idle' if opened else 'offline'
                kind={'codex':'客户端事件与输入框','opencode':'会话状态与输入框','wb':'会话状态与输入框',
                      'cc':'Claude Code 会话状态'}.get(source,'对话输入区')
                info=dict(state=state,kind=kind if opened else '未打开',count=len(active))
                if info!=app.sources[source] or app.turns[source]!=active:
                    app.sources[source]=info
                    app.turns[source]=active
                    app.notify()
            if (ev and app.study.settings['auto'] and app.study.settings.get(ev.source)
                    and gui.GetForegroundWindow()==fg):
                app.offer=fg,ev
                app.log(ev.source,'对话开始处理')
        return hosts

