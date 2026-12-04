import argparse
import hmac
import json
import logging
from logging.handlers import RotatingFileHandler
import multiprocessing
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

from main import Announcer, Brain, Desktop, Organizer, ROOT, Store, Alerts
from core.background_voice import Listener
from core.dashboard import Dashboard
from core.chat_console import ChatConsole
from core import gemini
from tools.reminders import Notifications
from datetime import datetime, timezone
from urllib.request import urlopen


def serve(directory, tray_test=False):
    import msvcrt
    directory.mkdir(parents=True,exist_ok=True)
    lock = (directory/"desktop.lock").open("a+b")
    lock.seek(0)
    try:
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:
        lock.close()
        return
    logs = directory/"logs"
    logs.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO,handlers=[RotatingFileHandler(logs/"desktop.log",maxBytes=250000,backupCount=2)],
                        format="%(asctime)s %(levelname)s %(message)s")
    config = json.loads((ROOT/"config.yaml").read_text(encoding="utf-8"))
    store = Store(directory/"jarvis.db")
    listener = Listener(store.path,directory)
    dashboard = Dashboard(store,directory)
    chat = ChatConsole(store, config)
    synthesis_lock = threading.Lock()
    typed = Organizer(store,Brain(config),desktop=Desktop(config,store),city=config["city"],
                      nudge_limit=config.get("task_nudges_per_day",1))
    command_lock = threading.Lock()
    stop = threading.Event()
    token = secrets.token_urlsafe(32)
    notifications = Notifications()
    speaker = Announcer(False, config["voice"], config.get("speech_backend", "windows"),
                        desktop_notification=False)

    def deliver_alert(text):
        notifications.add(text)
        listener.announce(speaker, text)

    alerts = Alerts(store, deliver_alert)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def send(self,status,data,mime="application/json"):
            body = json.dumps(data).encode() if mime=="application/json" else data
            self.send_response(status)
            self.send_header("Content-Type",mime)
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def allowed(self):
            return self.headers.get("Host")==address and self.headers.get("Origin",origin)==origin

        def auth(self):
            return self.allowed() and hmac.compare_digest(self.headers.get("Authorization",""),"Bearer "+token)

        def do_GET(self):
            path = urlsplit(self.path)
            if not self.allowed():
                return self.send(403,{})
            assets = {"/":("index.html","text/html; charset=utf-8"),"/dashboard.js":("dashboard.js","text/javascript"),
                      "/chat":("chat.html","text/html; charset=utf-8"),"/chat/":("chat.html","text/html; charset=utf-8"),
                      "/chat.js":("chat.js","text/javascript"),"/chat.css":("chat.css","text/css"),
                      "/chat/chat.js":("chat.js","text/javascript"),"/chat/chat.css":("chat.css","text/css"),
                      "/dashboard.css":("dashboard.css","text/css")}
            if path.path in assets:
                name,mime = assets[path.path]
                return self.send(200,(ROOT/"ui"/name).read_bytes(),mime)
            if not self.auth():
                return self.send(403,{})
            if path.path=="/status":
                state = {**listener.status(), **tray_info}
                value = parse_qs(path.query).get("alert_after")
                if value:
                    try:
                        state["notifications"] = notifications.since(int(value[0]))
                    except ValueError:
                        return self.send(400, {"message": "Invalid notification cursor."})
                return self.send(200, state)
            if path.path == "/chat/resource":
                ref = parse_qs(path.query).get("ref", [""])[0]
                resource = chat.resource(ref)
                if not resource:
                    return self.send(404, {"message": "This result has expired."})
                kind, data, _ = resource
                if kind == "image":
                    try:
                        return self.send(200, data.read_bytes(), "image/png")
                    except OSError:
                        return self.send(404, {"message": "The screenshot is no longer available."})
                if not synthesis_lock.acquire(blocking=False):
                    return self.send(503, {"message": "Voice is busy. Try Read aloud again."})
                try:
                    audio = subprocess.run([sys.executable, "-m", "core.chat_audio"], cwd=ROOT,
                        input=json.dumps({"text": data, "backend": config.get("speech_backend", "windows")}).encode(),
                        capture_output=True, check=True, timeout=40, creationflags=subprocess.CREATE_NO_WINDOW)
                    return self.send(200, audio.stdout, "audio/wav")
                except (OSError, subprocess.SubprocessError):
                    return self.send(503, {"message": "Voice playback is unavailable. The reply is on screen."})
                finally:
                    synthesis_lock.release()
            if path.path=="/diagnostics":
                gemini_active = config["provider"] == "gemini"
                service = "Gemini" if gemini_active else "Groq"
                with store.write() as db:
                    health=db.execute("PRAGMA quick_check").fetchone()[0]
                    day=datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0).timestamp()
                    count=db.execute("SELECT count(*) FROM usage_log WHERE service=? AND timestamp>=?",(service,day)).fetchone()[0]
                if gemini_active:
                    try:
                        key_status = "configured" if gemini.api_key() else "unset"
                    except OSError:
                        key_status = "unreadable"
                    limit = config.get("gemini_daily_request_limit",40)
                    model = config.get("gemini_model",gemini.DEFAULT_MODEL)
                    return self.send(200, {"message": f"Database: {health}. Microphone: {listener.status()['state']}. "
                                           f"Gemini model: {model}. Gemini key: {key_status}. "
                                           f"Gemini requests today: {count}/{limit}. Local language model: disabled."})
                try:
                    with urlopen("http://127.0.0.1:11434/api/tags",timeout=2) as resp:
                        models=[m["name"] for m in json.load(resp)["models"]]
                    model="ready" if config["ollama_model"] in models else "model missing"
                except (OSError,ValueError,KeyError):
                    model="unavailable"
                limit=config.get("groq_daily_request_limit",1000)
                quota=" (daily limit nearing)" if count >= .8*limit else ""
                return self.send(200,{"message":f"Database: {health}. Local model: {model}. Microphone: {listener.status()['state']}. Groq key: {'configured' if typed.brain.key else 'unset'}. Groq requests today: {count}/{limit}{quota}."})
            if path.path=="/records":
                q=parse_qs(path.query)
                try:
                    return self.send(200,dashboard.rows(q["view"][0],max(0,int(q.get("page",["0"])[0]))))
                except (ValueError,KeyError,OverflowError):
                    return self.send(400,{})
            return self.send(404,{})

        def do_POST(self):
            if not self.auth():
                return self.send(403,{})
            try:
                length=int(self.headers.get("Content-Length","0"))
                if not 0<=length<=65536:
                    return self.send(413,{})
                req=json.loads(self.rfile.read(length) or b"{}")
                if self.path in {"/pause","/resume"}:
                    result=listener.set_paused(self.path=="/pause")
                elif self.path=="/tray-ready":
                    tray_info.update(tray_pid=int(req["pid"]),hotkey_registered=req["registered"] is True)
                    result={"message":"Ready"}
                elif self.path == "/tray-notified":
                    last_id = int(req["id"])
                    if not 0 <= last_id <= notifications.since(0)["latest"]:
                        raise ValueError("Invalid notification receipt.")
                    tray_info["last_notification"] = max(last_id, tray_info.get("last_notification", 0))
                    result = {"message": "Notification received."}
                elif self.path in {"/command", "/chat/command"}:
                    text=req["text"].strip()
                    if not text or len(text)>4000:
                        raise ValueError("Enter a shorter command.")
                    if self.path == "/chat/command":
                        result = chat.reply(req["session"], text)
                    else:
                        with command_lock:
                            result={"message":typed.reply(text)}
                elif self.path=="/change":
                    result=dashboard.change(req)
                elif self.path=="/backup":
                    result=dashboard.backup()
                elif self.path=="/quit":
                    logging.info("Desktop shutdown requested")
                    stop.set()
                    result={"message":"Closing JARVIS."}
                else:
                    return self.send(404,{})
                self.send(200,result)
            except (ValueError,KeyError,TypeError,AttributeError,sqlite3.Error) as exc:
                self.send(400,{"message":str(exc)})

    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    address="127.0.0.1:"+str(server.server_port)
    origin="http://"+address
    env={**os.environ,"JARVIS_URL":origin,"JARVIS_TOKEN":token,"JARVIS_PARENT":str(os.getpid()),
         "JARVIS_DATA":str(directory),"JARVIS_TRAY_TEST":"1" if tray_test else ""}
    endpoint=directory/"desktop-session.json"
    endpoint.write_text(json.dumps({"url":origin,"token":token,"pid":os.getpid()}))
    tray_info={}
    tray=None
    retry=0
    try:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        alerts.start()
        while not stop.is_set():
            listener.tick()
            if tray and tray.poll() is not None:
                logging.warning("Tray exited with %s; restarting",tray.returncode)
                tray=None
                retry=time.monotonic()+2
            if tray is None and time.monotonic()>=retry:
                tray=subprocess.Popen(["powershell.exe","-NoProfile","-STA","-NonInteractive","-WindowStyle","Hidden",
                    "-ExecutionPolicy","RemoteSigned","-File",str(ROOT/"ui"/"tray.ps1")],
                    cwd=ROOT,env=env,creationflags=subprocess.CREATE_NO_WINDOW)
            stop.wait(.25)
    finally:
        stop.set()
        listener.close()
        alerts.close()
        server.shutdown()
        server.server_close()
        if tray and tray.poll() is None:
            tray.terminate()
            tray.wait(5)
        endpoint.unlink(missing_ok=True)
        lock.close()


if __name__=="__main__":
    multiprocessing.freeze_support()
    parser=argparse.ArgumentParser()
    parser.add_argument("--data",type=Path,default=ROOT/"data")
    parser.add_argument("--tray-test",action="store_true",help=argparse.SUPPRESS)
    args=parser.parse_args()
    serve(args.data.resolve(),args.tray_test)
