"""Run only file-independent modeling commands, against private copies of native designs."""
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
from zipfile import BadZipFile, ZipFile

from ..cad_files import MAX_FILE_BYTES
from ..paths import SOLIDCRAFT_NATIVE_DIR, project_path

# Narrow by both verb and arguments. No file, import, script, plugin or network commands.
COMMANDS = {
    'parameters.change': {'name', 'expression'},
    'sketch.create': {'plane', 'name'}, 'sketch.finish': set(),
    'sketch.line': {'points', 'closed'}, 'sketch.circle.center': {'center', 'diameter', 'radius'},
    'solid.extrude': {'distance', 'direction', 'body_name', 'operation'},
    'solid.box': {'length', 'width', 'height', 'corner', 'body_name', 'operation', 'targets'},
    'solid.cylinder': {'radius', 'height', 'base', 'body_name', 'operation', 'targets'},
}
_slots = threading.BoundedSemaphore(2)


def native_document(data):
    # Linked designs/imports and executable features are not standalone geometry. Do not hand them to the engine.
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len({i.filename for i in entries}) != len(entries):
                raise ValueError('CAD 容器内文件名重复')
            if len(entries) > 256 or sum(i.file_size for i in entries) > MAX_FILE_BYTES * 2:
                raise ValueError('CAD 容器展开后过大')
            doc = json.loads(archive.read('document.json'))
        if not isinstance(doc, dict) or not str(doc.get('format', '')).startswith('solidcraft/'):
            raise ValueError('需要原生 SolidCraft 设计')
        if (doc.keys() - {'features', 'format', 'format_pending', 'name', 'next_component_color_index', 'next_id',
                          'params', 'units', 'metadata', 'reserved_body_names'} or not isinstance(doc.get('features'), list) or
                any(not isinstance(f, dict) or f.get('type') not in ('sketch', 'extrude', 'box', 'cylinder')
                    for f in doc['features'])):
            raise ValueError('此设计含当前无头工具不支持的特征或外部依赖，原件未修改')
    except (BadZipFile, KeyError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError('不是受支持的原生 SolidCraft 容器') from exc


def cli():
    selected = os.environ.get('YFS_SOLIDCRAFT_CLI') or project_path(SOLIDCRAFT_NATIVE_DIR, 'solidcraft-cli.exe')
    if not selected or not Path(selected).is_absolute() or not Path(selected).is_file():
        raise ValueError('Windows 无头引擎未就位：请设置 YFS_SOLIDCRAFT_CLI 为 SolidCraft CLI 的绝对路径后启动软件')
    return selected


def run_model(data, commands=None):
    if commands is not None:
        if not isinstance(commands, list) or not 1 <= len(commands) <= 256:
            raise ValueError('需要 1 至 256 条建模命令')
        for step in commands:
            if not isinstance(step, dict) or set(step) != {'command', 'params'} or not isinstance(step['command'], str):
                raise ValueError('命令需包含 command 和 params')
            keys = COMMANDS.get(step['command'])
            if keys is None or not isinstance(step['params'], dict) or step['params'].keys() - keys:
                raise ValueError('未开放此建模命令或参数')
    exe = cli()
    if data is not None:
        native_document(data)
    if not _slots.acquire(blocking=False):
        raise ValueError('无头引擎繁忙，请稍后重试')
    try:
        with tempfile.TemporaryDirectory(prefix='yfs-design-') as tmp:
            work = Path(tmp)
            args = ['run', 'steps.json', '--save', 'result.sc', '--param-check', 'strict'] if commands else ['eval']
            if commands:
                (work/'steps.json').write_text(json.dumps({'commands': commands}), encoding='utf-8')
            if data is not None:
                (work/'input.sc').write_bytes(data)
                args += ['--in', 'input.sc']
            args += ['--json-out', 'model.json']
            try:
                subprocess.run([exe, *args], cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=60, check=True,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
                raise ValueError('建模失败或超时：请核对命令、参数、特征与引擎版本。原件未修改') from exc
            out = work/'result.sc'
            if (commands and out.stat().st_size > MAX_FILE_BYTES) or (work/'model.json').stat().st_size > 4*1024*1024:
                raise ValueError('建模结果超出限制')
            model = json.loads((work/'model.json').read_text(encoding='utf-8'))
            result = out.read_bytes() if commands else None
            if result:
                native_document(result)
            return result, {key: model[key] for key in ('bodies', 'total', 'params', 'sketches', 'timeline') if key in model}
    finally:
        _slots.release()
