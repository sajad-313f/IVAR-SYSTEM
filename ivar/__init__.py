"""IVAR GAMING — gaming lounge management platform."""
import html as htmllib
import json
import logging
import os
import re
import subprocess
import threading
import time
from logging.handlers import RotatingFileHandler

from flask import Flask, abort, redirect, request, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

from . import core


class TenantPathMiddleware:
    """Expose each customer under /c/<slug>/ while reusing the same Flask app safely."""
    _prefix = re.compile(r'^/c/([a-z0-9][a-z0-9_-]{1,47})(/.*)?
    app = Flask(__name__, static_folder=os.path.join(os.path.dirname(__file__), 'static'), static_url_path='')
    app.config.update(config or {})
    if os.environ.get('IVAR_TRUST_PROXY') == '1':   # behind the host's HTTPS proxy: trust one hop for scheme/host/IP
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    core.init_app(app)
    app.wsgi_app = TenantPathMiddleware(app.wsgi_app)

    from . import auth, hr, inventory, license, ops, reports, system, till, venue
    for m in (auth, ops, inventory, hr, reports, system, till, venue, license):
        app.register_blueprint(m.bp)
    app.before_request(license.gate)      # a sold copy that is not activated answers 402 to everything except the activation endpoints

    log_path = os.path.join(os.path.dirname(app.config['DB_PATH']), 'app.log')
    if not app.testing:
        h = RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=3, encoding='utf-8')
        h.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
        app.logger.addHandler(h)
        app.logger.setLevel(logging.INFO)

    @app.get('/go/<kind>/<token>')
    def go(kind, token):
        """Target of the links inside emails (verify / reset / confirm-email). A plain path, so it survives sign-in redirects and mail
        apps that drop the #fragment; it only forwards to the page that uses the token (nothing is consumed by this GET)."""
        if kind not in ('verify', 'reset', 'confirm-email') or not re.fullmatch(r'[A-Za-z0-9_-]{16,128}', token):
            abort(404)
        r = redirect(f'/#/{kind}/{token}', code=302)
        r.headers['Referrer-Policy'] = 'no-referrer'
        r.headers['Cache-Control'] = 'no-store'
        return r

    @app.get('/')
    def index():
        name = license.brand()
        if name == license.DEFAULT_BRAND:
            return _nocache(send_from_directory(app.static_folder, 'index.html'))
        # a sold copy shows ITS system name in the browser tab and under the iPhone/iPad home-screen icon
        with open(os.path.join(app.static_folder, 'index.html'), encoding='utf-8') as fh:
            page = fh.read()
        esc = htmllib.escape(name, quote=True)
        page = page.replace('<title>IVAR GAMING</title>', f'<title>{esc}</title>').replace('name="apple-mobile-web-app-title" content="IVAR GAMING"',
                                                                                         f'name="apple-mobile-web-app-title" content="{esc}"')
        return _nocache(app.response_class(page, mimetype='text/html'))

    @app.get('/manifest.webmanifest')
    def manifest():
        with open(os.path.join(app.static_folder, 'manifest.webmanifest'), encoding='utf-8') as fh:
            m = json.load(fh)
        m['name'] = m['short_name'] = license.brand()
        return _nocache(app.response_class(json.dumps(m, ensure_ascii=False), mimetype='application/manifest+json'))

    @app.get('/sw.js')
    def sw():
        return _nocache(send_from_directory(app.static_folder, 'sw.js', mimetype='application/javascript'))

    @app.get('/media/p/<name>')
    def product_photo(name):
        # product photos: random file names, so the address itself is the key; cached hard because a new photo gets a new name
        if not re.fullmatch(r'[0-9a-f]{24}\.(jpg|png|webp)', name):
            abort(404)
        r = send_from_directory(os.path.join(app.config['UPLOAD_DIR'], 'products'), name)
        r.headers['Cache-Control'] = 'private, max-age=604800, immutable'
        return r

    app.config['BUILD'] = _build_id()

    @app.get('/healthz')
    def healthz():
        return {'ok': True, 'build': app.config['BUILD']}

    @app.after_request
    def static_revalidate(resp):
        # app files must be re-checked on every load (ETag makes that cheap) so an update shows up right away on phones
        if not resp.headers.get('Cache-Control') and not request.path.startswith('/api/'):
            resp.headers['Cache-Control'] = 'no-cache'
        return resp

    if not app.testing and os.environ.get('IVAR_AUTOBACKUP', '1') == '1':
        _start_backup_thread(app)
    return app


APP_VERSION = '11'


def _build_id():
    """Version shown on the login/menu screens: the app version + the git commit this server process started from,
    so after an update you can see whether the running server really has the new code."""
    sha = ''
    try:
        sha = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:
        pass
    return f"{APP_VERSION}.{sha or os.environ.get('IVAR_BUILD') or 'dev'}"


def _nocache(resp):
    resp.headers['Cache-Control'] = 'no-cache'
    return resp


def _start_backup_thread(app):
    def loop():
        from .system import backup_now
        while True:
            try:
                with app.app_context():
                    d = app.config['BACKUP_DIR']
                    files = sorted(f for f in (os.listdir(d) if os.path.isdir(d) else []) if f.startswith('ivar-'))
                    last = os.path.getmtime(os.path.join(d, files[-1])) if files else 0
                    if time.time() - last > 23 * 3600:
                        name, size = backup_now(d)
                        app.logger.info('auto backup %s (%d bytes)', name, size)
            except Exception:  # noqa: BLE001
                app.logger.exception('auto backup failed')
            time.sleep(3600)
    threading.Thread(target=loop, daemon=True, name='ivar-backup').start()
)

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        path = environ.get('PATH_INFO', '') or '/'
        match = self._prefix.fullmatch(path)
        if match:
            prefix = '/c/' + match.group(1)
            environ['ivar.tenant_slug'] = match.group(1)
            environ['SCRIPT_NAME'] = (environ.get('SCRIPT_NAME', '') or '') + prefix
            environ['PATH_INFO'] = match.group(2) or '/'
        return self.app(environ, start_response)


def create_app(config=None):
    app = Flask(__name__, static_folder=os.path.join(os.path.dirname(__file__), 'static'), static_url_path='')
    app.config.update(config or {})
    if os.environ.get('IVAR_TRUST_PROXY') == '1':   # behind the host's HTTPS proxy: trust one hop for scheme/host/IP
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    core.init_app(app)

    from . import auth, hr, inventory, license, ops, reports, system, till, venue
    for m in (auth, ops, inventory, hr, reports, system, till, venue, license):
        app.register_blueprint(m.bp)
    app.before_request(license.gate)      # a sold copy that is not activated answers 402 to everything except the activation endpoints

    log_path = os.path.join(os.path.dirname(app.config['DB_PATH']), 'app.log')
    if not app.testing:
        h = RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=3, encoding='utf-8')
        h.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
        app.logger.addHandler(h)
        app.logger.setLevel(logging.INFO)

    @app.get('/go/<kind>/<token>')
    def go(kind, token):
        """Target of the links inside emails (verify / reset / confirm-email). A plain path, so it survives sign-in redirects and mail
        apps that drop the #fragment; it only forwards to the page that uses the token (nothing is consumed by this GET)."""
        if kind not in ('verify', 'reset', 'confirm-email') or not re.fullmatch(r'[A-Za-z0-9_-]{16,128}', token):
            abort(404)
        r = redirect(f'/#/{kind}/{token}', code=302)
        r.headers['Referrer-Policy'] = 'no-referrer'
        r.headers['Cache-Control'] = 'no-store'
        return r

    @app.get('/')
    def index():
        name = license.brand()
        if name == license.DEFAULT_BRAND:
            return _nocache(send_from_directory(app.static_folder, 'index.html'))
        # a sold copy shows ITS system name in the browser tab and under the iPhone/iPad home-screen icon
        with open(os.path.join(app.static_folder, 'index.html'), encoding='utf-8') as fh:
            page = fh.read()
        esc = htmllib.escape(name, quote=True)
        page = page.replace('<title>IVAR GAMING</title>', f'<title>{esc}</title>').replace('name="apple-mobile-web-app-title" content="IVAR GAMING"',
                                                                                         f'name="apple-mobile-web-app-title" content="{esc}"')
        return _nocache(app.response_class(page, mimetype='text/html'))

    @app.get('/manifest.webmanifest')
    def manifest():
        with open(os.path.join(app.static_folder, 'manifest.webmanifest'), encoding='utf-8') as fh:
            m = json.load(fh)
        m['name'] = m['short_name'] = license.brand()
        return _nocache(app.response_class(json.dumps(m, ensure_ascii=False), mimetype='application/manifest+json'))

    @app.get('/sw.js')
    def sw():
        return _nocache(send_from_directory(app.static_folder, 'sw.js', mimetype='application/javascript'))

    @app.get('/media/p/<name>')
    def product_photo(name):
        # product photos: random file names, so the address itself is the key; cached hard because a new photo gets a new name
        if not re.fullmatch(r'[0-9a-f]{24}\.(jpg|png|webp)', name):
            abort(404)
        r = send_from_directory(os.path.join(app.config['UPLOAD_DIR'], 'products'), name)
        r.headers['Cache-Control'] = 'private, max-age=604800, immutable'
        return r

    app.config['BUILD'] = _build_id()

    @app.get('/healthz')
    def healthz():
        return {'ok': True, 'build': app.config['BUILD']}

    @app.after_request
    def static_revalidate(resp):
        # app files must be re-checked on every load (ETag makes that cheap) so an update shows up right away on phones
        if not resp.headers.get('Cache-Control') and not request.path.startswith('/api/'):
            resp.headers['Cache-Control'] = 'no-cache'
        return resp

    if not app.testing and os.environ.get('IVAR_AUTOBACKUP', '1') == '1':
        _start_backup_thread(app)
    return app


APP_VERSION = '11'


def _build_id():
    """Version shown on the login/menu screens: the app version + the git commit this server process started from,
    so after an update you can see whether the running server really has the new code."""
    sha = ''
    try:
        sha = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:
        pass
    return f"{APP_VERSION}.{sha or os.environ.get('IVAR_BUILD') or 'dev'}"


def _nocache(resp):
    resp.headers['Cache-Control'] = 'no-cache'
    return resp


def _start_backup_thread(app):
    def loop():
        from .system import backup_now
        while True:
            try:
                with app.app_context():
                    d = app.config['BACKUP_DIR']
                    files = sorted(f for f in (os.listdir(d) if os.path.isdir(d) else []) if f.startswith('ivar-'))
                    last = os.path.getmtime(os.path.join(d, files[-1])) if files else 0
                    if time.time() - last > 23 * 3600:
                        name, size = backup_now(d)
                        app.logger.info('auto backup %s (%d bytes)', name, size)
            except Exception:  # noqa: BLE001
                app.logger.exception('auto backup failed')
            time.sleep(3600)
    threading.Thread(target=loop, daemon=True, name='ivar-backup').start()
