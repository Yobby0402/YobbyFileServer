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
2. If used, configure `YFS_PROD_MODELS` with the tested model cache before enabling the speech profile. `YFS_PROD_CAD` only serves an existing legacy CAD installation for direct compatibility; it is not a requirement for the unified Hub or its standalone SolidCraft.
3. Run `docker compose --env-file <production.env> -f compose.production.yaml config --quiet`, then `docker compose --env-file <production.env> -f compose.production.yaml up -d --build`. By default only the gateway is exposed, on loopback HTTPS port 8443. The service also publishes `8765` on the same bind IP for the PCB assembly receiver; it stays unbound inside the app until a workspace clicks 启动接收, and the Hub's server settings switch can disable the whole feature. With `YFS_BIND_IP` set to a LAN address, browsers on that LAN point the JLC 3D export extension at `ws://<bind IP>:8765`; browsers on the host keep the default `ws://localhost:8765`. Use `https://yfs.localhost:8443/`. Trust Caddy's internal CA on the test clients. For production, set separate DNS names (`YFS_HOST`, `YFS_CRAFT_HOST`), the intended bind IP and TLS port, and establish trusted TLS before exposing to users. Neither upstream port should be exposed directly.
4. Visit `/server-settings` after site login and unlock with the administrator password. Upload limits and game/CAD/PCB switches take effect immediately and persist under the data mount. Disabling PCB makes `/pcb-assembly`, its APIs and assets return 503, blocks new receivers and stops a running one; the published 8765 port then refuses connections. Notify users to save before disabling. Restart and updates remain host operations.
5. Start optional services explicitly with `up -d --build craft` or `up -d --build speech-service` using the same Compose file and environment. `stop craft` and `stop speech-service` do not stop the main service. Configure the private Craft service account below, then manage tools from the existing YFS server settings. All listed Craft tools are enabled by default and missing versions install in the background. A manual disable persists across restarts and overrides the defaults. Discovery and automatic upgrades of installed releases remain off. It does not save into the YFS file library. The Hub retains all entries while the Launcher is stopped; Craft tools do not get a file-library mount.

Before switch-over, exercise login, upload/download, game data after re-enable, opening any enabled standalone SolidCraft from the Hub, and the PCB entry from the Hub in a real browser: receive one board through `ws://localhost:8765` on the host, save a GLB, then verify the settings switch returns 503 while disabled and restores after re-enable and container restart. Recreate the main container and verify continuity. When speech is in production use, also verify real recording, transcription, and saving. By default, verify Craft direct access rejects an unauthenticated browser; for the LAN exception below, verify the tool opens but admin access and YFS saves remain protected. Verify default-enabled tools install, manually disabled tools stay disabled after a restart, and record actual image/volume/rollback space. Do not run `down -v` on production.

### Unified app Hub (#8)

Both HTTPS hosts serve the same homepage from YFS. The production gateway sends only the Craft host's root, the Hub status path and the Hub static assets to YFS, without forwarding Craft cookies. Keep the standalone tools, tool sign-in where required, and the existing PdfCraft bridge on their original Craft origin. `YFS_PUBLIC_URL` and `YFS_CRAFT_PUBLIC_URL` must be the exact client-facing HTTPS origins; Compose supplies both for its default DNS-based layout.

**Custom LAN gateway:** if the deployment mounts a private Caddyfile, add the `@hub` matcher and `handle @hub` block from the repository gateway config to its Craft site block. Keep the LAN binding, existing cookie filtering, PdfCraft headers and all persistent mounts. Do not switch the private Caddyfile to the repository default. Preserve the private override for the Craft origin when it uses a different port. A release rolls out both the YFS image and the gateway routing change; the optional launcher image and its configuration need not change.

Validate in an isolated Compose project: stop `craft`, then use a fresh browser session to open both HTTPS homepages and enter the YFS file library. Craft apps remain listed but unavailable. Restart `craft` and verify enabled apps regain Open links, while disabled apps stay unavailable. Homepage interaction does not run any installer, updater, or lifecycle command.

### Craft management through YFS (#9)

Use the YFS HTTPS address for the Hub and **Server settings → Craft management and updates**. Site login alone does not grant access; unlock Server settings with the existing YFS administrator password. The public Hub and app details remain available without Launcher and never start or update tools. An enabled tool gets an Open link only when ready; the Hub distinguishes installation in progress or failure from disabled tools. At the existing LAN site, port `4298` is the daily YFS entrance; port `4299` still serves existing Craft URLs and the PdfCraft bridge. The default DNS-based Compose layout is unchanged.

1. On the private Launcher instance, create a dedicated local administrator with `docker compose <site options> exec -T craft craft-host user add <name> --role admin`, supplying the new service password on standard input from a private source. This is not a YFS password or a browser account. Keep Launcher local sign-in and its internal admin API enabled. Do not change existing app enablement, version pins, automatic updates, or per-site tool access rules.
2. Store `{"username":"<name>","password":"<service password>"}` in a private JSON file outside the repository and file library. In the private Compose override, bind it **read-only to YFS only** (e.g. at `/run/yfs-craft-admin.json`) and set `YFS_CRAFT_ADMIN_CREDENTIALS_FILE` to that container path in the `yfs` service. Set host file permissions so the YFS runtime user can read it. Do not put the password in arguments, environment variables, Docker images, or logs. `YFS_CRAFT_INTERNAL_URL` must point to the private Launcher origin; do not publish its upstream port.
3. A private Caddyfile also needs the `@craftManagement` matcher and `respond @craftManagement 404` from `docker/Caddyfile` in its Craft site block. Apply only this addition; retain the LAN address, original tool/PdfCraft routes, cookie filtering, and mounts. Keep `YFS_PUBLIC_URL` equal to the browser's YFS HTTPS origin (including the non-default port); management form submissions check this origin.
4. Validate the effective Compose and gateway configuration. Verify both old `/admin/` and its API are blocked on the Craft origin. Verify an existing YFS administrator can enter without a second login and ordinary site sessions cannot submit changes. If the credentials are not configured or Launcher is down, only the Craft management page reports unavailable. Do not change YFS passwords or file-library mounts during this rollout. Run `e2e/app-hub.spec.js` only against disposable loopback Compose addresses with `HUB_TEST_ISOLATED=1`: the ready phase toggles SolidCraft and saves a test PDF.

### Existing LAN deployment only: keep the former YFS passwords

Do not use this option for a new deployment or one exposed to the internet. Confirm the HTTPS gateway is LAN-only, with no public forwarding and no published YFS application port. In a private site-specific Compose override, set `YFS_ALLOW_LEGACY_LAN_PASSWORDS: "1"` in the `yfs` service's `environment`. Do not add it to the shared Compose defaults. Without this explicit opt-in, the standard production password rules still apply.

Before recreating YFS, keep a private copy of its current INI and copy **only** the two password fields from the former YFS INI into the private production INI. Preserve all other settings, including container paths, and keep the existing session key. Do not put credentials in terminal arguments, repository files, image layers, or acceptance reports. Both passwords must be explicitly configured and distinct; the site password still uses the six-character login protocol. The opt-in does not disable HTTPS, secure session cookies, or administrator unlock.

After an authorized deployment, test from a fresh browser: log in with the former site password, verify it cannot unlock settings, unlock with the former administrator password, and check that logout removes the unlock. Recreate the YFS service with the same site override, then verify continuity. If reverting this exception, restore compliant credentials before removing the opt-in.

### Existing LAN deployment only: Craft tools without a sign-in

For the site that already uses anonymous Craft access, keep the persistent site-specific Launcher config mounted when recreating Craft. Leave local sign-in and the internal admin API enabled; omit the `apps = "signed-in"` restriction only in that site-specific config. In a fresh browser, open an enabled tool from the native Hub and via its direct address. Check that disabled tools remain unavailable and an anonymous browser cannot open the admin page or submit an admin action. With PdfCraft, verify a client download needs no login and a YFS save requires a YFS session and uses the existing share directory. Leave the shared Launcher defaults and existing app enablement and update settings unchanged.

### PdfCraft: save to the YFS share

Opt in by setting `YFS_CRAFT_SHARE_DIR=Craft` in the production environment and creating that directory under the mounted file library (`YFS_PROD_FILES`). The value must be a relative subdirectory, not a host drive path. Make it writable by YFS; do not mount it into Launcher. Start Launcher and enable PdfCraft. The integration uses PdfCraft's same-origin host save bridge (verified against 0.23.2); keep the validated version pinned when enabling upgrades.

Open PdfCraft from the unified Hub. Its save command offers **Download to this computer** and **Save to YFS share**. The latter opens a YFS window using the existing YFS login; allow the popup, select an existing subfolder and enter a filename. Files appear in the normal library immediately. Only PDF writes are supported, up to the lesser of 64 MiB and the configured upload limit; existing files are never overwritten. The integration does not open files from the shared directory, and other Craft apps retain their existing behavior. If no share directory is configured, the selector uses the original standalone PdfCraft page. Keep both gateway hostnames and the HTTPS port aligned with the client-facing origin.

### Restore the original file-library hierarchy (#7)

Only apply this procedure to an authorized cutover. Preserve the existing INI, passwords, session key, TLS gateway configuration, and isolated data/log mounts. Build and verify the authenticated file routes before applying any broader mounts. A container configured for selective mounts still uses `root_dir = /workspace`.

1. Keep the real mount list and policy outside Git. Check every selected host path and its nested content; reject junctions, symlinks, hard links to unapproved files and nested mounts that expose other locations. Choose an empty staging directory **outside** the source library. In staging, create a matching empty directory or empty file as a placeholder for each approved entry. Do not copy business files into staging.
2. Copy `docker/file-library.override.example.yaml` into the private deployment folder. Replace its example targets and sources with the approved entries. Bind staging read-only at `/workspace`; bind each approved directory read-write and each standalone file read-only at its exact relative name. Do not bind the library's host parent or enable automatic creation of bind sources. The base Compose still requires a value for `YFS_PROD_FILES` at interpolation; set it to staging in the private restore env and use the override to make it read-only. Do not give any of these mounts to Craft.
3. Bind a private, YFS-readable JSON policy as shown in the example override. Its `entries` names must exactly match the approved direct children and their types. The ID identifies the reviewed library; use a different ID if entries are repointed to different originals. Selective mode refuses to start with unexpected, nested, overlapping, missing or incorrectly writable mounts. Recheck the Compose configuration and the running container's bind **sources** against the private manifest; the application can validate the container layout but not the intended host identities. Keep staging private and unchanged while the container is running.

   ```json
   {
     "id": "restored-file-library-v1",
     "entries": {"Shared": "directory", "Example.txt": "file"},
     "legacy_shares": {}
   }
   ```

4. Back up the share database consistently. On a private copy, reconcile each record with its original pre-cutover file/directory and the final bind source, on the host. Add an entry to `legacy_shares` keyed by its existing share code only if the original target and final mounted target are confirmed to be the same object. The value is `{"old_path":"Exact path stored in the database","path":"Shared/original-relative-path","kind":"file"}` (`"directory"` for directories). A matching name, path or copy is not evidence of identity. Omit missing, out-of-scope or uncertain records. The policy does not copy, recreate or rewrite these records; existing codes, password, expiration and visit history remain in the database. Omitted links are unavailable in the restored library. Report counts only.
5. Run `docker compose --env-file <private.env> -f compose.production.yaml -f <private-library-override.yaml> config --quiet`, including any existing site-specific overrides when checking the effective mounts. First rehearse with an isolated project and synthetic files. Check that the root and the individually bound files cannot be written, directories can be written, the source parent is not mounted, and that excluded items/links are never listed or served. Verify both the legacy file browser and the workbench entry, share access constraints and authenticated direct preview/download. For the preserved PdfCraft destination use `YFS_CRAFT_SHARE_DIR=Shared/Craft` when `Shared` is mounted at `/workspace/Shared`; verify both client download and signed-in server save. Production browser checks happen only after the operator authorizes the switch.

### File library with an exclusion list

For a host directory whose new top-level entries should appear without new mounts, bind that directory read-only at `/workspace` with `create_host_path: false`. Keep the existing writeable directory binds. In the private policy, replace `entries` with `exclude` (mapping top-level names to `file` or `directory`) and `writable_directories` (list of top-level directory names with approved read-write binds). Keep `id` and `legacy_shares` only when the reviewed relative paths still refer to the same original files. Do not mount the library into Craft.

For each excluded entry, bind an empty file or empty directory of the same type over its exact container path, read-only, from a private staging location outside the host library. The service refuses to start if any mask or writable mount is missing, unexpected or has the wrong mode. New host entries appear on refresh, read-only unless separately approved for writes. After changing exclusions, update both the private policy and the masks, then recreate only YFS. Test with a synthetic library before changing production and verify the mount sources, existing shared paths, new entries and direct downloads after the cutover.

For a trusted installation that needs signed-in users to create files and folders throughout the library, set `root_writable: true` in the private policy and make the `/workspace` bind writable. Keep the existing read-only exclusion masks; the excluded paths are still rejected by the application.

### Draw.io MCP (private HTTPS)

Opt in with `YFS_ENABLE_DESIGN_MCP: "1"` in the YFS service environment. The `/mcp` endpoint uses OAuth with local operator approval. In Docker it exposes only Draw.io tools, with reads and writes further constrained by the existing file-library policy. Its SQLite authorization store is under the existing persistent `/app/data/design-mcp` directory; do not mount it into the file library or Craft.

To enable the full browseable library for this installation, run the following from the Docker host. Leave HTTPS certificate verification enabled on the client and use the configured HTTPS LAN origin followed by `/mcp`.

```powershell
docker exec yfs-production-yfs-1 python -c "from yobboy_file_server.external_mcp.access import Access; Access('/app/data/design-mcp/access.db').configure('/workspace', '/workspace', True)"
# After the client opens its OAuth authorization page, verify the pending request and approve its exact ID.
docker exec yfs-production-yfs-1 python -c "from yobboy_file_server.external_mcp.access import Access; print(Access('/app/data/design-mcp/access.db').pending())"
docker exec yfs-production-yfs-1 python -c "from yobboy_file_server.external_mcp.access import Access; Access('/app/data/design-mcp/access.db').decide('<request-id>', True)"
```

The pending approval expires after 60 seconds. Remove the environment opt-in and recreate only YFS to disable the endpoint. Do not approve unknown clients.
