import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from ctypes import wintypes
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from core.brain import ROOT
from core.dashboard import Dashboard
from core.store import Store


class DashboardTests(unittest.TestCase):
    def test_edit_conflict_confirmation_and_export(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/"jarvis.db")
            dash=Dashboard(store,folder)
            with store.write() as db:
                db.execute("INSERT INTO notes(content,created_at) VALUES('A',1)")
            row=dash.rows("Notes",0)["rows"][0]
            dash.change({"op":"edit","view":"Notes","row":row,"value":"B"})
            with self.assertRaises(ValueError):
                dash.change({"op":"delete","view":"Notes","row":row,"confirmed":True})
            row=dash.rows("Notes",0)["rows"][0]
            with self.assertRaises(ValueError):
                dash.change({"op":"delete","view":"Notes","row":row})
            dash.backup()
            original=json.loads(next((Path(folder)/"backups").glob("*.json")).read_text())
            self.assertEqual(original["notes"][0]["content"],"B")
            dash.change({"op":"delete","view":"Notes","row":row,"confirmed":True})
            self.assertFalse(dash.rows("Notes",0)["rows"])


@unittest.skipUnless(os.environ.get("JARVIS_LIVE_TRAY_TEST")=="1","requires an interactive Windows desktop and a free Ctrl+Alt+J")
class WindowsTrayTests(unittest.TestCase):
    def test_real_menu_hotkey_and_crash_recovery(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            launcher=subprocess.Popen([sys.executable,str(ROOT/"desktop_launcher.pyw"),"--data",folder,"--tray-test"],
                                      creationflags=subprocess.CREATE_NO_WINDOW)
            def until(fn,timeout=55):
                end=time.monotonic()+timeout
                while time.monotonic()<end:
                    value=fn()
                    if value:return value
                    time.sleep(.25)
                self.fail("Timed out waiting for "+fn.__name__)
            endpoint=root/"desktop-session.json"
            def api(path,body=None):
                e=json.loads(endpoint.read_text())
                req=Request(e["url"]+path,headers={"Authorization":"Bearer "+e["token"]},
                            data=None if body is None else json.dumps(body).encode())
                with urlopen(req,timeout=10) as r:return json.load(r)
            def terminate(pid):
                k=ctypes.WinDLL("kernel32",use_last_error=True)
                k.OpenProcess.restype=wintypes.HANDLE
                handle=k.OpenProcess(1,False,pid)
                self.assertTrue(handle)
                try:self.assertTrue(k.TerminateProcess(wintypes.HANDLE(handle),77))
                finally:k.CloseHandle(wintypes.HANDLE(handle))
            try:
                until(endpoint.exists)
                evidence=root/"tray-test.json"
                until(evidence.exists,90)
                proof=json.loads(evidence.read_text(encoding="utf-8-sig"))
                print("Native tray test:",proof,flush=True)
                self.assertTrue(proof["pause_released"])
                self.assertNotEqual(proof["first_voice"],proof["resumed_voice"])
                self.assertTrue(proof["hotkey_registered"])
                self.assertTrue(proof["hotkey_opens_chat"])
                self.assertEqual(proof["hotkey_reply"],"Four.")
                self.assertTrue(proof["indicator_standby_hidden"])
                self.assertTrue(proof["indicator_conversation_visible"])
                self.assertTrue(proof["indicator_abort_hidden"])
                self.assertTrue(proof["indicator_unobtrusive"])
                self.assertTrue(proof["indicator_placed"])
                self.assertTrue(proof["indicator_paused_hidden"])
                self.assertTrue(proof["indicator_resumed_hidden"])
                before=api("/status")
                terminate(before["voice_pid"])
                def recovered():
                    s=api("/status")
                    return s if s["state"]=="listening" and s["voice_pid"]!=before["voice_pid"] else None
                after=until(recovered)
                self.assertGreater(after["restarts"],0)
                print("Voice worker recovery:",before["voice_pid"],"->",after["voice_pid"],flush=True)
                api("/pause",{})
                terminate(after["host_pid"])
                def new_host():
                    try:
                        s=api("/status")
                        return s if s["host_pid"]!=after["host_pid"] else None
                    except (OSError,ValueError):return None
                restarted=until(new_host)
                self.assertTrue(restarted["paused"])
                self.assertFalse(restarted["voice_pid"])
                print("Host recovery while paused:",after["host_pid"],"->",restarted["host_pid"],flush=True)
                self.assertEqual(api("/command",{"text":"two plus two"})["message"],"Four.")
                with self.assertRaises(HTTPError) as denied:
                    urlopen(json.loads(endpoint.read_text())["url"]+"/records?view=Notes")
                self.assertEqual(denied.exception.code,403)
            finally:
                try:api("/quit",{})
                except OSError:pass
                launcher.wait(timeout=20)
