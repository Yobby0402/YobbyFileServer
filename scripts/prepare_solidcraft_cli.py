"""Stage the verified official Windows x64 CLI and its notices alongside the application, not in static/."""
import argparse
import hashlib
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from yobboy_file_server.paths import SOLIDCRAFT_NATIVE_DIR

ENGINE_DIR = Path(SOLIDCRAFT_NATIVE_DIR)
ARCHIVE_HASH = 'ab86d3a146c9d4cf3962c980edc3e3bf52ddb9e55f2d6d1cddeeed0a0b914a6d'
CLI_HASH = '34a5aeefc9bc6510ea564e272c5ad79d4659d06006304ac44de04dc04fe2b8a6'
FILES = ('LICENSE-APACHE', 'LICENSE-MIT', 'NOTICE', 'THIRD-PARTY-LICENSES.txt', 'solidcraft-cli.exe')


def sha256(stream):
    h = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        h.update(chunk)
    return h.hexdigest()


def stage(archive, root):
    with archive.open('rb') as source:
        if sha256(source) != ARCHIVE_HASH:
            raise ValueError('压缩包 SHA-256 与固定的官方 Windows x64 0.43.0 发布资产不符')
        source.seek(0)
        with ZipFile(source) as package:
            folder = root / ENGINE_DIR
            folder.mkdir(parents=True, exist_ok=True)
            for name in FILES:
                member = 'solidcraft-0.43.0-windows-x64-portable/' + name
                with package.open(member) as original, (folder / (name + '.part')).open('wb') as output:
                    shutil.copyfileobj(original, output)
                (folder / (name + '.part')).replace(folder / name)
    return folder


def copy_to_dist(root, dist):
    folder = root / ENGINE_DIR
    if not folder.is_dir():
        return False  # Draw.io and the existing web CAD still work without a native engine.
    with (folder/'solidcraft-cli.exe').open('rb') as exe:
        if sha256(exe) != CLI_HASH:
            raise ValueError('本地无头 CAD 引擎不是已验证的固定版本，不打包')
    target = dist / ENGINE_DIR
    target.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copy2(folder/name, target/name)
    return True


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path, help='official solidcraft-0.43.0-windows-x64-portable.zip')
    args = parser.parse_args()
    print(stage(args.archive, Path(__file__).resolve().parents[1]))
