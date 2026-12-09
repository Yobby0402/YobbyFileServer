# Docker Runbook

This compose setup starts the web server and an NVIDIA GPU speech-transcription service. The Windows PyQt management window and host serial-device access are not available inside the container.

## First run

1. Create a `.env` file beside `compose.yaml` with host directories. Use forward slashes on Windows:

   ```ini
   YFS_DATA_DIR=F:/Work/YFS/data
   YFS_ROOT_DIR=F:/Work
   YFS_LOG_DIR=F:/Work/YobboyFileServer/logs
   YFS_PORT=5001
   YFS_HTTPS_PORT=5002
   YFS_SPEECH_MODELS_DIR=C:/Users/YourName/.cache/modelscope/models
   ```

   `YFS_DATA_DIR` must point to the existing data directory to retain the current game database at `games/game_hub.sqlite3`.

2. Change the login and admin passwords in `docker/config.ini` before exposing the server to a LAN. The GPU speech service requires Docker Desktop NVIDIA GPU support and the three cached ModelScope model folders.

3. Build and run:

   ```powershell
   docker compose up --build
   ```

   Open `http://localhost:5001`.

## Daily use

Use `docker compose up`. The project directory is mounted into `/app`, so Python, template, and static-file changes do not require an EXE build or a Docker image rebuild. Re-run `docker compose build` only after changing `requirements.txt` or `Dockerfile`.

Do not use `docker compose down -v`: that removes Docker-managed volumes. With the host-path configuration above, application data is a host directory and remains intact.

## HTTPS settings

Open `/docker-settings` after logging in. Enter the administrator password to enable HTTPS or change its port; the default is `5002`. The page synchronizes `YFS_HTTPS_PORT` in `.env`; run `docker compose up -d --force-recreate` after saving.

## Production Docker (.exe migration, Issue #5)

`compose.production.yaml` is separate from the development Compose above. First use a copy of the live data and file library, never the same writable mounts as the Windows process. Archive the **actual deployed** Windows executable and its runtime assets before cutover, record SHA-256, and keep configuration/secrets and a consistent data backup separately. Verify both Windows restart and data restore; an image rollback does not roll back data. The archive destination must be supplied by the operator.

1. Copy `docker/production.example.ini` outside the project and set a random six-character site password (existing login protocol) and a distinct administrator password of at least 12 characters. Keep its container paths. Set `YFS_PROD_CONFIG`, `YFS_PROD_DATA`, `YFS_PROD_LOGS`, `YFS_PROD_FILES` to separate paths, `YFS_VERSION` to a release identifier, and `YFS_SECRET_KEY` to a persistent random secret of at least 32 characters. Use an explicit environment file (`--env-file <production.env>`), not the dev `.env`. Linux host mounts for data, logs and the file library must be writable by UID/GID 10001.
2. Set `YFS_PROD_CAD` to the verified SolidCraft resource directory created with `python scripts/build_solidcraft.py`, keeping its editor assets and existing file-library integration. Without that runtime the CAD editor is not ready. If used, configure `YFS_PROD_MODELS` with the tested model cache before enabling the speech profile.
3. Run `docker compose --env-file <production.env> -f compose.production.yaml config --quiet`, then `docker compose --env-file <production.env> -f compose.production.yaml up -d --build`. By default only the gateway is exposed, on loopback HTTPS port 8443. Use `https://yfs.localhost:8443/`. Trust Caddy's internal CA on the test clients. For production, set separate DNS names (`YFS_HOST`, `YFS_CRAFT_HOST`), the intended bind IP and TLS port, and establish trusted TLS before exposing to users. Neither upstream port should be exposed directly.
4. Visit `/server-settings` after site login and unlock with the administrator password. Upload limits and game/CAD switches take effect immediately and persist under the data mount. Notify users to save before disabling. Restart and updates remain host operations.
5. Start optional services explicitly with `up -d --build craft` or `up -d --build speech-service` using the same Compose file and environment. `stop craft` and `stop speech-service` do not stop the main service. Launcher uses separate accounts; create an administrator with `exec craft craft-host user add <name> --role admin` (provide a password when prompted/stdin per the upstream CLI), then use `https://craft.localhost:8443/admin/` or the configured equivalent. Enable individual apps; discovery and automatic upgrades are off. SolidCraft stays on the file-server integration. The app selector retains all entries while the Launcher is stopped; Craft tools do not get a file-library mount.

Before switch-over, exercise login, upload/download, game data after re-enable, and opening/saving/reopening a SolidCraft design in a real browser. Recreate the main container and verify continuity. When speech is in production use, also verify real recording, transcription, and saving. Verify Craft direct access rejects an unauthenticated browser, enable only intended apps, and record actual image/volume/rollback space. Do not run `down -v` on production.

### PdfCraft: save to the YFS share

Opt in by setting `YFS_CRAFT_SHARE_DIR=Craft` in the production environment and creating that directory under the mounted file library (`YFS_PROD_FILES`). The value must be a relative subdirectory, not a host drive path. Make it writable by YFS; do not mount it into Launcher. Start Launcher and enable PdfCraft. The integration uses PdfCraft's same-origin host save bridge (verified against 0.23.2); keep the validated version pinned when enabling upgrades.

Open PdfCraft from the YFS selector. Its save command offers **Download to this computer** and **Save to YFS share**. The latter opens a YFS window using the existing YFS login; allow the popup, select an existing subfolder and enter a filename. Files appear in the normal library immediately. Only PDF writes are supported, up to the lesser of 64 MiB and the configured upload limit; existing files are never overwritten. The integration does not open files from the shared directory, and other Craft apps retain their existing behavior. If no share directory is configured, the selector uses the original standalone PdfCraft page. Keep both gateway hostnames and the HTTPS port aligned with the client-facing origin.
