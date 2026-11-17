"""Exercise the real isolated SenseVoice long-audio HTTP service, then stop it."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from urllib.request import urlopen

import requests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("--output", type=Path, default=Path("output/voice-smoke-result.json"))
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    address = f"http://127.0.0.1:{port}"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    log_path = args.output.with_suffix(".log")
    with tempfile.TemporaryDirectory(prefix="voice-model-smoke-") as runtime, log_path.open("wb") as log:
        environment = os.environ.copy()
        cache = Path(environment.get("TODO_SPEECH_MODEL_CACHE", Path.home() / ".cache/modelscope/models"))
        environment.update(TODO_SPEECH_LONG_AUDIO="1", TODO_SPEECH_DEVICE="cuda:0",
                           TODO_SPEECH_MODEL_DIR=str(cache / "iic--SenseVoiceSmall/snapshots/master"),
                           TODO_SPEECH_STATUS_FILE=str(Path(runtime) / "status.json"))
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "server:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=project / "speech_service", env=environment, stdout=log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            deadline = time.monotonic() + 180
            health = {}
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f"Model process exited; see {log_path}")
                try:
                    with urlopen(address + "/health", timeout=2) as response:
                        health = json.load(response)
                    if health["state"] == "ready":
                        break
                except OSError:
                    pass
                time.sleep(1)
            else:
                raise RuntimeError(f"Model startup timed out; see {log_path}")
            result = {}
            started = time.monotonic()

            def transcribe():
                try:
                    with args.audio.open("rb") as audio:
                        response = requests.post(address + "/transcribe-long",
                                                 files={"file": (args.audio.name, audio)}, timeout=600)
                    result.update(status=response.status_code, response=response.json())
                except Exception as exc:
                    result.update(error=str(exc))

            task = threading.Thread(target=transcribe)
            task.start()
            probes = []
            while task.is_alive():
                checked = time.monotonic()
                with urlopen(address + "/health", timeout=3) as response:
                    status = json.load(response)
                probes.append({"seconds": time.monotonic() - checked, "job": status["job"]})
                task.join(timeout=1)
            result.update(elapsed_seconds=time.monotonic() - started, health=health, probes=probes)
            args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps({"output": str(args.output), "status": result.get("status"),
                              "elapsed_seconds": result["elapsed_seconds"],
                              "segments": len(result.get("response", {}).get("segments", []))}))
            if result.get("status") != 200:
                raise RuntimeError(f"Transcription failed; see {args.output}")
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    main()
