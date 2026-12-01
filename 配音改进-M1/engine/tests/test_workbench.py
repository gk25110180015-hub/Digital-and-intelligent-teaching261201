import base64
import http.client
import io
import json
from pathlib import Path
import secrets
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

from PIL import Image

from handwriting_board.storage import read, save
from handwriting_board.workbench import Conflict, Handler, Jobs, upload_name


class WorkbenchTest(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)/"private"
        self.jobs=Jobs(self.root)

    def tearDown(self):
        self.jobs.close()

    def submit_text(self):
        source="x 的平方。".encode()
        return self.jobs.create([{"name":"课文.txt","data":base64.b64encode(source).decode()}],{})

    def wait(self,jid):
        until=time.monotonic()+20
        while time.monotonic()<until:
            state=self.jobs.detail(jid)
            if state["status"] not in {"running","queued"}:
                return state
            time.sleep(.02)
        self.fail("任务未在预期时间内完成")

    def test_real_plan_edit_approval_and_stale_revision(self):
        jid=self.submit_text()["id"]
        state=self.wait(jid)
        self.assertEqual(state["status"],"review",state["error"])
        self.assertTrue(state["pending"])
        self.assertFalse(state["approved"])
        with self.assertRaises(Conflict):
            self.jobs.act(jid,"preview",{"revision":0})
        with self.assertRaises(ValueError):
            self.jobs.act(jid,"approve",{"revision":0,"confirm":False})
        self.jobs.act(jid,"approve",{"revision":0,"confirm":True})
        edited=self.jobs.edit(jid,{"revision":0,"page":1,"elements":[{"id":"e001","source_tex":"x^{3}"}]})
        self.assertEqual(edited["pages"][0]["elements"][0]["content"],"x^{3}")
        self.assertTrue(edited["pending"])
        self.assertFalse(edited["approved"])
        with self.assertRaises(Conflict):
            self.jobs.act(jid,"approve",{"revision":0,"confirm":True})
        self.jobs.act(jid,"approve",{"revision":1,"confirm":True})
        self.assertEqual(self.jobs.detail(jid)["pending"],[])
        self.assertTrue(self.jobs.artifact(jid,"storyboard.json").is_file())

    def test_sibling_figure_and_duplicate_primary_documents(self):
        image = io.BytesIO()
        Image.new("RGB",(10,8),"white").save(image,format="PNG")
        parts = [("配图.png",image.getvalue()),("第一课.md","![配图](配图.png)".encode()),
                 ("附录.md","![复用](配图.png)".encode()),("附录.md",b"# Last")]
        files = [{"name":name,"data":base64.b64encode(raw).decode()} for name,raw in parts]
        jid = self.jobs.create(files,{})["id"]
        state = self.wait(jid)
        self.assertEqual(state["status"],"review",state["error"])
        self.assertEqual([Path(p["source"]).name for p in state["pages"]],["第一课.md","附录.md","附录.md"])
        self.assertEqual([p["elements"][0]["type"] for p in state["pages"]],["image","image","text"])
        self.assertEqual(state["pages"][-1]["elements"][0]["content"],"Last")

    def test_job_boundaries_and_recovery(self):
        for name in ("../page.png","D:\\file.md","secret.json"):
            with self.assertRaises(ValueError):
                upload_name(name)
        jid=self.submit_text()["id"]
        self.wait(jid)
        with self.assertRaises(KeyError):
            self.jobs.artifact(jid,"../../state.json")
        with self.assertRaises(ValueError):
            self.jobs.detail("../private")
        with self.assertRaises(ValueError):
            Jobs(self.root)
        self.jobs.close()
        path=self.root/jid/"state.json"
        state=read(path)
        state.update(status="running",action="plan")
        save(path,state)
        self.jobs=Jobs(self.root)
        self.assertEqual(self.jobs.detail(jid)["status"],"failed")
        self.jobs.act(jid,"retry",{"revision":0})
        self.assertEqual(self.wait(jid)["status"],"review")

    def test_browser_authentication_and_origin(self):
        with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
            server.jobs=self.jobs
            server.secret=secrets.token_hex(32)
            t=threading.Thread(target=server.serve_forever,daemon=True)
            t.start()
            try:
                conn=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=3)
                def request(method,path,data=None,extra=None):
                    headers={"Content-Type":"application/json","X-Board-Action":"1",**(extra or {})}
                    conn.request(method,path,body=None if data is None else json.dumps(data),headers=headers)
                    res=conn.getresponse()
                    body=res.read()
                    return res.status,res.getheader("Set-Cookie"),body
                self.assertEqual(request("GET","/api/jobs")[0],403)
                self.assertEqual(request("GET","/")[0],200)
                self.assertEqual(request("POST","/api/session",{"token":server.secret},{"Origin":"https://invalid.example"})[0],403)
                status,cookie,_=request("POST","/api/session",{"token":server.secret})
                self.assertEqual(status,200)
                self.assertIn("HttpOnly",cookie)
                self.assertEqual(request("GET","/api/jobs",extra={"Cookie":cookie})[0],200)
                conn.close()
            finally:
                server.shutdown()
                t.join()
