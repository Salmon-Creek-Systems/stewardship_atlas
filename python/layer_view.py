"""Layer view: one vector layer on a basemap, rendered on request, never stored.

The console's Dataset menu ("View") and the overlook's change list open it at
``/api/layer_view/{atlas}/{version}/{layer}``. The page is the ordinary webmap
page (templates/map.html, webmap.js), built by the same ``webmap_json`` the
webmap outlet uses, so the layer looks exactly as it does in the atlas and the
usual controls work: basemap picker, legend, feature popups, Share, Go to.

What makes it work without being an outlet:

* **No files.** The HTML is rendered per request from the atlas config. Nothing
  is written, so there is nothing to keep current or publish.
* **A ``<base href>`` at the version's webmap outlet.** The page's relative
  references (``css/``, ``js/``, ``../../layers/{layer}/…``, the Home link)
  then resolve exactly as they do for that version's real webmap, so the layer
  data comes from ``{atlas}/{version}/layers/`` through CloudFront, under
  CloudFront's own access rules: staging is behind the login cookie, and a
  published version only holds the public layers its outlets reference.
* **The version is in the path, not the query,** so Share (which builds its
  link from ``location.pathname``) gives a link back to this same view.

The style comes from the staging config even when viewing a published
version, so a layer restyled since that release shows in its new style.
"""

import re

VECTOR_TYPES = ('point', 'linestring', 'polygon')
# A published version name: a timestamp today, but anything path-safe works.
VERSION_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$')
LAYER_RE = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$')
# Outlet the page borrows its css/js and relative paths from.
BASE_OUTLET = 'webmap'
VIEW_ASSET = '_layer_view'


class LayerViewError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def check_request(version: str, layer: str) -> None:
    """Refuse malformed names before anything is opened."""
    if not VERSION_RE.match(version or ''):
        raise LayerViewError(f"not a version name: {version!r}")
    if not LAYER_RE.match(layer or ''):
        raise LayerViewError(f"not a layer name: {layer!r}")


def layer_def(config: dict, layer: str) -> dict:
    for lyr in (config.get('dataswale') or {}).get('layers') or []:
        if lyr.get('name') == layer:
            if lyr.get('geometry_type') not in VECTOR_TYPES:
                raise LayerViewError(
                    f"'{layer}' is a {lyr.get('geometry_type')} layer; the layer view shows vector layers")
            return lyr
    raise LayerViewError(f"no layer '{layer}' in this atlas", status=404)


def required_role(config: dict, layer: str, version: str) -> str:
    """Who may open the view: anyone for a public layer in a published version,
    otherwise a member of the atlas (staging is unpublished work)."""
    import atlas_auth
    import atlas_store
    import federation
    lyr = layer_def(config, layer)
    if version != 'staging' and atlas_store.is_public(federation.layer_access(lyr)):
        return atlas_auth.PUBLIC
    return atlas_auth.INTERNAL


def view_config(config: dict, layer: str) -> dict:
    """A shallow copy of the config with a one-layer outlet the webmap code can build."""
    assets = dict(config.get('assets') or {})
    assets[VIEW_ASSET] = {'in_layers': [layer]}
    return {**config, 'assets': assets}


def base_href(atlas: str, version: str) -> str:
    return f"/{atlas}/{version}/outlets/{BASE_OUTLET}/"


def inject_base(html: str, href: str) -> str:
    """Put <base href> first in <head>, ahead of every relative URL it must govern."""
    tag = f'<base href="{href}">'
    out, n = re.subn(r'<head>', '<head>\n    ' + tag, html, count=1)
    if not n:
        raise ValueError('map template has no <head>')
    return out


def page_title(config: dict, layer: str) -> str:
    import map_style
    lyr = layer_def(config, layer)
    name = lyr.get('display_name') or layer.replace('_', ' ').capitalize()
    return f"{name} · {map_style.atlas_display_name(config)}"


def render(config: dict, layer: str, version: str) -> str:
    """The layer view's HTML. Imports the webmap builder lazily (outlets is heavy)."""
    import outlets
    layer_def(config, layer)
    cfg = view_config(config, layer)
    # No sprite: icon layers fall back to loading their PNG from /local/, which
    # needs no files written for this page.
    map_data = outlets.webmap_json(cfg, VIEW_ASSET, sprite_json=None)
    html = outlets.render_map_page(cfg, page_title(config, layer), map_data,
                                   show_user_location=True, offer_lidar_basemap=False)
    return inject_base(html, base_href(config['name'], version))
