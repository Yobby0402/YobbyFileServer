"""Fail builds if the workbench entry or any manifest asset is missing."""
import json
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def check_workbench_assets(directory):
    directory = Path(directory).resolve()
    manifest = json.loads((directory / ".vite" / "manifest.json").read_text(encoding="utf-8"))
    referenced = {"index.html"}
    for entry in manifest.values():
        referenced.add(entry["file"])
        referenced.update(entry.get("css", []))
        referenced.update(entry.get("assets", []))
    html = (directory / "index.html").read_text(encoding="utf-8")
    for url in re.findall(r'<(?:script|link)\b[^>]*\b(?:src|href)="([^"]+)"', html):
        if url.startswith("data:"):
            continue
        if not url.startswith("/static/workbench/"):
            raise ValueError(f"Workbench resource is not local: {url}")
        referenced.add(url.removeprefix("/static/workbench/"))
    for asset in referenced:
        path = (directory / asset).resolve()
        if not path.is_relative_to(directory) or not path.is_file():
            raise ValueError(f"Workbench resource is missing or outside its directory: {asset}")
    return len(referenced)


if __name__ == "__main__":
    count = check_workbench_assets(PROJECT_ROOT / "static" / "workbench")
    print(f"Workbench resources verified: {count}")
