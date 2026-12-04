import ctypes
import json
import os
import re
import sqlite3
import stat
import subprocess
import time
import uuid
import winreg
from pathlib import Path
from urllib.parse import quote_plus, urlsplit
from ctypes import wintypes

from core.brain import ROOT, arithmetic
from tools import search


def windows(action, value=""):
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-STA",
        "-ExecutionPolicy", "RemoteSigned", "-File", str(ROOT / "tools" / "windows_control.ps1")],
        input=json.dumps({"action":action,"value":value}), capture_output=True, encoding="utf-8",
        timeout=15, check=True)
    return result.stdout.strip()


def local_path(raw, base):
    raw = raw.strip().strip('"')
    if not raw or raw.startswith(("\\", "//")) or re.search(r'[*?<>|\x00-\x1f]', raw) or ":" in os.path.splitdrive(raw)[1]:
        raise ValueError("Give me one local file path.")
    path = Path(raw)
    if path.drive and not path.is_absolute():
        raise ValueError("Use an absolute drive path.")
    return (base / path).resolve(strict=True)


def identity(path):
    st = path.stat()
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("Choose a single regular file.")
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def delete_exact(path, expected):
    # Compare identity on the same exclusively held handle used for deletion.
    import msvcrt
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = [wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,
                          wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    open_file.restype = wintypes.HANDLE
    handle = open_file(str(path), 0x10000 | 0x80, 0, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    fd = msvcrt.open_osfhandle(handle, os.O_RDONLY)
    try:
        st = os.fstat(fd)
        if (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns) != expected:
            return "The file changed. Ask again so I can confirm the new file."
        disposition = ctypes.c_ubyte(1)
        if not kernel.SetFileInformationByHandle(wintypes.HANDLE(handle), 4,
                                                 ctypes.byref(disposition), 1):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        os.close(fd)
    return f"Deleted {path.name}."


def app_path(name):
    aliases = {"chrome":"chrome", "google chrome":"chrome", "vs code":"code", "spotify":"spotify"}
    exe = aliases.get(name, name)
    if not re.fullmatch(r"[a-z0-9 _.-]+", exe):
        raise ValueError("Use the name of an installed app.")
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, "Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\" + exe + ".exe") as key:
                path = Path(winreg.QueryValueEx(key, "")[0].strip('"'))
                if path.is_absolute() and path.is_file() and path.suffix.lower() == ".exe":
                    return path
        except OSError:
            continue
    known = {"code": Path(os.environ["LOCALAPPDATA"]) / "Programs/Microsoft VS Code/Code.exe",
             "spotify": Path(os.environ["APPDATA"]) / "Spotify/Spotify.exe"}
    if exe in known and known[exe].is_file():
        return known[exe]
    raise ValueError(f"I couldn't find the installed app {name}.")


def website(url):
    parsed = urlsplit(url)
    if parsed.scheme not in {"https","http"} or not parsed.hostname or parsed.username or any(c.isspace() for c in url):
        raise ValueError("Use a full HTTP or HTTPS website address.")
    os.startfile(url)
    return f"Opening {parsed.hostname}."


def site_address(text):
    explicit = re.fullmatch(r"open website\s+(.+)", text, flags=re.I)
    if explicit:
        address = explicit[1].strip()
    else:
        target = re.fullmatch(r"(?:open|go to|visit)\s+(.+)", text, flags=re.I)
        if not target:
            return None
        address = target[1].strip()
        sites = {"youtube": "youtube.com", "google": "google.com", "wikipedia": "wikipedia.org"}
        if address.lower() in sites:
            address = sites[address.lower()]
        elif not address.lower().startswith(("http://", "https://")):
            # Require "open website" for unusual suffixes. This keeps file-like names unambiguous.
            if not re.fullmatch(r"[A-Za-z0-9.-]+\.(?:com|org|net|edu|gov|in|uk|io)(?:/\S*)?",
                                address, re.I):
                return None
    return address if "://" in address else "https://" + address


def youtube_command(text):
    home = "https://www.youtube.com/"
    if re.fullmatch(r"(?:open|go to|visit|launch) (?:the )?youtube", text, re.I):
        website(home)
        return "Opening YouTube."
    match = (re.fullmatch(r"(?:open|go to|launch) (?:the )?youtube (?:to|and) (?:play|find|search(?: for)?)\s+(.+)",
                          text, re.I)
             or re.fullmatch(r"(?:play|find|search(?: for)?)\s+(.+?)\s+on (?:the )?youtube", text, re.I))
    if not match:
        return None
    query = match[1].strip()
    if re.fullmatch(r"(?:this|that|the) (?:music|song|track|video)|it", query, re.I):
        return "Which song? Say its name, followed by ‘on YouTube’. For example, ‘play Yellow on YouTube’."
    link = re.fullmatch(r"https://(?:(?:www\.)?youtube\.com/watch\?v=|youtu\.be/)([\w-]{11})", query, re.ASCII | re.I)
    if link:
        website(home + "watch?v=" + link[1])
        return "Opening the video on YouTube."
    website(home + "results?search_query=" + quote_plus(query))
    return f"I opened YouTube’s search for {query}."


class Desktop:
    def __init__(self, config, store):
        self.store = store
        self.apps = {name.lower() for name in config["apps"]}
        self.folders = [Path(path).resolve() for path in config.get("allowed_folders", [ROOT])]
        self.pending = None
        self.results = []
        self.presentation = []

    def ask(self, question, action):
        self.pending = (time.monotonic() + 90, action)
        return question + " Say yes or no."

    def handle(self, text, pending):
        self.presentation = []
        confirmed = False
        try:
            if pending and text.lower().strip(" .?!") in {"yes","yes please","confirm","no","cancel","never mind"}:
                if time.monotonic() > pending[0]:
                    result = "Confirmation expired. Ask again."
                elif text.lower().strip(" .?!") in {"yes","yes please","confirm"}:
                    confirmed = True
                    result = pending[1]()
                else:
                    result = "Cancelled."
            else:
                result = self.command(text)
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            result = str(error) if isinstance(error, ValueError) else "The operation failed. Check the path, permissions or connection."
        if result is not None:
            try:
                with self.store.write() as db:
                    db.execute("INSERT INTO action_log(timestamp,tool,confirmed_by_user) VALUES(?,?,?)",
                               (time.time(), "desktop: " + text.split()[0].lower()[:20], int(confirmed)))
            except sqlite3.Error:
                pass
        return result

    def command(self, text):
        text = re.sub(r"^(?:please|can you|could you|would you|go ahead and)\s+", "", text, flags=re.I)
        if not re.match(r"(?:open|delete) (?:the )?file |write clipboard ", text, flags=re.I):
            text = re.sub(r"\s*,?\s+please[.!?]?$", "", text, flags=re.I)
        lower = text.lower().strip(" .?!")
        if lower in {"hi","hey","hello"}:
            return "Hey, Mohit."
        result = re.fullmatch(r"open (?:the )?(first|second|third) result", lower)
        if result or lower in {"open this","open that","open the source","open the full page"}:
            if not self.results:
                return "What would you like me to open? Tell me the app, file or website."
            index = ("first", "second", "third").index(result[1]) if result else 0
            if index >= len(self.results):
                return "There's no result at that position."
            hit = self.results[index]
            return self.ask(f"Open the result from {hit.source} in your browser?", lambda: website(hit.url))
        if lower in {"search this", "search that", "look this up"}:
            return "What should I search for? Say the topic or paste it into the command box."
        if lower in {"do this", "do that"}:
            return "What would you like me to do?"
        if lower in {"save search to notes","save results to notes"}:
            if not self.results:
                return "Search first so I have results to save."
            notes = ROOT / "data" / "notes"
            notes.mkdir(parents=True, exist_ok=True)
            path = notes / ("search-" + uuid.uuid4().hex[:12] + ".txt")
            with path.open("x", encoding="utf-8") as out:
                for h in self.results:
                    out.write(f"{h.source} {h.date}\n{h.title}\n{h.summary}\n{h.url}\n\n")
            return f"Saved the search to {path}."
        youtube = youtube_command(text.strip(" .?!"))
        if youtube:
            return youtube
        url = site_address(text)
        if url:
            return self.ask(f"Open {url}?", lambda: website(url))
        file = re.fullmatch(r"(open|delete) (?:the )?file (.+)", text, re.I)
        if file:
            path = local_path(file[2], ROOT)
            fingerprint = identity(path)
            if file[1].lower() == "delete":
                return self.ask(f"Permanently delete this file: {path}?", lambda: delete_exact(path, fingerprint))
            if path.suffix.lower() not in {".txt",".md",".pdf",".png",".jpg",".jpeg",".csv",".docx",".xlsx",".pptx",".mp3",".mp4"}:
                return "I can open documents, images and media files."
            def launch_file():
                if identity(path) != fingerprint:
                    return "The file changed. Please ask again."
                os.startfile(str(path))
                return f"Opening {path.name}."
            if not any(path.is_relative_to(folder) for folder in self.folders):
                return self.ask(f"Open {path} outside your allowed folders?", launch_file)
            return launch_file()
        find = re.fullmatch(r"(?:find files?|search files)(?: for)? (.+)", text, re.I)
        if find:
            names = []
            runtime_folders = {ROOT / "data" / name for name in ("speech", "temp")}
            for root in self.folders:
                for parent, dirs, files in os.walk(root):
                    dirs[:] = [d for d in dirs if d not in {".git", "__pycache__", ".venv"}
                               and Path(parent) / d not in runtime_folders
                               and not (Path(parent) / d).is_junction()
                               and not (Path(parent) / d).is_symlink()]
                    for name in files:
                        if name == ".env" or name.startswith(".env."):
                            continue
                        if find[1].lower() in name.lower():
                            names.append(str(Path(parent)/name))
                            if len(names) == 8:
                                return self.show_files(names)
            return self.show_files(names)
        app = re.fullmatch(r"(?:open|launch|start) (?:app )?(.+)", lower)
        if app:
            name = app[1].removeprefix("google ") if app[1] == "google chrome" else app[1]
            path = app_path(name)
            def launch():
                subprocess.Popen([str(path)], cwd=path.parent)
                return f"Opening {name.title()}."
            return launch() if name in self.apps else self.ask(f"Launch {path} outside your app allowlist?", launch)
        if lower in {"system status","get system status"}:
            return windows("status")
        if lower == "read clipboard":
            return (windows("clipboard_read")[:2000] or "The clipboard has no text.")
        if lower.startswith("write clipboard "):
            return self.ask("Replace the clipboard text?", lambda: windows("clipboard_write",text[16:]) or "Clipboard updated.")
        if lower in {"take screenshot","take a screenshot"}:
            def capture():
                folder = ROOT / "data" / "screenshots"
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / (uuid.uuid4().hex + ".png")
                windows("screenshot",str(path))
                self.presentation = [{"kind": "image", "title": "Screenshot", "path": str(path)}]
                return f"Saved screenshot to {path}."
            return self.ask("Capture the screen and save it on D:?", capture)
        if lower in {"lock screen","lock my screen"}:
            def lock():
                if not ctypes.windll.user32.LockWorkStation():
                    raise OSError("Lock failed")
                return "Locking your screen."
            return self.ask("Lock this Windows session?", lock)
        volume = re.fullmatch(r"set volume (?:to )?(\d{1,3})(?: percent|%)?", lower)
        if volume or lower in {"mute","unmute"}:
            level = int(volume[1]) if volume else 0
            if level > 100:
                return "Choose a volume between zero and one hundred."
            windows("volume" if volume else lower, level)
            return "Volume updated."
        media = {"play music":46,"pause music":47,"next track":11}
        if lower in media:
            user32 = ctypes.windll.user32
            user32.GetForegroundWindow.restype = wintypes.HWND
            if not user32.PostMessageW(wintypes.HWND(user32.GetForegroundWindow()),0x319,0,media[lower]<<16):
                raise OSError("Media command failed")
            return "Media command sent."
        intent = search.intent(text)
        if intent and arithmetic(text) is None:
            self.results = []
            self.results = search.search(*intent)
            if not self.results:
                return "I couldn't find a usable current source. Try another query."
            self.presentation = [
                {"kind": "source", "title": hit.title, "source": hit.source, "date": hit.date,
                 "url": hit.url, "description": hit.summary} for hit in self.results
            ]
            first = self.results[0]
            line = f"{first.source}{', ' + first.date if first.date else ''}: {first.title}."
            if first.summary:
                line += " " + first.summary
            if len(self.results) > 1:
                second = self.results[1]
                line += f" Also from {second.source}: {second.title}."
            return line + " Say 'open the source' or 'save search to notes' for details."

    def show_files(self, names):
        self.presentation = [{"kind": "file", "title": Path(name).name, "path": name} for name in names]
        return "\n".join(names) or "No matching files in the allowed folders."
