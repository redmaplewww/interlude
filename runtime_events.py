"""Read-only task lifecycle observations. No chat text, paths or session names leave this process."""
import json,os,re,sqlite3,time
from collections import deque
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import psutil

from watchers import Tail,epoch

HOME=Path.home()
LOCAL=Path(os.environ.get('LOCALAPPDATA',''))
WB=HOME/'.workbuddy/workbuddy.db'
OPENCODE=HOME/'.local/share/opencode/opencode.db'
CC=HOME/'.claude/sessions'
WB_STALE_SECONDS=30*60

@dataclass(frozen=True)
class Signal:
    source:str
    session:str
    at:float
    active:bool
    pid:int=0

def readonly(path):
    return closing(sqlite3.connect(path.absolute().as_uri()+'?mode=ro',uri=True,timeout=.08))

def cc_sessions(folder=CC):
    # Only PID JSON manifests, never peer keys, history or transcript files.
    result={}
    for path in folder.glob('*.json'):
        try:
            if path.stat().st_size>65536:continue
            o=json.loads(path.read_bytes())
            pid=o.get('pid')
            if type(pid)!=int or pid<=0 or o.get('kind') not in ('interactive',None):continue
            proc=psutil.Process(pid)
            if proc.name().lower() not in ('node.exe','claude.exe','bun.exe','claude-code.exe'):continue
            if abs(proc.create_time()-float(o.get('startedAt',0))/1000)>180:continue
            key=o['sessionId']
            if not isinstance(key,str) or not key:continue
            result[key]=(pid,o.get('status')=='busy',float(o.get('statusUpdatedAt') or o.get('updatedAt',0))/1000)
        except (OSError,KeyError,ValueError,TypeError,AttributeError,psutil.Error):continue
    return result

class RuntimeEvents:
    def __init__(self,wb=WB,opencode=OPENCODE,roots=None,started=None):
        self.start=time.time() if started is None else started
        self.wb=wb
        self.opencode=opencode
        self.last={}
        self.cc={}
        self.roots=roots if roots is not None else [LOCAL/'Codex/logs',*(
            p/'LocalCache/Local/Codex/logs' for p in (LOCAL/'Packages').glob('OpenAI.Codex_*'))]
        self.tail=Tail()
        self.logs=[]
        self.next_scan=0
        self.cc_at=0
        self.dbmarks={}
        self.wb_log=HOME/'.workbuddy/logs/renderer.log'
        self.wb_log_state={}

    def changes(self,source,values,now):
        previous=self.last.get(source,{})
        self.last[source]=values
        for key,(pid,busy,stamp) in values.items():
            old=previous.get(key)
            if busy and (not old or not old[1]) and self.start<=stamp<=now+1 and now-stamp<10:
                yield Signal(source,key,stamp,True,pid)
            elif old and old[1] and not busy:
                yield Signal(source,key,now,False,pid)
        for key,(pid,busy,_) in previous.items():
            if busy and key not in values:yield Signal(source,key,now,False,pid)

    def dirty(self,path):
        def mark(file):
            try:
                st=file.stat()
                return (st.st_mtime_ns,st.st_size)
            except OSError:return None
        val=mark(path),mark(Path(str(path)+'-wal'))
        if val==self.dbmarks.get(path):return False
        self.dbmarks[path]=val
        return True

    def workbuddy(self,now):
        # WorkBuddy's renderer log contains the lifecycle edge before the
        # session row is reliably committed. Read only conversation id and
        # lifecycle state. Message text and paths are never inspected.
        if self.wb_log.is_file():
            for row in self.tail.lines(self.wb_log,131072):
                if b'[ComputerUsePip]' in row:
                    m=re.search(rb'conversationId=([\w-]+).*?running=(true|false) runSeq=\d+',row)
                    if not m or m[1] in (b'null',b'undefined'):
                        continue
                    try:
                        stamp=epoch(json.loads(row).get('timestamp'))
                    except (ValueError,TypeError,AttributeError):
                        continue
                    if stamp and self.start<=stamp<=now+1 and now-stamp<10:
                        yield Signal('wb',m[1].decode(),stamp,m[2]==b'true')
                    continue
                if b'cl-cloud-guard' not in row and b'cl-status-sync' not in row \
                        and b'conversation:context-usage' not in row:
                    continue
                try:
                    stamp=epoch(json.loads(row).get('timestamp'))
                except (ValueError,TypeError,AttributeError):
                    continue
                if not stamp or now-stamp>30 or stamp>now+1:
                    continue
                m=re.search(rb'(?:convId|conversationId|id)=([0-9a-f]{8}-[0-9a-f-]{27,})',row,re.I)
                if not m:
                    continue
                active=None
                if b'cl-cloud-guard' in row and re.search(rb'\bstatus=working\b',row):
                    active=True
                elif b'cl-status-sync' in row:
                    nxt=re.search(rb'\bnextStatus=([A-Za-z_-]+)',row)
                    prev=re.search(rb'\bprevStatus=([A-Za-z_-]+)',row)
                    value=(nxt[1] if nxt else prev[1] if prev else b'').lower()
                    if value in (b'working',b'running',b'active',b'generating',b'in_progress',b'planning'):
                        active=True
                    elif value in (b'completed',b'idle',b'failed',b'cancelled',b'canceled',b'stopped',b'aborted'):
                        active=False
                elif b'conversation:context-usage' in row:
                    m_busy=re.search(rb'\bbusy=(true|false)\b',row)
                    if m_busy:active=m_busy[1]==b'true'
                if active is None:
                    continue
                sid=m[1].decode()
                old=self.wb_log_state.get(sid)
                self.wb_log_state[sid]=(active,stamp)
                if old is None:
                    if active and self.start<=stamp<=now+1:
                        yield Signal('wb',sid,stamp,True)
                elif old[0] != active:
                    yield Signal('wb',sid,stamp,active)

        if self.wb.is_file() and self.dirty(self.wb):
            with readonly(self.wb) as db:
                rows=db.execute("""SELECT id,status,created_at,updated_at,last_activity_at FROM sessions
                      WHERE deleted_at IS NULL AND coalesce(is_background_automation,0)=0
                      ORDER BY updated_at DESC LIMIT 80""").fetchall()
            values={}
            for sid,status,created,updated,last in rows:
                if not sid:continue
                active=status in ('running','active','generating','busy','in_progress')
                stamp=max(created or 0,updated or 0,last or 0)/1000
                # WorkBuddy keeps old conversations as active rows. They are
                # not a live turn once their last activity is stale. Newer
                # log edges above remain the source of truth while a turn is
                # running.
                if active and now-stamp>WB_STALE_SECONDS:
                    continue
                if not active and now-stamp>WB_STALE_SECONDS:
                    continue
                # A stale 'active' row may be opened just to read it.
                if status=='active' and str(sid) not in self.last.get('wb',{}):
                    stamp=(created or 0)/1000
                values[str(sid)]=(0,active,stamp)
            yield from self.changes('wb',values,now)

    def open_code(self,now):
        if not self.opencode.is_file() or not self.dirty(self.opencode):return
        with readonly(self.opencode) as db:
            # Extract only lifecycle columns. A tool-call finish is not an assistant answer.
            rows=db.execute("""WITH recent AS (
                SELECT id FROM session WHERE parent_id IS NULL AND time_archived IS NULL
                ORDER BY time_updated DESC LIMIT 60)
                SELECT m.session_id,m.time_created,json_extract(m.data,'$.role'),
                  json_extract(m.data,'$.finish'),json_type(m.data,'$.error'),
                  json_extract(m.data,'$.time.completed')
                FROM message m JOIN recent s ON s.id=m.session_id
                WHERE m.time_created>=? AND json_valid(m.data)
                ORDER BY m.time_created DESC,m.rowid DESC LIMIT 1500""",
                (int((self.start-12)*1000),)).fetchall()
        seen={}
        for sid,stamp,role,finish,error,done in rows:
            if role not in ('assistant','user'):continue
            if sid not in seen:
                ended=role=='assistant' and (error not in (None,'null') or
                       (finish and finish not in ('tool-calls','unknown','tool_calls','tool_use')))
                seen[sid]=[0,not ended,0]
            if role=='user' and not seen[sid][2]:seen[sid][2]=stamp/1000
        previous=self.last.get('opencode',{})
        for sid,(_,busy,stamp) in seen.items():
            old=previous.get(sid)
            if old and old[1] and busy and stamp>old[2] and stamp>=self.start and now-stamp<10:
                yield Signal('opencode',sid,stamp,True)
        yield from self.changes('opencode',seen,now)

    @staticmethod
    def codex_line(row):
        if b'conversationId=' not in row:return
        started=b'[AppServerConnection] response_routed ' in row and b' method=turn/start ' in row
        if started and (b' errorCode=null ' not in row or b'targetDestroyed=true' in row):return
        if not started and not (b'received turn-complete ' in row or b' method=turn/interrupt ' in row
                             or b' method=thread/archive ' in row or b'received turn-failed ' in row):return
        m=re.search(rb'\bconversationId=([\w-]{8,96})\b',row)
        if m:return Signal('codex',m[1].decode(),epoch(row[:36].split(b' ')[0].decode()),started)

    def codex(self,now):
        if now>=self.next_scan:
            self.next_scan=now+2
            paths=[]
            for root in self.roots:
                for dt in (datetime.fromtimestamp(now),datetime.utcfromtimestamp(now),datetime.fromtimestamp(now-86400)):
                    paths.extend((root/dt.strftime('%Y/%m/%d')).glob('*.log'))
                    paths.extend((root/str(dt.year)/str(dt.month)/str(dt.day)).glob('*.log'))
            self.logs=sorted(set(paths),key=lambda f:-f.stat().st_mtime)[:12]
        for path in self.logs:
            if not path.exists() or path.stat().st_mtime<now-15:continue
            for row in self.tail.lines(path,196608):
                ev=self.codex_line(row)
                if ev and self.start<=ev.at<=now+1 and now-ev.at<12:yield ev

    def poll(self,sources,now):
        events=[]
        if now>=self.cc_at:
            self.cc_at=now+.38
            self.cc=cc_sessions()
            events.extend(self.changes('cc',self.cc,now))
        for key,fn,path in [('wb',self.workbuddy,self.wb),('opencode',self.open_code,self.opencode),('codex',self.codex,None)]:
            if key not in sources:continue
            try:events.extend(fn(now))
            except (ValueError,OSError,sqlite3.Error,AttributeError,TypeError):
                self.dbmarks.pop(path,None)
        return sorted(events,key=lambda e:e.at)

