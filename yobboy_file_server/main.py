# main.py
import os
import sys
import configparser
import json
import logging
import threading
import importlib.util
import ssl
import urllib.request
import urllib.error
from datetime import datetime, timedelta
import socket
import ipaddress
from flask import Flask, request, session
from flask_socketio import SocketIO, emit, join_room, leave_room
from .logging_setup import (
    get_logs_dir,
    app_logger,
    connection_logger,
    ensure_connection_logger_handler,
    apply_log_level_from_sources,
    configure_flask_app_logger,
)
from . import routes
from .serial_manager import serial_manager
from .shared_serial_hub import (
    SOURCE_BROWSER_SERIAL,
    SOURCE_SERVER_PYSERIAL,
    STATE_ACTIVE,
    STATE_ACTIVATING,
    shared_serial_hub,
)
from .paths import project_base_dir
from .paths import get_data_dir, get_logs_dir as get_runtime_logs_dir, resolve_path
from .production_auth import validate_production_credentials
from .game_chat import init_games_chat_socketio
from .game_gomoku import init_gomoku_socketio
from .game_zhajinhua import init_zhajinhua_socketio
from .game_hub import GameHubStore
from .todo_audio_settings import (
    SPEECH_CONFIG_KEYS,
    append_speech_to_settings_data,
    apply_speech_config,
    speech_settings_dict_from_ini,
    write_speech_section_to_config,
)

DEFAULT_MAX_UPLOAD_SIZE_MB = 0
DEFAULT_TOPDOWN_SCORE_SOFT_CAP = 100000


def default_pcb_assembly_dir(root_dir):
    return os.path.join(root_dir or os.path.expanduser("~"), "PCB装配")


def normalize_max_upload_size_mb(value, default=DEFAULT_MAX_UPLOAD_SIZE_MB):
    """Normalize upload limit in MB. 0 disables Flask's request size limit."""
    try:
        size = int(value)
    except (TypeError, ValueError):
        size = default
    return max(size, 0)


def apply_upload_size_config(app, value=None):
    max_upload_size_mb = normalize_max_upload_size_mb(value)
    app.config['MAX_UPLOAD_SIZE_MB'] = max_upload_size_mb
    app.config['MAX_CONTENT_LENGTH'] = (
        max_upload_size_mb * 1024 * 1024 if max_upload_size_mb > 0 else None
    )


def normalize_topdown_score_soft_cap(value, default=DEFAULT_TOPDOWN_SCORE_SOFT_CAP):
    """Normalize the topdown score soft cap. Values below 0 fall back to default."""
    try:
        score_cap = int(value)
    except (TypeError, ValueError):
        score_cap = default
    return max(score_cap, 0)


# =============================
# 资源与路径处理函数
# =============================

def get_resource_path(relative_path):
    """
    获取资源路径：
    - 开发环境：返回相对于 .py 文件的路径
    - 打包环境：返回相对于 .exe 文件的路径（外部文件夹）
    """
    if getattr(sys, 'frozen', False):
        # 打包环境：exe 所在目录
        base_path = project_base_dir()
    else:
        # 开发环境：.py 文件所在目录
        base_path = project_base_dir()
    return os.path.join(base_path, relative_path)


def get_config_path():
    """获取配置文件路径，优先exe/py所在目录，否则用户目录"""
    config_name = 'config.ini'

    # 获取程序所在目录（打包后是exe目录，开发时是.py文件目录）
    if getattr(sys, 'frozen', False):
        # 打包环境：exe所在目录
        base_dir = project_base_dir()
        app_logger.info("[调试] 打包模式 - exe目录: %s", base_dir)
    else:
        # 开发环境：.py文件所在目录
        base_dir = project_base_dir()
        app_logger.info("[调试] 开发模式 - py目录: %s", base_dir)

    program_dir_path = os.path.join(base_dir, config_name)
    app_logger.info("[调试] 配置文件路径: %s", program_dir_path)

    # 如果配置文件已存在于程序目录，直接返回
    if os.path.exists(program_dir_path):
        app_logger.info("[调试] 配置文件已存在")
        return program_dir_path

    # 配置文件不存在，测试程序目录是否可写
    try:
        # 使用临时文件测试写权限
        test_file = os.path.join(base_dir, '.config_write_test')
        with open(test_file, 'w') as f:
            f.write('test')
        os.remove(test_file)
        # 程序目录可写，使用程序目录
        app_logger.info("[调试] 程序目录可写，配置文件将创建在: %s", program_dir_path)
        return program_dir_path
    except Exception as e:
        # 程序目录不可写，使用用户目录
        config_dir = os.path.join(os.path.expanduser("~"), ".yobboy_file_server")
        os.makedirs(config_dir, exist_ok=True)
        fallback_path = os.path.join(config_dir, config_name)
        app_logger.warning("[调试] 程序目录不可写(%s)，使用用户目录: %s", e, fallback_path)
        return fallback_path


DEFAULT_SERIAL_HTTPS_PORT = 5443
REMOTE_SERIAL_HTTPS_MODE_FULL = 'full'
REMOTE_SERIAL_HTTPS_MODE_COMPAT = 'compat'


def normalize_remote_serial_https_mode(value):
    """Normalize the remote-serial HTTPS mode."""
    mode = (value or '').strip().lower()
    if mode == REMOTE_SERIAL_HTTPS_MODE_COMPAT:
        return REMOTE_SERIAL_HTTPS_MODE_COMPAT
    return REMOTE_SERIAL_HTTPS_MODE_FULL


def default_serial_https_port(main_port=None):
    """Return a sensible default HTTPS port for the serial companion listener."""
    try:
        main_port_value = int(main_port)
    except (TypeError, ValueError):
        main_port_value = 5000

    default_port = DEFAULT_SERIAL_HTTPS_PORT
    if main_port_value == default_port:
        return default_port + 1
    return default_port


def normalize_serial_https_port(value, main_port=None):
    """Normalize the configured serial HTTPS port."""
    try:
        port = int(value)
        if 1 <= port <= 65535:
            return port
    except (TypeError, ValueError):
        pass
    return default_serial_https_port(main_port)


def resolve_relative_config_path(path_value, config_dir):
    """Resolve a config path relative to the config directory."""
    if not path_value:
        return ''
    candidate = os.path.expanduser(path_value)
    if os.path.isabs(candidate):
        return os.path.normpath(candidate)
    return os.path.normpath(os.path.join(config_dir, candidate))


def can_load_cert_pair(cert_path, key_path):
    """Check whether a certificate pair can be loaded by Python's SSL stack."""
    try:
        test_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        test_context.load_cert_chain(certfile=cert_path, keyfile=key_path)
        return True, ''
    except Exception as e:
        return False, str(e)


def can_bind_tcp_port(host, port):
    """Return whether a TCP port looks available for binding."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as test_socket:
            test_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            test_socket.bind((host, int(port)))
        return True
    except OSError:
        return False


def inspect_https_runtime(settings_data, verify_cert_pair=True):
    """Inspect whether HTTPS can be started with the current settings."""
    config_file = settings_data.get('CONFIG_FILE') or get_config_path()
    config_dir = os.path.dirname(config_file)
    main_port = settings_data.get('PORT', 5000)
    remote_serial_enabled = bool(settings_data.get('REMOTE_SERIAL_ENABLED', False))
    remote_serial_https_mode = normalize_remote_serial_https_mode(
        settings_data.get('REMOTE_SERIAL_HTTPS_MODE', REMOTE_SERIAL_HTTPS_MODE_FULL)
    )
    serial_https_port = normalize_serial_https_port(
        settings_data.get('SERIAL_HTTPS_PORT', default_serial_https_port(main_port)),
        main_port=main_port,
    )

    cert_file = (settings_data.get('HTTPS_CERT_FILE') or '').strip()
    key_file = (settings_data.get('HTTPS_KEY_FILE') or '').strip()
    resolved_cert_file = resolve_relative_config_path(cert_file, config_dir)
    resolved_key_file = resolve_relative_config_path(key_file, config_dir)

    cert_exists = bool(resolved_cert_file and os.path.exists(resolved_cert_file))
    key_exists = bool(resolved_key_file and os.path.exists(resolved_key_file))
    cert_pair_configured = bool(cert_file and key_file)
    cert_pair_ok = False
    cert_pair_error = ''
    if cert_exists and key_exists and verify_cert_pair:
        cert_pair_ok, cert_pair_error = can_load_cert_pair(resolved_cert_file, resolved_key_file)
    elif cert_exists and key_exists:
        cert_pair_ok = True

    has_cryptography = importlib.util.find_spec('cryptography') is not None
    https_available = cert_pair_ok or has_cryptography

    return {
        'config_file': config_file,
        'config_dir': config_dir,
        'main_port': main_port,
        'remote_serial_enabled': remote_serial_enabled,
        'remote_serial_https_mode': remote_serial_https_mode,
        'serial_https_port': serial_https_port,
        'cert_file': cert_file,
        'key_file': key_file,
        'resolved_cert_file': resolved_cert_file,
        'resolved_key_file': resolved_key_file,
        'cert_exists': cert_exists,
        'key_exists': key_exists,
        'cert_pair_configured': cert_pair_configured,
        'cert_pair_ok': cert_pair_ok,
        'cert_pair_error': cert_pair_error,
        'has_cryptography': has_cryptography,
        'https_available': https_available,
    }


def prepare_https_runtime(settings_data):
    """Prepare SSL context information for a remote-serial HTTPS listener."""
    runtime_info = inspect_https_runtime(settings_data, verify_cert_pair=True)
    ssl_context = None
    cert_source = 'none'

    if runtime_info['cert_exists'] and runtime_info['key_exists'] and runtime_info['cert_pair_ok']:
        ssl_context = (
            runtime_info['resolved_cert_file'],
            runtime_info['resolved_key_file'],
        )
        cert_source = 'configured'
        return runtime_info, ssl_context, cert_source

    if runtime_info['has_cryptography']:
        local_ips_for_cert = get_local_ips(verbose=False, use_cache=True)
        auto_cert_file, auto_key_file, auto_cert_created = get_or_create_local_https_cert(
            runtime_info['config_dir'],
            local_ips_for_cert
        )
        if auto_cert_file and auto_key_file:
            runtime_info['auto_cert_file'] = auto_cert_file
            runtime_info['auto_key_file'] = auto_key_file
            runtime_info['auto_cert_created'] = auto_cert_created
            ssl_context = (auto_cert_file, auto_key_file)
            cert_source = 'generated'
        else:
            ssl_context = 'adhoc'
            cert_source = 'adhoc'

    return runtime_info, ssl_context, cert_source


# IP地址缓存（避免重复查询）
_ip_cache = None
_ip_cache_time = 0
_ip_cache_ttl = 300  # 缓存5分钟

def get_local_ips(verbose=True, use_cache=True):
    """
    获取本机所有 IPv4 地址，智能排序优先返回真实可用的局域网IP
    优先级：
    1. 通过默认路由的IP（最可能是真实物理网卡）
    2. 常见局域网段的IP（10.x, 172.16-31.x, 192.168.x）
    3. 其他非虚拟网络的IP
    4. 排除虚拟网络接口（VMware、VirtualBox、Docker等）

    Args:
        verbose: 是否打印详细调试信息（默认True）
        use_cache: 是否使用缓存（默认True，5分钟内复用结果）
    """
    global _ip_cache, _ip_cache_time

    # 检查缓存
    if use_cache and _ip_cache is not None:
        import time
        if time.time() - _ip_cache_time < _ip_cache_ttl:
            if verbose:
                app_logger.info("[网络] 使用缓存的IP地址列表（%s个地址）", len(_ip_cache))
            return _ip_cache.copy()

    ip_list = []
    default_ip = None

    # 虚拟网络常见IP段（需要排除或降低优先级）
    virtual_prefixes = [
        '192.168.56.',   # VirtualBox Host-Only
        '192.168.99.',   # Docker Toolbox
        '192.168.116.',  # VMware
        '192.168.113.',  # VMware
        '192.168.137.',  # Windows移动热点
        '172.17.',       # Docker
        '172.18.',       # Docker
        '172.19.',       # Docker
        '10.0.2.',       # VirtualBox NAT
    ]

    # 1. 首先尝试获取默认路由的IP（最可靠的真实网卡IP）
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(1)  # 设置超时，避免长时间阻塞
            s.connect(("8.8.8.8", 80))
            default_ip = s.getsockname()[0]
            if verbose:
                app_logger.info("[网络] 默认路由IP（推荐）: %s", default_ip)
    except Exception as e:
        if verbose:
            app_logger.warning("[网络] 无法获取默认路由IP: %s", e)

    # 2. 获取所有网络接口的IP地址
    try:
        hostname = socket.gethostname()
        addr_info = socket.getaddrinfo(hostname, None)
        for info in addr_info:
            if info[0] == socket.AF_INET:
                ip = info[4][0]
                # 排除回环地址
                if ip != '127.0.0.1' and not ip.startswith('127.'):
                    ip_list.append(ip)
    except Exception as e:
        if verbose:
            app_logger.warning("[网络] 获取主机名IP时出错: %s", e)

    # 3. 智能排序IP地址
    def ip_priority(ip):
        """
        计算IP的优先级（数字越小优先级越高）
        """
        # 最高优先级：默认路由IP
        if ip == default_ip:
            return 0

        # 次高优先级：排除虚拟网络后的常见局域网段
        is_virtual = any(ip.startswith(prefix) for prefix in virtual_prefixes)

        if not is_virtual:
            # 常见局域网段
            if ip.startswith('192.168.'):
                # 提取第三段数字，避免虚拟网络段
                try:
                    third_octet = int(ip.split('.')[2])
                    # 常见的真实局域网第三段通常是 0-20 或者较大的数（如100+）
                    if third_octet <= 20 or third_octet >= 100:
                        return 1  # 高优先级真实局域网
                    else:
                        return 3  # 可能是特殊配置的局域网
                except (ValueError, IndexError):
                    return 3
            elif ip.startswith('10.'):
                return 2  # 10.x.x.x 段
            elif ip.startswith('172.'):
                # 172.16.0.0 - 172.31.255.255 是私有地址
                try:
                    second_octet = int(ip.split('.')[1])
                    if 16 <= second_octet <= 31:
                        return 2  # 私有局域网
                    else:
                        return 4  # 其他172段（可能是虚拟网络）
                except (ValueError, IndexError):
                    return 4

        # 低优先级：已知的虚拟网络
        return 10

    # 去重并排序
    ip_list = list(set(ip_list))

    # 如果有默认IP且不在列表中，添加到列表
    if default_ip and default_ip not in ip_list:
        ip_list.append(default_ip)

    # 按优先级排序
    ip_list.sort(key=ip_priority)

    # 打印所有找到的IP及其优先级（仅在verbose模式下）
    if verbose:
        app_logger.info("[网络] 找到的所有IP地址（按优先级排序）:")
        for ip in ip_list:
            priority = ip_priority(ip)
            # 使用ASCII字符替代Unicode字符，避免Windows控制台编码问题
            if priority <= 2:
                status = "[推荐]"
            elif priority >= 10:
                status = "[虚拟网络]"
            else:
                status = "[可用]"

            try:
                app_logger.info("  %s %s (优先级: %s)", status, ip, priority)
            except UnicodeEncodeError:
                # 如果仍然有编码问题，使用纯ASCII输出
                app_logger.info("  %s %s (priority: %s)", status, ip, priority)

    # 更新缓存
    if use_cache:
        import time
        _ip_cache = ip_list.copy()
        _ip_cache_time = time.time()

    return ip_list


def log_connection_info():
    """记录当前请求的连接信息"""
    if request:
        path = request.path
        # 跳过高频静态资源与连接探测请求，减少日志 I/O 压力
        if path.startswith('/static/') or path.startswith('/socket.io/') or path == '/favicon.ico':
            return
        client_ip = request.environ.get('REMOTE_ADDR')
        user_agent = request.headers.get('User-Agent', 'Unknown')
        method = request.method
        msg = f"IP: {client_ip} | Method: {method} | Path: {path} | User-Agent: {user_agent}"
        connection_logger.info(msg)


def create_app(debug=False):
    """应用工厂函数"""
    # 显式指定 templates 和 static 目录（外部文件夹）
    template_dir = get_resource_path('templates')
    static_dir = get_resource_path('static')

    app = Flask('yobboy_file_server.web', template_folder=template_dir, static_folder=static_dir)
    app.secret_key = 'your_super_secret_key_change_this_in_production'
    app.config['CONFIG_FILE'] = get_config_path()
    app.config['DEFAULT_ROOT_DIR'] = os.path.expanduser("~")
    apply_upload_size_config(app)

    # 调试模式由启动参数控制，避免 GUI 场景默认开启调试
    app.debug = debug

    # 确保模板和静态目录存在（用于首次运行时创建）
    os.makedirs(template_dir, exist_ok=True)
    os.makedirs(static_dir, exist_ok=True)

    # 仅在真正启动 Flask 应用时绑定 access logger，避免多进程文件锁冲突。
    ensure_connection_logger_handler()

    @app.before_request
    def before_request():
        log_connection_info()

    # 先加载配置，再初始化路由（这样路由初始化时能读取到正确的配置）
    production = os.environ.get('YFS_PRODUCTION') == '1'
    load_or_create_config(app, production=production)

    if production:
        secret = os.environ.get('YFS_SECRET_KEY', '')
        validate_production_credentials(
            secret, app.config['PASSWORD'], app.config['ADMIN_PASSWORD'],
            allow_legacy_lan=os.environ.get('YFS_ALLOW_LEGACY_LAN_PASSWORDS') == '1',
        )
        app.config.update(YFS_PRODUCTION=True, SECRET_KEY=secret,
                          SESSION_COOKIE_SECURE=True, SESSION_COOKIE_SAMESITE='Lax',
                          YFS_VERSION=os.environ.get('YFS_VERSION', '未标记版本'),
                          VOICE_NOTES_SERVICE_URL=os.environ.get('YFS_VOICE_NOTES_SERVICE_URL', ''),
                          CRAFT_SHARE_DIR=os.environ.get('YFS_CRAFT_SHARE_DIR', ''),
                          YFS_PUBLIC_URL=os.environ.get('YFS_PUBLIC_URL', '').rstrip('/'),
                          CRAFT_ADMIN_CREDENTIALS_FILE=os.environ.get('YFS_CRAFT_ADMIN_CREDENTIALS_FILE', ''),
                          CRAFT_INTERNAL_URL=os.environ.get('YFS_CRAFT_INTERNAL_URL', ''),
                          CRAFT_PUBLIC_URL=os.environ.get('YFS_CRAFT_PUBLIC_URL', '').rstrip('/'))
        from .file_library import read_policy, validate_mounts
        app.config['FILE_LIBRARY_POLICY'] = read_policy(os.environ.get('YFS_FILE_LIBRARY_POLICY'))
        validate_mounts(app.config)
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1)

    routes.init_app(app)

    # 初始化 SocketIO（显式使用 threading 模式以加快启动速度）
    socketio = SocketIO(app,
                      cors_allowed_origins=None if app.config.get('YFS_PRODUCTION') else "*",
                      logger=False,
                      engineio_logger=False,
                      async_mode='threading',  # 显式指定 threading 模式，避免自动检测延迟
                      ping_timeout=60,
                      ping_interval=25)
    init_serial_socketio(socketio)
    game_socket = socketio
    if app.config.get('YFS_PRODUCTION'):
        from .server_settings import GameSocketGate
        game_socket = GameSocketGate(socketio, app)
    init_gomoku_socketio(
        game_socket,
        profile_resolver=lambda req: routes.resolve_game_profile_payload(req),
    )
    init_games_chat_socketio(
        game_socket,
        profile_resolver=lambda req: routes.resolve_game_profile_payload(req),
    )
    init_zhajinhua_socketio(
        game_socket,
        profile_resolver=lambda req: routes.resolve_game_profile_payload(req),
    )
    app.socketio = socketio

    configure_flask_app_logger(app)

    return app


def init_serial_socketio(socketio):
    """初始化串口 WebSocket 事件"""

    # 存储客户端会话
    serial_sessions = {}
    serial_sessions_lock = threading.Lock()

    @socketio.on('connect', namespace='/serial')
    def handle_connect():
        """客户端连接"""
        app_logger.info('[Serial WebSocket] 客户端连接: %s', request.sid)
        emit('connected', {'client_id': request.sid})

    @socketio.on('disconnect', namespace='/serial')
    def handle_disconnect():
        """客户端断开"""
        app_logger.info('[Serial WebSocket] 客户端断开: %s', request.sid)

        # 清理会话
        with serial_sessions_lock:
            session_ports = dict(serial_sessions.pop(request.sid, {}))
        for port_id, listener_id in session_ports.items():
            try:
                serial_manager.release_port(port_id, listener_id)
            except Exception:
                pass

    @socketio.on('list_ports', namespace='/serial')
    def handle_list_ports():
        """列出可用串口"""
        try:
            ports = serial_manager.list_available_ports()
            emit('ports_list', {'success': True, 'ports': ports})
        except Exception as e:
            emit('ports_list', {'success': False, 'error': str(e)})

    @socketio.on('open_port', namespace='/serial')
    def handle_open_port(data):
        """打开串口"""
        try:
            port_id = data.get('port_id')
            device = data.get('device')
            baudrate = int(data.get('baudrate', 9600))
            bytesize = int(data.get('bytesize', 8))
            parity = data.get('parity', 'N')
            stopbits = int(data.get('stopbits', 1))

            listener_id = f"{request.sid}:{port_id}"

            def on_data_received(pid, data_bytes):
                """数据接收回调"""
                # 广播数据给所有监听此端口的客户端
                socketio.emit('serial_data', {
                    'port_id': pid,
                    'data': list(data_bytes),  # 转换为列表以便 JSON 序列化
                    'timestamp': datetime.now().isoformat()
                }, namespace='/serial', room=f'port_{pid}')

            # 打开串口
            success = serial_manager.open_port(
                port_id=port_id,
                device=device,
                baudrate=baudrate,
                bytesize=bytesize,
                parity=parity,
                stopbits=stopbits,
                listener_id=listener_id,
                callback=on_data_received
            )

            if success:
                # 记录会话
                with serial_sessions_lock:
                    serial_sessions.setdefault(request.sid, {})[port_id] = listener_id

                # 加入房间
                join_room(f'port_{port_id}')

                # 获取端口信息
                port_info = serial_manager.get_port_info(port_id)

                emit('port_opened', {
                    'success': True,
                    'port_id': port_id,
                    'port_info': port_info
                })
            else:
                emit('port_opened', {
                    'success': False,
                    'port_id': port_id,
                    'error': '打开串口失败'
                })

        except Exception as e:
            app_logger.error('[错误] 打开串口失败: %s', e)
            emit('port_opened', {
                'success': False,
                'error': str(e)
            })

    @socketio.on('close_port', namespace='/serial')
    def handle_close_port(data):
        """关闭串口"""
        try:
            port_id = data.get('port_id')

            with serial_sessions_lock:
                session_ports = serial_sessions.get(request.sid, {})
                listener_id = session_ports.pop(port_id, None)

            # 释放监听器（若没有其他监听器与日志，则会关闭串口）
            serial_manager.release_port(port_id, listener_id)

            # 离开房间
            leave_room(f'port_{port_id}')

            emit('port_closed', {
                'success': True,
                'port_id': port_id
            })

        except Exception as e:
            app_logger.error('[错误] 关闭串口失败: %s', e)
            emit('port_closed', {
                'success': False,
                'error': str(e)
            })

    @socketio.on('write_data', namespace='/serial')
    def handle_write_data(data):
        """写入数据到串口"""
        try:
            port_id = data.get('port_id')
            data_bytes = bytes(data.get('data', []))

            # 写入数据
            bytes_written = serial_manager.write_data(port_id, data_bytes)

            if bytes_written >= 0:
                emit('data_written', {
                    'success': True,
                    'port_id': port_id,
                    'bytes_written': bytes_written
                })
            else:
                emit('data_written', {
                    'success': False,
                    'port_id': port_id,
                    'error': '写入数据失败'
                })

        except Exception as e:
            app_logger.error('[错误] 写入数据失败: %s', e)
            emit('data_written', {
                'success': False,
                'error': str(e)
            })

    @socketio.on('get_port_info', namespace='/serial')
    def handle_get_port_info(data):
        """获取串口信息"""
        try:
            port_id = data.get('port_id')
            port_info = serial_manager.get_port_info(port_id)

            if port_info:
                emit('port_info', {
                    'success': True,
                    'port_id': port_id,
                    'port_info': port_info
                })
            else:
                emit('port_info', {
                    'success': False,
                    'port_id': port_id,
                    'error': '串口不存在'
                })

        except Exception as e:
            emit('port_info', {
                'success': False,
                'error': str(e)
            })


def init_serial_socketio(socketio):
    """Initialize shared serial Socket.IO events."""

    def channel_room(channel_id):
        return f'channel_{channel_id}'

    def emit_shared_channels():
        socketio.emit(
            'shared_channels',
            {'success': True, 'channels': shared_serial_hub.list_channels()},
            namespace='/serial'
        )

    def emit_serial_relays():
        socketio.emit(
            'serial_relays',
            {'success': True, 'relays': shared_serial_hub.list_relays()},
            namespace='/serial',
        )

    def emit_channel_state(channel_id):
        channel = shared_serial_hub.get_channel(channel_id)
        if channel:
            socketio.emit(
                'channel_state',
                {'success': True, 'channel': channel},
                namespace='/serial',
                room=channel_room(channel_id),
            )

    def emit_serial_entry(entry):
        if not entry:
            return
        payload = {
            'success': True,
            'channel_id': entry['channel_id'],
            'port_id': entry['channel_id'],
            'direction': entry['dir'],
            'data': list(bytes.fromhex(entry.get('hex', ''))),
            'timestamp': entry['ts'],
            'entry': entry,
        }
        # 仅广播 serial_data，避免客户端同时监听 serial_entry + serial_data 时重复显示
        socketio.emit('serial_data', payload, namespace='/serial', room=channel_room(entry['channel_id']))

    def apply_serial_actions(actions):
        if not actions:
            return
        catalog_dirty = False
        for action in actions:
            action_type = action.get('type')
            channel_id = action.get('channel_id')
            if action_type == 'server_open':
                current_channel = shared_serial_hub.get_channel(channel_id)
                if not current_channel or current_channel.get('state') != STATE_ACTIVE:
                    continue
                config = action.get('config', {})
                listener_id = f"hub:{channel_id}"

                def on_data_received(_pid, data_bytes, current_channel_id=channel_id):
                    entry = shared_serial_hub.append_rx_entry(current_channel_id, data_bytes)
                    emit_serial_entry(entry)
                    forward_relay_rx(current_channel_id, data_bytes)

                success = serial_manager.open_port(
                    port_id=channel_id,
                    device=action.get('device'),
                    baudrate=int(config.get('baudrate', 9600)),
                    bytesize=int(config.get('bytesize', 8)),
                    parity=config.get('parity', 'N'),
                    stopbits=int(config.get('stopbits', 1)),
                    listener_id=listener_id,
                    callback=on_data_received,
                )
                shared_serial_hub.mark_server_channel_state(
                    channel_id,
                    active=success,
                    error='' if success else 'server_open_failed',
                )
                emit_channel_state(channel_id)
                if not success:
                    relay_info = shared_serial_hub.get_relay_target(channel_id)
                    if relay_info:
                        stop_relay_after_error(relay_info['relay_id'], 'server_open_failed')
                    socketio.emit(
                        'channel_error',
                        {
                            'success': False,
                            'channel_id': channel_id,
                            'error': '打开服务器串口失败',
                        },
                        namespace='/serial',
                        room=channel_room(channel_id),
                    )
                catalog_dirty = True
            elif action_type == 'server_close':
                try:
                    serial_manager.release_port(channel_id, listener_id=f"hub:{channel_id}", force=True)
                except Exception:
                    pass
                shared_serial_hub.mark_server_channel_state(channel_id, active=False, error='')
                emit_channel_state(channel_id)
                catalog_dirty = True
            elif action_type == 'browser_activate':
                current_channel = shared_serial_hub.get_channel(channel_id)
                if (
                    not current_channel
                    or current_channel.get('state') != STATE_ACTIVATING
                    or current_channel.get('owner_sid') != action.get('owner_sid')
                ):
                    continue
                socketio.emit(
                    'browser_channel_activate',
                    {
                        'success': True,
                        'channel_id': channel_id,
                        'config': action.get('config', {}),
                    },
                    namespace='/serial',
                    room=action.get('owner_sid'),
                )
                catalog_dirty = True
            elif action_type == 'browser_sleep':
                socketio.emit(
                    'browser_channel_sleep',
                    {
                        'success': True,
                        'channel_id': channel_id,
                    },
                    namespace='/serial',
                    room=action.get('owner_sid'),
                )
                catalog_dirty = True
            elif action_type == 'browser_write_request':
                socketio.emit(
                    'browser_write_request',
                    {
                        'success': True,
                        'channel_id': channel_id,
                        'request_id': action.get('request_id'),
                        'data': action.get('data', []),
                    },
                    namespace='/serial',
                    room=action.get('owner_sid'),
                )
        if catalog_dirty:
            emit_shared_channels()

    def stop_relay_after_error(relay_id, error):
        stopped, actions, _stop_error = shared_serial_hub.stop_relay(relay_id, reason=error)
        if not stopped:
            return
        apply_serial_actions(actions)
        emit_serial_relays()
        emit_shared_channels()
        for channel_id in (stopped.get('channel_a'), stopped.get('channel_b')):
            if channel_id:
                emit_channel_state(channel_id)
        socketio.emit(
            'relay_error',
            {'success': False, 'relay_id': relay_id, 'error': error},
            namespace='/serial',
        )

    def forward_relay_rx(source_channel_id, data_bytes):
        relay_info = shared_serial_hub.get_relay_target(source_channel_id)
        if not relay_info or not data_bytes:
            return

        relay_id = relay_info['relay_id']
        target = relay_info['target_channel']
        target_id = target['channel_id']
        actor = f"relay:{source_channel_id}"
        if target['source_type'] == SOURCE_SERVER_PYSERIAL:
            bytes_written = serial_manager.write_data(target_id, data_bytes)
            if bytes_written < 0:
                stop_relay_after_error(relay_id, 'relay_target_write_failed')
                return
            entry = shared_serial_hub.append_tx_entry(target_id, data_bytes, actor=actor)
            emit_serial_entry(entry)
            return

        if target['source_type'] == SOURCE_BROWSER_SERIAL:
            action, error = shared_serial_hub.build_browser_write_request(
                channel_id=target_id,
                requester_sid=f"relay:{relay_id}",
                data=data_bytes,
                actor=actor,
            )
            if error or not action:
                if error not in ('channel_not_active',):
                    stop_relay_after_error(relay_id, error or 'relay_target_write_failed')
                return
            apply_serial_actions([action])
            return

        stop_relay_after_error(relay_id, 'relay_target_type_unsupported')

    socketio.serial_action_runner = apply_serial_actions
    socketio.serial_emit_shared_channels = emit_shared_channels
    socketio.serial_emit_channel_state = emit_channel_state
    socketio.serial_emit_relays = emit_serial_relays

    @socketio.on('connect', namespace='/serial')
    def handle_connect():
        if not session.get('logged_in'):
            app_logger.warning('[Serial WebSocket] Rejecting unauthorized socket connection: %s', request.sid)
            return False
        app_logger.info('[Serial WebSocket] 客户端连接: %s', request.sid)
        emit('connected', {'client_id': request.sid})
        emit('shared_channels', {'success': True, 'channels': shared_serial_hub.list_channels()})
        emit('serial_relays', {'success': True, 'relays': shared_serial_hub.list_relays()})
        return True

    @socketio.on('disconnect', namespace='/serial')
    def handle_disconnect():
        app_logger.info('[Serial WebSocket] 客户端断开: %s', request.sid)
        failed_writes = shared_serial_hub.fail_browser_writes_for_owner(request.sid)
        changed_channels, actions = shared_serial_hub.handle_socket_disconnect(request.sid)
        for failed in failed_writes:
            requester_sid = failed.get('requester_sid') or ''
            if requester_sid.startswith('relay:'):
                continue
            socketio.emit(
                'data_written',
                {
                    'success': False,
                    'port_id': failed.get('channel_id'),
                    'channel_id': failed.get('channel_id'),
                    'bytes_written': failed.get('bytes_written', 0),
                    'error': failed.get('error', 'owner_disconnected'),
                },
                namespace='/serial',
                room=requester_sid,
            )
        apply_serial_actions(actions)
        if changed_channels or failed_writes:
            emit_shared_channels()
            for channel in changed_channels:
                emit_channel_state(channel['channel_id'])
        emit_serial_relays()

    @socketio.on('list_ports', namespace='/serial')
    def handle_list_ports():
        try:
            ports = serial_manager.list_available_ports()
            emit('ports_list', {'success': True, 'ports': ports})
        except Exception as e:
            emit('ports_list', {'success': False, 'error': str(e)})

    @socketio.on('list_channels', namespace='/serial')
    def handle_list_channels():
        emit('shared_channels', {'success': True, 'channels': shared_serial_hub.list_channels()})

    @socketio.on('list_relays', namespace='/serial')
    def handle_list_relays():
        emit('serial_relays', {'success': True, 'relays': shared_serial_hub.list_relays()})

    @socketio.on('start_relay', namespace='/serial')
    def handle_start_relay(data):
        relay, actions, error = shared_serial_hub.start_relay(
            channel_a=(data.get('channel_a') or '').strip(),
            channel_b=(data.get('channel_b') or '').strip(),
            started_by=request.sid,
        )
        if error or not relay:
            emit('relay_started', {'success': False, 'error': error or 'relay_start_failed'})
            return
        apply_serial_actions(actions)
        emit('relay_started', {'success': True, 'relay': relay})
        emit_serial_relays()
        emit_shared_channels()
        emit_channel_state(relay['channel_a'])
        emit_channel_state(relay['channel_b'])

    @socketio.on('stop_relay', namespace='/serial')
    def handle_stop_relay(data):
        relay, actions, error = shared_serial_hub.stop_relay(
            relay_id=(data.get('relay_id') or '').strip(),
            reason='manual',
        )
        if error or not relay:
            emit('relay_stopped', {'success': False, 'error': error or 'relay_stop_failed'})
            return
        apply_serial_actions(actions)
        emit('relay_stopped', {'success': True, 'relay': relay})
        emit_serial_relays()
        emit_shared_channels()
        emit_channel_state(relay['channel_a'])
        emit_channel_state(relay['channel_b'])

    @socketio.on('register_browser_port', namespace='/serial')
    def handle_register_browser_port(data):
        try:
            config = {
                'baudrate': int(data.get('baudrate', 9600)),
                'bytesize': int(data.get('bytesize', 8)),
                'parity': data.get('parity', 'N'),
                'stopbits': int(data.get('stopbits', 1)),
            }
            channel = shared_serial_hub.register_browser_channel(
                owner_sid=request.sid,
                display_name=data.get('display_name', ''),
                config=config,
                browser_port=data.get('browser_port') or {},
            )
            emit('browser_port_registered', {'success': True, 'channel': channel})
            emit_shared_channels()
        except Exception as e:
            emit('browser_port_registered', {'success': False, 'error': str(e)})

    @socketio.on('unregister_browser_port', namespace='/serial')
    def handle_unregister_browser_port(data):
        try:
            channel_id = data.get('channel_id') or data.get('port_id')
            channel, actions = shared_serial_hub.unregister_browser_channel(request.sid, channel_id)
            if not channel:
                emit('browser_port_unregistered', {'success': False, 'error': '共享串口不存在'})
                return
            apply_serial_actions(actions)
            emit('browser_port_unregistered', {'success': True, 'channel_id': channel_id})
            emit_shared_channels()
            emit_serial_relays()
        except Exception as e:
            emit('browser_port_unregistered', {'success': False, 'error': str(e)})

    @socketio.on('open_port', namespace='/serial')
    def handle_open_port(data):
        try:
            channel_id = (data.get('channel_id') or data.get('port_id') or '').strip()
            if not channel_id:
                device = (data.get('device') or '').strip()
                if not device:
                    emit('port_opened', {'success': False, 'error': '缺少串口设备信息'})
                    return
                config = {
                    'baudrate': int(data.get('baudrate', 9600)),
                    'bytesize': int(data.get('bytesize', 8)),
                    'parity': data.get('parity', 'N'),
                    'stopbits': int(data.get('stopbits', 1)),
                }
                channel_info, _created = shared_serial_hub.ensure_server_channel(
                    device=device,
                    config=config,
                    display_name=data.get('display_name') or device,
                )
                channel_id = channel_info['channel_id']

            channel, actions, error = shared_serial_hub.attach_client(channel_id, request.sid)
            if error or not channel:
                emit('port_opened', {'success': False, 'port_id': channel_id, 'error': error or '打开共享串口失败'})
                return

            join_room(channel_room(channel_id))
            apply_serial_actions(actions)
            channel = shared_serial_hub.get_channel(channel_id) or channel
            emit(
                'port_opened',
                {
                    'success': True,
                    'port_id': channel_id,
                    'channel': channel,
                    'port_info': channel,
                },
            )
            emit_channel_state(channel_id)
            emit_shared_channels()
        except Exception as e:
            app_logger.error('[错误] 打开共享串口失败: %s', e)
            emit('port_opened', {'success': False, 'error': str(e)})

    @socketio.on('close_port', namespace='/serial')
    def handle_close_port(data):
        try:
            channel_id = (data.get('channel_id') or data.get('port_id') or '').strip()
            channel, actions = shared_serial_hub.detach_client(channel_id, request.sid)
            leave_room(channel_room(channel_id))
            apply_serial_actions(actions)
            emit(
                'port_closed',
                {
                    'success': True,
                    'port_id': channel_id,
                    'channel': channel,
                },
            )
            emit_channel_state(channel_id)
            emit_shared_channels()
        except Exception as e:
            app_logger.error('[错误] 关闭共享串口失败: %s', e)
            emit('port_closed', {'success': False, 'error': str(e)})

    @socketio.on('write_data', namespace='/serial')
    def handle_write_data(data):
        try:
            channel_id = (data.get('channel_id') or data.get('port_id') or '').strip()
            if not shared_serial_hub.is_client_attached(channel_id, request.sid):
                emit('data_written', {'success': False, 'port_id': channel_id, 'error': '当前客户端未连接此串口'})
                return

            channel = shared_serial_hub.get_channel(channel_id)
            if not channel:
                emit('data_written', {'success': False, 'port_id': channel_id, 'error': '共享串口不存在'})
                return

            data_bytes = bytes(data.get('data', []))
            if channel['source_type'] == SOURCE_SERVER_PYSERIAL:
                bytes_written = serial_manager.write_data(channel_id, data_bytes)
                if bytes_written >= 0:
                    entry = shared_serial_hub.append_tx_entry(channel_id, data_bytes, actor=None)
                    emit(
                        'data_written',
                        {
                            'success': True,
                            'port_id': channel_id,
                            'channel_id': channel_id,
                            'bytes_written': bytes_written,
                        },
                    )
                    emit_serial_entry(entry)
                else:
                    emit('data_written', {'success': False, 'port_id': channel_id, 'error': '写入数据失败'})
            elif channel['source_type'] == SOURCE_BROWSER_SERIAL:
                action, error = shared_serial_hub.build_browser_write_request(
                    channel_id=channel_id,
                    requester_sid=request.sid,
                    data=data_bytes,
                    actor=None,
                )
                if error or not action:
                    emit('data_written', {'success': False, 'port_id': channel_id, 'error': error or '浏览器串口未激活'})
                    return
                apply_serial_actions([action])
            else:
                emit('data_written', {'success': False, 'port_id': channel_id, 'error': '未知串口类型'})
        except Exception as e:
            app_logger.error('[错误] 写入共享串口失败: %s', e)
            emit('data_written', {'success': False, 'error': str(e)})

    @socketio.on('get_port_info', namespace='/serial')
    def handle_get_port_info(data):
        try:
            channel_id = (data.get('channel_id') or data.get('port_id') or '').strip()
            channel = shared_serial_hub.get_channel(channel_id)
            if channel:
                emit(
                    'port_info',
                    {
                        'success': True,
                        'port_id': channel_id,
                        'channel': channel,
                        'port_info': channel,
                    },
                )
            else:
                emit('port_info', {'success': False, 'port_id': channel_id, 'error': '共享串口不存在'})
        except Exception as e:
            emit('port_info', {'success': False, 'error': str(e)})

    @socketio.on('browser_channel_ready', namespace='/serial')
    def handle_browser_channel_ready(data):
        channel_id = (data.get('channel_id') or '').strip()
        channel = shared_serial_hub.mark_browser_channel_ready(
            owner_sid=request.sid,
            channel_id=channel_id,
            active=bool(data.get('active', False)),
            error=(data.get('error') or '').strip() or None,
        )
        if channel:
            if not channel.get('state') == STATE_ACTIVE and channel.get('last_error'):
                stopped_relays, actions = shared_serial_hub.stop_relays_for_channel(
                    channel_id,
                    'browser_activation_failed',
                )
                if stopped_relays:
                    apply_serial_actions(actions)
                    emit_serial_relays()
            emit_channel_state(channel_id)
            emit_shared_channels()

    @socketio.on('browser_port_data', namespace='/serial')
    def handle_browser_port_data(data):
        channel_id = (data.get('channel_id') or '').strip()
        if not shared_serial_hub.is_browser_owner(channel_id, request.sid):
            return
        data_bytes = bytes(data.get('data', []))
        entry = shared_serial_hub.append_rx_entry(channel_id, data_bytes)
        emit_serial_entry(entry)
        forward_relay_rx(channel_id, data_bytes)

    @socketio.on('browser_port_tx', namespace='/serial')
    def handle_browser_port_tx(data):
        channel_id = (data.get('channel_id') or '').strip()
        if not shared_serial_hub.is_browser_owner(channel_id, request.sid):
            return
        entry = shared_serial_hub.append_tx_entry(channel_id, bytes(data.get('data', [])), actor='owner')
        emit_serial_entry(entry)

    @socketio.on('browser_write_result', namespace='/serial')
    def handle_browser_write_result(data):
        ack, entry, error = shared_serial_hub.complete_browser_write(
            owner_sid=request.sid,
            request_id=(data.get('request_id') or '').strip(),
            success=bool(data.get('success', False)),
            error=(data.get('error') or '').strip() or None,
        )
        if error or not ack:
            return
        requester_sid = ack.get('requester_sid') or ''
        if requester_sid.startswith('relay:') and not ack['success']:
            stop_relay_after_error(requester_sid.split(':', 1)[1], ack.get('error') or 'relay_target_write_failed')
        if requester_sid and not requester_sid.startswith('relay:'):
            socketio.emit(
                'data_written',
                {
                    'success': ack['success'],
                    'port_id': ack['channel_id'],
                    'channel_id': ack['channel_id'],
                    'bytes_written': ack.get('bytes_written', 0),
                    'error': ack.get('error', ''),
                },
                namespace='/serial',
                room=requester_sid,
            )
        if entry:
            emit_serial_entry(entry)


LOCAL_AI_CONFIG_KEYS = (
    'LOCAL_AI_API_BASE_URL',
    'LOCAL_AI_API_MODEL',
    'LOCAL_AI_EMBED_API_BASE_URL',
    'LOCAL_AI_EMBED_MODEL',
    'LOCAL_AI_EMBED_API_KEY',
    'LOCAL_AI_EMBED_QUERY_INSTRUCTION',
    'LOCAL_AI_EMBED_BATCH_SIZE',
    'LOCAL_AI_SKILLS_DIR',
    'LOCAL_AI_KB_STORAGE_DIR',
    'LOCAL_AI_MODELS_DIR',
    'LOCAL_AI_HF_HOME',
    'LOCAL_AI_APPEND_SKILLS',
    'LOCAL_AI_DEVICE',
    'LOCAL_AI_TORCH_DTYPE',
    'LOCAL_AI_MAX_NEW_TOKENS',
    'LOCAL_AI_DRAWIO_MAX_NEW_TOKENS',
    'LOCAL_AI_DRAWIO_OUTPUT',
    'LOCAL_AI_TEMPERATURE',
    'LOCAL_AI_TOP_P',
    'LOCAL_AI_LLAMA_CTX',
    'LOCAL_AI_LLAMA_GPU_LAYERS',
    'LOCAL_AI_PROMPT_CONTEXT_CAP',
    'LOCAL_AI_USE_MCP_BRIDGE',
)

def local_ai_settings_dict_from_ini(ini_config=None):
    """解析 [local_ai] 为字典（GUI / read_runtime_settings 与 Flask 共用逻辑）。"""
    from .local_ai_paths import (
        default_knowledge_storage_dir,
        default_hf_home,
        default_models_dir,
        default_skills_dir,
        project_base_dir,
        resolve_project_path,
    )

    base = project_base_dir()
    d = {
        'LOCAL_AI_API_BASE_URL': 'http://127.0.0.1:1234/v1',
        'LOCAL_AI_API_MODEL': '',
        'LOCAL_AI_EMBED_API_BASE_URL': 'http://127.0.0.1:1234/v1',
        'LOCAL_AI_EMBED_MODEL': '',
        'LOCAL_AI_EMBED_API_KEY': 'lm-studio',
        'LOCAL_AI_EMBED_QUERY_INSTRUCTION': (
            'Represent this query for retrieving relevant passages from the local knowledge base.'
        ),
        'LOCAL_AI_EMBED_BATCH_SIZE': 16,
        'LOCAL_AI_SKILLS_DIR': default_skills_dir(),
        'LOCAL_AI_KB_STORAGE_DIR': default_knowledge_storage_dir(),
        'LOCAL_AI_MODELS_DIR': default_models_dir(),
        'LOCAL_AI_HF_HOME': default_hf_home(),
        'LOCAL_AI_APPEND_SKILLS': True,
        'LOCAL_AI_DEVICE': 'auto',
        'LOCAL_AI_TORCH_DTYPE': 'bfloat16',
        'LOCAL_AI_MAX_NEW_TOKENS': 2048,
        'LOCAL_AI_DRAWIO_MAX_NEW_TOKENS': 8192,
        'LOCAL_AI_DRAWIO_OUTPUT': 'text_dsl',
        'LOCAL_AI_TEMPERATURE': 0.7,
        'LOCAL_AI_TOP_P': 0.95,
        'LOCAL_AI_LLAMA_CTX': 4096,
        'LOCAL_AI_LLAMA_GPU_LAYERS': -1,
        'LOCAL_AI_PROMPT_CONTEXT_CAP': 4096,
        'LOCAL_AI_USE_MCP_BRIDGE': True,
    }
    if ini_config and ini_config.has_section('local_ai'):
        la = ini_config['local_ai']
        if (la.get('api_base_url') or '').strip():
            d['LOCAL_AI_API_BASE_URL'] = la.get('api_base_url').strip()
        if la.get('api_model') is not None:
            d['LOCAL_AI_API_MODEL'] = (la.get('api_model') or '').strip()
        if (la.get('embed_api_base_url') or '').strip():
            d['LOCAL_AI_EMBED_API_BASE_URL'] = la.get('embed_api_base_url').strip()
        else:
            d['LOCAL_AI_EMBED_API_BASE_URL'] = d['LOCAL_AI_API_BASE_URL']
        if la.get('embed_model') is not None:
            d['LOCAL_AI_EMBED_MODEL'] = (la.get('embed_model') or '').strip()
        if la.get('embed_api_key') is not None:
            d['LOCAL_AI_EMBED_API_KEY'] = (la.get('embed_api_key') or '').strip() or 'lm-studio'
        if la.get('embed_query_instruction') is not None:
            d['LOCAL_AI_EMBED_QUERY_INSTRUCTION'] = (
                la.get('embed_query_instruction') or d['LOCAL_AI_EMBED_QUERY_INSTRUCTION']
            ).strip()
        try:
            d['LOCAL_AI_EMBED_BATCH_SIZE'] = max(1, int(la.get('embed_batch_size', '16')))
        except ValueError:
            pass
        if (la.get('skills_dir') or '').strip():
            d['LOCAL_AI_SKILLS_DIR'] = resolve_project_path(la.get('skills_dir'), base)
        if (la.get('knowledge_storage_dir') or '').strip():
            d['LOCAL_AI_KB_STORAGE_DIR'] = resolve_project_path(la.get('knowledge_storage_dir'), base)
        if (la.get('models_dir') or '').strip():
            d['LOCAL_AI_MODELS_DIR'] = resolve_project_path(la.get('models_dir'), base)
        if (la.get('hf_home') or '').strip():
            d['LOCAL_AI_HF_HOME'] = resolve_project_path(la.get('hf_home'), base)
        if (la.get('append_skills') or '').strip():
            d['LOCAL_AI_APPEND_SKILLS'] = la.get('append_skills', 'true').strip().lower() in (
                '1',
                'true',
                'yes',
                'on',
            )
        if (la.get('device') or '').strip():
            d['LOCAL_AI_DEVICE'] = la.get('device').strip()
        if (la.get('torch_dtype') or '').strip():
            d['LOCAL_AI_TORCH_DTYPE'] = la.get('torch_dtype').strip()
        try:
            d['LOCAL_AI_MAX_NEW_TOKENS'] = int(la.get('max_new_tokens', '2048'))
        except ValueError:
            pass
        try:
            d['LOCAL_AI_DRAWIO_MAX_NEW_TOKENS'] = int(la.get('drawio_max_new_tokens', '8192'))
        except ValueError:
            pass
        if (la.get('drawio_output') or '').strip():
            _dout = la.get('drawio_output', 'text_dsl').strip().lower()
            if _dout in ('text_dsl', 'xml'):
                d['LOCAL_AI_DRAWIO_OUTPUT'] = _dout
        try:
            d['LOCAL_AI_LLAMA_CTX'] = int(la.get('llama_ctx', '4096'))
        except ValueError:
            pass
        try:
            raw_pcap = (la.get('prompt_context_cap') or '4096').strip().lower()
            if raw_pcap in ('0', 'none', 'off', ''):
                d['LOCAL_AI_PROMPT_CONTEXT_CAP'] = 0
            else:
                d['LOCAL_AI_PROMPT_CONTEXT_CAP'] = int(raw_pcap or '4096')
        except ValueError:
            pass
        try:
            d['LOCAL_AI_LLAMA_GPU_LAYERS'] = int(la.get('llama_gpu_layers', '-1'))
        except ValueError:
            pass
        try:
            d['LOCAL_AI_TEMPERATURE'] = float(la.get('temperature', '0.7'))
        except ValueError:
            pass
        try:
            d['LOCAL_AI_TOP_P'] = float(la.get('top_p', '0.95'))
        except ValueError:
            pass
        if (la.get('use_mcp_bridge') or '').strip():
            d['LOCAL_AI_USE_MCP_BRIDGE'] = la.get('use_mcp_bridge', 'false').strip().lower() in (
                '1',
                'true',
                'yes',
                'on',
            )
    return d


def _append_local_ai_to_settings_data(settings_data, ini_config=None):
    settings_data.update(local_ai_settings_dict_from_ini(ini_config))


def _write_local_ai_section_to_config(config, settings_data):
    """把 settings_data 中的 LOCAL_AI_* 写入 configparser 的 [local_ai]（路径尽量存相对项目根）。"""
    from .local_ai_paths import project_base_dir

    base = project_base_dir()

    def _rel(p):
        if not p:
            return ''
        try:
            rel = os.path.relpath(str(p), base)
            if not rel.startswith('..'):
                return rel.replace('\\', '/')
        except ValueError:
            pass
        return os.path.normpath(str(p)).replace('\\', '/')

    if not config.has_section('local_ai'):
        config.add_section('local_ai')
    la = config['local_ai']
    la['api_base_url'] = str(settings_data.get('LOCAL_AI_API_BASE_URL', '') or '')
    la['api_model'] = str(settings_data.get('LOCAL_AI_API_MODEL', '') or '')
    la['embed_api_base_url'] = str(
        settings_data.get('LOCAL_AI_EMBED_API_BASE_URL', settings_data.get('LOCAL_AI_API_BASE_URL', '')) or ''
    )
    la['embed_model'] = str(settings_data.get('LOCAL_AI_EMBED_MODEL', '') or '')
    la['embed_api_key'] = str(settings_data.get('LOCAL_AI_EMBED_API_KEY', 'lm-studio') or 'lm-studio')
    la['embed_query_instruction'] = str(
        settings_data.get(
            'LOCAL_AI_EMBED_QUERY_INSTRUCTION',
            'Represent this query for retrieving relevant passages from the local knowledge base.',
        )
        or ''
    )
    la['embed_batch_size'] = str(int(settings_data.get('LOCAL_AI_EMBED_BATCH_SIZE', 16) or 16))
    la['skills_dir'] = _rel(settings_data.get('LOCAL_AI_SKILLS_DIR', '') or '')
    la['knowledge_storage_dir'] = _rel(settings_data.get('LOCAL_AI_KB_STORAGE_DIR', '') or '')
    la['models_dir'] = _rel(settings_data.get('LOCAL_AI_MODELS_DIR', '') or '')
    la['hf_home'] = _rel(settings_data.get('LOCAL_AI_HF_HOME', '') or '')
    la['append_skills'] = str(bool(settings_data.get('LOCAL_AI_APPEND_SKILLS', True))).lower()
    la['device'] = str(settings_data.get('LOCAL_AI_DEVICE', 'auto') or 'auto')
    la['torch_dtype'] = str(settings_data.get('LOCAL_AI_TORCH_DTYPE', 'bfloat16') or 'bfloat16')
    la['max_new_tokens'] = str(int(settings_data.get('LOCAL_AI_MAX_NEW_TOKENS', 2048) or 2048))
    la['drawio_max_new_tokens'] = str(int(settings_data.get('LOCAL_AI_DRAWIO_MAX_NEW_TOKENS', 8192) or 8192))
    _dout_w = str(settings_data.get('LOCAL_AI_DRAWIO_OUTPUT', 'text_dsl') or 'text_dsl').strip().lower()
    if _dout_w not in ('text_dsl', 'xml'):
        _dout_w = 'text_dsl'
    la['drawio_output'] = _dout_w
    la['llama_ctx'] = str(int(settings_data.get('LOCAL_AI_LLAMA_CTX', 4096) or 4096))
    _pcap_w = settings_data.get('LOCAL_AI_PROMPT_CONTEXT_CAP', 4096)
    la['prompt_context_cap'] = str(int(4096 if _pcap_w is None else _pcap_w))
    la['llama_gpu_layers'] = str(int(settings_data.get('LOCAL_AI_LLAMA_GPU_LAYERS', -1) or -1))
    la['temperature'] = str(float(settings_data.get('LOCAL_AI_TEMPERATURE', 0.7) or 0.7))
    la['top_p'] = str(float(settings_data.get('LOCAL_AI_TOP_P', 0.95) or 0.95))
    la['use_mcp_bridge'] = str(bool(settings_data.get('LOCAL_AI_USE_MCP_BRIDGE', True))).lower()


def apply_local_ai_config(app, ini_config=None):
    """本地 AI 默认项 + 可选 [local_ai] 段覆盖。Skill 与模型默认目录为项目下 AI/skills、AI/models。"""
    d = local_ai_settings_dict_from_ini(ini_config)
    for k, v in d.items():
        app.config[k] = v


def load_or_create_config(app, *, production=False):
    """加载或创建配置文件"""
    config_file = app.config['CONFIG_FILE']
    config = configparser.ConfigParser()

    config_exists = os.path.exists(config_file)
    if config_exists:
        try:
            config.read(config_file, encoding='utf-8')
        except (configparser.Error, UnicodeError):
            if production:
                raise RuntimeError('Invalid production configuration') from None
            raise
    if production and 'settings' not in config:
        raise RuntimeError('Production requires a configuration file with a settings section')

    if config_exists:
        if 'settings' in config:
            settings = config['settings']
            root_dir = settings.get('root_dir', app.config['DEFAULT_ROOT_DIR'])
            pcb_assembly_dir = settings.get('pcb_assembly_dir', default_pcb_assembly_dir(root_dir))
            try:
                password = settings.get('password', '' if production else 'password')
                admin_password = settings.get('admin_password', '' if production else 'admin123')
            except configparser.Error:
                if production:
                    raise RuntimeError('Invalid production credentials configuration') from None
                raise
            close_to_tray = settings.get('close_to_tray', 'false').lower() == 'true'  # 关闭到托盘
            port = int(settings.get('port', '5000'))  # 服务器端口
            git_enabled = settings.get('git_enabled', 'false').lower() == 'true'  # Git功能开关
            git_workdir = settings.get('git_workdir', '')  # Git工作目录
            git_external_app_path = settings.get('git_external_app_path', '')  # Git外部软件路径（如VSCode）
            max_upload_size_mb = normalize_max_upload_size_mb(
                settings.get('max_upload_size', DEFAULT_MAX_UPLOAD_SIZE_MB)
            )
            topdown_score_soft_cap = normalize_topdown_score_soft_cap(
                settings.get('topdown_score_soft_cap', DEFAULT_TOPDOWN_SCORE_SOFT_CAP)
            )
            remote_serial_enabled = settings.get('remote_serial_enabled', 'false').lower() == 'true'
            remote_serial_https_mode = normalize_remote_serial_https_mode(
                settings.get('remote_serial_https_mode', REMOTE_SERIAL_HTTPS_MODE_FULL)
            )
            serial_https_port = normalize_serial_https_port(
                settings.get('serial_https_port', default_serial_https_port(port)),
                main_port=port,
            )
            https_cert_file = settings.get('https_cert_file', '').strip()
            https_key_file = settings.get('https_key_file', '').strip()
            log_level_raw = (settings.get('log_level', 'INFO') or 'INFO').strip()
            app.config['LOG_LEVEL'] = (log_level_raw or 'INFO').upper()

            # 保存配置到app中（即使路径不存在也保留用户设置）
            app.config['ROOT_DIR'] = os.path.normpath(root_dir) if root_dir else app.config['DEFAULT_ROOT_DIR']
            app.config['PCB_ASSEMBLY_DIR'] = os.path.normpath(pcb_assembly_dir)
            app.config['DATA_DIR'] = resolve_path(settings.get('data_dir', 'data'), project_base_dir())
            app.config['LOG_DIR'] = resolve_path(settings.get('log_dir', 'logs'), project_base_dir())
            app.config['PASSWORD'] = password
            app.config['ADMIN_PASSWORD'] = admin_password
            app.config['CLOSE_TO_TRAY'] = close_to_tray
            app.config['PORT'] = port
            app.config['GIT_ENABLED'] = git_enabled
            app.config['GIT_WORKDIR'] = os.path.normpath(git_workdir) if git_workdir else ''
            app.config['GIT_EXTERNAL_APP_PATH'] = git_external_app_path if git_external_app_path else ''
            apply_upload_size_config(app, max_upload_size_mb)
            app.config['TOPDOWN_SCORE_SOFT_CAP'] = topdown_score_soft_cap
            app.config['REMOTE_SERIAL_ENABLED'] = remote_serial_enabled
            app.config['REMOTE_SERIAL_HTTPS_MODE'] = remote_serial_https_mode
            app.config['SERIAL_HTTPS_PORT'] = serial_https_port
            app.config['HTTPS_CERT_FILE'] = https_cert_file
            app.config['HTTPS_KEY_FILE'] = https_key_file
            apply_local_ai_config(app, config)
            apply_speech_config(app, config)
            apply_log_level_from_sources(ini_level=app.config['LOG_LEVEL'], app_debug=app.debug)

            # 检查路径是否有效（仅警告，不修改配置）
            if not os.path.isdir(app.config['ROOT_DIR']):
                app_logger.warning("[警告] 配置的根目录 '%s' 不存在或无效", app.config['ROOT_DIR'])
                app_logger.warning("  请通过设置界面修改根目录，或手动创建该目录")

            app_logger.info("[OK] 配置已加载: 根目录=%s, 密码长度=%s, 管理员密码已设置", app.config['ROOT_DIR'], len(password))
            app_logger.info("[配置] Git功能开关: %s (从配置文件读取: %s)", git_enabled, settings.get('git_enabled', 'false'))
            app_logger.info("[配置] Git工作目录: %s", app.config['GIT_WORKDIR'] if app.config['GIT_WORKDIR'] else '未设置')
            app_logger.info(
                "[配置] 远程串口: %s, HTTPS模式: %s, HTTPS端口: %s, HTTPS证书已配置: %s",
                remote_serial_enabled,
                remote_serial_https_mode,
                serial_https_port,
                bool(https_cert_file and https_key_file),
            )
        else:
            # 配置文件格式错误，使用默认值并保存
            app_logger.warning("[警告] 配置文件格式错误，使用默认配置")
            app.config['ROOT_DIR'] = app.config['DEFAULT_ROOT_DIR']
            app.config['PCB_ASSEMBLY_DIR'] = default_pcb_assembly_dir(app.config['ROOT_DIR'])
            app.config['DATA_DIR'] = get_data_dir(config_file=config_file, create=False)
            app.config['LOG_DIR'] = get_runtime_logs_dir(config_file=config_file, create=False)
            app.config['PASSWORD'] = 'password'
            app.config['ADMIN_PASSWORD'] = 'admin123'
            app.config['CLOSE_TO_TRAY'] = False
            app.config['PORT'] = 5000
            app.config['GIT_ENABLED'] = False
            app.config['GIT_WORKDIR'] = ''
            apply_upload_size_config(app)
            app.config['TOPDOWN_SCORE_SOFT_CAP'] = DEFAULT_TOPDOWN_SCORE_SOFT_CAP
            app.config['REMOTE_SERIAL_ENABLED'] = False
            app.config['REMOTE_SERIAL_HTTPS_MODE'] = REMOTE_SERIAL_HTTPS_MODE_FULL
            app.config['SERIAL_HTTPS_PORT'] = default_serial_https_port(app.config['PORT'])
            app.config['HTTPS_CERT_FILE'] = ''
            app.config['HTTPS_KEY_FILE'] = ''
            app.config['LOG_LEVEL'] = 'INFO'
            apply_local_ai_config(app, config)
            apply_speech_config(app, config)
            apply_log_level_from_sources(ini_level='INFO', app_debug=app.debug)
            save_config(app)
    else:
        # 配置文件不存在，创建默认配置
        app_logger.info("配置文件不存在，创建默认配置")
        app.config['ROOT_DIR'] = app.config['DEFAULT_ROOT_DIR']
        app.config['PCB_ASSEMBLY_DIR'] = default_pcb_assembly_dir(app.config['ROOT_DIR'])
        app.config['DATA_DIR'] = get_data_dir(config_file=config_file, create=False)
        app.config['LOG_DIR'] = get_runtime_logs_dir(config_file=config_file, create=False)
        app.config['PASSWORD'] = 'password'
        app.config['ADMIN_PASSWORD'] = 'admin123'
        app.config['CLOSE_TO_TRAY'] = False
        app.config['PORT'] = 5000
        app.config['GIT_ENABLED'] = False
        app.config['GIT_WORKDIR'] = ''
        apply_upload_size_config(app)
        app.config['TOPDOWN_SCORE_SOFT_CAP'] = DEFAULT_TOPDOWN_SCORE_SOFT_CAP
        app.config['REMOTE_SERIAL_ENABLED'] = False
        app.config['REMOTE_SERIAL_HTTPS_MODE'] = REMOTE_SERIAL_HTTPS_MODE_FULL
        app.config['SERIAL_HTTPS_PORT'] = default_serial_https_port(app.config['PORT'])
        app.config['HTTPS_CERT_FILE'] = ''
        app.config['HTTPS_KEY_FILE'] = ''
        app.config['LOG_LEVEL'] = 'INFO'
        apply_local_ai_config(app, None)
        apply_speech_config(app, None)
        apply_log_level_from_sources(ini_level='INFO', app_debug=app.debug)
        save_config(app)


def read_runtime_settings(create_if_missing=True, config_file=None):
    """
    轻量读取运行配置，避免仅为读取配置而初始化 Flask/SocketIO。
    返回结构与 app.config 关键字段保持一致。
    """
    default_root_dir = os.path.expanduser("~")
    config_file = config_file or get_config_path()
    config = configparser.ConfigParser()
    settings_data = {
        'CONFIG_FILE': config_file,
        'ROOT_DIR': default_root_dir,
        'PCB_ASSEMBLY_DIR': default_pcb_assembly_dir(default_root_dir),
        'DATA_DIR': get_data_dir(config_file=config_file, create=False),
        'LOG_DIR': get_runtime_logs_dir(config_file=config_file, create=False),
        'PASSWORD': 'password',
        'ADMIN_PASSWORD': 'admin123',
        'CLOSE_TO_TRAY': False,
        'PORT': 5000,
        'GIT_ENABLED': False,
        'GIT_WORKDIR': '',
        'GIT_EXTERNAL_APP_PATH': '',
        'MAX_UPLOAD_SIZE_MB': DEFAULT_MAX_UPLOAD_SIZE_MB,
        'TOPDOWN_SCORE_SOFT_CAP': DEFAULT_TOPDOWN_SCORE_SOFT_CAP,
        'REMOTE_SERIAL_ENABLED': False,
        'REMOTE_SERIAL_HTTPS_MODE': REMOTE_SERIAL_HTTPS_MODE_FULL,
        'SERIAL_HTTPS_PORT': default_serial_https_port(5000),
        'HTTPS_CERT_FILE': '',
        'HTTPS_KEY_FILE': '',
        'LOG_LEVEL': 'INFO',
    }

    config_read_from_disk = False
    if os.path.exists(config_file):
        config.read(config_file, encoding='utf-8')
        config_read_from_disk = True
        if 'settings' in config:
            settings = config['settings']
            root_dir = settings.get('root_dir', default_root_dir)
            settings_data['ROOT_DIR'] = os.path.normpath(root_dir) if root_dir else default_root_dir
            settings_data['PCB_ASSEMBLY_DIR'] = os.path.normpath(
                settings.get('pcb_assembly_dir', default_pcb_assembly_dir(settings_data['ROOT_DIR']))
            )
            settings_data['DATA_DIR'] = resolve_path(
                settings.get('data_dir', settings_data['DATA_DIR']),
                project_base_dir(),
            )
            settings_data['LOG_DIR'] = resolve_path(
                settings.get('log_dir', settings_data['LOG_DIR']),
                project_base_dir(),
            )
            settings_data['PASSWORD'] = settings.get('password', 'password')
            settings_data['ADMIN_PASSWORD'] = settings.get('admin_password', 'admin123')
            settings_data['CLOSE_TO_TRAY'] = settings.get('close_to_tray', 'false').lower() == 'true'
            try:
                settings_data['PORT'] = int(settings.get('port', '5000'))
            except ValueError:
                app_logger.warning("[警告] 配置文件中的端口无效，已回退到 5000")
                settings_data['PORT'] = 5000
            settings_data['GIT_ENABLED'] = settings.get('git_enabled', 'false').lower() == 'true'
            git_workdir = settings.get('git_workdir', '')
            settings_data['GIT_WORKDIR'] = os.path.normpath(git_workdir) if git_workdir else ''
            settings_data['GIT_EXTERNAL_APP_PATH'] = settings.get('git_external_app_path', '')
            settings_data['MAX_UPLOAD_SIZE_MB'] = normalize_max_upload_size_mb(
                settings.get('max_upload_size', DEFAULT_MAX_UPLOAD_SIZE_MB)
            )
            settings_data['TOPDOWN_SCORE_SOFT_CAP'] = normalize_topdown_score_soft_cap(
                settings.get('topdown_score_soft_cap', DEFAULT_TOPDOWN_SCORE_SOFT_CAP)
            )
            settings_data['REMOTE_SERIAL_ENABLED'] = settings.get('remote_serial_enabled', 'false').lower() == 'true'
            settings_data['REMOTE_SERIAL_HTTPS_MODE'] = normalize_remote_serial_https_mode(
                settings.get('remote_serial_https_mode', REMOTE_SERIAL_HTTPS_MODE_FULL)
            )
            settings_data['SERIAL_HTTPS_PORT'] = normalize_serial_https_port(
                settings.get('serial_https_port', default_serial_https_port(settings_data['PORT'])),
                main_port=settings_data['PORT'],
            )
            settings_data['HTTPS_CERT_FILE'] = settings.get('https_cert_file', '').strip()
            settings_data['HTTPS_KEY_FILE'] = settings.get('https_key_file', '').strip()
            settings_data['LOG_LEVEL'] = (
                (settings.get('log_level', 'INFO') or 'INFO').strip() or 'INFO'
            ).upper()
            _append_local_ai_to_settings_data(settings_data, config)
            append_speech_to_settings_data(settings_data, config)
            return settings_data
        app_logger.warning("[警告] 配置文件缺少 [settings] 段，使用默认配置")
    elif not create_if_missing:
        _append_local_ai_to_settings_data(settings_data, None)
        append_speech_to_settings_data(settings_data, None)
        return settings_data
    else:
        app_logger.info("配置文件不存在，创建默认配置")

    if config_read_from_disk:
        _append_local_ai_to_settings_data(settings_data, config)
        append_speech_to_settings_data(settings_data, config)
    else:
        _append_local_ai_to_settings_data(settings_data, None)
        append_speech_to_settings_data(settings_data, None)

    if create_if_missing:
        save_runtime_settings(settings_data, config_file=config_file)
    return settings_data


def save_runtime_settings(settings_data, config_file=None):
    """保存轻量配置字典到配置文件"""
    config_file = config_file or settings_data.get('CONFIG_FILE', get_config_path())
    existing_remote_serial_enabled = False
    existing_remote_serial_https_mode = REMOTE_SERIAL_HTTPS_MODE_FULL
    existing_serial_https_port = default_serial_https_port(settings_data.get('PORT', 5000))
    existing_https_cert_file = ''
    existing_https_key_file = ''
    existing_log_level = 'INFO'
    existing_max_upload_size_mb = DEFAULT_MAX_UPLOAD_SIZE_MB
    existing_topdown_score_soft_cap = DEFAULT_TOPDOWN_SCORE_SOFT_CAP
    existing_data_dir = get_data_dir(config_file=config_file, create=False)
    existing_log_dir = get_runtime_logs_dir(config_file=config_file, create=False)
    existing_pcb_assembly_dir = default_pcb_assembly_dir(settings_data.get('ROOT_DIR', os.path.expanduser("~")))
    if os.path.exists(config_file):
        existing_config = configparser.ConfigParser()
        existing_config.read(config_file, encoding='utf-8')
        if 'settings' in existing_config:
            existing_settings = existing_config['settings']
            existing_log_level = (existing_settings.get('log_level', 'INFO') or 'INFO').strip() or 'INFO'
            existing_max_upload_size_mb = normalize_max_upload_size_mb(
                existing_settings.get('max_upload_size', DEFAULT_MAX_UPLOAD_SIZE_MB)
            )
            existing_topdown_score_soft_cap = normalize_topdown_score_soft_cap(
                existing_settings.get('topdown_score_soft_cap', DEFAULT_TOPDOWN_SCORE_SOFT_CAP)
            )
            existing_remote_serial_enabled = existing_settings.get('remote_serial_enabled', 'false').lower() == 'true'
            existing_remote_serial_https_mode = normalize_remote_serial_https_mode(
                existing_settings.get('remote_serial_https_mode', REMOTE_SERIAL_HTTPS_MODE_FULL)
            )
            existing_serial_https_port = normalize_serial_https_port(
                existing_settings.get('serial_https_port', default_serial_https_port(settings_data.get('PORT', 5000))),
                main_port=settings_data.get('PORT', 5000),
            )
            existing_https_cert_file = existing_settings.get('https_cert_file', '').strip()
            existing_https_key_file = existing_settings.get('https_key_file', '').strip()
            existing_data_dir = resolve_path(existing_settings.get('data_dir', existing_data_dir), project_base_dir())
            existing_log_dir = resolve_path(existing_settings.get('log_dir', existing_log_dir), project_base_dir())
            existing_pcb_assembly_dir = existing_settings.get(
                'pcb_assembly_dir',
                default_pcb_assembly_dir(existing_settings.get('root_dir', settings_data.get('ROOT_DIR'))),
            )

    remote_serial_enabled_value = settings_data.get('REMOTE_SERIAL_ENABLED', existing_remote_serial_enabled)
    if isinstance(remote_serial_enabled_value, str):
        remote_serial_enabled = remote_serial_enabled_value.strip().lower() == 'true'
    else:
        remote_serial_enabled = bool(remote_serial_enabled_value)

    remote_serial_https_mode = normalize_remote_serial_https_mode(
        settings_data.get('REMOTE_SERIAL_HTTPS_MODE', existing_remote_serial_https_mode)
    )
    main_port = settings_data.get('PORT', 5000)
    serial_https_port = normalize_serial_https_port(
        settings_data.get('SERIAL_HTTPS_PORT', existing_serial_https_port),
        main_port=main_port,
    )
    https_cert_file = (settings_data.get('HTTPS_CERT_FILE', existing_https_cert_file) or '').strip()
    https_key_file = (settings_data.get('HTTPS_KEY_FILE', existing_https_key_file) or '').strip()
    data_dir = resolve_path(settings_data.get('DATA_DIR', existing_data_dir), project_base_dir())
    log_dir = resolve_path(settings_data.get('LOG_DIR', existing_log_dir), project_base_dir())
    pcb_assembly_dir = os.path.normpath(
        settings_data.get('PCB_ASSEMBLY_DIR', existing_pcb_assembly_dir)
        or default_pcb_assembly_dir(settings_data.get('ROOT_DIR'))
    )
    max_upload_size_mb = normalize_max_upload_size_mb(
        settings_data.get('MAX_UPLOAD_SIZE_MB', existing_max_upload_size_mb)
    )
    topdown_score_soft_cap = normalize_topdown_score_soft_cap(
        settings_data.get('TOPDOWN_SCORE_SOFT_CAP', existing_topdown_score_soft_cap)
    )

    config = configparser.ConfigParser()
    if os.path.exists(config_file):
        config.read(config_file, encoding='utf-8')
    config['settings'] = {
        'root_dir': settings_data.get('ROOT_DIR', os.path.expanduser("~")),
        'pcb_assembly_dir': pcb_assembly_dir,
        'data_dir': data_dir,
        'log_dir': log_dir,
        'password': settings_data.get('PASSWORD', 'password'),
        'admin_password': settings_data.get('ADMIN_PASSWORD', 'admin123'),
        'close_to_tray': str(settings_data.get('CLOSE_TO_TRAY', False)).lower(),
        'port': str(settings_data.get('PORT', 5000)),
        'git_enabled': str(settings_data.get('GIT_ENABLED', False)).lower(),
        'git_workdir': settings_data.get('GIT_WORKDIR', ''),
        'git_external_app_path': settings_data.get('GIT_EXTERNAL_APP_PATH', ''),
        'max_upload_size': str(max_upload_size_mb),
        'topdown_score_soft_cap': str(topdown_score_soft_cap),
        'remote_serial_enabled': str(remote_serial_enabled).lower(),
        'remote_serial_https_mode': remote_serial_https_mode,
        'serial_https_port': str(serial_https_port),
        'https_cert_file': https_cert_file,
        'https_key_file': https_key_file,
        'log_level': (settings_data.get('LOG_LEVEL') or existing_log_level or 'INFO').strip().lower(),
    }
    if any(k in settings_data for k in LOCAL_AI_CONFIG_KEYS):
        _write_local_ai_section_to_config(config, settings_data)
    if any(k in settings_data for k in SPEECH_CONFIG_KEYS):
        write_speech_section_to_config(config, settings_data)
    with open(config_file, 'w', encoding='utf-8') as f:
        config.write(f)


def save_config(app):
    """保存当前配置到文件"""
    la_defaults = local_ai_settings_dict_from_ini(None)
    settings_data = {
        'CONFIG_FILE': app.config['CONFIG_FILE'],
        'ROOT_DIR': app.config['ROOT_DIR'],
        'PCB_ASSEMBLY_DIR': app.config.get(
            'PCB_ASSEMBLY_DIR', default_pcb_assembly_dir(app.config['ROOT_DIR'])
        ),
        'DATA_DIR': app.config.get('DATA_DIR', get_data_dir(config_file=app.config['CONFIG_FILE'], create=False)),
        'LOG_DIR': app.config.get('LOG_DIR', get_runtime_logs_dir(config_file=app.config['CONFIG_FILE'], create=False)),
        'PASSWORD': app.config['PASSWORD'],
        'ADMIN_PASSWORD': app.config.get('ADMIN_PASSWORD', 'admin123'),
        'CLOSE_TO_TRAY': app.config.get('CLOSE_TO_TRAY', False),
        'PORT': app.config.get('PORT', 5000),
        'GIT_ENABLED': app.config.get('GIT_ENABLED', False),
        'GIT_WORKDIR': app.config.get('GIT_WORKDIR', ''),
        'GIT_EXTERNAL_APP_PATH': app.config.get('GIT_EXTERNAL_APP_PATH', ''),
        'MAX_UPLOAD_SIZE_MB': app.config.get('MAX_UPLOAD_SIZE_MB', DEFAULT_MAX_UPLOAD_SIZE_MB),
        'TOPDOWN_SCORE_SOFT_CAP': app.config.get('TOPDOWN_SCORE_SOFT_CAP', DEFAULT_TOPDOWN_SCORE_SOFT_CAP),
        'REMOTE_SERIAL_ENABLED': app.config.get('REMOTE_SERIAL_ENABLED', False),
        'REMOTE_SERIAL_HTTPS_MODE': app.config.get('REMOTE_SERIAL_HTTPS_MODE', REMOTE_SERIAL_HTTPS_MODE_FULL),
        'SERIAL_HTTPS_PORT': app.config.get('SERIAL_HTTPS_PORT', default_serial_https_port(app.config.get('PORT', 5000))),
        'HTTPS_CERT_FILE': app.config.get('HTTPS_CERT_FILE', ''),
        'HTTPS_KEY_FILE': app.config.get('HTTPS_KEY_FILE', ''),
        'LOG_LEVEL': app.config.get('LOG_LEVEL', 'INFO'),
    }
    for k in LOCAL_AI_CONFIG_KEYS:
        settings_data[k] = app.config.get(k, la_defaults.get(k))
    speech_defaults = speech_settings_dict_from_ini(None)
    for k in SPEECH_CONFIG_KEYS:
        settings_data[k] = app.config.get(k, speech_defaults.get(k))
    save_runtime_settings(settings_data, config_file=app.config['CONFIG_FILE'])
    app_logger.info("配置已保存到: %s", app.config['CONFIG_FILE'])


def get_or_create_local_https_cert(config_dir, local_ips=None):
    """
    Create a persistent local HTTPS certificate when custom cert/key are not configured.
    This avoids re-generating adhoc certs on every start and usually improves first-load latency.
    """
    cert_dir = os.path.join(config_dir, ".https")
    cert_file = os.path.join(cert_dir, "local_https_cert.pem")
    key_file = os.path.join(cert_dir, "local_https_key.pem")

    if os.path.exists(cert_file) and os.path.exists(key_file):
        return cert_file, key_file, False

    try:
        from cryptography import x509
        from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
    except Exception as e:
        app_logger.error("[serial] Unable to import cryptography modules for local HTTPS cert: %s", e)
        return '', '', False

    try:
        os.makedirs(cert_dir, exist_ok=True)
        private_key = ec.generate_private_key(ec.SECP256R1())

        dns_names = {"localhost"}
        host_name = socket.gethostname().strip()
        if host_name:
            dns_names.add(host_name)

        ip_values = {"127.0.0.1"}
        for ip_text in (local_ips or []):
            ip_text = (ip_text or '').strip()
            if not ip_text:
                continue
            try:
                ip_values.add(str(ipaddress.ip_address(ip_text)))
            except ValueError:
                dns_names.add(ip_text)

        san_entries = [x509.DNSName(name) for name in sorted(dns_names)]
        for ip_text in sorted(ip_values):
            san_entries.append(x509.IPAddress(ipaddress.ip_address(ip_text)))

        subject = issuer = x509.Name([
            x509.NameAttribute(NameOID.COUNTRY_NAME, "CN"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Yobboy File Server"),
            x509.NameAttribute(NameOID.COMMON_NAME, "Yobboy Local HTTPS"),
        ])

        now = datetime.utcnow()
        certificate = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(private_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(
                x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
                critical=False
            )
            .sign(private_key, hashes.SHA256())
        )

        with open(key_file, "wb") as f:
            f.write(
                private_key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.PKCS8,
                    encryption_algorithm=serialization.NoEncryption()
                )
            )
        with open(cert_file, "wb") as f:
            f.write(certificate.public_bytes(serialization.Encoding.PEM))

        return cert_file, key_file, True
    except Exception as e:
        app_logger.error("[serial] Failed to create local HTTPS certificate: %s", e)
        return '', '', False


def run_flask_app(info_file_path=None):
    """运行 Flask 应用"""
    # 当从GUI启动时（有info_file_path参数），将debug设为False以避免冲突
    debug = False if info_file_path else True
    # 注意：load_or_create_config 现在在 create_app() 中调用
    application = create_app(debug=debug)

    # === 显示加载的配置信息（写入统一日志，便于 GUI 捕获 stdout）===
    apply_log_level_from_sources(
        ini_level=application.config.get('LOG_LEVEL', 'INFO'),
        app_debug=application.debug,
    )
    app_logger.info("=" * 60)
    app_logger.info("[服务器配置信息]")
    app_logger.info("配置文件路径: %s", application.config.get('CONFIG_FILE'))
    app_logger.info("根目录: %s", application.config.get('ROOT_DIR'))
    app_logger.info("登录密码长度: %s", len(application.config.get('PASSWORD', '') or ''))
    app_logger.info("Git功能: %s", '已启用' if application.config.get('GIT_ENABLED') else '已禁用')
    app_logger.info("Git工作目录: %s", application.config.get('GIT_WORKDIR', '未设置'))
    app_logger.info("Git外部软件路径: %s", application.config.get('GIT_EXTERNAL_APP_PATH', '未设置'))
    app_logger.info(
        "远程串口: %s",
        '已启用' if application.config.get('REMOTE_SERIAL_ENABLED') else '已禁用',
    )
    app_logger.info(
        "串口 HTTPS 模式: %s",
        normalize_remote_serial_https_mode(
            application.config.get('REMOTE_SERIAL_HTTPS_MODE', REMOTE_SERIAL_HTTPS_MODE_FULL)
        ),
    )
    app_logger.info(
        "串口 HTTPS 端口: %s",
        normalize_serial_https_port(
            application.config.get(
                'SERIAL_HTTPS_PORT', default_serial_https_port(application.config.get('PORT', 5000))
            ),
            main_port=application.config.get('PORT', 5000),
        ),
    )
    app_logger.info("=" * 60)

    host = "0.0.0.0"
    port = application.config.get('PORT', 5000)
    remote_serial_enabled = bool(application.config.get('REMOTE_SERIAL_ENABLED', False))
    remote_serial_https_mode = normalize_remote_serial_https_mode(
        application.config.get('REMOTE_SERIAL_HTTPS_MODE', REMOTE_SERIAL_HTTPS_MODE_FULL)
    )
    serial_https_port = normalize_serial_https_port(
        application.config.get('SERIAL_HTTPS_PORT', default_serial_https_port(port)),
        main_port=port,
    )

    settings_data = {
        'CONFIG_FILE': application.config.get('CONFIG_FILE') or get_config_path(),
        'PORT': port,
        'REMOTE_SERIAL_ENABLED': remote_serial_enabled,
        'REMOTE_SERIAL_HTTPS_MODE': remote_serial_https_mode,
        'SERIAL_HTTPS_PORT': serial_https_port,
        'HTTPS_CERT_FILE': application.config.get('HTTPS_CERT_FILE', ''),
        'HTTPS_KEY_FILE': application.config.get('HTTPS_KEY_FILE', ''),
    }
    runtime_info = inspect_https_runtime(settings_data, verify_cert_pair=True)
    remote_ssl_context = None
    remote_cert_source = 'none'
    if remote_serial_enabled:
        runtime_info, remote_ssl_context, remote_cert_source = prepare_https_runtime(settings_data)

    def log_remote_https_runtime():
        if remote_ssl_context is None:
            return
        if remote_cert_source == 'configured':
            app_logger.info("[serial] HTTPS enabled with configured certificate files.")
            return
        if runtime_info['cert_exists'] and runtime_info['key_exists'] and not runtime_info['cert_pair_ok']:
            app_logger.warning(
                "[serial] HTTPS cert/key files exist but cannot be loaded, fallback certificate will be used. cert=%s, key=%s, error=%s",
                runtime_info['resolved_cert_file'],
                runtime_info['resolved_key_file'],
                runtime_info['cert_pair_error'],
            )
        elif runtime_info['resolved_cert_file'] or runtime_info['resolved_key_file']:
            app_logger.warning(
                "[serial] HTTPS cert/key not ready, fallback certificate will be used. cert=%s (exists=%s), key=%s (exists=%s)",
                runtime_info['resolved_cert_file'] or "(empty)",
                runtime_info['cert_exists'],
                runtime_info['resolved_key_file'] or "(empty)",
                runtime_info['key_exists'],
            )
        if remote_cert_source == 'generated':
            if runtime_info.get('auto_cert_created'):
                app_logger.info(
                    "[serial] Generated local HTTPS certificate: cert=%s, key=%s",
                    runtime_info.get('auto_cert_file'),
                    runtime_info.get('auto_key_file'),
                )
            else:
                app_logger.info("[serial] HTTPS enabled with local persistent certificate.")
        elif remote_cert_source == 'adhoc':
            app_logger.info("[serial] HTTPS enabled with adhoc certificate.")

    primary_scheme = 'http'
    primary_ssl_context = None
    serial_https_active = False
    serial_websocket_scheme = 'ws'

    if remote_serial_enabled:
        if remote_ssl_context is not None:
            log_remote_https_runtime()
            serial_websocket_scheme = 'wss'
            if remote_serial_https_mode == REMOTE_SERIAL_HTTPS_MODE_FULL:
                primary_scheme = 'https'
                primary_ssl_context = remote_ssl_context
                serial_https_active = True
            else:
                serial_https_active = True
        else:
            app_logger.error(
                "[serial] remote_serial_enabled=true 但当前无法启动 HTTPS。mode=%s",
                remote_serial_https_mode,
            )
            app_logger.error(
                "[serial] 如需 HTTPS，请安装 cryptography 或在 config.ini 配置 https_cert_file/https_key_file。"
            )
            app_logger.warning(
                "远程串口已启用，但当前无法启动 HTTPS：缺少 cryptography 且未配置有效证书。"
            )
            app_logger.warning("请执行: pip install cryptography")
            app_logger.warning("或在 config.ini 设置 https_cert_file / https_key_file 后重启服务。")

    if (
        remote_serial_enabled
        and remote_serial_https_mode == REMOTE_SERIAL_HTTPS_MODE_COMPAT
        and serial_https_active
        and not can_bind_tcp_port(host, serial_https_port)
    ):
        serial_https_active = False
        serial_websocket_scheme = 'ws'
        app_logger.error(
            "[serial] Compatibility HTTPS port is already in use: %s",
            serial_https_port,
        )
        app_logger.warning(
            "串口 HTTPS 端口 %s 已被占用，兼容模式下的 HTTPS 入口未启动。",
            serial_https_port,
        )

    application.config['SERVER_SCHEME'] = primary_scheme
    application.config['PRIMARY_SERVER_SCHEME'] = primary_scheme
    application.config['REMOTE_SERIAL_HTTPS_MODE'] = remote_serial_https_mode
    application.config['SERIAL_HTTPS_PORT'] = serial_https_port
    application.config['SERIAL_HTTPS_ACTIVE'] = serial_https_active

    local_ips = get_local_ips()
    app_logger.info(" * Running on all addresses (%s)", host)

    if remote_serial_enabled and remote_serial_https_mode == REMOTE_SERIAL_HTTPS_MODE_COMPAT:
        for ip in local_ips:
            if ip != '0.0.0.0':
                app_logger.info(" * Main site: http://%s:%s", ip, port)
        app_logger.info(" * Main WebSocket endpoint: ws://<server>:%s/serial", port)
        if serial_https_active:
            for ip in local_ips:
                if ip != '0.0.0.0':
                    app_logger.info(" * Serial HTTPS: https://%s:%s/serial_tool", ip, serial_https_port)
            app_logger.info(" * Serial WebSocket endpoint: wss://<server>:%s/serial", serial_https_port)
        else:
            app_logger.info("[说明] 当前兼容模式仅启动 HTTP 主站，串口 HTTPS 入口尚未就绪。")
    else:
        for ip in local_ips:
            if ip != '0.0.0.0':
                app_logger.info(" * Running on %s://%s:%s", primary_scheme, ip, port)
        app_logger.info(
            " * WebSocket endpoint: %s://<server>:%s/serial", serial_websocket_scheme, port
        )

    sys.stdout.flush()

    if remote_serial_enabled and remote_serial_https_mode == REMOTE_SERIAL_HTTPS_MODE_COMPAT and serial_https_active:
        def run_serial_https_listener():
            try:
                run_kwargs = {
                    'host': host,
                    'port': serial_https_port,
                    'debug': False,
                    'use_reloader': False,
                    'allow_unsafe_werkzeug': True,
                    'log_output': False,
                    'ssl_context': remote_ssl_context,
                }
                application.socketio.run(application, **run_kwargs)
            except Exception as e:
                app_logger.error("[serial] Failed to start compatibility HTTPS listener: %s", e)
                app_logger.error("兼容模式下的串口 HTTPS 监听启动失败: %s", e)

        serial_https_thread = threading.Thread(
            target=run_serial_https_listener,
            name='serial-https-listener',
            daemon=True,
        )
        serial_https_thread.start()

    # 使用 socketio.run 而不是 app.run
    # 添加 use_reloader=False 以加快启动速度（避免自动检测和重载机制）
    run_kwargs = {
        'host': host,
        'port': port,
        'debug': debug,
        'use_reloader': False,  # 禁用自动重载，加快启动
        'allow_unsafe_werkzeug': True,
        'log_output': False
    }
    if primary_ssl_context is not None:
        run_kwargs['ssl_context'] = primary_ssl_context
    application.socketio.run(application, **run_kwargs)


def __getattr__(name):
    if name in {'MainWindow', 'SettingsDialog', 'FlaskServerProcess', 'GitConfigDialog',
                'GitConfigEditDialog', 'LogMessageReceiver'}:
        from . import desktop
        return getattr(desktop, name)
    raise AttributeError(name)


if __name__ == '__main__':
    from .__main__ import main
    main()
