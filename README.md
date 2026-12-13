# webosbrew-apps-json

Contenedor que genera y sirve un `apps.json` actualizado con las apps de
[webosbrew/apps-repo](https://github.com/webosbrew/apps-repo).

## Qué hace
1. Descarga `packages/*.yml` de la rama `main` del repo.
2. Descarga en vivo el manifest de cada app (`manifestUrl`) → `version`, `ipkUrl`, `ipkHash`...
3. Escribe `/data/apps.json` con el formato `{paging, packages}` (orden por id).
4. Repite cada `CHECK_INTERVAL_MINUTES` (60). Solo reescribe si cambió algo; en `status.json` deja qué apps se añadieron, quitaron o subieron de versión.

Si el repo no responde, se mantiene el JSON anterior. Si falla el manifest de una app, con
`KEEP_FAILED=true` se conserva su última versión conocida (se lista en `failed.json`).

`org.xbmc.kodi` no se incluye: en el repo está definido como script `.py`, no como `.yml` con manifestUrl.

## Endpoints (puerto 80 en el contenedor, 8087 en el host)
| Ruta | Contenido |
|---|---|
| `/` y `/apps.json` | el JSON |
| `/status.json` | última comprobación, último cambio, errores |
| `/failed.json` | apps cuyo manifest falló |
| `/refresh` | fuerza una comprobación ahora |

## Variables
`PORT` (80), `CHECK_INTERVAL_MINUTES` (60), `DATA_DIR` (/data), `KEEP_FAILED` (true),
`WORKERS` (8), `HTTP_TIMEOUT` (60), `LOG_LEVEL` (INFO), `REPO_TARBALL`.

## Publicar la imagen (GHCR)
1. Crea un repo en GitHub `webosbrew-apps-json` y sube esta carpeta (incluida `.github/workflows/docker.yml`).
2. Al hacer push a `main`, GitHub Actions construye `ghcr.io/<usuario>/webosbrew-apps-json:latest` (amd64 + arm64).
3. En GitHub → Packages → webosbrew-apps-json → Package settings → cambia la visibilidad a **Public**
   (si no, Unraid necesita login en ghcr.io).

## Unraid
Plantilla en [dodert/unraid-templates](https://github.com/dodert/unraid-templates) (copia en `unraid/`). En el terminal de Unraid:
```
mkdir -p /boot/config/plugins/dockerMan/templates-user && curl -fsSL https://raw.githubusercontent.com/dodert/unraid-templates/main/webosbrew-apps-json.xml -o /boot/config/plugins/dockerMan/templates-user/my-webosbrew-apps-json.xml
```
Después Docker → Add Container → webosbrew-apps-json. URL: `http://IP-DE-UNRAID:8087/apps.json`

## Sin Unraid
```
docker build -t webosbrew-apps-json .
docker run -d --name webosbrew-apps-json -p 8087:80 -v $PWD/data:/data webosbrew-apps-json
```
Prueba sin Docker: `DATA_DIR=./data python3 app.py once` (genera una vez y sale).
