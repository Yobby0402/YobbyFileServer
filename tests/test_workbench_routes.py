from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from flask import Flask

from yobboy_file_server import routes


@pytest.fixture()
def client(tmp_path):
    project = Path(__file__).resolve().parents[1]
    app = Flask(
        __name__,
        template_folder=str(project / "templates"),
        static_folder=str(project / "static"),
    )
    app.config.update(
        TESTING=True, SECRET_KEY="test-workbench", PASSWORD="ui1234",
        ROOT_DIR=str(tmp_path), DATA_DIR=str(tmp_path / "data"),
        TODO_SPEECH_SERVICE_URL="http://127.0.0.1:8765",
    )
    routes.init_app(app)
    return app.test_client()


def test_workbench_deep_link_requires_site_login_not_todo_direct_access(client):
    with client.session_transaction() as session:
        session["todo_direct_access"] = True

    response = client.get("/workbench/samples?section=history")

    assert response.status_code == 302
    destination = urlsplit(response.location)
    assert destination.path == "/workbench/login"
    assert parse_qs(destination.query)["next"] == ["/workbench/samples?section=history"]


def test_voice_notes_login_preserves_note_context(client):
    response = client.get("/voice-notes?note=abc")
    assert parse_qs(urlsplit(response.location).query)["next"] == ["/voice-notes?note=abc"]
    client.post("/login", data={"password": "ui1234"}, headers={"Accept": "application/json"})
    response = client.get("/workbench/login", query_string={"next": "/voice-notes?note=abc"})
    assert response.location == "/voice-notes?note=abc"
    assert client.get("/voice-notes?note=abc").status_code == 200


@pytest.mark.parametrize("destination", ["https://example.com", "//example.com", "https://[", "/workbench/\\evil", "/workbench/login"])
def test_login_return_stays_inside_the_new_workbench(client, destination):
    client.post("/login", data={"password": "ui1234"}, headers={"Accept": "application/json"})
    response = client.get("/workbench/login", query_string={"next": destination})
    assert response.status_code == 302
    assert response.location == "/workbench/"


def test_missing_bundle_is_explicit_and_does_not_replace_the_legacy_home(client, tmp_path):
    client.application.static_folder = str(tmp_path / "no-bundle")
    client.post("/login", data={"password": "ui1234"}, headers={"Accept": "application/json"})
    missing = client.get("/workbench/")
    assert missing.status_code == 503
    assert "npm run build" in missing.text
    legacy = client.get("/")
    assert legacy.status_code == 200
    assert "选择一个工作区" in legacy.text


def test_local_development_keeps_the_workbench_preview(client):
    client.post("/login", data={"password": "ui1234"}, headers={"Accept": "application/json"})
    assert client.get("/workbench/").status_code == 200
    assert client.get("/workbench/samples").status_code == 200


@pytest.mark.parametrize("path", [
    "/workbench/", "/workbench/samples?section=history", "/workbench/login",
    "/workbench/login?next=/workbench/", "/static/workbench/index.html",
])
@pytest.mark.parametrize("logged_in", [False, True])
def test_production_workbench_redirects_to_hub(client, path, logged_in):
    client.application.config["YFS_PRODUCTION"] = True
    if logged_in:
        client.post("/login", data={"password": "ui1234"})

    response = client.get(path)
    assert response.status_code == 302
    assert response.location == "/"


def test_production_voice_notes_uses_site_login_and_preserves_note_context(client):
    client.application.config["YFS_PRODUCTION"] = True
    target = "/voice-notes?note=abc"
    response = client.get(target)
    login = urlsplit(response.location)
    assert login.path == "/login"
    assert parse_qs(login.query)["next"] == [target]
    assert client.get("/workbench/login", query_string={"next": target}).location == response.location
    assert client.get(response.location).status_code == 200

    response = client.post(response.location, data={"password": "ui1234"},
                           headers={"Accept": "application/json"})
    assert response.json["redirect"] == target
    assert client.get(target).status_code == 200
    assert client.get("/workbench/login", query_string={"next": target}).location == target
