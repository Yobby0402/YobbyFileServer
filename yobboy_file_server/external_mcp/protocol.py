"""Stateless MCP JSON responses. No sessions, SSE stream or server-initiated calls are required."""
import json

from flask import jsonify, request

from .access import Denied
from .tools import TOOLS, execute

VERSIONS = ('2025-11-25', '2025-06-18', '2025-03-26')


def dispatch(guard, library_config=None):
    if request.method != 'POST':
        return '', 405, {'Allow': 'POST'}
    if request.headers.get('MCP-Protocol-Version', VERSIONS[0]) not in VERSIONS:
        return jsonify(error='Unsupported MCP protocol version'), 400
    msg = request.get_json(silent=True)
    if not isinstance(msg, dict) or msg.get('jsonrpc') != '2.0' or not isinstance(msg.get('method'), str):
        return jsonify(jsonrpc='2.0', id=None, error=dict(code=-32600, message='Invalid Request')), 400
    if 'id' not in msg:
        return '', 202
    mid, method, p = msg['id'], msg['method'], msg.get('params', {})
    def error(code, message):
        return jsonify(jsonrpc='2.0', id=mid, error=dict(code=code, message=message))
    if not isinstance(p, dict):
        return error(-32602, 'Invalid params')
    if method == 'initialize':
        version = p.get('protocolVersion')
        result = dict(protocolVersion=version if version in VERSIONS else VERSIONS[0], capabilities={'tools': {}},
                      serverInfo={'name': 'yfs-designs', 'version': '1'})
    elif method == 'ping':
        result = {}
    elif method == 'tools/list':
        result = dict(tools=[tool for tool in TOOLS if library_config is None or not tool['name'].startswith('cad_')])
    elif method == 'tools/call':
        try:
            output = execute(p.get('name'), p.get('arguments', {}), guard, library_config)
            result = dict(structuredContent=output, content=[dict(type='text', text=json.dumps(output, ensure_ascii=False))])
        except Denied:
            raise
        except (ValueError, OSError) as exc:
            text = '文件操作失败，请检查目录或引擎是否可用' if isinstance(exc, OSError) else str(exc)
            result = dict(isError=True, content=[dict(type='text', text=text)])
    else:
        return error(-32601, 'Method not found')
    return jsonify(jsonrpc='2.0', id=mid, result=result)
