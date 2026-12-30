import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from agent_catalog import identify,terminal_source,LABELS
from runtime_events import RuntimeEvents
from runtime_events import Signal
from study import Study

class AgentAdapterTests(unittest.TestCase):
    def test_catalog_covers_installed_clients(self):
        self.assertEqual(identify('ChatGPT.exe',r'C:\Program Files\OpenAI.Codex_1\app\ChatGPT.exe'),'codex')
        self.assertEqual(identify('WorkBuddy-app.exe'),'wb')
        self.assertEqual(identify('OpenCode.exe'),'opencode')
        self.assertEqual(terminal_source('claude code | project'),'cc')
        self.assertIn('codex',LABELS)
        self.assertIn('wb',LABELS)
        self.assertIn('opencode',LABELS)

    def test_codex_event_is_redacted_and_parsed(self):
        r=RuntimeEvents(started=time.time()-1)
        stamp='2026-12-20T02:00:00.000Z'
        r.start=time.time()-2
        line=(stamp+' info [AppServerConnection] response_routed '
              'broadcastFallback=false conversationId=abc12345-1234-5678-90ab-abcdef123456 '
              'durationMs=2 errorCode=null method=turn/start originWebcontentsId=1').encode()
        ev=r.codex_line(line)
        self.assertEqual(ev.source,'codex')
        self.assertTrue(ev.active)
        self.assertEqual(ev.session,'abc12345-1234-5678-90ab-abcdef123456')

    def test_default_settings_include_agents(self):
        from study import DEFAULTS
        self.assertTrue({'agy','zcode','codex','wb','opencode','cc','claude'} <= set(DEFAULTS))

    def test_workbuddy_renderer_lifecycle_edges(self):
        now=time.time()
        with tempfile.TemporaryDirectory() as tmp:
            log=Path(tmp)/'renderer.log'
            r=RuntimeEvents(wb=Path(tmp)/'missing.db', started=now-2)
            r.wb_log=log
            stamp=time.strftime('%Y-%m-%dT%H:%M:%S',time.gmtime(now))+'.000Z'
            sid='12345678-1234-5678-90ab-abcdef123456'
            log.write_text(json.dumps({'timestamp':stamp,'message':[f'[cl-cloud-guard] guard set convId={sid} status=working']})+'\n',encoding='utf-8')
            events=list(r.workbuddy(now+0.1))
            self.assertEqual([(e.source,e.session,e.active) for e in events],[('wb',sid,True)])
            with log.open('a',encoding='utf-8') as f:
                f.write(json.dumps({'timestamp':stamp,'message':[f'[cl-status-sync] [infoChanged] id={sid} coreState=idle mappedStatus=completed prevStatus=working nextStatus=completed']})+'\n')
            events=list(r.workbuddy(now+0.2))
            self.assertEqual([(e.source,e.session,e.active) for e in events],[('wb',sid,False)])

    def test_workbuddy_computer_use_pip_single_tail_pass(self):
        now=time.time()
        with tempfile.TemporaryDirectory() as tmp:
            log=Path(tmp)/'renderer.log'
            r=RuntimeEvents(wb=Path(tmp)/'missing.db', started=now-2)
            r.wb_log=log
            stamp=time.strftime('%Y-%m-%dT%H:%M:%S',time.gmtime(now))+'.000Z'
            lines=[
                'not-json [ComputerUsePip] conversationId=broken running=true runSeq=1',
                json.dumps({'timestamp':stamp,'message':['[ComputerUsePip] conversationId=null running=true runSeq=1']}),
                json.dumps({'timestamp':stamp,'message':['[ComputerUsePip] conversationId=conv-42 running=true runSeq=1']}),
            ]
            log.write_text('\n'.join(lines)+'\n',encoding='utf-8')
            events=list(r.workbuddy(now+0.1))
            self.assertEqual([(e.source,e.session,e.active) for e in events],[('wb','conv-42',True)])
            with log.open('a',encoding='utf-8') as f:
                f.write(json.dumps({'timestamp':stamp,'message':['[ComputerUsePip] conversationId=conv-42 running=false runSeq=2']})+'\n')
            events=list(r.workbuddy(now+0.2))
            self.assertEqual([(e.source,e.session,e.active) for e in events],[('wb','conv-42',False)])

    def test_workbuddy_ignores_old_active_rows(self):
        now=time.time()
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'workbuddy.db'
            con=sqlite3.connect(db)
            con.execute('create table sessions (id text,status text,created_at integer,updated_at integer,last_activity_at integer,deleted_at integer,is_background_automation integer)')
            old=int((now-3600)*1000)
            con.execute('insert into sessions values (?,?,?,?,?,?,?)',('old','active',old,old,old,None,0))
            con.commit(); con.close()
            r=RuntimeEvents(wb=db, started=now-2)
            r.wb_log=Path(tmp)/'missing.log'
            self.assertEqual(list(r.workbuddy(now)),[])

    def test_workbuddy_event_reaches_popup_offer(self):
        from bridge import Bridge
        from adapters import Adapters
        from composer import Surface
        from unittest.mock import patch
        app=Bridge(Study(':memory:'),'http://127.0.0.1')
        app.study.configure({'auto':True,'motion':False,'agy':True,'zcode':True,'wb':True})
        app.closed.set()  # stop the observer thread after its current pass
        adapters=Adapters(app)
        app.closed.set()
        now=time.time()
        adapters.runtime.poll=lambda sources,stamp:[Signal('wb','session',stamp,True)]
        with patch('adapters.gui.GetForegroundWindow',return_value=123), patch('adapters.is_terminal',return_value=False), \
             patch('adapters.fallback',return_value=Surface((100,500,800,560),(123,),'123',True)):
            adapters.publish({123:('wb',now)},123)
        self.assertIsNotNone(app.offer)
        self.assertEqual(app.offer[1].source,'wb')
        app.study.db.close()

