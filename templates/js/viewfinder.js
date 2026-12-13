// Viewfinder, 2D half (the 3D half is _VIEWFINDER_JS in python/3dview.py).
//
// * The header's 3D link opens the 3D view where you are: at the pin, if the
//   map has one (a pin link or Go to), standing at eye level there; otherwise
//   over the centre of the current view. The observer travels as `v`, and this
//   map's own view as `w`, so "Show on 2D map" comes back to it.
// * Sight lines cast in 3D come back in `vf` (base64 JSON {o: [lat, lng],
//   y: [[bearing°, distance m], ...]}) and are drawn here as rays from the
//   observer, out to VF_RAY_LENGTH_M, with a dot where each was aimed.
//   They live in the URL only: Clear drops them, and nothing is stored.
(function () {
    const VF_RAY_LENGTH_M = 50000;
    const params = new URLSearchParams(window.location.search);

    // A '+' in base64 reads back as a space from an unescaped query string.
    function decode(s) { try { return JSON.parse(atob(s.replace(/ /g, '+'))); } catch (e) { return null; } }
    function encode(o) { return btoa(JSON.stringify(o)); }

    function destination(lng, lat, bearingDeg, distM) {
        const R = 6371008.8, d = distM / R, b = bearingDeg * Math.PI / 180;
        const p1 = lat * Math.PI / 180, l1 = lng * Math.PI / 180;
        const p2 = Math.asin(Math.sin(p1) * Math.cos(d) + Math.cos(p1) * Math.sin(d) * Math.cos(b));
        const l2 = l1 + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(p1),
                                   Math.cos(d) - Math.sin(p1) * Math.sin(p2));
        return [((l2 * 180 / Math.PI) + 540) % 360 - 180, p2 * 180 / Math.PI];
    }
    function compass(b) {
        return ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'][Math.round(b / 22.5) % 16];
    }
    function distLabel(m) {
        const mi = m / 1609.344;
        return mi < 0.2 ? Math.round(m * 3.28084) + ' ft' : mi.toFixed(mi < 10 ? 1 : 0) + ' mi';
    }

    // Sight lines from ?vf=, validated: anything malformed is ignored, not drawn.
    function parseSightLines(raw) {
        const vf = raw && decode(raw);
        if (!vf || !Array.isArray(vf.o) || vf.o.length !== 2 || !Array.isArray(vf.y)) return null;
        const [lat, lng] = vf.o.map(Number);
        if (!(lat >= -90 && lat <= 90 && lng >= -180 && lng <= 180)) return null;
        const rays = vf.y.filter(r => Array.isArray(r) && r.length === 2 && isFinite(r[0]) && isFinite(r[1]) && r[1] >= 0)
                         .map(r => [Number(r[0]), Number(r[1])]);
        return rays.length ? { lat, lng, rays } : null;
    }
    const sight = parseSightLines(params.get('vf'));
    // Read by webmap.js's Share, so a shared link keeps the sight lines.
    window.viewfinderParam = sight ? params.get('vf') : null;

    function sightLineFeatures(s) {
        const o = [s.lng, s.lat];
        const feats = [{ type: 'Feature', properties: { kind: 'observer' }, geometry: { type: 'Point', coordinates: o } }];
        s.rays.forEach(([b, d], i) => {
            feats.push({ type: 'Feature', properties: { kind: 'ray', n: i + 1 },
                         geometry: { type: 'LineString', coordinates: [o, destination(o[0], o[1], b, VF_RAY_LENGTH_M)] } });
            feats.push({ type: 'Feature', properties: { kind: 'target', n: String(i + 1) },
                         geometry: { type: 'Point', coordinates: destination(o[0], o[1], b, d) } });
        });
        return { type: 'FeatureCollection', features: feats };
    }

    const VF_LAYERS = ['vf-ray-casing', 'vf-ray', 'vf-target', 'vf-target-label', 'vf-observer'];

    function drawSightLines(s) {
        map.addSource('viewfinder', { type: 'geojson', data: sightLineFeatures(s) });
        map.addLayer({ id: 'vf-ray-casing', type: 'line', source: 'viewfinder', filter: ['==', ['get', 'kind'], 'ray'],
            layout: { 'line-cap': 'round' }, paint: { 'line-color': '#ffffff', 'line-width': 6, 'line-opacity': 0.85 } });
        map.addLayer({ id: 'vf-ray', type: 'line', source: 'viewfinder', filter: ['==', ['get', 'kind'], 'ray'],
            layout: { 'line-cap': 'round' }, paint: { 'line-color': '#ff6a00', 'line-width': 3 } });
        map.addLayer({ id: 'vf-target', type: 'circle', source: 'viewfinder', filter: ['==', ['get', 'kind'], 'target'],
            paint: { 'circle-radius': 9, 'circle-color': '#ff6a00', 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 2 } });
        map.addLayer({ id: 'vf-target-label', type: 'symbol', source: 'viewfinder', filter: ['==', ['get', 'kind'], 'target'],
            layout: { 'text-field': ['get', 'n'], 'text-font': ['Open Sans Regular'], 'text-size': 12, 'text-allow-overlap': true },
            paint: { 'text-color': '#ffffff' } });
        map.addLayer({ id: 'vf-observer', type: 'circle', source: 'viewfinder', filter: ['==', ['get', 'kind'], 'observer'],
            paint: { 'circle-radius': 8, 'circle-color': '#ff6a00', 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 3 } });
        addSightLinePanel(s);
    }

    function clearSightLines() {
        VF_LAYERS.forEach(id => { if (map.getLayer(id)) map.removeLayer(id); });
        if (map.getSource('viewfinder')) map.removeSource('viewfinder');
        const panel = document.getElementById('viewfinder-panel');
        if (panel) panel.remove();
        window.viewfinderParam = null;
        const q = new URLSearchParams(window.location.search);
        q.delete('vf');
        const qs = q.toString();
        history.replaceState(null, '', window.location.pathname + (qs ? '?' + qs : ''));
    }

    // A small "Sight lines" panel in the nav body, listing the rays, with Clear.
    function addSightLinePanel(s) {
        const nav = document.getElementById('nav-body');
        if (!nav) return;
        const panel = document.createElement('div');
        panel.id = 'viewfinder-panel';
        panel.className = 'control-panel viewfinder-panel';
        const head = document.createElement('div');
        head.className = 'viewfinder-head';
        const title = document.createElement('strong');
        title.textContent = 'Sight lines';
        const help = document.createElement('a');
        help.href = '/local/documents/help/viewfinder.html';
        help.target = '_blank';
        help.className = 'help-icon';
        help.title = 'Help: viewfinder';
        help.textContent = '?';
        const clear = document.createElement('button');
        clear.className = 'button viewfinder-clear';
        clear.textContent = 'Clear';
        clear.onclick = clearSightLines;
        head.append(title, help, clear);
        const ol = document.createElement('ol');
        ol.className = 'viewfinder-list';
        s.rays.forEach(([b, d]) => {
            const li = document.createElement('li');
            li.textContent = `${Math.round(b)}° ${compass(b)}, aimed ${distLabel(d)} out`;
            ol.appendChild(li);
        });
        panel.append(head, ol);
        nav.appendChild(panel);
    }

    // This map's view as a share-state blob (webmap.js encodeMapState's keys),
    // so the 3D view can bring you back to it.
    function currentWebmapState() {
        const c = map.getCenter();
        const layers = [];
        for (const [layerId, layerName] of Object.entries(LEGEND_TARGETS)) {
            if (map.getLayer(layerId) && map.getLayoutProperty(layerId, 'visibility') !== 'none') layers.push(layerName);
        }
        const basemap = document.getElementById('basemap-select');
        return encode({ a: +c.lat.toFixed(6), o: +c.lng.toFixed(6), z: +map.getZoom().toFixed(2),
                        b: basemap ? basemap.value : undefined, l: layers });
    }

    // The 3D link: open the 3D view where you are.
    function threeDHref() {
        const pin = window.webmapPin;
        const c = map.getCenter();
        const at = pin || { lat: c.lat, lng: c.lng };
        const state = {
            a: +at.lat.toFixed(6), o: +at.lng.toFixed(6),
            z: Math.min(16, Math.max(12, +map.getZoom().toFixed(2))),
            t: 60, r: Math.round(map.getBearing()),
            v: [+at.lat.toFixed(6), +at.lng.toFixed(6)],
            w: currentWebmapState(),
        };
        if (pin) state.stand = 1;   // a defined location: open standing there
        // Sight lines already on this map go along, if they start from the same place.
        if (sight && Math.abs(sight.lat - at.lat) < 1e-6 && Math.abs(sight.lng - at.lng) < 1e-6) {
            state.y = sight.rays;
        }
        return '../3dview/?s=' + encodeURIComponent(encode(state));
    }

    const link = document.getElementById('three-d-link');
    if (link) {
        link.addEventListener('click', e => {
            if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) {
                link.href = threeDHref();   // new tab/window: let the browser open the updated link
                return;
            }
            e.preventDefault();
            window.location.href = threeDHref();
        });
        // Keep the href current for long-press / "copy link" too.
        link.addEventListener('pointerdown', () => { link.href = threeDHref(); });
    }

    if (sight) {
        // After webmap.js's own load work, so the sight lines draw on top of everything.
        const go = () => map.once('idle', () => drawSightLines(sight));
        if (map.loaded()) go(); else map.on('load', go);
    }

    // For tests (python/tests/test_viewfinder.py drives these in node).
    window.viewfinder = { parseSightLines, destination, sightLineFeatures };
})();
