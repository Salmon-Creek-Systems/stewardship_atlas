#!/usr/bin/env python3
"""
3D Terrain View Generator for Stewardship Atlas
Uses MapLibre GL JS to create 3D terrain visualization from existing elevation data.
"""

import html
import json
from pathlib import Path
from typing import Any, Dict, List, Tuple
import versioning
import utils
import map_style


_VECTOR_INCLUDE_TYPES = {'linestring', 'point', 'polygon'}
_INDEX_SUFFIXES = ('_index',)
_GLYPHS_URL = 'https://fonts.undpgeohub.org/fonts/{fontstack}/{range}.pbf'
_AWS_TERRAIN_TILES = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'

# Camera route animation defaults: height above the aimed-at ground point (m),
# camera angle (MapLibre pitch: 0 = straight down, 85 = MapLibre 4's max), and
# total duration (s) to traverse every line in the layer.
_ROUTE_DEFAULTS = {'height': 300, 'angle': 45, 'secs': 240}

# Layer names containing any of these substrings start visible; all others start hidden.
_DEFAULT_VISIBLE_PATTERNS = ('road', 'creek', 'stream', 'photo')


def _is_default_visible(name: str) -> bool:
    name_lower = name.lower()
    return any(p in name_lower for p in _DEFAULT_VISIBLE_PATTERNS)


def _build_vector_overlay(config: Dict[str, Any], in_layers: List[str] = None,
                          visible_layers: List[str] = None) -> Tuple[dict, list, list]:
    """
    Build MapLibre sources, layers, and toggle info for non-index vector layers.
    Returns (sources_dict, layers_list, toggle_list).
    Layer order: polygons first, then lines, then points.
    Each toggle_list item: {ids, label, visible} where ids covers geometry + label layers.
    If in_layers is provided, only those layers are included (order preserved from config).
    If visible_layers is provided, exactly those start visible; otherwise the name
    patterns in _DEFAULT_VISIBLE_PATTERNS decide.
    """
    sources = {}
    polygon_layers: List[dict] = []
    line_layers: List[dict] = []
    point_layers: List[dict] = []
    toggle_list: List[dict] = []

    for layer in config['dataswale']['layers']:
        name = layer['name']
        geom_type = layer.get('geometry_type', '')
        if geom_type not in _VECTOR_INCLUDE_TYPES:
            continue
        if any(name.endswith(s) for s in _INDEX_SUFFIXES):
            continue
        if in_layers is not None and name not in in_layers:
            continue

        visible = (name in visible_layers) if visible_layers is not None else _is_default_visible(name)
        visibility = 'visible' if visible else 'none'

        sources[name] = {'type': 'geojson', 'data': f'../../layers/{name}/{name}.geojson'}
        color = utils.rgb_to_css(layer.get('color', [150, 150, 150]))
        layer_id = f'{name}-layer'
        toggle_ids = [layer_id]

        if geom_type == 'polygon':
            fill_color = utils.rgb_to_css(layer.get('fill_color', layer.get('color', [150, 150, 150])))
            polygon_layers.append({
                'id': layer_id, 'type': 'fill', 'source': name,
                'layout': {'visibility': visibility},
                'paint': {
                    'fill-color': fill_color,
                    'fill-opacity': layer.get('fill_opacity', 0.4),
                    'fill-outline-color': color,
                }
            })
            symbol_placement = 'point'
        elif geom_type == 'linestring':
            line_layers.append({
                'id': layer_id, 'type': 'line', 'source': name,
                'layout': {'visibility': visibility},
                'paint': {
                    'line-color': color,
                    'line-width': ['coalesce', ['get', 'vector_width'], 2],
                }
            })
            symbol_placement = 'line'
        elif geom_type == 'point':
            point_layers.append({
                'id': layer_id, 'type': 'circle', 'source': name,
                'layout': {'visibility': visibility},
                'paint': {
                    'circle-color': color,
                    'circle-radius': 5,
                    'circle-stroke-width': 1,
                    'circle-stroke-color': '#ffffff',
                }
            })
            symbol_placement = 'point'

        # Add label layer for layers that opt in and don't use sprites
        if layer.get('add_labels') and not layer.get('symbol'):
            label_id = f'{name}-label-layer'
            label_layer = {
                'id': label_id,
                'type': 'symbol',
                'source': name,
                'minzoom': layer.get('label_minzoom', 13),
                'layout': {
                    'visibility': visibility,
                    'symbol-placement': symbol_placement,
                    'text-field': ['get', 'name'],
                    'text-font': ['Open Sans Regular'],
                    'text-size': 12,
                },
                'paint': {
                    'text-color': '#ffffff',
                    'text-halo-color': 'rgba(0,0,0,0.7)',
                    'text-halo-width': 2,
                }
            }
            if 'label_maxzoom' in layer:
                label_layer['maxzoom'] = layer['label_maxzoom']
            # Append label after the geometry layer bucket it belongs to
            if geom_type == 'polygon':
                polygon_layers.append(label_layer)
            elif geom_type == 'linestring':
                line_layers.append(label_layer)
            else:
                point_layers.append(label_layer)
            toggle_ids.append(label_id)

        toggle_list.append({
            'name': name,
            'ids': toggle_ids,
            'label': name.replace('_', ' ').title(),
            'visible': visible,
            'geometry_type': geom_type,
        })

    return sources, polygon_layers + line_layers + point_layers, toggle_list


_COLLAPSE_BTN = '<button class="panel-collapse-btn" title="Collapse panel">&#x25be;</button>'


def _build_view_panel_html(toggle_list: list) -> str:
    """Bottom-left View panel: Share view, the layer toggles, then the terrain sliders.

    Always renders, so Share view and the sliders are there even for atlases
    with no overlay layers; the Layers list only appears when there are some.
    """
    lines = [
        '<div class="panel view-panel">',
        '    <div class="panel-head">',
        f'        {_COLLAPSE_BTN}',
        '        <button id="share-view-btn" class="share-view-btn">&#x1f517; Share view</button>',
        '        <a href="/local/documents/help/3d_terrain_view.html" target="_blank" class="help-icon" title="Help: 3D view">?</a>',
        '    </div>',
        '    <div class="panel-body">',
    ]
    if toggle_list:
        lines += [
            '        <div class="panel-heading">Layers</div>',
            '        <div class="layer-panel-list">',
        ]
        for t in toggle_list:
            ids_attr = ','.join(t['ids'])
            checked = ' checked' if t['visible'] else ''
            lines.append(
                f'            <label>'
                f'<input type="checkbox" data-layers="{ids_attr}" data-name="{t["name"]}"{checked}> '
                f'{t["label"]}</label>'
            )
        lines += ['        </div>']
    lines += [
        '        <div class="terrain-controls">',
        '            <label>Exaggeration',
        '                <input type="range" id="exaggeration" min="0.1" max="3" step="0.1" value="1.5">',
        '                <span id="exaggeration-value">1.5x</span></label>',
        '            <label>Pitch',
        '                <input type="range" id="pitch" min="0" max="85" step="5" value="60">',
        '                <span id="pitch-value">60&deg;</span></label>',
        '        </div>',
        '    </div>',
        '</div>',
    ]
    return '\n'.join(lines)


def _build_route_panel_html(route_layers: list) -> str:
    """'Animate Camera' controls; empty when the 3D view has no line layers.

    One line (label, layer dropdown, help) until a layer is chosen; the camera
    settings and buttons then appear beneath it.
    """
    if not route_layers:
        return ''
    options = '\n'.join(
        f'                    <option value="{t["name"]}">{t["label"]}</option>'
        for t in route_layers
    )
    return f'''
            <div class="route-controls">
                <div class="route-row">
                    <span class="route-title">Animate Camera</span>
                    <select id="route-layer">
                    <option value="">Choose a layer&hellip;</option>
{options}
                    </select>
                    <a href="/local/documents/help/3d_terrain_view.html#animating-a-camera-route" target="_blank" class="help-icon" title="Help: animate camera">?</a>
                </div>
                <div id="route-details" hidden>
                    <label>Height above ground (m): <input type="number" id="route-height" min="1" step="50" value="{_ROUTE_DEFAULTS['height']}"></label>
                    <label>Camera angle (&deg;): <input type="number" id="route-angle" min="0" max="85" step="5" value="{_ROUTE_DEFAULTS['angle']}"></label>
                    <label>Duration (s): <input type="number" id="route-secs" min="1" step="10" value="{_ROUTE_DEFAULTS['secs']}"></label>
                    <div class="route-buttons">
                        <button id="route-play" disabled>&#x25b6; Play</button>
                        <button id="route-stop" disabled>&#x25a0; Stop</button>
                    </div>
                </div>
                <div id="route-status" class="route-status"></div>
            </div>'''


# Camera route playback. The camera aims at a point moving along the line at a
# constant pace; MapLibre puts that point on the terrain, so the camera follows
# the ground. Height above ground becomes a zoom via the camera-to-center
# distance. Bearing points ROUTE_LOOKAHEAD_M further along the line, so turns
# swing gradually instead of snapping at every vertex. Every line in the layer
# is played in file order; the camera jumps between disconnected lines.
# Plain ?route=&height=&angle=&secs= params are accepted alongside the ?s= state.
_ROUTE_JS = """
        const ROUTE_URLS = __ROUTE_URLS__;
        const ROUTE_LOOKAHEAD_M = 150;
        const ROUTE_SMOOTH_M = 75;         // averaging half-window along the line
        const ROUTE_SMOOTH_SAMPLES = 6;    // samples each side of the target
        const ROUTE_BEARING_TAU_S = 0.6;   // bearing ease time constant
        const ROUTE_MAX_ZOOM = 22;
        const BASE_MAX_ZOOM = map.getMaxZoom();
        const route = {layer: '', legs: [], total: 0, playing: false, progress: 0,
                       startedAt: 0, secs: 60, raf: null, bearing: null, lastFrame: null};
        const routeEls = {
            layer: document.getElementById('route-layer'),
            details: document.getElementById('route-details'),
            height: document.getElementById('route-height'),
            angle: document.getElementById('route-angle'),
            secs: document.getElementById('route-secs'),
            play: document.getElementById('route-play'),
            stop: document.getElementById('route-stop'),
            status: document.getElementById('route-status'),
        };

        function haversineM(a, b) {
            const R = 6371008.8, rad = Math.PI / 180;
            const dLat = (b[1] - a[1]) * rad, dLng = (b[0] - a[0]) * rad;
            const h = Math.sin(dLat / 2) ** 2 +
                Math.cos(a[1] * rad) * Math.cos(b[1] * rad) * Math.sin(dLng / 2) ** 2;
            return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
        }

        function bearingDeg(a, b) {
            const rad = Math.PI / 180;
            const y = Math.sin((b[0] - a[0]) * rad) * Math.cos(b[1] * rad);
            const x = Math.cos(a[1] * rad) * Math.sin(b[1] * rad) -
                Math.sin(a[1] * rad) * Math.cos(b[1] * rad) * Math.cos((b[0] - a[0]) * rad);
            return Math.atan2(y, x) / rad;
        }

        // One leg per LineString (or MultiLineString part), with cumulative metres per
        // vertex. A smoothed layer (camera_route_smooth eddy) also carries
        // camera_lift_m, one value per vertex: metres added to the height slider there.
        // Lines without it get zero lift, so they fly exactly as before.
        function buildRouteLegs(fc) {
            const parts = [];
            ((fc && fc.features) || []).forEach(f => {
                const g = f && f.geometry;
                if (!g) return;
                const lift = f.properties && f.properties.camera_lift_m;
                if (g.type === 'LineString') parts.push({coords: g.coordinates, lift});
                else if (g.type === 'MultiLineString') g.coordinates.forEach(c => parts.push({coords: c, lift: null}));
            });
            const legs = [];
            parts.forEach(({coords, lift}) => {
                const usable = Array.isArray(lift) && lift.length === (coords || []).length;
                const pts = [], lifts = [];
                (coords || []).forEach((c, i) => {
                    if (!Array.isArray(c) || c.length < 2) return;
                    pts.push([c[0], c[1]]);
                    lifts.push(usable && Number.isFinite(lift[i]) ? lift[i] : 0);
                });
                if (pts.length < 2) return;
                const cum = [0];
                for (let i = 1; i < pts.length; i++) cum.push(cum[i - 1] + haversineM(pts[i - 1], pts[i]));
                const len = cum[cum.length - 1];
                if (len > 0) legs.push({pts, lifts, cum, len});
            });
            return legs;
        }

        // Position and lift at distance d along a leg, interpolated between vertices.
        function sampleAlong(leg, d) {
            d = Math.max(0, Math.min(leg.len, d));
            let lo = 1, hi = leg.cum.length - 1;
            while (lo < hi) {
                const mid = (lo + hi) >> 1;
                if (leg.cum[mid] < d) lo = mid + 1; else hi = mid;
            }
            const seg = leg.cum[lo] - leg.cum[lo - 1];
            const t = seg > 0 ? (d - leg.cum[lo - 1]) / seg : 0;
            const a = leg.pts[lo - 1], b = leg.pts[lo];
            return {pt: [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t],
                    lift: leg.lifts[lo - 1] + (leg.lifts[lo] - leg.lifts[lo - 1]) * t};
        }

        // Triangle-weighted average of position and lift over +-ROUTE_SMOOTH_M along
        // the leg: rounds any corner the eddy left (or a raw line's every corner) and
        // the apex the eddy's lift has on ridge tops. Clamped at the leg's ends.
        function smoothedAlong(leg, d) {
            const n = ROUTE_SMOOTH_SAMPLES;
            let x = 0, y = 0, lift = 0, wsum = 0;
            for (let k = -n; k <= n; k++) {
                const w = n + 1 - Math.abs(k);
                const s = sampleAlong(leg, d + k * ROUTE_SMOOTH_M / n);
                x += w * s.pt[0]; y += w * s.pt[1]; lift += w * s.lift; wsum += w;
            }
            return {pt: [x / wsum, y / wsum], lift: lift / wsum};
        }

        // Turn the camera toward `target` bearing at most as fast as an exponential
        // ease with ROUTE_BEARING_TAU_S, the shorter way round.
        function easeBearing(current, target, dtSecs) {
            if (current === null) return target;
            const diff = ((target - current + 540) % 360) - 180;
            const k = 1 - Math.exp(-Math.max(0, dtSecs) / ROUTE_BEARING_TAU_S);
            return current + diff * k;
        }

        function legAt(dist) {
            for (let k = 0; k < route.legs.length; k++) {
                const leg = route.legs[k];
                if (dist <= leg.len || k === route.legs.length - 1) return {leg, d: Math.min(dist, leg.len)};
                dist -= leg.len;
            }
        }

        function routeNumber(el, def, lo, hi) {
            const v = parseFloat(el.value);
            return Number.isFinite(v) ? Math.min(hi, Math.max(lo, v)) : def;
        }

        function routeParams() {
            return {
                h: routeNumber(routeEls.height, __DEF_HEIGHT__, 1, 100000),
                c: routeNumber(routeEls.angle, __DEF_ANGLE__, 0, 85),
                d: routeNumber(routeEls.secs, __DEF_SECS__, 1, 86400),
            };
        }

        // Zoom that puts the camera h metres above the aimed-at ground point at this pitch.
        function zoomForHeight(h, pitchDeg, lat) {
            const tr = map.transform;
            const camPx = (tr && tr.cameraToCenterDistance) || 1.5 * map.getCanvas().clientHeight;
            const camM = h / Math.max(Math.cos(pitchDeg * Math.PI / 180), 0.05);
            const metresPerPx = camM / camPx;
            const z = Math.log2(40075016.686 * Math.cos(lat * Math.PI / 180) / (512 * metresPerPx));
            return Math.max(0, Math.min(ROUTE_MAX_ZOOM, z));
        }

        function setRouteStatus(msg) { routeEls.status.textContent = msg; }

        function setRouteButtons() {
            const ready = route.legs.length > 0;
            routeEls.play.disabled = !ready;
            routeEls.stop.disabled = !ready || (!route.playing && route.progress === 0);
            routeEls.play.innerHTML = route.playing ? '&#x275a;&#x275a; Pause' : '&#x25b6; Play';
        }

        function routeFrame(now) {
            if (!route.playing) return;
            const p = routeParams();  // height and angle can be changed mid-flight
            const frac = Math.min(1, route.progress + (now - route.startedAt) / (route.secs * 1000));
            const {leg, d} = legAt(frac * route.total);
            const here = smoothedAlong(leg, d);
            const center = here.pt;
            const ahead = smoothedAlong(leg, d + ROUTE_LOOKAHEAD_M).pt;
            const dt = route.lastFrame === null ? 0 : (now - route.lastFrame) / 1000;
            route.lastFrame = now;
            if (haversineM(center, ahead) > 1) {
                route.bearing = easeBearing(route.bearing, bearingDeg(center, ahead), dt);
            }
            // MapLibre refreshes the target's ground elevation only when it renders,
            // so it still holds the previous frame's ground. queryTerrainElevation
            // gives (new ground - that), which we add so the camera height is right
            // even on slow devices where frames are far apart. here.lift is the
            // smoothed layer's extra height (0 on a raw line), on top of the slider.
            const lag = map.queryTerrainElevation(center) || 0;
            map.jumpTo({
                center,
                zoom: zoomForHeight(Math.max(1, p.h + here.lift + lag), p.c, center[1]),
                pitch: p.c,
                bearing: route.bearing === null ? map.getBearing() : route.bearing,
            });
            if (frac >= 1) {
                routeStop(true);
                setRouteStatus('Finished. Press Play to run it again.');
                return;
            }
            route.raf = requestAnimationFrame(routeFrame);
        }

        function routePlay() {
            if (!route.legs.length || route.playing) return;
            // MapLibre 4.7.1 leaves _elevationFreeze stuck true after any animated
            // (non-gesture) camera move on terrain -- fitBounds, the zoom/compass
            // buttons -- until the next drag. While stuck, the ground elevation under
            // the camera's target is never refreshed, so the camera stays at the old
            // height, sinks into rising terrain, and MapLibre flattens the pitch.
            map.stop();
            if (map._elevationFreeze) map._elevationFreeze = false;
            route.secs = routeParams().d;
            route.playing = true;
            route.startedAt = performance.now();
            route.lastFrame = null;
            map.setMaxZoom(ROUTE_MAX_ZOOM);
            setRouteButtons();
            route.raf = requestAnimationFrame(routeFrame);
        }

        function routePause() {
            if (!route.playing) return;
            route.progress = Math.min(1, route.progress + (performance.now() - route.startedAt) / (route.secs * 1000));
            route.playing = false;
            cancelAnimationFrame(route.raf);
            setRouteButtons();
        }

        // keepView: leave the camera where the flight ended (restoring the normal
        // max zoom would pull a low camera back up).
        function routeStop(keepView) {
            route.playing = false;
            route.progress = 0;
            route.bearing = null;
            cancelAnimationFrame(route.raf);
            if (!keepView) map.setMaxZoom(BASE_MAX_ZOOM);
            setRouteButtons();
        }

        async function loadRoute(name, opts) {
            routeStop();
            route.layer = name;
            route.legs = [];
            route.total = 0;
            setRouteButtons();
            routeEls.details.hidden = !name;
            if (!name) { setRouteStatus(''); return false; }
            setRouteStatus('Loading route...');
            let fc;
            try {
                const resp = await fetch(ROUTE_URLS[name]);
                fc = await resp.json();
            } catch (e) {
                setRouteStatus('Could not load this layer.');
                return false;
            }
            if (route.layer !== name) return false;  // selection changed while loading
            route.legs = buildRouteLegs(fc);
            route.total = route.legs.reduce((s, l) => s + l.len, 0);
            setRouteButtons();
            if (!route.legs.length) {
                setRouteStatus('No lines to follow in this layer.');
                return false;
            }
            const km = (route.total / 1000).toFixed(1);
            setRouteStatus(route.legs.length > 1
                ? `${km} km in ${route.legs.length} separate lines; the camera jumps between them.`
                : `${km} km route.`);
            if (opts.show) {
                const cb = document.querySelector(`.layer-panel-list input[data-name="${name}"]`);
                if (cb && !cb.checked) {
                    cb.checked = true;
                    cb.dataset.layers.split(',').forEach(id => {
                        if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', 'visible');
                    });
                }
            }
            if (opts.fit) {
                // Frame the whole route so its terrain tiles load before playback.
                // jumpTo, not fitBounds: see the elevation note in routePlay.
                const b = new maplibregl.LngLatBounds();
                route.legs.forEach(l => l.pts.forEach(pt => b.extend(pt)));
                const cam = map.cameraForBounds(b, {padding: 60});
                if (cam) map.jumpTo(cam);
            }
            return true;
        }

        routeEls.layer.addEventListener('change', e => loadRoute(e.target.value, {fit: true, show: true}));
        routeEls.play.addEventListener('click', () => route.playing ? routePause() : routePlay());
        routeEls.stop.addEventListener('click', () => { routeStop(); setRouteStatus(''); });

        function routeShareState() {
            if (!route.layer) return {};
            const p = routeParams();
            return {p: route.layer, h: p.h, c: p.c, d: p.d};
        }

        // A shared link naming a route loads it and starts playing once the map settles.
        function initRouteFromUrl(st) {
            const q = new URLSearchParams(window.location.search);
            const s = st || {};
            const name = q.get('route') || s.p;
            if (!name) return;
            if (!(name in ROUTE_URLS)) {
                setRouteStatus(`No line layer named "${name}" in this 3D view.`);
                return;
            }
            const pick = (key, short) => q.get(key) !== null ? q.get(key) : s[short];
            [['height', 'h', routeEls.height], ['angle', 'c', routeEls.angle], ['secs', 'd', routeEls.secs]]
                .forEach(([key, short, el]) => {
                    const v = pick(key, short);
                    if (v !== undefined && v !== null && v !== '') el.value = v;
                });
            routeEls.layer.value = name;
            loadRoute(name, {fit: false, show: false}).then(ok => {
                if (!ok) return;
                let started = false;
                const go = () => { if (!started) { started = true; routePlay(); } };
                map.once('idle', go);
                setTimeout(go, 4000);
            });
        }"""



# ── Viewfinder ───────────────────────────────────────────────────────────────
# Stand at a point, aim at something on the skyline (a peak, a lookout), and
# take that sight line back to the 2D web map, where it is drawn as a ray from
# the point so you can see what it lines up with.
#
# * The observer is `v` in the share state ([lat, lng]); the web map's 3D link
#   sets it from its pin, else from the map centre. With no `v` it is the
#   view's starting centre.
# * Hold R and click (or tap Aim, then tap) to cast a ray from the observer
#   through the clicked ground point. A ray is [bearing°, distance m to the
#   clicked point]; it is drawn out to RAY_LENGTH_M. Hold O and click to move
#   the observer (clears the rays).
# * "Stand here" puts the camera at eye height over the observer, looking
#   along the current bearing.
# * "Show on 2D map" opens ../webmap/ with the rays in `vf` (webmap.js draws
#   them), keeping the web map view the 3D link came from (`w`, its ?s= blob).
# Nothing is stored: rays live in the URL only.
_VIEWFINDER_PANEL_HTML = """
        <div class="panel viewfinder-panel">
            <div class="panel-head">
                <button class="panel-collapse-btn" title="Collapse panel">&#x25be;</button>
                <span class="vf-title">Viewfinder</span>
                <a href="/local/documents/help/viewfinder.html" target="_blank" class="help-icon" title="Help: viewfinder">?</a>
            </div>
            <div class="panel-body">
                <div class="vf-hint">Hold <kbd>R</kbd> and click a peak to cast a sight line from <span class="vf-dot"></span>.
                    <kbd>O</kbd>-click moves the observer.</div>
                <ul id="vf-rays" class="vf-rays"></ul>
                <div class="vf-buttons">
                    <button id="vf-aim" title="Cast one sight line with the next tap">Aim</button>
                    <button id="vf-stand" title="Camera at eye height over the observer">Stand here</button>
                </div>
                <div class="vf-buttons">
                    <button id="vf-2d" class="vf-primary" title="Open the 2D map with these sight lines">Show on 2D map</button>
                    <button id="vf-clear" title="Remove every sight line">Clear</button>
                </div>
            </div>
        </div>"""

_VIEWFINDER_CSS = """
        .viewfinder-panel { top: 10px; left: 10px; max-width: 250px; }
        .viewfinder-panel.collapsed .panel-body { display: none; }
        .vf-title { font-weight: bold; flex: 1; }
        .vf-hint { font-size: 12px; color: #333; margin: 6px 0; line-height: 1.4; }
        .vf-hint kbd { border: 1px solid #999; border-radius: 3px; padding: 0 4px; background: #fff; font-size: 11px; }
        .vf-dot, .vf-observer { display: inline-block; width: 10px; height: 10px; border-radius: 50%;
            background: #ff6a00; border: 2px solid #fff; box-shadow: 0 0 0 1px #ff6a00; vertical-align: middle; }
        .vf-observer { width: 14px; height: 14px; cursor: default; }
        .vf-rays { list-style: none; margin: 4px 0; padding: 0; font-size: 13px; }
        .vf-rays li { display: flex; align-items: center; gap: 6px; padding: 2px 0; }
        .vf-rays li span { flex: 1; }
        .vf-rays li button { border: none; background: none; cursor: pointer; color: #888; font-size: 14px; }
        .vf-buttons { display: flex; gap: 6px; margin-top: 6px; }
        .vf-buttons button { flex: 1; padding: 4px 6px; cursor: pointer; font-size: 12px;
            border: 1px solid #ccc; border-radius: 4px; background: #f0f0f0; }
        .vf-buttons button.vf-primary { background: #ff6a00; border-color: #e05e00; color: #fff; font-weight: bold; }
        .vf-buttons button.vf-armed { background: #ffe0c8; border-color: #ff6a00; }
        body.vf-aiming #map canvas { cursor: crosshair !important; }
        html.embed .viewfinder-panel { display: none !important; }"""

_VIEWFINDER_JS = """
        // ── Viewfinder (see _VIEWFINDER_PANEL_HTML in 3dview.py) ──
        const VF_RAY_LENGTH_M = 50000;
        const VF_EYE_HEIGHT_M = 20;      // above the ground: clears most trees and roofs
        const vf = { observer: null, rays: [], webmapState: null, mode: null, armed: false, marker: null };

        function vfDestination(lng, lat, bearingDeg, distM) {
            const R = 6371008.8, d = distM / R, b = bearingDeg * Math.PI / 180;
            const p1 = lat * Math.PI / 180, l1 = lng * Math.PI / 180;
            const p2 = Math.asin(Math.sin(p1) * Math.cos(d) + Math.cos(p1) * Math.sin(d) * Math.cos(b));
            const l2 = l1 + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(p1), Math.cos(d) - Math.sin(p1) * Math.sin(p2));
            return [((l2 * 180 / Math.PI) + 540) % 360 - 180, p2 * 180 / Math.PI];
        }
        function vfBearing(a, b) {   // [lng, lat] -> [lng, lat], degrees clockwise from north
            const p1 = a[1] * Math.PI / 180, p2 = b[1] * Math.PI / 180, dl = (b[0] - a[0]) * Math.PI / 180;
            const y = Math.sin(dl) * Math.cos(p2);
            const x = Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl);
            return (Math.atan2(y, x) * 180 / Math.PI + 360) % 360;
        }
        function vfDistance(a, b) {
            const R = 6371008.8, p1 = a[1] * Math.PI / 180, p2 = b[1] * Math.PI / 180;
            const dp = p2 - p1, dl = (b[0] - a[0]) * Math.PI / 180;
            const h = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
            return 2 * R * Math.asin(Math.sqrt(h));
        }
        function vfCompass(b) {
            return ['N','NNE','NE','ENE','E','ESE','SE','SSE','S','SSW','SW','WSW','W','WNW','NW','NNW'][Math.round(b / 22.5) % 16];
        }
        function vfDistLabel(m) {
            const mi = m / 1609.344;
            return mi < 0.2 ? Math.round(m * 3.28084) + ' ft' : mi.toFixed(mi < 10 ? 1 : 0) + ' mi';
        }

        function vfFeatures(preview) {
            const feats = [];
            if (!vf.observer) return feats;
            const o = vf.observer;
            const rays = vf.rays.map((r, i) => ({ b: r[0], d: r[1], i: i + 1 }));
            if (preview) rays.push({ b: preview[0], d: preview[1], i: 0, preview: true });
            rays.forEach(r => {
                feats.push({ type: 'Feature', properties: { kind: r.preview ? 'preview' : 'ray', n: r.i },
                             geometry: { type: 'LineString', coordinates: [o, vfDestination(o[0], o[1], r.b, VF_RAY_LENGTH_M)] } });
                feats.push({ type: 'Feature', properties: { kind: r.preview ? 'preview-target' : 'target', n: r.i },
                             geometry: { type: 'Point', coordinates: vfDestination(o[0], o[1], r.b, r.d) } });
            });
            return feats;
        }
        function vfRedraw(preview) {
            const src = map.getSource('viewfinder');
            if (src) src.setData({ type: 'FeatureCollection', features: vfFeatures(preview) });
        }
        function vfRenderList() {
            const ul = document.getElementById('vf-rays');
            ul.innerHTML = '';
            vf.rays.forEach((r, i) => {
                const li = document.createElement('li');
                const s = document.createElement('span');
                s.textContent = `${i + 1}. ${Math.round(r[0])}° ${vfCompass(r[0])} · aimed ${vfDistLabel(r[1])} out`;
                const x = document.createElement('button');
                x.textContent = '×';
                x.title = 'Remove this sight line';
                x.onclick = () => { vf.rays.splice(i, 1); vfRenderList(); vfRedraw(); };
                li.append(s, x);
                ul.appendChild(li);
            });
            document.getElementById('vf-2d').disabled = !vf.rays.length;
        }
        function vfSetObserver(lngLat, keepRays) {
            vf.observer = [lngLat[0], lngLat[1]];
            if (!keepRays) vf.rays = [];
            if (!vf.marker) {
                const el = document.createElement('div');
                el.className = 'vf-observer';
                el.title = 'Observer: sight lines start here';
                vf.marker = new maplibregl.Marker({ element: el }).setLngLat(vf.observer).addTo(map);
            } else {
                vf.marker.setLngLat(vf.observer);
            }
            vfRenderList();
            vfRedraw();
        }
        function vfAimAt(lngLat) {
            const t = [lngLat.lng, lngLat.lat];
            return [vfBearing(vf.observer, t), vfDistance(vf.observer, t)];
        }

        // Camera at eye height over the observer, looking along the current bearing.
        function vfStandHere() {
            if (!vf.observer) return;
            const o = vf.observer;
            const ahead = vfDestination(o[0], o[1], map.getBearing(), 3000);
            const g = map.queryTerrainElevation(o) || 0;
            const ga = map.queryTerrainElevation(ahead);
            const cam = map.calculateCameraOptionsFromTo(
                maplibregl.LngLat.convert(o), g + VF_EYE_HEIGHT_M,
                maplibregl.LngLat.convert(ahead), ga === null ? g : ga);
            map.easeTo({ ...cam, duration: 1500 });
        }

        function vfWebmapHref() {
            let w = {};
            if (vf.webmapState) { try { w = JSON.parse(atob(vf.webmapState)) || {}; } catch (e) { w = {}; } }
            const o = vf.observer;
            w.a = +o[1].toFixed(6); w.o = +o[0].toFixed(6);
            if (typeof w.z !== 'number') w.z = 14;
            delete w.p;   // the observer is drawn by the sight lines themselves
            const rays = { o: [+o[1].toFixed(6), +o[0].toFixed(6)],
                           y: vf.rays.map(r => [+r[0].toFixed(2), Math.round(r[1])]) };
            return `../webmap/?s=${encodeURIComponent(btoa(JSON.stringify(w)))}&vf=${encodeURIComponent(btoa(JSON.stringify(rays)))}`;
        }
        // For the Share button (buildShareUrl): the sight lines travel with a shared 3D view.
        function viewfinderShareState() {
            if (!vf.observer) return {};
            const out = { v: [+vf.observer[1].toFixed(6), +vf.observer[0].toFixed(6)] };
            if (vf.rays.length) out.y = vf.rays.map(r => [+r[0].toFixed(2), Math.round(r[1])]);
            if (vf.webmapState) out.w = vf.webmapState;
            return out;
        }

        function vfSetMode(mode) {
            vf.mode = mode;
            document.body.classList.toggle('vf-aiming', !!mode || vf.armed);
            if (!mode && !vf.armed) vfRedraw();
        }
        document.addEventListener('keydown', e => {
            if (e.target.closest && e.target.closest('input, select, textarea')) return;
            if (e.repeat || e.metaKey || e.ctrlKey || e.altKey) return;
            const k = e.key.toLowerCase();
            if (k === 'r') vfSetMode('ray');
            else if (k === 'o') vfSetMode('observer');
            else if (k === 'escape') { vf.armed = false; document.getElementById('vf-aim').classList.remove('vf-armed'); vfSetMode(null); }
        });
        document.addEventListener('keyup', e => {
            const k = e.key.toLowerCase();
            if ((k === 'r' && vf.mode === 'ray') || (k === 'o' && vf.mode === 'observer')) vfSetMode(null);
        });
        window.addEventListener('blur', () => vfSetMode(null));

        function initViewfinder(st) {
            map.addSource('viewfinder', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
            map.addLayer({ id: 'vf-ray-casing', type: 'line', source: 'viewfinder',
                filter: ['==', ['get', 'kind'], 'ray'],
                layout: { 'line-cap': 'round' }, paint: { 'line-color': '#fff', 'line-width': 6, 'line-opacity': 0.8 } });
            map.addLayer({ id: 'vf-ray', type: 'line', source: 'viewfinder',
                filter: ['in', ['get', 'kind'], ['literal', ['ray', 'preview']]],
                layout: { 'line-cap': 'round' },
                paint: { 'line-color': '#ff6a00', 'line-width': 3,
                         'line-dasharray': ['case', ['==', ['get', 'kind'], 'preview'], ['literal', [2, 2]], ['literal', [1, 0]]] } });
            map.addLayer({ id: 'vf-target', type: 'circle', source: 'viewfinder',
                filter: ['in', ['get', 'kind'], ['literal', ['target', 'preview-target']]],
                paint: { 'circle-radius': 6, 'circle-color': '#ff6a00', 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 } });

            vf.webmapState = (st && typeof st.w === 'string') ? st.w : null;
            const v = st && Array.isArray(st.v) ? [st.v[1], st.v[0]] : null;
            const c = map.getCenter();
            vfSetObserver(v || [c.lng, c.lat]);
            if (st && Array.isArray(st.y)) {
                vf.rays = st.y.filter(r => Array.isArray(r) && r.length === 2).map(r => [+r[0], +r[1]]);
                vfRenderList();
                vfRedraw();
            }

            map.on('mousemove', e => {
                if (vf.mode === 'ray' || vf.armed) vfRedraw(vfAimAt(e.lngLat));
            });
            map.on('click', e => {
                if (vf.mode === 'observer') { vfSetObserver([e.lngLat.lng, e.lngLat.lat]); return; }
                if (vf.mode === 'ray' || vf.armed) {
                    vf.rays.push(vfAimAt(e.lngLat));
                    if (vf.armed) { vf.armed = false; document.getElementById('vf-aim').classList.remove('vf-armed'); vfSetMode(vf.mode); }
                    vfRenderList();
                    vfRedraw();
                }
            });
            document.getElementById('vf-aim').onclick = (e) => {
                vf.armed = !vf.armed;
                e.target.classList.toggle('vf-armed', vf.armed);
                vfSetMode(vf.mode);
            };
            document.getElementById('vf-stand').onclick = vfStandHere;
            document.getElementById('vf-clear').onclick = () => { vf.rays = []; vfRenderList(); vfRedraw(); };
            document.getElementById('vf-2d').onclick = () => { window.location.href = vfWebmapHref(); };
            // A web map pin arrives as `v` with `stand` set: open at eye level there,
            // once the terrain under the observer has loaded (standing on a missing
            // tile would put the camera at sea level, inside the hill). Given up if
            // the viewer moves the map first, so it never yanks the view away.
            if (st && st.stand) {
                let tries = 0, moved = false;
                map.once('dragstart', () => { moved = true; });
                map.once('wheel', () => { moved = true; });
                const tryStand = () => {
                    if (moved || BARE_MODE) return;
                    if (map.queryTerrainElevation(vf.observer) !== null) { vfStandHere(); return; }
                    if (++tries < 30) setTimeout(tryStand, 500);
                };
                tryStand();
            }
        }"""



def generate_3d_terrain_html(config: Dict[str, Any]) -> str:
    """
    Generate a 3D terrain HTML page using MapLibre GL JS with AWS Open Data terrain.
    """
    atlas_name = config['name']
    display_name = map_style.atlas_display_name(config)

    bbox = config['dataswale']['bbox']
    center_lng = (bbox['west'] + bbox['east']) / 2
    center_lat = (bbox['south'] + bbox['north']) / 2

    view_asset = config.get('assets', {}).get('3dview', {})
    in_layers = view_asset.get('in_layers')
    visible_layers = view_asset.get('visible_layers')
    vector_sources, vector_layers, toggle_list = _build_vector_overlay(config, in_layers, visible_layers)
    view_panel_html = _build_view_panel_html(toggle_list)

    route_layers = [t for t in toggle_list if t['geometry_type'] == 'linestring']
    route_panel_html = _build_route_panel_html(route_layers)
    route_js = ""
    if route_layers:
        route_urls = {t['name']: vector_sources[t['name']]['data'] for t in route_layers}
        route_js = (_ROUTE_JS
                    .replace('__ROUTE_URLS__', json.dumps(route_urls))
                    .replace('__DEF_HEIGHT__', str(_ROUTE_DEFAULTS['height']))
                    .replace('__DEF_ANGLE__', str(_ROUTE_DEFAULTS['angle']))
                    .replace('__DEF_SECS__', str(_ROUTE_DEFAULTS['secs'])))

    style = {
        "version": 8,
        "glyphs": _GLYPHS_URL,
        "sources": {
            "satellite": {
                "type": "raster",
                "tiles": ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"],
                "tileSize": 256,
                "attribution": "&copy; Esri",
                "maxzoom": 19,
            },
            "terrain": {
                "type": "raster-dem",
                "tiles": [_AWS_TERRAIN_TILES],
                "encoding": "terrarium",
                "tileSize": 256,
                "maxzoom": 15,
                "attribution": "Terrain &copy; Mapzen/AWS Open Data",
            },
            **vector_sources,
        },
        "layers": [
            {"id": "satellite", "type": "raster", "source": "satellite",
             "paint": {"raster-opacity": 1.0}},
            *vector_layers,
        ],
        "terrain": {"source": "terrain", "exaggeration": 1.5},
    }
    style_json = json.dumps(style, indent=4)

    # Checkbox change listeners only matter when there are toggleable layers.
    checkbox_listener_js = ""
    if toggle_list:
        checkbox_listener_js = """
            document.querySelectorAll('.layer-panel-list input[type=checkbox]').forEach(cb => {
                cb.addEventListener('change', e => {
                    const vis = e.target.checked ? 'visible' : 'none';
                    e.target.dataset.layers.split(',').forEach(id => {
                        map.setLayoutProperty(id, 'visibility', vis);
                    });
                });
            });"""

    # Share view + restore-from-URL. Always emitted so the Share button works
    # even when the atlas has no overlay layers.
    # Share state is a base64-encoded JSON blob in the ?s= param. This codec is
    # intentionally independent of the webmap's share state (different camera
    # fields), so the two are not coupled.
    # Keys: a=lat, o=lng, z=zoom, t=pitch, r=bearing, e=exaggeration, l=visible layer names;
    # with a camera route chosen, also p=route layer, h=height (m), c=camera angle, d=duration (s).
    interaction_js = """
        // Snapshot mode (?chrome=0), used by the slides outlet (outlets_slides.py):
        // hide the panels and controls, don't play a camera route, and set
        // window.atlasMapReady on the first idle once the view state is applied.
        const BARE_MODE = new URLSearchParams(window.location.search).get('chrome') === '0';
        if (BARE_MODE) {
            const bareStyle = document.createElement('style');
            bareStyle.textContent = '.panel, .maplibregl-ctrl-group, .success-notification, .back-link { display: none !important; }';
            document.head.appendChild(bareStyle);
        }

        function encode3DState(s) { return btoa(JSON.stringify(s)); }
        function decode3DState(s) { try { return JSON.parse(atob(s.replace(/ /g, '+'))); } catch (e) { return null; } }

        function showSuccessNotification(message, duration = 2000) {
            const n = document.createElement('div');
            n.className = 'success-notification';
            n.textContent = message;
            document.body.appendChild(n);
            setTimeout(() => n.remove(), duration);
        }

        function buildShareUrl() {
            const c = map.getCenter();
            const exEl = document.getElementById('exaggeration');
            const layers = [];
            document.querySelectorAll('.layer-panel-list input[type=checkbox]').forEach(cb => {
                if (cb.checked) layers.push(cb.dataset.name);
            });
            const state = {
                a: +c.lat.toFixed(6),
                o: +c.lng.toFixed(6),
                z: +map.getZoom().toFixed(2),
                t: Math.round(map.getPitch()),
                r: Math.round(map.getBearing()),
                e: exEl ? parseFloat(exEl.value) : 1.5,
                l: layers,
            };
            if (typeof routeShareState === 'function') Object.assign(state, routeShareState());
            if (typeof viewfinderShareState === 'function') Object.assign(state, viewfinderShareState());
            return `https://${window.location.hostname}${window.location.pathname}?s=${encode3DState(state)}`;
        }

        const shareBtn = document.getElementById('share-view-btn');
        if (shareBtn) {
            shareBtn.addEventListener('click', () => {
                const url = buildShareUrl();
                if (navigator.clipboard && navigator.clipboard.writeText) {
                    navigator.clipboard.writeText(url)
                        .then(() => showSuccessNotification('View link copied to clipboard!'))
                        .catch(() => prompt('Copy this link:', url));
                } else {
                    prompt('Copy this link:', url);
                }
            });
        }

        map.on('load', () => {
            CHECKBOX_LISTENERS

            const st = decode3DState(new URLSearchParams(window.location.search).get('s'));
            if (typeof initRouteFromUrl === 'function' && !BARE_MODE) initRouteFromUrl(st);
            if (!st) { initViewfinder(null); return; }
            if (typeof st.a === 'number' && typeof st.o === 'number') map.setCenter([st.o, st.a]);
            if (typeof st.z === 'number') map.setZoom(st.z);
            if (typeof st.t === 'number') map.setPitch(st.t);
            if (typeof st.r === 'number') map.setBearing(st.r);
            if (typeof st.e === 'number') {
                const exEl = document.getElementById('exaggeration');
                const exVal = document.getElementById('exaggeration-value');
                if (exEl) exEl.value = st.e;
                if (exVal) exVal.textContent = st.e + 'x';
                map.setTerrain({source: 'terrain', exaggeration: st.e});
            }
            if (Array.isArray(st.l)) {
                const want = new Set(st.l);
                document.querySelectorAll('.layer-panel-list input[type=checkbox]').forEach(cb => {
                    const on = want.has(cb.dataset.name);
                    cb.checked = on;
                    const vis = on ? 'visible' : 'none';
                    cb.dataset.layers.split(',').forEach(id => {
                        if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', vis);
                    });
                });
            }
            // After the camera is set, so a view with no `v` takes its centre as the observer.
            initViewfinder(st);
        });

        // Registered after the state handler, so this idle comes after the camera,
        // terrain and layer visibility from ?s= are applied.
        map.on('load', () => {
            map.once('idle', () => { window.atlasMapReady = true; });
            map.triggerRepaint();
        });""".replace('CHECKBOX_LISTENERS', checkbox_listener_js)

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <title>{html.escape(display_name)} 3D View</title>
    <meta charset='utf-8'>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <link rel='stylesheet' href='https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.css' />
    <script src='https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.js'></script>
    <script src='https://unpkg.com/pmtiles@4/dist/pmtiles.js'></script>
    <script src='https://unpkg.com/@geomatico/maplibre-cog-protocol@0.8.0/dist/index.js'></script>
    <style>
        body {{
            margin: 0;
            padding: 0;
            font-family: Arial, sans-serif;
        }}
        html, body, #map {{
            height: 100%;
            width: 100%;
        }}
        /* Sky: MapLibre 4 draws nothing above the horizon, so the canvas is
           transparent there and this shows through (5.x adds style `sky`). */
        #map {{
            background: linear-gradient(to bottom, #4a7fc1 0%, #8fb8e3 45%, #d6e6f3 75%, #eef4f8 100%);
        }}
        .map-container {{
            position: relative;
            width: 100%;
            height: 100%;
        }}
        /* Panels mirror the web map's: 80%-opaque white, a ▾/▸ collapse toggle top-left. */
        .panel {{
            position: absolute;
            background: rgba(255, 255, 255, 0.8);
            padding: 8px 10px;
            border-radius: 6px;
            z-index: 1000;
            font-size: 14px;
        }}
        .panel-head {{
            display: flex;
            align-items: center;
            gap: 6px;
        }}
        .panel-collapse-btn {{
            flex-shrink: 0;
            background: none;
            border: none;
            padding: 0 2px;
            cursor: pointer;
            font-size: 16px;
            color: #666;
            line-height: 1;
        }}
        .panel-collapse-btn:hover {{
            color: #000;
        }}
        .panel.collapsed .panel-body {{
            display: none;
        }}
        .title-panel {{
            top: 10px;
            right: 54px;  /* clear of MapLibre's zoom/compass/terrain buttons */
            max-width: 300px;
        }}
        .title-panel h3 {{
            margin: 0;
            font-size: 16px;
            color: #333;
        }}
        .title-panel p {{
            margin: 6px 0 0 0;
            font-size: 13px;
        }}
        .view-panel {{
            bottom: 10px;
            left: 10px;
            max-width: 240px;
        }}
        .panel-heading {{
            font-weight: bold;
            margin: 8px 0 4px 0;
        }}
        .terrain-controls {{
            margin-top: 8px;
            padding-top: 6px;
            border-top: 1px solid #ccc;
        }}
        .terrain-controls label {{
            display: flex;
            align-items: center;
            gap: 6px;
            margin: 4px 0;
            font-size: 13px;
        }}
        .terrain-controls input {{
            flex: 1;
            min-width: 0;
        }}
        .route-controls {{
            margin-top: 8px;
            padding-top: 8px;
            border-top: 1px solid #ccc;
            font-size: 14px;
        }}
        .route-row {{
            display: flex;
            align-items: center;
            gap: 6px;
        }}
        .route-title {{
            font-weight: bold;
            white-space: nowrap;
        }}
        .route-row select {{
            flex: 1;
            min-width: 0;
        }}
        .route-controls label {{
            display: flex;
            margin: 5px 0;
            justify-content: space-between;
            align-items: center;
        }}
        .route-controls input[type=number] {{
            width: 70px;
        }}
        .route-buttons {{
            display: flex;
            gap: 6px;
            margin-top: 6px;
        }}
        .route-buttons button {{
            flex: 1;
            padding: 4px 8px;
            cursor: pointer;
        }}
        .route-status {{
            margin-top: 4px;
            font-size: 12px;
            color: #555;
        }}
        .layer-panel-list {{
            max-height: 300px;
            overflow-y: auto;
        }}
        .layer-panel-list label {{
            display: block;
            margin: 4px 0;
            font-size: 13px;
            cursor: pointer;
        }}
        .layer-panel-list input {{
            margin-right: 5px;
            cursor: pointer;
        }}
        .share-view-btn {{
            flex: 1;
            padding: 5px 10px;
            background: #f0f0f0;
            border: 1px solid #ccc;
            border-radius: 4px;
            font-size: 13px;
            font-weight: bold;
            color: #333;
            cursor: pointer;
        }}
        .share-view-btn:hover {{
            background: #e0e0e0;
        }}
        .help-icon {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            flex-shrink: 0;
            width: 18px;
            height: 18px;
            border: 1px solid #9ab;
            border-radius: 50%;
            font-size: 11px;
            font-weight: bold;
            color: #007bff;
            background: #fff;
            text-decoration: none;
        }}
        .success-notification {{
            position: fixed;
            top: 20px;
            right: 20px;
            background: #4CAF50;
            color: white;
            padding: 10px 15px;
            border-radius: 5px;
            z-index: 1000;
            font-family: Arial, sans-serif;
            box-shadow: 0 2px 10px rgba(0,0,0,0.2);
        }}
        .back-link {{
            position: absolute;
            bottom: 10px;
            right: 10px;
            background: rgba(255, 255, 255, 0.8);
            padding: 8px 15px;
            border-radius: 5px;
            z-index: 1000;
            text-decoration: none;
            color: #333;
            font-weight: bold;
        }}
        .back-link:hover {{
            background: rgba(255, 255, 255, 1);
        }}
        /* Viewfinder */{_VIEWFINDER_CSS}
        /* Embed mode (?embed=1): only the map and its navigation buttons stay. */
        html.embed .panel,
        html.embed .back-link {{
            display: none !important;
        }}
    </style>
</head>
<body>
    <div class="map-container">
        <div id="map"></div>

        <div class="panel title-panel">
            <div class="panel-head">
                {_COLLAPSE_BTN}
                <h3>{html.escape(display_name)} 3D View</h3>
            </div>
            <div class="panel-body">
                <p><em>Drag to pan &middot; Scroll to zoom &middot; Right-click drag to rotate</em></p>{route_panel_html}
            </div>
        </div>

        {view_panel_html}{_VIEWFINDER_PANEL_HTML}

        <a href="#" onclick="history.back(); return false;" class="back-link">&larr; Back</a>
    </div>

    <script>
        const protocol = new pmtiles.Protocol();
        maplibregl.addProtocol('pmtiles', protocol.tile);
        maplibregl.addProtocol('cog', MaplibreCOGProtocol.cogProtocol);

        // Embed mode (?embed=1): shown in a small frame inside another page (a tour).
        // Panels are hidden by the html.embed CSS rule; cooperative gestures keep the
        // map from capturing the scroll of the page around it.
        const EMBED = new URLSearchParams(window.location.search).get('embed') === '1';
        if (EMBED) document.documentElement.classList.add('embed');

        const map = new maplibregl.Map({{
            container: 'map',
            cooperativeGestures: EMBED,
            zoom: 14,
            center: [{center_lng}, {center_lat}],
            pitch: 60,
            bearing: 0,
            style: {style_json},
            maxZoom: 18,
            maxPitch: 85
        }});

        map.addControl(new maplibregl.NavigationControl({{
            visualizePitch: true,
            showZoom: true,
            showCompass: true
        }}));

        map.addControl(new maplibregl.TerrainControl({{
            source: 'terrain',
            exaggeration: 1.5
        }}));

        // Panel collapse toggles, as on the web map: ▾ open, ▸ collapsed.
        document.querySelectorAll('.panel-collapse-btn').forEach(btn => {{
            btn.addEventListener('click', () => {{
                const collapsed = btn.closest('.panel').classList.toggle('collapsed');
                btn.textContent = collapsed ? '\u25b8' : '\u25be';
                btn.title = collapsed ? 'Expand panel' : 'Collapse panel';
            }});
        }});

        const exaggerationSlider = document.getElementById('exaggeration');
        const exaggerationValue = document.getElementById('exaggeration-value');
        exaggerationSlider.addEventListener('input', (e) => {{
            const value = parseFloat(e.target.value);
            exaggerationValue.textContent = value + 'x';
            map.setTerrain({{source: 'terrain', exaggeration: value}});
        }});

        const pitchSlider = document.getElementById('pitch');
        const pitchValue = document.getElementById('pitch-value');
        pitchSlider.addEventListener('input', (e) => {{
            const value = parseInt(e.target.value);
            pitchValue.textContent = value + '°';
            map.setPitch(value);
        }});

        map.on('pitch', () => {{
            const pitch = map.getPitch();
            pitchSlider.value = pitch;
            pitchValue.textContent = Math.round(pitch) + '°';
        }});
        {route_js}
        {_VIEWFINDER_JS}
        {interaction_js}
        map.on('load', () => {{
            console.log('3D Terrain map loaded — atlas: {atlas_name}');
        }});

        map.on('error', (e) => {{
            console.error('MapLibre error:', e);
        }});
    </script>
</body>
</html>"""

    return html_content


def create_3d_terrain_view(config: Dict[str, Any]) -> Path:
    """
    Create a 3D terrain HTML file for the given atlas.
    Returns the path to the generated HTML file.
    """
    output_path = versioning.atlas_path(config) / "outlets" / "3dview" / "index.html"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    html_content = generate_3d_terrain_html(config)

    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(html_content)

    print(f"3D terrain view generated: {output_path}")
    return output_path


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        config_path = sys.argv[1]
        config = json.load(open(config_path))
        create_3d_terrain_view(config)
    else:
        print("Usage: python 3dview.py <config_path>")
