import subprocess
import sys


def test_web_entrypoint_does_not_import_desktop_dependencies():
    result = subprocess.run(
        [sys.executable, '-c', '''
import sys
sys.modules['PyQt5'] = None
from main import run_flask_app
from yobboy_file_server.__main__ import main
assert callable(run_flask_app) and callable(main)
'''],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
