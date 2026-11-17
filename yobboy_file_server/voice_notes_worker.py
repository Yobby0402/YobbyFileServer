"""Bounded final-transcription queue; recording uploads never wait for inference."""
from __future__ import annotations

import http.client
import json
import os
import queue
import threading
from urllib.parse import urlsplit
from urllib.request import urlopen

from .voice_notes_store import VoiceError, now


class VoiceNotesWorker:
    def __init__(self, service_url, service=None):
        self.service_url = service_url
        self.service = service
        self.queue = queue.Queue(maxsize=10)
        self.lock = threading.Lock()
        self.thread = None

    def enqueue(self, store, key):
        with self.lock, store.lock:
            item = store.read("recording", key)
            store.audio_path(key)
            if item["transcription"]["state"] in ("queued", "loading", "transcribing"):
                return item
            if self.queue.full():
                raise VoiceError("转写队列已满，请稍后重试", 429)
            item["transcription"] = {"state": "queued", "started_at": now(),
                                     "updated_at": now(), "model": "SenseVoiceSmall"}
            store.write("recording", item)
            self.queue.put_nowait((store, key))
            if not self.thread or not self.thread.is_alive():
                self.thread = threading.Thread(target=self.run, name="voice-notes-transcription", daemon=True)
                self.thread.start()
            return item

    def update(self, store, key, **values):
        with store.lock:
            item = store.read("recording", key)
            item["transcription"].update(values, updated_at=now())
            store.write("recording", item)

    def health(self):
        parsed = urlsplit(self.service_url)
        with urlopen(f"{parsed.scheme}://{parsed.netloc}/health", timeout=2) as response:
            return json.load(response)

    def ensure_model(self):
        if self.service:
            self.service.wait_until_ready()
        health = self.health()
        if health.get("backend") != "sensevoice" or not health.get("long_audio"):
            raise RuntimeError("实际服务不是 SenseVoiceSmall 长录音模式，已停止转写；原录音保留")

    def schedule_idle(self):
        with self.lock:
            if self.service and not self.queue.unfinished_tasks:
                self.service.schedule_idle_shutdown()

    def request_transcription(self, path):
        parsed = urlsplit(self.service_url)
        boundary = "VoiceNote" + os.urandom(16).hex()
        prefix = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                  f'filename="recording{path.suffix}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
        suffix = f"\r\n--{boundary}--\r\n".encode()
        connection_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        connection = connection_cls(parsed.hostname, parsed.port, timeout=4 * 3600)
        try:
            connection.putrequest("POST", parsed.path)
            connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
            connection.putheader("Content-Length", str(len(prefix) + path.stat().st_size + len(suffix)))
            connection.endheaders()
            connection.send(prefix)
            with path.open("rb") as source:
                while data := source.read(1024 * 1024):
                    connection.send(data)
            connection.send(suffix)
            response = connection.getresponse()
            payload = json.loads(response.read(16 * 1024 * 1024).decode("utf-8"))
            if response.status != 200:
                raise RuntimeError(str(payload.get("detail") or "语音服务拒绝转写")[:500])
            return payload
        finally:
            connection.close()

    def run(self):
        while True:
            store, key = self.queue.get()
            try:
                self.update(store, key, state="loading")
                self.ensure_model()
                self.update(store, key, state="transcribing", actual_model="SenseVoiceSmall")
                result = self.request_transcription(store.audio_path(key))
                self.update(store, key, state="completed", text=str(result.get("text") or ""),
                            segments=result.get("segments") or [], finished_at=now())
            except Exception as exc:
                self.update(store, key, state="failed", error=str(exc)[:1000], finished_at=now())
            finally:
                self.queue.task_done()
                self.schedule_idle()
