# webosbrew-apps-json

Container that generates and serves an up-to-date `apps.json` with the apps of
[webosbrew/apps-repo](https://github.com/webosbrew/apps-repo) (webOS Homebrew).

Its purpose is to keep a self-hosted backup of the official webOS Homebrew app list on your
Unraid server or in your own container, so you still have it if the original is unavailable.

Original: [repo.webosbrew.org](https://repo.webosbrew.org/), whose JSON is
[`https://repo.webosbrew.org/api/apps.json`](https://repo.webosbrew.org/api/apps.json)
(non-free apps: [`/api/non-free/apps.json`](https://repo.webosbrew.org/api/non-free/apps.json)).
This container puts both pools in a single `apps.json`.

## What it does
1. Downloads `packages/*.yml` from the repo's `main` branch.
2. Fetches each app's live manifest (`manifestUrl`) → `version`, `ipkUrl`, `ipkHash`...
   `shortDescription` is the package's own, or else the manifest's `appDescription`, as on repo.webosbrew.org.
3. Writes `/data/apps.json` in the `{paging, packages}` format (sorted by title, A-Z, like repo.webosbrew.org).
4. Repeats every `CHECK_INTERVAL_MINUTES` (60). It only rewrites the file when something changed;
   `status.json` records which apps were added, removed or got a new version.

If the repo can't be reached, the previous JSON keeps being served. If an app's manifest fails,
`KEEP_FAILED=true` keeps its last known version (the app is listed in `failed.json`).

`org.xbmc.kodi` is not included: the repo defines it as a `.py` script, not a `.yml` with a manifestUrl.

## Endpoints (port 80 in the container, 8087 on the host)
| Path | Content |
|---|---|
| `/` and `/apps.json` | the JSON |
| `/status.json` | last check, last change, errors |
| `/failed.json` | apps whose manifest failed |
| `/refresh` | runs a check now |

## Environment variables
`PORT` (80), `CHECK_INTERVAL_MINUTES` (60), `DATA_DIR` (/data), `KEEP_FAILED` (true),
`WORKERS` (8), `HTTP_TIMEOUT` (60), `LOG_LEVEL` (INFO), `REPO_TARBALL`.

## Image
Every push to `main` builds `ghcr.io/dodert/webosbrew-apps-json:latest` (amd64 + arm64)
with GitHub Actions (`.github/workflows/docker.yml`).

## Unraid
The template is in [dodert/unraid-templates](https://github.com/dodert/unraid-templates) (copy in `unraid/`).
In the Unraid terminal:
```
mkdir -p /boot/config/plugins/dockerMan/templates-user && curl -fsSL https://raw.githubusercontent.com/dodert/unraid-templates/main/webosbrew-apps-json.xml -o /boot/config/plugins/dockerMan/templates-user/my-webosbrew-apps-json.xml
```
Then Docker → Add Container → Template → User templates → webosbrew-apps-json.
URL: `http://UNRAID-IP:8087/apps.json`

## Without Unraid
```
docker run -d --name webosbrew-apps-json -p 8087:80 -v $PWD/data:/data ghcr.io/dodert/webosbrew-apps-json:latest
```
Without Docker: `DATA_DIR=./data python3 app.py once` (generates once and exits).
