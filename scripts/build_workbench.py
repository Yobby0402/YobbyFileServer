"""Build the workbench before packaging the Flask application."""
import shutil
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def build_workbench():
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    if not npm:
        print("[ERROR] Node.js/npm is required to build the workbench.")
        return False
    directory = PROJECT_ROOT / "modules" / "workbench"
    try:
        subprocess.run([npm, "ci", "--no-fund", "--no-audit"], cwd=directory, check=True)
        subprocess.run([npm, "run", "build"], cwd=directory, check=True)
    except subprocess.CalledProcessError:
        print("[ERROR] Workbench build failed; existing distribution was not cleared.")
        return False
    return True


if __name__ == "__main__":
    raise SystemExit(0 if build_workbench() else 1)
