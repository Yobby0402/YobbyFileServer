"""Run real Flask routes with disposable data for workbench browser tests."""
import argparse
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.isolated_runtime import isolated_runtime


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5179)
    args = parser.parse_args()

    with isolated_runtime() as runtime:
        from flask import Flask
        from yobboy_file_server import routes

        files = runtime / "files"
        files.mkdir()
        app = Flask(
            __name__,
            template_folder=str(PROJECT_ROOT / "templates"),
            static_folder=str(PROJECT_ROOT / "static"),
        )
        app.config.update(
            SECRET_KEY="isolated-ui-test-session",
            TESTING=True,
            PASSWORD="ui1234",
            ROOT_DIR=str(files),
            DATA_DIR=str(runtime / "data"),
            CONFIG_FILE=str(runtime / "config.ini"),
            GIT_ENABLED=False,
            TODO_SPEECH_ENABLED=False,
            TODO_SPEECH_SERVICE_URL="http://127.0.0.1:8765",
            LOCAL_AI_ENABLED=False,
        )
        routes.init_app(app)
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        app.run(host="127.0.0.1", port=args.port, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
