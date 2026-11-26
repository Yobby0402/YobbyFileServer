"""Real installed Codex app-server + stock browser editors, isolated from the user's settings and files."""
from contextlib import contextmanager
import json
import logging
import multiprocessing
import math
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading
import time
from xml.etree import ElementTree as ET
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.isolated_runtime import isolated_runtime
from yobboy_file_server.external_mcp.access import installed_access


class Codex:
    def __init__(self, home):
        self.process = subprocess.Popen([shutil.which('codex') or 'codex', 'app-server'], cwd=home,
            env=dict(os.environ, CODEX_HOME=str(home)), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding='utf-8', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.messages = queue.Queue()
        self.counter = 0
        threading.Thread(target=self.read, daemon=True).start()
        self.request('initialize', {'clientInfo': {'name': 'yfs-smoke', 'version': '1'}, 'capabilities': {'experimentalApi': True}})
        self.send({'method': 'initialized', 'params': {}})

    def read(self):
        for line in self.process.stdout:
            if line.strip():
                self.messages.put(json.loads(line))

    def send(self, msg):
        self.process.stdin.write(json.dumps(msg) + '\n'); self.process.stdin.flush()

    def wait(self, match):
        until = time.monotonic() + 75
        while True:
            item = self.messages.get(timeout=max(0.1, until-time.monotonic()))
            if match(item):
                if 'error' in item:
                    raise RuntimeError(str(item['error'])[:500])
                return item.get('result', item.get('params'))
            if time.monotonic() >= until:
                raise TimeoutError('Codex response')

    def request(self, method, params):
        self.counter += 1
        self.send({'method': method, 'id': self.counter, 'params': params})
        return self.wait(lambda m: m.get('id') == self.counter)

    def login(self, operator, decision='allow'):
        from unittest.mock import patch
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QApplication, QMessageBox
        from yobboy_file_server.external_mcp.desktop import ApprovalWatcher
        qt = QApplication.instance() or QApplication([])
        watcher = ApprovalWatcher(operator, None)
        url = self.request('mcpServer/oauth/login', {'name': 'designs', 'timeoutSecs': 75})['authorizationUrl']
        http = build_opener(ProxyHandler({}))
        with http.open(url, timeout=8) as reply:
            assert reply.status == 200
        pending, = operator.pending()
        real_open = QMessageBox.open
        def hidden_open(box):
            box.setAttribute(Qt.WA_DontShowOnScreen)
            real_open(box)
        with patch.object(QMessageBox, 'open', hidden_open):
            watcher.poll()
            box, = [w for w in qt.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()]
            assert all(label in box.text() for label in (pending['name'], pending['remote'], pending['folder'], '保存'))
            if decision == 'timeout':
                time.sleep(max(0, pending['deadline'] - time.time()) + 0.1)
                watcher.poll()
                assert not box.isVisible() and not operator.pending()
            else:
                box.button(QMessageBox.Yes if decision == 'allow' else QMessageBox.No).click()
            qt.processEvents()
            watcher.stop()
        try:
            with http.open(url, timeout=8) as reply:
                assert reply.status == 200
        except HTTPError as exc:  # A client callback may render an error page after refusal.
            if decision == 'allow' or exc.url == url:
                raise
        completed = self.wait(lambda m: m.get('method') == 'mcpServer/oauthLogin/completed')
        assert completed['success'] == (decision == 'allow'), completed
        if decision != 'allow':
            assert not operator.clients() and not operator.pending()

    def tools(self, home):
        tid = self.request('thread/start', {'cwd': str(home), 'ephemeral': True})['thread']['id']
        def call(tool, **args):
            result = self.request('mcpServer/tool/call', {'threadId': tid, 'server': 'designs', 'tool': tool, 'arguments': args})
            if result.get('isError'):
                raise ValueError(result['content'][0]['text'])
            return result['structuredContent']
        return call

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.terminate(); self.process.wait(timeout=10)


@contextmanager
def session(home, operator=None):
    client = Codex(home)
    try:
        if operator:
            client.login(operator)
        yield client.tools(home)
    finally:
        client.close()


@contextmanager
def temporary_consent(config):
    # The random config path owns exactly one registry value. Never clear the shared key.
    import winreg
    from yobboy_file_server.external_mcp.registry import HIVE_KEY
    operator = installed_access(config)
    if operator.exists:
        raise RuntimeError('Isolated configuration unexpectedly already has consent state')
    try:
        yield operator
    finally:
        if operator.exists:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, HIVE_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, operator.name)


def serve(runtime, files, port, ready, stop):
    from flask import Flask
    from werkzeug.serving import make_server
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    with isolated_runtime():  # Isolate import-time file managers in this child, too.
        from yobboy_file_server import routes
        app = Flask(__name__, template_folder=str(ROOT/'templates'), static_folder=str(ROOT/'static'))
        app.config.update(TESTING=True, SECRET_KEY='isolated', PASSWORD='ui1234', ROOT_DIR=str(files),
                          DATA_DIR=str(runtime/'data'), CONFIG_FILE=str(runtime/'config.ini'),
                          TODO_SPEECH_SERVICE_URL='http://127.0.0.1:8765', GIT_ENABLED=False, LOCAL_AI_ENABLED=False)
        routes.init_app(app)
        with make_server('127.0.0.1', port, app, threaded=True) as http:
            app.config['PORT'] = http.server_port
            threading.Thread(target=http.serve_forever, daemon=True).start()
            ready.send(http.server_port); ready.close()
            stop.wait(); http.shutdown()


@contextmanager
def server(runtime, files, port=0):
    ctx = multiprocessing.get_context('spawn')
    rx, tx = ctx.Pipe(duplex=False)
    stop = ctx.Event()
    child = ctx.Process(target=serve, args=(runtime, files, port, tx, stop))
    child.start(); tx.close()
    try:
        if not rx.poll(45):
            raise TimeoutError('Isolated file server failed to start')
        yield rx.recv()
    finally:
        rx.close(); stop.set(); child.join(15)
        if child.is_alive():
            child.terminate(); child.join()
        if child.exitcode:
            raise RuntimeError(f'Isolated file server exited {child.exitcode}')


def main():
    from yobboy_file_server.external_mcp.cad import cli
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    print(subprocess.check_output([cli(), '--version'], text=True).strip(), flush=True)
    if os.name != 'nt':
        raise SystemExit('This acceptance uses the Windows production consent store and native CAD engine.')
    with isolated_runtime() as runtime, temporary_consent(runtime/'config.ini') as operator:
        files, home = runtime/'designs', runtime/'codex'
        files.mkdir(); home.mkdir()
        assert not operator.configuration()['enabled']
        operator.configure(files, files, True)
        fixture = json.loads((ROOT/'modules/workbench/e2e/fixtures/external-design.json').read_text(encoding='utf-8'))
        def browser(stage):
            subprocess.run(['node', str(ROOT/'modules/workbench/e2e/fixtures/external-design-web.cjs'),
                            url, stage, str(ROOT/'modules/workbench/e2e/fixtures/external-design.json')], check=True, timeout=260)
        with server(runtime, files) as port:
            url = f'http://127.0.0.1:{port}'
            (home/'config.toml').write_text(f'mcp_oauth_credentials_store="file"\n[features]\nplugins=false\nremote_plugin=false\n[mcp_servers.designs]\nurl="{url}/mcp"\n')
            negative = Codex(home)
            try:
                for decision in ('deny', 'timeout'):
                    negative.login(operator, decision)
                    print(f'PASS: desktop {decision} denied Codex access.', flush=True)
            finally:
                negative.close()
            with session(home, operator) as call:
                graph = call('drawio_save', path='ai.drawio', version='new', xml=fixture['xml'])
                src = call('drawio_read', path='ai.drawio')
                doc = ET.fromstring(src['xml'])
                cells = doc.find('.//mxGraphModel/root')
                branch = ET.SubElement(cells, 'mxCell', id='revise', value='Revise', vertex='1', parent='1')
                ET.SubElement(branch, 'mxGeometry', {'as': 'geometry', 'x': '240', 'y': '160', 'width': '100', 'height': '48'})
                edge = ET.SubElement(cells, 'mxCell', id='return-edge', edge='1', parent='1', source='a', target='revise')
                ET.SubElement(edge, 'mxGeometry', {'as': 'geometry', 'relative': '1'})
                revised = ET.tostring(doc, encoding='unicode')
                call('drawio_save', path='ai.drawio', version=graph['version'], xml=revised)
                page = call('drawio_read', path='ai.drawio')['pages'][0]
                assert {(e['source'], e['target']) for e in page['edges']} == {('a', 'b'), ('a', 'revise')}
                part = call('cad_apply', path='ai.sc', version='new', commands=fixture['commands'])
                assert part['version'] == call('cad_inspect', path='ai.sc')['version']
                def change(call, path, version, diameter):
                    return call('cad_apply', path=path, version=version, commands=[{'command': 'parameters.change',
                                'params': {'name': 'hole_diameter', 'expression': f'{diameter} mm'}}])
                change(call, 'ai.sc', part['version'], 10)
        print('Codex OAuth and headless saves passed; restarting both peers', flush=True)
        with server(runtime, files, port):
            with session(home) as call:
                assert set(call('design_list')['files']) == {'ai.sc', 'ai.drawio'} and not operator.pending()
                browser('edit')  # Browsers close before the next MCP edits.
                def volume(path):
                    return call('cad_inspect', path=path)['model']['total']['volume_mm3']
                assert math.isclose(volume('ai.sc'), (1200-math.pi*36)*6, abs_tol=.01)
                assert any(n['value']=='Browser edit' for n in call('drawio_read', path='ai.drawio')['pages'][0]['nodes'])
                web = call('drawio_read', path='web.drawio'); assert 'Web original' in web['xml']
                call('drawio_save', path='web.drawio', version=web['version'], xml=web['xml'].replace('Web original', 'AI return'))
                change(call, 'web.sc', call('cad_inspect', path='web.sc')['version'], 14)
                browser('verify')
                approved, = operator.clients()
                operator.revoke(approved['id'])
                try:
                    call('design_list')
                except (RuntimeError, ValueError) as exc:
                    assert any(word in str(exc).lower() for word in ('auth', '401', 'login', 'unauthor', 'access denied')), exc
                else:
                    raise AssertionError('Revoked Codex client retained access')
                assert not operator.clients()
                print('PASS: live Codex client denied after individual revocation.', flush=True)
        print('PASS: reconnect + Draw.io and native CAD editable in both directions.', flush=True)


if __name__ == '__main__':
    main()
