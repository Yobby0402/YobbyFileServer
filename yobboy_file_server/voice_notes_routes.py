"""Authenticated public interface for the independent voice workspace."""
from functools import wraps
import threading
import shutil
from pathlib import Path
from urllib.parse import urlsplit

from flask import jsonify, request, send_file

from .voice_notes_store import VoiceError, VoiceNotesStore
from .voice_notes_worker import VoiceNotesWorker


def register_voice_notes_routes(app, is_logged_in):
    stores = {}
    lock = threading.Lock()
    worker = None
    captions = None
    caption_sessions = {}

    def transcription_worker():
        nonlocal worker
        with lock:
            if worker is None:
                configured = app.config.get("VOICE_NOTES_SERVICE_URL")
                service = None
                url = configured or "http://127.0.0.1:8900/transcribe-long"
                if not configured:
                    if not app.config.get("TODO_SPEECH_ENABLED", False):
                        raise VoiceError("本地语音服务未启用；录音和笔记仍可使用", 503)
                    from .todo_speech_service_manager import TodoSpeechServiceManager
                    import os
                    cache = Path(os.environ.get("TODO_SPEECH_MODEL_CACHE",
                                               Path.home() / ".cache/modelscope/models"))
                    model = os.environ.get("TODO_SPEECH_MODEL") or str(
                        cache / "iic--SenseVoiceSmall/snapshots/master")
                    service = TodoSpeechServiceManager(
                        enabled=True, service_url=url, model_dir=model, long_audio=True,
                        status_path=str(Path(app.config.get("DATA_DIR", app.config["ROOT_DIR"]))
                                        / "voice-notes-service-status.json"))
                worker = VoiceNotesWorker(url, service)
            return worker

    def store():
        root = str(app.config["ROOT_DIR"])
        with lock:
            if root not in stores:
                stores[root] = VoiceNotesStore(root)
            return stores[root]

    def body():
        if request.content_length and request.content_length > 5 * 1024 * 1024:
            raise VoiceError("请求内容过大", 413)
        value = request.get_json()
        if not isinstance(value, dict):
            raise VoiceError("请求内容必须是 JSON 对象")
        return value

    def authenticated(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            if not is_logged_in():
                return jsonify(error="请先登录"), 401
            if request.method != "GET" and (
                request.headers.get("Sec-Fetch-Site") == "cross-site"
                or (request.headers.get("Origin") and request.headers["Origin"] != request.host_url.rstrip("/"))
            ):
                return jsonify(error="不允许跨站修改"), 403
            try:
                return fn(*args, **kwargs)
            except VoiceError as exc:
                return jsonify(error=str(exc)), exc.status
            except OSError:
                app.logger.exception("语音笔记文件操作失败")
                return jsonify(error="无法写入语音笔记，请检查磁盘空间和目录权限"), 507
        return wrapped

    @app.after_request
    def voice_notes_no_cache(response):
        if request.path.startswith("/api/voice-notes/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/voice-notes/notes")
    @authenticated
    def voice_notes_list():
        return jsonify(notes=sorted(store().list_items("note"),
                                    key=lambda item: item["updated_at"], reverse=True))

    @app.post("/api/voice-notes/notes")
    @authenticated
    def voice_notes_create():
        return jsonify(store().create_note(body().get("title")))

    @app.get("/api/voice-notes/notes/<key>")
    @authenticated
    def voice_notes_get(key):
        return jsonify(store().note(key))

    @app.put("/api/voice-notes/notes/<key>")
    @authenticated
    def voice_notes_save(key):
        return jsonify(store().save_note(key, body()))

    @app.post("/api/voice-notes/recordings")
    @authenticated
    def voice_recordings_create():
        data = body()
        return jsonify(store().create_recording(data.get("note_id", ""), data.get("mime", "")))

    @app.get("/api/voice-notes/recordings/<key>")
    @authenticated
    def voice_recordings_get(key):
        return jsonify(store().recording(key))

    @app.put("/api/voice-notes/recordings/<key>/chunks/<int:sequence>")
    @authenticated
    def voice_recordings_chunk(key, sequence):
        try:
            duration = int(request.args.get("duration_ms", "0"))
        except ValueError:
            raise VoiceError("分段时长无效")
        if request.content_length and request.content_length > 16 * 1024 * 1024:
            raise VoiceError("录音分段超过 16 MB", 413)
        data = request.stream.read(16 * 1024 * 1024 + 1)
        return jsonify(store().put_chunk(key, sequence, data, duration))

    @app.post("/api/voice-notes/recordings/<key>/finish")
    @authenticated
    def voice_recordings_finish(key):
        return jsonify(store().finish(key, body().get("count")))

    @app.get("/api/voice-notes/recordings/<key>/audio")
    @authenticated
    def voice_recordings_audio(key):
        path = store().audio_path(key)
        response = send_file(path, as_attachment=True, download_name=path.name)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.delete("/api/voice-notes/recordings/<key>")
    @authenticated
    def voice_recordings_delete(key):
        store().delete_recording(key)
        return jsonify(ok=True)

    @app.delete("/api/voice-notes/notes/<key>")
    @authenticated
    def voice_notes_delete(key):
        store().delete_note(key)
        return jsonify(ok=True)

    @app.post("/api/voice-notes/recordings/<key>/transcribe")
    @authenticated
    def voice_recordings_transcribe(key):
        return jsonify(transcription_worker().enqueue(store(), key)), 202

    @app.post("/api/voice-notes/recordings/<key>/append")
    @authenticated
    def voice_recordings_append(key):
        data = body()
        speakers = data.get("speakers", {})
        if not isinstance(speakers, dict):
            raise VoiceError("讲话人名称格式无效")
        return jsonify(store().append_transcript(key, data.get("revision"), speakers))

    @app.get("/api/voice-notes/status")
    @authenticated
    def voice_notes_status():
        disk = shutil.disk_usage(store().root)
        https_url = ""
        if app.config.get("SERIAL_HTTPS_ACTIVE"):
            host = urlsplit(request.host_url).hostname
            host = f"[{host}]" if ":" in host else host
            default_port = 5444 if app.config.get("PORT") == 5443 else 5443
            port = int(app.config.get("SERIAL_HTTPS_PORT", default_port))
            https_url = f"https://{host}:{port}/voice-notes"
        service = {"state": "stopped", "message": "等待转写任务", "backend": ""}
        status_worker = transcription_worker() if app.config.get("VOICE_NOTES_SERVICE_URL") else worker
        if status_worker:
            try:
                service = status_worker.health()
            except (OSError, ValueError):
                service = (status_worker.service.status() if status_worker.service else
                           {"state": "unavailable", "message": "语音转写不可用，录音和笔记仍可使用", "backend": ""})
        return jsonify(free_bytes=disk.free, low_disk=disk.free < 1024 ** 3,
                       https_url=https_url, model=service,
                       queue=worker.queue.qsize() if worker else 0)

    @app.route("/api/voice-notes/recordings/<key>/captions", methods=["POST", "GET", "PUT", "DELETE"])
    @authenticated
    def voice_notes_captions(key):
        nonlocal captions
        current = store()
        current.read("recording", key)
        identity = (str(current.root), key)
        if request.method == "POST":
            speech = transcription_worker()
            with lock:
                if captions is None:
                    from .todo_live_transcription import TodoLiveTranscriptionManager

                    def before_caption():
                        if speech.queue.unfinished_tasks:
                            raise RuntimeError("最终转写正在使用模型，临时字幕暂停；录音保存不受影响")
                        speech.ensure_model()

                    captions = TodoLiveTranscriptionManager(
                        speech.service_url, queue_limit=2, before_transcribe=before_caption,
                        on_idle=speech.schedule_idle)
                previous = caption_sessions.get(identity)
                if previous:
                    captions.stop_session(previous)
                session = captions.create_session()
                caption_sessions[identity] = session["id"]
            return jsonify(session)
        session_id = caption_sessions.get(identity)
        if captions is None or session_id is None:
            raise VoiceError("实时字幕会话已中断，请继续录音，停止后执行最终转写", 409)
        try:
            if request.method == "GET":
                return jsonify(captions.get_captions(session_id, int(request.args.get("after", 0))))
            if request.method == "DELETE":
                return jsonify(captions.stop_session(session_id))
            pcm = request.stream.read(1024 * 1024 + 1)
            if len(pcm) > 1024 * 1024:
                raise VoiceError("字幕片段过大", 413)
            if not captions.enqueue_chunk(session_id, int(request.args.get("offset_ms", 0)), pcm):
                raise VoiceError("字幕积压，已跳过临时片段；原录音仍继续保存", 429)
            return jsonify(ok=True), 202
        except ValueError as exc:
            raise VoiceError(str(exc)) from exc
