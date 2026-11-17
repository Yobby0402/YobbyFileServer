"""Root-scoped Markdown notes and durable, ordered recording chunks."""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
import hashlib
import shutil
from datetime import datetime, timezone
from pathlib import Path


class VoiceError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def now():
    return datetime.now(timezone.utc).isoformat()


class VoiceNotesStore:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.base = self.root / "语音笔记"
        self.lock = threading.RLock()
        for name in ("notes", "recordings", ".metadata"):
            self.safe(name).mkdir(parents=True, exist_ok=True)
        for item in self.list_items("recording"):
            if item["transcription"]["state"] in ("queued", "loading", "transcribing"):
                item["transcription"].update(state="failed", error="服务重启中断了转写，请手动重试；原音频保留")
                self.write("recording", item)

    def safe(self, *parts):
        path = self.base.joinpath(*parts)
        if not path.resolve().is_relative_to(self.root) or self.base.is_symlink():
            raise VoiceError("语音笔记目录不能指向根目录之外", 409)
        # Reject links even inside the root: note operations must not alter other files.
        cursor = path
        while cursor != self.root and cursor != cursor.parent:
            try:
                reparse = bool(getattr(cursor.lstat(), "st_file_attributes", 0) & 0x400)
            except FileNotFoundError:
                reparse = False
            if cursor.is_symlink() or reparse:
                raise VoiceError("语音笔记目录不支持符号链接或目录联接", 409)
            cursor = cursor.parent
        return path

    @staticmethod
    def identifier(value):
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
            raise VoiceError("记录不存在", 404)
        return value

    def metadata_path(self, kind, key):
        return self.safe(".metadata", f"{kind}-{self.identifier(key)}.json")

    def read(self, kind, key):
        path = self.metadata_path(kind, key)
        if not path.is_file():
            raise VoiceError("记录不存在", 404)
        return json.loads(path.read_text(encoding="utf-8"))

    def atomic(self, path, data):
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("xb") as target:
                target.write(data)
                target.flush()
                os.fsync(target.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def write(self, kind, item):
        item["updated_at"] = now()
        self.atomic(self.metadata_path(kind, item["id"]),
                    json.dumps(item, ensure_ascii=False).encode("utf-8"))
        return item

    def note(self, key):
        item = self.read("note", key)
        item["markdown"] = self.safe("notes", f"{key}.md").read_text(encoding="utf-8")
        item["recordings"] = [self.recording(value["id"]) for value in self.list_items("recording")
                              if value["note_id"] == key]
        return item

    def create_note(self, title):
        with self.lock:
            key = uuid.uuid4().hex
            self.atomic(self.safe("notes", f"{key}.md"), b"")
            self.write("note", {"id": key, "title": str(title or "未命名笔记")[:160],
                                "revision": 0, "created_at": now()})
            return self.note(key)

    def save_note(self, key, data):
        with self.lock:
            item = self.read("note", key)
            if data.get("revision") != item["revision"]:
                raise VoiceError("笔记已在其他页面更新，请重新载入后合并", 409)
            markdown = data.get("markdown")
            if not isinstance(markdown, str) or len(markdown.encode("utf-8")) > 4 * 1024 * 1024:
                raise VoiceError("笔记内容无效或超过 4 MB")
            item.update(title=str(data.get("title") or "未命名笔记")[:160],
                        revision=item["revision"] + 1)
            self.atomic(self.safe("notes", f"{key}.md"), markdown.encode("utf-8"))
            self.write("note", item)
            return self.note(key)

    def list_items(self, kind):
        return [json.loads(self.safe(".metadata", path.name).read_text(encoding="utf-8"))
                for path in self.safe(".metadata").glob(f"{kind}-*.json")]

    def recording(self, key):
        item = self.read("recording", key)
        if item["state"] == "recording":
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(item["updated_at"])).total_seconds()
            if age > 45:
                item["state"] = "interrupted"
        return item

    def create_recording(self, note_id, mime):
        if not isinstance(note_id, str):
            raise VoiceError("笔记标识无效")
        extensions = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "mp4"}
        mime = str(mime).split(";")[0]
        if mime not in extensions:
            raise VoiceError("不支持的录音格式")
        with self.lock:
            self.read("note", note_id)
            key = uuid.uuid4().hex
            self.safe("recordings", key).mkdir()
            return self.write("recording", {
                "id": key, "note_id": note_id, "mime": mime, "extension": extensions[mime],
                "state": "recording", "chunks": {}, "bytes": 0, "duration_ms": 0,
                "created_at": now(), "transcription": {"state": "idle"},
            })

    def put_chunk(self, key, sequence, data, duration):
        if sequence < 0 or sequence > 100000 or not data or len(data) > 16 * 1024 * 1024:
            raise VoiceError("录音分段无效或超过 16 MB")
        if duration < 0 or duration > 3600000:
            raise VoiceError("分段时长无效")
        digest = hashlib.sha256(data).hexdigest()
        with self.lock:
            item = self.read("recording", key)
            previous = item["chunks"].get(str(sequence))
            if previous:
                if previous["sha256"] != digest or previous["duration_ms"] != duration:
                    raise VoiceError("同序号录音分段内容不一致", 409)
                return item
            if item["state"] == "saved":
                raise VoiceError("录音已经封存", 409)
            if shutil.disk_usage(self.root).free < len(data) + 32 * 1024 * 1024:
                raise VoiceError("服务器磁盘空间不足，录音尚未保存", 507)
            self.atomic(self.safe("recordings", key, f"{sequence:08d}.part"), data)
            item["chunks"][str(sequence)] = {"sha256": digest, "duration_ms": duration}
            item["bytes"] += len(data)
            item["duration_ms"] += duration
            return self.write("recording", item)

    def finish(self, key, count):
        with self.lock:
            item = self.read("recording", key)
            if not isinstance(count, int) or count < 1 or count > 100001:
                raise VoiceError("录音段数无效")
            if set(item["chunks"]) != {str(value) for value in range(count)}:
                raise VoiceError("录音仍有缺段，待同步内容必须上传后才能完成", 409)
            if item["state"] == "saved":
                return item
            output = self.safe("recordings", f"{key}.{item['extension']}")
            temporary = self.safe("recordings", f"{key}.assembling")
            try:
                with temporary.open("wb") as target:
                    for sequence in range(count):
                        with self.safe("recordings", key, f"{sequence:08d}.part").open("rb") as source:
                            shutil.copyfileobj(source, target, 1024 * 1024)
                    target.flush()
                    os.fsync(target.fileno())
                os.replace(temporary, output)
                item["state"] = "saved"
                self.write("recording", item)
            finally:
                temporary.unlink(missing_ok=True)
            for sequence in range(count):
                self.safe("recordings", key, f"{sequence:08d}.part").unlink(missing_ok=True)
            return item

    def audio_path(self, key):
        item = self.read("recording", key)
        if item["state"] != "saved":
            raise VoiceError("录音尚未封存，请先恢复已上传分段", 409)
        return self.safe("recordings", f"{key}.{item['extension']}")

    def delete_recording(self, key):
        with self.lock:
            item = self.read("recording", key)
            if item["transcription"]["state"] in ("queued", "loading", "transcribing"):
                raise VoiceError("转写中不能删除原音频", 409)
            directory = self.safe("recordings", key)
            if directory.exists():
                for path in directory.iterdir():
                    self.safe("recordings", key, path.name).unlink()
                directory.rmdir()
            self.safe("recordings", f"{key}.{item['extension']}").unlink(missing_ok=True)
            self.metadata_path("recording", key).unlink()

    def delete_note(self, key):
        with self.lock:
            self.read("note", key)
            recordings = [value for value in self.list_items("recording") if value["note_id"] == key]
            if recordings:
                raise VoiceError("请先逐条删除关联录音，再删除笔记", 409)
            self.safe("notes", f"{key}.md").unlink()
            self.metadata_path("note", key).unlink()

    def append_transcript(self, key, revision, speakers):
        with self.lock:
            item = self.read("recording", key)
            transcript = item["transcription"]
            if transcript["state"] != "completed":
                raise VoiceError("最终转写尚未完成", 409)
            note = self.note(item["note_id"])
            marker = f"<!-- voice-note:{key} -->"
            if marker in note["markdown"]:
                raise VoiceError("这段转写已经追加过，未重复写入", 409)
            lines = []
            for segment in transcript.get("segments") or []:
                speaker = str(segment.get("speaker") or "SPK0")
                label = str(speakers.get(speaker) or speaker).replace("\n", " ")[:80]
                seconds = int(segment.get("start_ms") or 0) // 1000
                lines.append(f"**{label}** [{seconds // 60:02d}:{seconds % 60:02d}]\n\n{segment.get('text', '')}")
            content = "\n\n".join(lines) or transcript.get("text", "")
            return self.save_note(note["id"], {
                "revision": revision, "title": note["title"],
                "markdown": note["markdown"].rstrip() + f"\n\n{marker}\n## 录音转写\n\n{content}\n",
            })
