from pathlib import Path
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from flask import Flask


@pytest.fixture
def client(tmp_path):
    from yobboy_file_server.voice_notes_routes import register_voice_notes_routes

    app = Flask(__name__, static_folder=str(Path(__file__).parents[1] / "static"))
    app.config.update(TESTING=True, SECRET_KEY="test", ROOT_DIR=str(tmp_path))
    register_voice_notes_routes(app, lambda: __import__("flask").session.get("logged_in"))
    with app.test_client() as client:
        with client.session_transaction() as session:
            session["logged_in"] = True
        yield client, tmp_path


def test_note_is_a_real_markdown_file_in_configured_root(client):
    api, root = client
    created = api.post("/api/voice-notes/notes", json={"title": "会议"}).get_json()
    note_id = created["id"]
    saved = api.put(f"/api/voice-notes/notes/{note_id}", json={
        "title": "讨论", "markdown": "# 议程\n\n保留这段文字", "revision": 0,
    })
    assert saved.status_code == 200
    assert api.get(f"/api/voice-notes/notes/{note_id}").json["markdown"] == "# 议程\n\n保留这段文字"
    files = list((root / "语音笔记" / "notes").glob("*.md"))
    assert len(files) == 1
    assert files[0].read_text(encoding="utf-8") == "# 议程\n\n保留这段文字"


def test_recording_chunks_are_idempotent_and_missing_chunks_prevent_completion(client):
    api, root = client
    note = api.post("/api/voice-notes/notes", json={}).json
    recording = api.post("/api/voice-notes/recordings", json={
        "note_id": note["id"], "mime": "audio/webm",
    }).json
    url = f"/api/voice-notes/recordings/{recording['id']}"
    assert api.put(f"{url}/chunks/1?duration_ms=10000", data=b"second").status_code == 200
    assert api.post(f"{url}/finish", json={"count": 2}).status_code == 409
    assert api.put(f"{url}/chunks/0?duration_ms=10000", data=b"first").status_code == 200
    assert api.put(f"{url}/chunks/0?duration_ms=10000", data=b"first").status_code == 200
    assert api.put(f"{url}/chunks/0?duration_ms=10000", data=b"changed").status_code == 409
    assert api.post(f"{url}/finish", json={"count": 2}).json["state"] == "saved"
    assert api.get(f"{url}/audio").data == b"firstsecond"
    assert api.get(f"/api/voice-notes/notes/{note['id']}").json["recordings"][0]["bytes"] == 11
    assert (root / "语音笔记" / "recordings" / f"{recording['id']}.webm").read_bytes() == b"firstsecond"


def test_notes_reject_stale_edits_and_audio_is_not_public(client):
    api, _ = client
    note = api.post("/api/voice-notes/notes", json={}).json
    url = f"/api/voice-notes/notes/{note['id']}"
    assert api.put(url, json={"revision": 0, "markdown": "first"}).status_code == 200
    assert api.put(url, json={"revision": 0, "markdown": "lost update"}).status_code == 409
    with api.session_transaction() as session:
        session.clear()
        session["todo_direct_access"] = True
    assert api.get(url).status_code == 401
    assert api.get("/api/voice-notes/recordings/" + "a" * 32 + "/audio").status_code == 401


def test_one_note_keeps_multiple_recordings_independent(client):
    api, _ = client
    note = api.post("/api/voice-notes/notes", json={}).json
    recordings = []
    for data in (b"first recording", b"second recording"):
        recording = api.post("/api/voice-notes/recordings", json={
            "note_id": note["id"], "mime": "audio/webm",
        }).json
        url = f"/api/voice-notes/recordings/{recording['id']}"
        assert api.put(f"{url}/chunks/0?duration_ms=1000", data=data).status_code == 200
        assert api.post(f"{url}/finish", json={"count": 1}).status_code == 200
        recordings.append(recording["id"])
    note_url = f"/api/voice-notes/notes/{note['id']}"
    assert {item["id"] for item in api.get(note_url).json["recordings"]} == set(recordings)
    assert api.delete(f"/api/voice-notes/recordings/{recordings[0]}").status_code == 200
    assert api.get(f"/api/voice-notes/recordings/{recordings[1]}/audio").data == b"second recording"
    assert len(api.get(note_url).json["recordings"]) == 1


def test_recovery_survives_new_app_and_deleting_audio_keeps_note_text(client):
    api, root = client
    note = api.post("/api/voice-notes/notes", json={}).json
    api.put(f"/api/voice-notes/notes/{note['id']}", json={"revision": 0, "markdown": "保留笔记"})
    recording = api.post("/api/voice-notes/recordings", json={
        "note_id": note["id"], "mime": "audio/webm",
    }).json
    url = f"/api/voice-notes/recordings/{recording['id']}"
    api.put(f"{url}/chunks/0?duration_ms=8000", data=b"recovered")
    from yobboy_file_server.voice_notes_routes import register_voice_notes_routes
    restarted = Flask("restart")
    restarted.config.update(ROOT_DIR=str(root), TESTING=True)
    register_voice_notes_routes(restarted, lambda: True)
    other = restarted.test_client()
    assert other.get(url).json["duration_ms"] == 8000
    assert other.post(f"{url}/finish", json={"count": 1}).status_code == 200
    assert other.delete(url).status_code == 200
    assert other.get(f"/api/voice-notes/notes/{note['id']}").json["markdown"] == "保留笔记"
    assert other.get(f"{url}/audio").status_code == 404


def test_final_transcription_is_explicit_and_append_preserves_markdown(tmp_path):
    from yobboy_file_server.voice_notes_routes import register_voice_notes_routes

    class Speech(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"state":"ready","backend":"sensevoice","long_audio":true}')

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"text": "hello", "segments": [
                {"start_ms": 0, "end_ms": 1000, "speaker": "SPK0", "text": "hello"},
            ]}).encode())

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Speech)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        app = Flask("transcription")
        app.config.update(ROOT_DIR=str(tmp_path), TESTING=True,
                          VOICE_NOTES_SERVICE_URL=f"http://127.0.0.1:{server.server_port}/transcribe-long")
        register_voice_notes_routes(app, lambda: True)
        api = app.test_client()
        note = api.post("/api/voice-notes/notes", json={}).json
        note_url = f"/api/voice-notes/notes/{note['id']}"
        api.put(note_url, json={"revision": 0, "markdown": "# existing"})
        recording = api.post("/api/voice-notes/recordings", json={
            "note_id": note["id"], "mime": "audio/webm",
        }).json
        url = f"/api/voice-notes/recordings/{recording['id']}"
        api.put(f"{url}/chunks/0?duration_ms=1000", data=b"audio")
        api.post(f"{url}/finish", json={"count": 1})
        assert api.post(f"{url}/transcribe").status_code == 202
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            result = api.get(url).json["transcription"]
            if result["state"] in ("completed", "failed"):
                break
            time.sleep(0.02)
        assert result["state"] == "completed", result
        assert api.get(note_url).json["markdown"] == "# existing"
        appended = api.post(f"{url}/append", json={"revision": 1, "speakers": {"SPK0": "Alice"}})
        assert appended.status_code == 200
        assert "Alice" in appended.json["markdown"]
        assert appended.json["markdown"].startswith("# existing")
        assert api.post(f"{url}/append", json={"revision": 2}).status_code == 409
        assert api.get(f"{url}/audio").data == b"audio"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize("body", [[], "invalid", {"note_id": None, "mime": "audio/webm"}])
def test_invalid_recording_requests_are_rejected_without_server_errors(client, body):
    api, _ = client
    assert api.post("/api/voice-notes/recordings", json=body).status_code == 400


def test_cross_site_changes_and_path_identifiers_are_rejected(client):
    api, _ = client
    assert api.post("/api/voice-notes/notes", json={}, headers={"Origin": "https://other.test"}).status_code == 403
    assert api.get("/api/voice-notes/notes/not-an-id").status_code == 404
    assert api.get("/api/voice-notes/notes").headers["Cache-Control"] == "no-store"


def test_low_disk_does_not_acknowledge_or_discard_a_chunk(client, monkeypatch):
    import shutil
    from types import SimpleNamespace

    api, root = client
    note = api.post("/api/voice-notes/notes", json={"title": "same title"}).json
    another = api.post("/api/voice-notes/notes", json={"title": "same title"}).json
    assert another["id"] != note["id"]
    assert len(list((root / "语音笔记/notes").glob("*.md"))) == 2
    recording = api.post("/api/voice-notes/recordings", json={"note_id": note["id"], "mime": "audio/webm"}).json
    url = f"/api/voice-notes/recordings/{recording['id']}"
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: SimpleNamespace(free=0))
    assert api.put(f"{url}/chunks/0?duration_ms=10000", data=b"retain-on-client").status_code == 507
    assert api.get(url).json["bytes"] == 0
    assert api.get(url).json["chunks"] == {}


def test_https_status_points_directly_at_voice_notes(client):
    api, _ = client
    api.application.config.update(SERIAL_HTTPS_ACTIVE=True, SERIAL_HTTPS_PORT=4299)
    assert api.get("/api/voice-notes/status").json["https_url"] == "https://localhost:4299/voice-notes"
