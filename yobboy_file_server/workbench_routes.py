"""Serve voice notes and keep the retired workbench preview available in development."""
from pathlib import Path
from flask import abort, redirect, request, send_from_directory, session, url_for


def _return_path(value):
    path = value.split("?", 1)[0].split("#", 1)[0]
    if (
        path in ("/workbench/", "/workbench/samples", "/voice-notes")
        and not any(character in value for character in ("\\", "\r", "\n"))
    ):
        return value
    return "/workbench/"


def is_voice_notes_target(value):
    return (value.split("?", 1)[0] == "/voice-notes" and _return_path(value) == value)


def register_workbench_routes(app, is_logged_in):
    def page():
        directory = Path(app.static_folder) / "workbench"
        index = directory / "index.html"
        if not index.is_file():
            return "新版资源尚未构建，请在 modules/workbench 中运行 npm ci 和 npm run build。", 503
        response = send_from_directory(directory, "index.html")
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/static/workbench/index.html")
    def workbench_bundle_entry():
        if app.config.get("YFS_PRODUCTION"):
            return redirect(url_for("index"))
        return app.send_static_file("workbench/index.html")

    @app.get("/workbench/login")
    def workbench_login():
        target = request.args.get("next", "")
        if app.config.get("YFS_PRODUCTION"):
            if is_voice_notes_target(target):
                return redirect(target if is_logged_in() else url_for("login", next=target))
            return redirect(url_for("index"))
        if is_logged_in():
            return redirect(_return_path(target))
        return page()

    @app.get("/workbench/")
    @app.get("/voice-notes")
    @app.get("/workbench/<path:view>")
    def workbench_page(view=""):
        if view not in ("", "samples"):
            abort(404)
        production = app.config.get("YFS_PRODUCTION")
        if production and request.path != "/voice-notes":
            return redirect(url_for("index"))
        if not is_logged_in():
            login = "login" if production else "workbench_login"
            return redirect(url_for(login, next=request.full_path.rstrip("?")))
        return page()

    @app.post("/workbench/logout")
    def workbench_logout():
        session.pop("logged_in", None)
        session.pop("server_settings_csrf", None)
        return redirect(url_for("workbench_login"))
