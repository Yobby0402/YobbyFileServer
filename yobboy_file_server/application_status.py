from concurrent.futures import ThreadPoolExecutor
from threading import Lock, Thread
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from flask import abort, jsonify

CRAFT_APPS = {
    'photocraft': 'PhotoCraft', 'vectorcraft': 'VectorCraft', 'filmcraft': 'FilmCraft',
    'lightcraft': 'LightCraft', 'pdfcraft': 'PdfCraft', 'effectcraft': 'EffectCraft',
    'designcraft': 'DesignCraft', 'figcraft': 'FigCraft', 'wordcraft': 'WordCraft',
    'soundcraft': 'SoundCraft', 'deckcraft': 'DeckCraft', 'cadcraft': 'CADCraft',
    'gridcraft': 'GridCraft', 'texturecraft': 'TextureCraft', 'materialcraft': 'MaterialCraft',
    'craft-anything': 'Craft Anything',
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def craft_status(internal, public):
    if not internal or urlsplit(public).scheme != 'https' or not urlsplit(public).netloc:
        return {}

    def probe(key):
        try:
            with build_opener(NoRedirect()).open(f'{internal}/readyz/{key}', timeout=0.6) as response:
                return key, f'{public}/{key}/' if response.status == 200 else None
        except (HTTPError, URLError, OSError):
            return key, None

    with ThreadPoolExecutor(max_workers=len(CRAFT_APPS)) as pool:
        return dict(pool.map(probe, CRAFT_APPS))


def register_application_status(app, is_logged_in):
    cache_lock = Lock()
    links = {}
    next_probe = 0
    probing = False

    def refresh():
        nonlocal links, next_probe, probing
        try:
            result = craft_status(app.config.get('CRAFT_INTERNAL_URL', ''), app.config.get('CRAFT_PUBLIC_URL', ''))
            with cache_lock:
                links = result
        finally:
            with cache_lock:
                next_probe = monotonic() + 10
                probing = False

    @app.get('/api/applications')
    def application_status():
        if not is_logged_in():
            abort(401)
        nonlocal probing
        with cache_lock:
            if not probing and monotonic() >= next_probe:
                probing = True
                Thread(target=refresh, daemon=True).start()
            apps = [{'id': key, 'href': links.get(key)} for key in CRAFT_APPS]
            if app.config.get('CRAFT_SHARE_DIR') and links.get('pdfcraft'):
                next(item for item in apps if item['id'] == 'pdfcraft')['hosted'] = (
                    links['pdfcraft'].removesuffix('/pdfcraft/') + '/yfs-pdfcraft/'
                )
            return jsonify(refreshing=probing, applications=apps)
