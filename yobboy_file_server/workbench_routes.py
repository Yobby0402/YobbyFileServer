"""Serve the independent workbench without changing legacy page addresses."""
from pathlib import Path
from flask import abort, make_response, redirect, request, send_from_directory, session, url_for


def _return_path(value):
    path = value.split("?", 1)[0].split("#", 1)[0]
    if (
        path in ("/workbench/", "/workbench/samples", "/voice-notes")
        and not any(character in value for character in ("\\", "\r", "\n"))
    ):
        return value
    return "/workbench/"


def register_workbench_routes(app, is_logged_in):
    def page():
        directory = Path(app.static_folder) / "workbench"
        index = directory / "index.html"
        if not index.is_file():
            return "新版资源尚未构建，请在 modules/workbench 中运行 npm ci 和 npm run build。", 503
        if app.config.get("YFS_PRODUCTION"):
            html = index.read_text(encoding="utf-8")
            response = make_response(html.replace('</head>', '<meta name="yfs-standalone-cad">\n</head>', 1))
        else:
            response = send_from_directory(directory, "index.html")
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/workbench/login")
    def workbench_login():
        if is_logged_in():
            return redirect(_return_path(request.args.get("next", "")))
        return page()

    @app.get("/workbench/")
    @app.get("/voice-notes")
    @app.get("/workbench/<path:view>")
    def workbench_page(view=""):
        if view not in ("", "samples"):
            abort(404)
        if not is_logged_in():
            return redirect(url_for("workbench_login", next=request.full_path.rstrip("?")))
        return page()

    @app.post("/workbench/logout")
    def workbench_logout():
        session.pop("logged_in", None)
        session.pop("server_settings_csrf", None)
        return redirect(url_for("workbench_login"))
