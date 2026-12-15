import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
LIMIT = 48 * 1024 * 1024
VOICES = {"xenia", "eugene"}
FORMATS = {"mp4", "m4a", "mov", "webm", "mkv", "mp3", "wav"}
TOKEN = os.environ.get("DUB_TOKEN", "")
if len(TOKEN) < 24:
    raise SystemExit("Set DUB_TOKEN to a random token of at least 24 characters.")
DEMO_ONLY = os.environ.get("DUB_DEMO_ONLY") == "1"
YOUTUBE = os.environ.get("DUB_YOUTUBE") == "1" and shutil.which("yt-dlp")
STORAGE = TemporaryDirectory(prefix="home-dubbing-")
JOBS = {}
LOCK = threading.Lock()


def render(job, source, kind, voice):
    try:
        if kind == "youtube":
            fetched = source.parent / "youtube.m4a"
            subprocess.run([YOUTUBE, "--ignore-config", "--no-playlist", "--no-progress",
                            "--socket-timeout", "12", "--max-filesize", str(LIMIT),
                            "--match-filter", "!is_live & duration <= 180",
                            "-f", "bestaudio[ext=m4a][protocol=https]", "-o", str(fetched),
                            "--", source.read_text()], check=True, capture_output=True, timeout=90)
            if not fetched.is_file() or fetched.stat().st_size > LIMIT:
                raise ValueError("Не удалось получить короткую аудиодорожку YouTube.")
            source, kind = fetched, "m4a"
        result = json.loads(subprocess.run(
            [sys.executable, str(ROOT / "engine.py"), str(source), kind, str(source.parent / "dub.mp3"), voice],
            check=True, capture_output=True, timeout=300
        ).stdout)
    except ValueError as error:
        result = {"status": "error", "error": str(error)}
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        print(f"Media processing failed: {error}", flush=True)
        result = {"status": "error", "error": "Не удалось прочитать или обработать медиа."}
    except Exception as error:
        print(f"Dubbing engine failed: {type(error).__name__}: {error}", flush=True)
        result = {"status": "error", "error": "Ошибка движка озвучки. Подробности есть в журнале API."}
    finally:
        source.unlink(missing_ok=True)
        (source.parent / "upload").unlink(missing_ok=True)
        (source.parent / "youtube.m4a").unlink(missing_ok=True)
    with LOCK:
        JOBS[job] = {**result, "expires": time.monotonic() + 1800}


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def log_message(self, fmt, *args):
        return

    def reply(self, status, data, mime="application/json", headers=None):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def authenticated(self):
        supplied = self.headers.get("Authorization", "").encode()
        if hmac.compare_digest(supplied, ("Bearer " + TOKEN).encode()):
            return True
        self.reply(401, {"error": "Проверь токен API."})
        return False

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/auth":
            if self.authenticated():
                self.reply(204, b"")
            return
        if path == "/health":
            self.reply(200, {"ok": True, "upload": not DEMO_ONLY, "captions": not DEMO_ONLY, "youtube": bool(YOUTUBE and not DEMO_ONLY)})
            return
        assets = {
            "/demo": (ROOT / "demo/index.html", "text/html; charset=utf-8"),
            "/demo/video.mp4": (ROOT / "demo/video.mp4", "video/mp4"),
            "/demo/player.js": (ROOT / "extension/player.js", "text/javascript; charset=utf-8"),
            "/demo/dub.mp3": (ROOT / "demo/dub.mp3", "audio/mpeg"),
            "/demo/demo.js": (ROOT / "demo/demo.js", "text/javascript; charset=utf-8"),
        }
        if path in assets:
            file, mime = assets[path]
            data = file.read_bytes()
            if path == "/demo/video.mp4":
                size = len(data)
                range_header = self.headers.get("Range")
                headers = {"Accept-Ranges": "bytes"}
                if range_header:
                    request = re.fullmatch(r"bytes=([0-9]{0,15})-([0-9]{0,15})", range_header)
                    if request and any(request.groups()):
                        first, last = request.groups()
                        start = int(first) if first else max(0, size - int(last))
                        end = min(size - 1, int(last)) if first and last else size - 1
                        if start <= end and (first or int(last)):
                            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
                            self.reply(206, data[start:end + 1], mime, headers)
                            return
                    headers["Content-Range"] = f"bytes */{size}"
                    self.reply(416, b"", mime, headers)
                    return
                self.reply(200, data, mime, headers)
                return
            self.reply(200, data, mime)
            return
        match = re.fullmatch(r"/api/jobs/(demo|[0-9a-f]{32})(/audio)?", path)
        if not match:
            self.reply(404, {"error": "Адрес не найден."})
            return
        if not self.authenticated():
            return
        job, audio = match.groups()
        with LOCK:
            status = {"status": "ready"} if job == "demo" else JOBS.get(job)
            if status is None:
                self.reply(404, {"error": "Задание не найдено или устарело."})
                return
            if audio and status["status"] == "ready":
                track = ROOT / "demo/dub.mp3" if job == "demo" else Path(STORAGE.name) / job / "dub.mp3"
                data = track.read_bytes()
            else:
                data = {key: value for key, value in status.items() if key != "expires"}
        self.reply(200, data, "audio/mpeg" if isinstance(data, bytes) else "application/json")

    def do_POST(self):
        if self.path != "/api/jobs":
            self.reply(404, {"error": "Адрес не найден."})
            return
        if not self.authenticated():
            return
        if DEMO_ONLY:
            self.reply(503, {"error": "Этот экземпляр обслуживает демонстрацию."})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        kind = self.headers.get("X-Media-Kind", "").lower()
        voice = self.headers.get("X-Voice", "xenia")
        if kind == "youtube" and not YOUTUBE:
            self.reply(422, {"error": "На сервере выключена обработка ссылок YouTube."})
            return
        if not 0 < size <= {"youtube": 32, "captions": 65536}.get(kind, LIMIT):
            self.reply(413, {"error": "Файл пустой или больше 48 МБ."})
            return
        if (kind not in FORMATS and kind not in {"youtube", "captions"}) or voice not in VOICES:
            self.reply(415, {"error": "Выбери MP4, MOV, M4A, WebM, MKV, MP3 или WAV."})
            return
        with LOCK:
            now = time.monotonic()
            for old_job in [key for key, value in JOBS.items() if value.get("expires", now + 1) <= now]:
                shutil.rmtree(Path(STORAGE.name) / old_job, ignore_errors=True)
                del JOBS[old_job]
            if any(value["status"] == "processing" for value in JOBS.values()):
                self.reply(429, {"error": "Сервер уже обрабатывает один ролик."})
                return
            if len(JOBS) >= 30:
                self.reply(429, {"error": "Очередь заполнена. Повтори позже."})
                return
            job = uuid.uuid4().hex
            directory = Path(STORAGE.name) / job
            directory.mkdir()
            JOBS[job] = {"status": "processing"}
        source = directory / "upload"
        try:
            with source.open("wb") as file:
                remaining = size
                deadline = time.monotonic() + 120
                while remaining:
                    if time.monotonic() > deadline:
                        raise TimeoutError
                    chunk = self.rfile.read1(min(65536, remaining))
                    if not chunk:
                        raise ValueError("Файл загрузился не полностью.")
                    file.write(chunk)
                    remaining -= len(chunk)
            if kind == "youtube":
                video_id = source.read_text(encoding="ascii")
                if not re.fullmatch(r"[a-zA-Z0-9_-]{11}", video_id):
                    raise ValueError("Некорректный ID видео YouTube.")
                source.write_text(f"https://www.youtube.com/watch?v={video_id}", encoding="ascii")
        except (OSError, ValueError):
            with LOCK:
                del JOBS[job]
            shutil.rmtree(directory, ignore_errors=True)
            self.close_connection = True
            self.reply(400, {"error": "Вложение не получено или ссылка некорректна."})
            return
        threading.Thread(target=render, args=(job, source, kind, voice), daemon=True).start()
        self.reply(202, {"job": job, "status": "processing"})


if __name__ == "__main__":
    address = os.environ.get("DUB_BIND", "127.0.0.1")
    port = int(os.environ.get("DUB_PORT", "18765"))
    with ThreadingHTTPServer((address, port), Handler) as server:
        print(f"Home dubbing listening on {address}:{port}", flush=True)
        server.serve_forever()
