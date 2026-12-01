"""Local review workbench for an OS user's private board projects."""
import argparse
import base64
import binascii
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import fcntl
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shutil
import threading
import time
import unicodedata
from urllib.parse import parse_qs, quote, urlsplit
from uuid import uuid4

from .ingest_figures import RASTER, dependencies
from .pipeline import (EXTENSIONS, approve, check_schema, create_project, render_project,
                       storyboard, validate_project)
from .storage import project_lock, read, save

BUSY = {"queued","running"}
MUTABLE = {"content","source_tex","reading_order","bbox","duration","pause_after"}
MAX_BODY = 64 * 1024 * 1024


class Conflict(ValueError):
    pass


def upload_name(name):
    if not isinstance(name,str) or not name or len(name)>220 or name in {".",".."} or any(
            c in "/\\" or ord(c)<32 for c in name) or Path(name).suffix.lower() not in EXTENSIONS:
        raise ValueError("文件名或扩展名无效")
    return name


class Jobs:
    def __init__(self,root):
        root = Path(root).expanduser()
        root.mkdir(parents=True,mode=0o700,exist_ok=True)
        if root.is_symlink() or root.stat().st_uid!=os.getuid() or root.stat().st_mode & 0o077:
            raise ValueError("请选择归当前用户所有且权限为 0700 的任务目录")
        self.root = root.resolve()
        self.guard = (self.root/".workbench.lock").open("a")
        try:
            fcntl.flock(self.guard,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.guard.close()
            raise ValueError("该任务目录已有工作台运行")
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=1,thread_name_prefix="board")
        for state in self.list():
            if state["status"] in BUSY:
                self._set(state,status="failed",error="上次服务中断，可以重试上次操作")

    def close(self):
        self.pool.shutdown(wait=True)
        self.guard.close()

    def _dir(self,jid):
        if not isinstance(jid,str) or not re.fullmatch("[0-9a-f]{32}",jid):
            raise ValueError("任务编号无效")
        d = self.root/jid
        if d.is_symlink() or not d.is_dir():
            raise KeyError("任务不存在")
        return d

    def _state(self,jid):
        return read(self._dir(jid)/"state.json")

    def _set(self,state,**changes):
        state.update(changes,updated=time.time())
        save(self._dir(state["id"])/"state.json",state)
        return state

    def list(self):
        with self.lock:
            states = [read(p) for p in self.root.glob("*/state.json")
                      if re.fullmatch("[0-9a-f]{32}",p.parent.name) and not p.parent.is_symlink()]
            return sorted(states,key=lambda s:s["updated"],reverse=True)

    def create(self,files,options):
        if not isinstance(files,list) or not 1<=len(files)<=100:
            raise ValueError("请选择 1 到 100 个文件")
        uploads = []
        for f in files:
            name = upload_name(f["name"])
            try:
                raw = base64.b64decode(f["data"],validate=True)
            except (TypeError,ValueError,binascii.Error) as exc:
                raise ValueError("文件编码无效") from exc
            if not raw:
                raise ValueError("文件为空")
            uploads.append((name,raw))
        if sum(len(b) for _,b in uploads)>47*1024*1024:
            raise ValueError("每次上传最多 47 MiB")
        options = dict(options)
        settings = {k:options[k] for k in ("speed","pause","hold","background","mode","pen") if k in options}
        groups = options.get("groups")
        if groups is not None and (not isinstance(groups,list) or not all(
                isinstance(g,list) and g and all(type(i) is int and i>=0 for i in g) for g in groups)):
            raise ValueError("页码分组格式错误")
        jid = uuid4().hex
        job = self.root/jid
        with self.lock:
            job.mkdir(mode=0o700)
            try:
                sources = []
                names = [unicodedata.normalize("NFC",name).casefold() for name,_ in uploads]
                counts = Counter(names)
                unique_figures = []
                isolated_documents = []
                for i,(name,raw) in enumerate(uploads):
                    unique = counts[names[i]]==1
                    folder = job/"uploads"/"shared" if unique else job/"uploads"/"duplicates"/str(i)
                    folder.mkdir(parents=True,exist_ok=True)
                    f = folder/name
                    f.write_bytes(raw)
                    sources.append(str(f.relative_to(job)))
                    if unique and f.suffix.lower() in RASTER:
                        unique_figures.append(f)
                    if not unique and f.suffix.lower() in {".md",".markdown",".tex",".latex"}:
                        isolated_documents.append(folder)
                # Let same-named lecture files both see unambiguous figures. An
                # ambiguous figure name stays unresolved for review.
                for folder in isolated_documents:
                    for figure in unique_figures:
                        os.link(figure,folder/figure.name)
                state = dict(id=jid,label=uploads[0][0],sources=sources,settings=settings,groups=groups,
                             revision=0,approved=False,artifacts=[],error="")
                return self._queue(state,"plan")
            except Exception:
                shutil.rmtree(job)
                raise

    def _project(self,jid):
        return self._dir(jid)/"project"/"project.yaml"

    def _queue(self,state,action):
        self._set(state,status="queued",action=action,error="")
        self.pool.submit(self._execute,state["id"],action)
        return dict(state)

    def _execute(self,jid,action):
        with self.lock:
            state = self._set(self._state(jid),status="running")
        project = self._project(jid)
        try:
            if action=="plan":
                if not project.exists():
                    job = self._dir(jid)
                    files = [job/s for s in state["sources"]]
                    embedded = {(f.parent/rel).stat().st_ino for f in files for rel in dependencies(f)}
                    files = [f for f in files if f.stat().st_ino not in embedded]
                    # Preserve uploaded order, except the four documented sample pages whose
                    # canonical order is established by image digest when loading a directory.
                    catalog = read(Path(__file__).with_name("sample_integrals.json"))
                    sample = [catalog.get(hashlib.sha256(f.read_bytes()).hexdigest(),{}).get("sample_index") for f in files]
                    if len(sample)==4 and set(sample)=={1,2,3,4}:
                        files = [f for _,f in sorted(zip(sample,files))]
                    create_project(files,project.parent,state["groups"],state["settings"])
                validate_project(project)
                artifacts,status = ["project.yaml","storyboard.json"],"review"
            else:
                paths = render_project(project,action)
                produced = [str(Path(p).relative_to(project.parent)) for p in paths]
                if action=="preview":
                    produced.extend(["preview/preview.mp4","preview/contact_sheet.png"])
                    status = "preview_ready"
                else:
                    from .qa import qa
                    with project_lock(project.parent):
                        result = qa(project)
                    if not result["passed"]:
                        raise ValueError("视频质检失败："+"；".join(result["errors"][:4]))
                    produced.extend(["qa/report.md","qa/report.json"])
                    status = "complete"
                artifacts = sorted(set(state["artifacts"]+produced))
            with self.lock:
                self._set(self._state(jid),status=status,artifacts=artifacts,error="")
        except Exception as error:
            with self.lock:
                self._set(self._state(jid),status="failed",error=str(error)[:2200])

    def detail(self,jid):
        with self.lock:
            state = self._state(jid)
            p = self._project(jid)
            if state["status"] in BUSY or not p.is_file():
                return state
            pages = []
            config = read(p)
            for idx,ref in enumerate(config["pages"]):
                page = read(p.parent/ref)
                rows = [{k:v for k,v in e.items() if k in MUTABLE | {"id","type","needs_human_review",
                         "review_reason","human_approved","semantic_role","source_text","animation_level"}}
                        for e in page["elements"]]
                pages.append(dict(page=idx+1,source=page["source_file"],canvas=page["canvas"],elements=rows))
            return dict(state,pages=pages,pending=validate_project(p),video_groups=config["groups"])

    def edit(self,jid,payload):
        with self.lock:
            state = self._free(jid,payload)
            p = self._project(jid)
            with project_lock(p.parent):
                cfg = read(p)
                index = payload["page"]
                if type(index) is not int or not 1<=index<=len(cfg["pages"]):
                    raise ValueError("页码无效")
                path = p.parent/cfg["pages"][index-1]
                page = read(path)
                entries = {e["id"]:e for e in page["elements"]}
                edits = payload["elements"]
                if not isinstance(edits,list) or not edits:
                    raise ValueError("请选择要修改的行")
                for changes in edits:
                    if not isinstance(changes,dict) or set(changes)-MUTABLE-{"id"}:
                        raise ValueError("修改中含有不支持的字段")
                    row = entries[changes["id"]]
                    delta = {k:v for k,v in changes.items() if k!="id" and row.get(k)!=v}
                    if "source_tex" in delta and row["type"]=="math":
                        delta["content"] = delta["source_tex"]
                    if delta:
                        row.update(delta,needs_human_review=True,human_approved=False)
                        if "content" in delta and row.get("inline_runs") and row["type"]=="text":
                            from .phasec_project import inline_runs
                            row["inline_runs"] = inline_runs(row["content"])
                        row.pop("approval_digest",None)
                        row.pop("strokes",None)
                check_schema("page",page)
                orders = [e["reading_order"] for e in entries.values()]
                if len(set(orders))!=len(orders):
                    raise ValueError("书写序号重复")
                w,h = page["canvas"]["width"],page["canvas"]["height"]
                for e in entries.values():
                    x,y,r,b = e["bbox"]
                    if not (0<=x<r<=w and 0<=y<b<=h):
                        raise ValueError("书写区域超出页面")
                    if e["type"]=="math" and not isinstance(e.get("source_tex"),str):
                        raise ValueError("数学对象需要 LaTeX 源码")
                # Invalidate published state before committing edited content.
                self._set(state,revision=state["revision"]+1,approved=False,status="review",
                          artifacts=["project.yaml","storyboard.json"],error="")
                save(path,page)
                storyboard(p.parent,cfg)
            return self.detail(jid)

    def _free(self,jid,payload):
        state = self._state(jid)
        if state["status"] in BUSY:
            raise Conflict("任务运行中")
        if payload.get("revision")!=state["revision"]:
            raise Conflict("分镜已更新，请刷新后重试")
        return state

    def act(self,jid,action,payload):
        with self.lock:
            state = self._free(jid,payload)
            p = self._project(jid)
            if action=="approve":
                if payload.get("confirm") is not True or not p.is_file():
                    raise ValueError("请明确确认当前分镜")
                approve(p,["all"])
                validate_project(p,ready=True)
                return self._set(state,approved=True,status="review",error="")
            if action=="retry":
                if state["status"]!="failed":
                    raise Conflict("只有失败或中断的任务可以重试")
                action = state["action"]
            if action not in ("preview","final","plan") or action=="plan" and state["status"]!="failed":
                raise ValueError("操作无效")
            if action!="plan" and not state["approved"]:
                raise Conflict("请先核对并确认分镜")
            return self._queue(state,action)

    def artifact(self,jid,relative):
        with self.lock:
            state = self._state(jid)
            p = self._project(jid)
            allowed = set(state["artifacts"])
            if p.is_file():
                for ref in read(p)["pages"]:
                    page = read(p.parent/ref)
                    allowed.add(page["source_file"])
            if relative not in allowed:
                raise KeyError("找不到此任务的文件")
            target = (p.parent/relative).resolve()
            if not target.is_relative_to(p.parent) or not target.is_file():
                raise KeyError("任务文件不存在")
            return target


class Handler(BaseHTTPRequestHandler):
    # No query strings, filenames or session tokens in access logs.
    def log_message(self, format, *args):
        pass

    def end_headers(self):
        for key,val in (("X-Content-Type-Options","nosniff"),("Referrer-Policy","no-referrer"),
                        ("X-Frame-Options","DENY"),("Cache-Control","no-store")):
            self.send_header(key,val)
        super().end_headers()

    def reply(self,status,data,kind="application/json; charset=utf-8",cookie=None):
        if isinstance(data,bytes):
            body = data
        else:
            body = json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(body)))
        if cookie:
            self.send_header("Set-Cookie",cookie)
        if kind.startswith("text/html"):
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        cookie = self.headers.get("Cookie","").split(";")
        return any(secrets.compare_digest(pair.strip(),"board_session="+self.server.secret) for pair in cookie)

    def body(self):
        if self.headers.get_content_type()!="application/json":
            raise ValueError("需要 JSON 请求")
        size = int(self.headers.get("Content-Length",0))
        if not 1<=size<=MAX_BODY:
            raise ValueError("请求长度无效，每次支持最多 47 MiB 文件")
        data = json.loads(self.rfile.read(size))
        if not isinstance(data,dict):
            raise ValueError("请求必须是对象")
        return data

    def run(self):
        path = urlsplit(self.path)
        host = self.headers.get("Host","")
        if not re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::[0-9]{1,5})?",host):
            return self.reply(403,{"error":"仅接受本机访问"})
        write = self.command=="POST"
        if write and (self.headers.get("X-Board-Action")!="1" or self.headers.get("Origin","http://"+host)!="http://"+host):
            return self.reply(403,{"error":"请求来源无效"})
        if not write and path.path=="/":
            return self.reply(200,Path(__file__).with_name("web_ui.html").read_bytes(),"text/html; charset=utf-8")
        if write and path.path=="/api/session":
            key = self.body().get("token","")
            if not isinstance(key,str) or not key.isascii() or not secrets.compare_digest(key,self.server.secret):
                return self.reply(403,{"error":"会话口令失效，请使用工作台启动时输出的链接"})
            return self.reply(200,{"ok":True},cookie="board_session="+self.server.secret+"; Path=/; HttpOnly; SameSite=Strict")
        if not self.authorized():
            return self.reply(403,{"error":"请使用服务启动时显示的本机访问链接"})
        jobs = self.server.jobs
        if path.path=="/api/jobs":
            if write:
                data = self.body()
                return self.reply(201,jobs.create(data["files"],data.get("options",{})))
            return self.reply(200,jobs.list())
        match = re.fullmatch(r"/api/jobs/([0-9a-f]{32})(?:/(edit|approve|preview|final|retry|file))?",path.path)
        if not match:
            return self.reply(404,{"error":"地址不存在"})
        jid,act = match.groups()
        if write and act in ("edit","approve","preview","final","retry"):
            data = self.body()
            result = jobs.edit(jid,data) if act=="edit" else jobs.act(jid,act,data)
            return self.reply(200,result)
        if not write and act=="file":
            name = parse_qs(path.query).get("path",[""])[0]
            target = jobs.artifact(jid,name)
            kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            size = target.stat().st_size
            self.send_response(200)
            self.send_header("Content-Type",kind)
            self.send_header("Content-Length",str(size))
            self.send_header("Content-Disposition","attachment; filename*=UTF-8''"+quote(target.name))
            self.end_headers()
            with target.open("rb") as source:
                shutil.copyfileobj(source,self.wfile,1024*1024)
            return
        if not write and act is None:
            return self.reply(200,jobs.detail(jid))
        return self.reply(405,{"error":"请求方式不支持"})

    def do_GET(self):
        try:
            self.run()
        except (BrokenPipeError,ConnectionResetError):
            pass
        except Conflict as e:
            self.reply(409,{"error":str(e)})
        except (FileNotFoundError,KeyError) as e:
            self.reply(404,{"error":str(e)})
        except (ValueError,TypeError,IndexError) as e:
            self.reply(400,{"error":str(e)})
        except Exception as e:
            self.reply(500,{"error":str(e)[:1200]})

    do_POST = do_GET


def main():
    cli = argparse.ArgumentParser(description="启动本机数学板书任务工作台")
    cli.add_argument("--root",type=Path,default=Path.home()/".local/share/handwriting-board/jobs")
    cli.add_argument("--port",type=int,default=8765)
    args = cli.parse_args()
    os.umask(0o077)
    jobs = Jobs(args.root)
    try:
        with ThreadingHTTPServer(("127.0.0.1",args.port),Handler) as server:
            server.jobs = jobs
            server.secret = secrets.token_hex(32)
            print(f"http://127.0.0.1:{server.server_port}/#{server.secret}",flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        jobs.close()


if __name__=="__main__":
    main()
