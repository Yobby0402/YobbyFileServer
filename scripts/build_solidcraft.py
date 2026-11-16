"""Build the pinned, permitted SolidCraft integration and install its local Web assets."""
import argparse
from pathlib import Path
import subprocess
import uuid

ROOT = Path(__file__).resolve().parents[1]
IMAGE = 'rust:1.99.1-bookworm'


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-only', action='store_true', help='Leave the build in the Docker cache without installing assets')
    args = parser.parse_args()
    staging = ROOT / 'build' / 'solidcraft-dist'
    destination = ROOT / 'static' / 'solidcraft'
    backup = ROOT / 'build' / 'solidcraft-previous'
    if not args.build_only:
        for previous in (staging, backup):
            if previous.exists():
                raise SystemExit(f'Review or move the previous build before installing: {previous}')
    container = f'yobboy-cad-build-{uuid.uuid4().hex[:8]}'
    # Keep source and compiler output on a Linux volume; Windows bind mounts are too slow here.
    try:
        run('docker', 'run', '--name', container,
            '--mount', f'type=bind,source={ROOT},target=/host,readonly',
            '-v', 'yobboy-cad-cargo:/usr/local/cargo',
            '-v', 'yobboy-cad-rustup:/usr/local/rustup',
            '-v', 'yobboy-cad-target:/src/target',
            IMAGE, 'sh', '/host/modules/solidcraft/build.sh')
        if args.build_only:
            return
        staging.parent.mkdir(parents=True, exist_ok=True)
        run('docker', 'cp', f'{container}:/src/target/source/dist/web', str(staging))
    finally:
        subprocess.run(['docker', 'rm', '-f', container], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not (staging / 'index.html').is_file() or not list(staging.glob('*.wasm')):
        raise SystemExit('Build did not produce a complete Web runtime; existing assets were preserved')
    if destination.exists():
        destination.rename(backup)
    try:
        staging.rename(destination)
    except OSError:
        if backup.exists():
            backup.rename(destination)
        raise
    print(f'Installed runtime: {destination}')
    print('Restart the file-server process if this is its first CAD deployment.')


if __name__ == '__main__':
    main()
