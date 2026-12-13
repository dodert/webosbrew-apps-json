#!/usr/bin/env python3
"""webOS Brew apps JSON - generates and serves an up-to-date apps.json.

- Reads packages/*.yml from https://github.com/webosbrew/apps-repo (main branch).
- Fetches each package's live manifest (manifestUrl).
- Writes /data/apps.json in the {paging, packages[...]} format (sorted by title, A-Z).
- Repeats every CHECK_INTERVAL_MINUTES; only rewrites the file when something changed.
- Serves over HTTP on PORT (80 by default):
    /            -> apps.json
    /apps.json   -> apps.json
    /failed.json -> packages whose manifest could not be fetched
    /status.json -> state of the last check
    /refresh     -> triggers a check now

Environment variables:
  PORT (80), CHECK_INTERVAL_MINUTES (60), DATA_DIR (/data),
  REPO_TARBALL (tarball of the main branch), WORKERS (8), HTTP_TIMEOUT (60),
  KEEP_FAILED (true: if a manifest fails, keep the last known good version),
  LOG_LEVEL (INFO).
"""
import io
import json
import logging
import os
import tarfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urljoin

import yaml

PORT = int(os.environ.get('PORT', '80'))
INTERVAL = int(os.environ.get('CHECK_INTERVAL_MINUTES', '60'))
DATA_DIR = os.environ.get('DATA_DIR', '/data')
REPO_TARBALL = os.environ.get(
    'REPO_TARBALL', 'https://codeload.github.com/webosbrew/apps-repo/tar.gz/refs/heads/main')
WORKERS = int(os.environ.get('WORKERS', '8'))
TIMEOUT = int(os.environ.get('HTTP_TIMEOUT', '60'))
KEEP_FAILED = os.environ.get('KEEP_FAILED', 'true').lower() in ('1', 'true', 'yes')
UA = {'User-Agent': 'webosbrew-apps-json/1.0'}

APPS = os.path.join(DATA_DIR, 'apps.json')
FAILED = os.path.join(DATA_DIR, 'failed.json')
STATUS = os.path.join(DATA_DIR, 'status.json')

log = logging.getLogger('webosbrew-json')
refresh_event = threading.Event()


def http_get(url, timeout=TIMEOUT):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def load_packages(packages_dir=None):
    """{id: yml content}. From a local directory, or by downloading the repo tarball."""
    pkgs = {}
    if packages_dir:
        for name in os.listdir(packages_dir):
            if name.endswith('.yml'):
                with open(os.path.join(packages_dir, name), encoding='utf-8') as f:
                    pkgs[name[:-4]] = yaml.safe_load(f)
        return pkgs
    data = http_get(REPO_TARBALL, timeout=max(TIMEOUT, 120))
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as tar:
        for m in tar.getmembers():
            parts = m.name.split('/')
            if m.isfile() and len(parts) == 3 and parts[1] == 'packages' and parts[2].endswith('.yml'):
                pkgs[parts[2][:-4]] = yaml.safe_load(tar.extractfile(m).read().decode('utf-8'))
    return pkgs


def fetch_manifest(url):
    manifest = json.loads(http_get(url))
    if 'ipkUrl' in manifest:
        # Same as repogen: a relative ipkUrl is resolved against the manifest URL.
        manifest['ipkUrl'] = urljoin(url, manifest['ipkUrl'])
    return manifest


def read_json(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)  # atomic: a half-written file is never served


def build(pkgs, previous=None):
    prev = {p['id']: p for p in (previous or {}).get('packages', [])}

    def one(item):
        pid, c = item
        url = (c or {}).get('manifestUrl')
        try:
            if not url:
                raise ValueError('no manifestUrl')
            return pid, c, fetch_manifest(url), None
        except Exception as e:  # noqa: BLE001
            return pid, c, None, f'{type(e).__name__}: {e}'

    with ThreadPoolExecutor(WORKERS) as ex:
        results = list(ex.map(one, sorted(pkgs.items())))

    packages, failed = [], []
    for pid, c, manifest, err in results:
        c = c or {}
        if err:
            kept = KEEP_FAILED and pid in prev
            failed.append({'id': pid, 'manifestUrl': c.get('manifestUrl'), 'error': err,
                           'keptPreviousVersion': kept})
            if not kept:
                continue
            manifest = prev[pid]['manifest']
        packages.append({
            'id': pid,
            'title': c.get('title', ''),
            'iconUri': c.get('iconUri', ''),
            'manifestUrl': c.get('manifestUrl', ''),
            # Same as repogen (apidata.py): the package's shortDescription, else the manifest's
            # appDescription. The Homebrew Channel shows this field in the app details
            # (frontend/views/DetailsPanel.js) when there is no fullDescriptionUrl.
            'shortDescription': c.get('shortDescription') or (manifest or {}).get('appDescription') or '',
            'category': c.get('category', ''),
            'pool': str(c.get('pool', 'main')).strip(),
            'manifest': manifest,
        })
    # Same order as repo.webosbrew.org: by title, case-insensitive (A-Z); id breaks ties.
    packages.sort(key=lambda p: (str(p['title']).casefold(), p['id']))
    n = len(packages)
    return {'paging': {'page': 1, 'count': n, 'maxPage': 1, 'itemsTotal': n},
            'packages': packages}, failed


def diff(old, new):
    o = {p['id']: p['manifest'].get('version') for p in (old or {}).get('packages', [])}
    n = {p['id']: p['manifest'].get('version') for p in new['packages']}
    return {
        'added': sorted(set(n) - set(o)),
        'removed': sorted(set(o) - set(n)),
        'updated': {k: f'{o[k]} -> {n[k]}' for k in sorted(set(o) & set(n)) if o[k] != n[k]},
    }


def run_once(packages_dir=None):
    started = datetime.now(timezone.utc).isoformat(timespec='seconds')
    status = read_json(STATUS, {})
    status['lastCheck'] = started
    try:
        previous = read_json(APPS, None)
        pkgs = load_packages(packages_dir)
        if not pkgs:
            raise RuntimeError('the repo returned no packages')
        data, failed = build(pkgs, previous)
        changes = diff(previous, data)
        changed = previous != data
        if changed:
            write_json(APPS, data)
            status['lastChange'] = started
            status['lastChanges'] = changes
        write_json(FAILED, failed)
        status.update({'ok': True, 'error': None, 'packages': data['paging']['itemsTotal'],
                       'failed': len(failed), 'changed': changed})
        log.info('%d packages, %d failed, changed=%s %s', data['paging']['itemsTotal'],
                 len(failed), changed, json.dumps(changes, ensure_ascii=False) if changed else '')
        for f in failed:
            log.warning('manifest failed %s: %s', f['id'], f['error'])
    except Exception as e:  # noqa: BLE001
        status.update({'ok': False, 'error': f'{type(e).__name__}: {e}'})
        log.exception('regeneration failed; keeping the previous apps.json')
    write_json(STATUS, status)


def scheduler():
    while True:
        run_once()
        refresh_event.wait(INTERVAL * 60)
        refresh_event.clear()


class Handler(BaseHTTPRequestHandler):
    ROUTES = {'/': APPS, '/apps.json': APPS, '/failed.json': FAILED, '/status.json': STATUS}

    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path == '/refresh':
            refresh_event.set()
            return self._send(202, b'{"refresh":"scheduled"}')
        f = self.ROUTES.get(path)
        if not f:
            return self._send(404, b'{"error":"not found"}')
        try:
            with open(f, 'rb') as fh:
                return self._send(200, fh.read())
        except OSError:
            return self._send(503, b'{"error":"still generating, retry in a few seconds"}')

    do_HEAD = do_GET

    def log_message(self, fmt, *args):
        log.debug('%s - %s', self.address_string(), fmt % args)


def main():
    logging.basicConfig(level=os.environ.get('LOG_LEVEL', 'INFO'),
                        format='%(asctime)s %(levelname)s %(message)s')
    os.makedirs(DATA_DIR, exist_ok=True)
    threading.Thread(target=scheduler, daemon=True).start()
    log.info('Serving on :%d, checking every %d min', PORT, INTERVAL)
    ThreadingHTTPServer(('0.0.0.0', PORT), Handler).serve_forever()


if __name__ == '__main__':
    import sys
    if len(sys.argv) >= 2 and sys.argv[1] == 'once':
        # Usage: python app.py once [packages_dir]  -> generate once and exit
        logging.basicConfig(level='INFO', format='%(asctime)s %(levelname)s %(message)s')
        os.makedirs(DATA_DIR, exist_ok=True)
        run_once(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        main()
