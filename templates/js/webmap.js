// Embed mode (?embed=1): the map is shown in a small frame inside another page, e.g. a
// tour on salmoncreeksystems.com. The panels and controls are hidden by the html.embed
// rules in map.css, and cooperative gestures (Ctrl/Cmd + scroll, two fingers on a phone)
// keep the map from capturing the scroll of the page around it.
const EMBED = new URLSearchParams(window.location.search).get('embed') === '1';
if (EMBED) document.documentElement.classList.add('embed');

// Initialize the map
const map = new maplibregl.Map(
    EMBED ? Object.assign({}, MAP_CONFIG, {cooperativeGestures: true}) : MAP_CONFIG);

// Snapshot mode (?chrome=0), used by the slides outlet (outlets_slides.py): hide every
// panel and control except the scale bar and attribution, so a headless render
// captures just the map. The renderer waits for window.atlasMapReady, set below
// on the first idle after the load handler has finished.
if (new URLSearchParams(window.location.search).get('chrome') === '0') {
    const bareStyle = document.createElement('style');
    bareStyle.textContent =
        '#controls, #basemap-control, .maplibregl-ctrl-group, #zoom-indicator, ' +
        '.maplibregl-popup, .success-notification { display: none !important; }';
    document.head.appendChild(bareStyle);
}

// Add scale control
map.addControl(new maplibregl.ScaleControl({
    maxWidth: 80,
    unit: 'metric'
}));

// "Show my location" control — opt-in per outlet via the show_user_location asset flag.
// typeof guard: webmap.js is raw-copied and may be served from a page generated before
// SHOW_USER_LOCATION existed, where the global is undefined.
if (typeof SHOW_USER_LOCATION !== 'undefined' && SHOW_USER_LOCATION) {
    map.addControl(new maplibregl.GeolocateControl({
        positionOptions: { enableHighAccuracy: true },
        trackUserLocation: true,
        showUserLocation: true,
        showAccuracyCircle: true
    }), 'top-right');
}

// Legend is added inside map.on('load') so dynamically-added layers (COG) exist when it initializes

// Zoom indicator — custom MapLibre control at bottom-left (appears below legend/scale)
const zoomControl = {
    onAdd(map) {
        this._map = map;
        this._container = document.createElement('div');
        this._container.className = 'maplibregl-ctrl';
        this._el = document.createElement('span');
        this._el.id = 'zoom-indicator';
        this._container.appendChild(this._el);
        map.on('zoom', () => this._update());
        return this._container;
    },
    onRemove() { this._container.parentNode.removeChild(this._container); },
    _update() { this._el.textContent = 'z\u2009' + this._map.getZoom().toFixed(1); }
};
map.addControl(zoomControl, 'bottom-left');


// Function to get URL parameters
function getUrlParameter(name) {
    const urlParams = new URLSearchParams(window.location.search);
    return urlParams.get(name);
}

// Map state encoding: ?s=<base64(JSON)>
// Keys: a=lat, o=lng, z=zoom, b=basemap, l=visible layer names, p=point marker (omit for view-only links)
function encodeMapState(lat, lng, zoom, basemap, layers, isPoint = false) {
    const state = {a: lat, o: lng, z: zoom, b: basemap, l: layers};
    if (isPoint) state.p = true;
    return btoa(JSON.stringify(state));
}
function decodeMapState(s) {
    try { return JSON.parse(atob(s)); } catch(e) { return null; }
}

// Function to add a marker at specified coordinates
function addLocationMarker(lat, lng) {
    // Create a marker element
    const markerEl = document.createElement('div');
    markerEl.className = 'location-marker';
    markerEl.style.cssText = `
        width: 20px;
        height: 20px;
        background-color: #ff0000;
        border: 2px solid #ffffff;
        border-radius: 50%;
        cursor: pointer;
        box-shadow: 0 2px 8px rgba(0,0,0,0.3);
    `;
    
    // Add the marker to the map
    new maplibregl.Marker(markerEl)
        .setLngLat([lng, lat])
        .addTo(map);
}

// Check for lat/lng in URL parameters
const urlLat = getUrlParameter('lat');
const urlLng = getUrlParameter('lng');
const urlZoom = getUrlParameter('zoom');

console.log('URL parameters found:', { lat: urlLat, lng: urlLng, zoom: urlZoom });

// Legend toggles move a layer's whole group (line + label); see shared_utils.js
const originalSetLayoutProperty = installLayerGroupVisibility(map);

// Add satellite source and layer
map.on('load', async () => {
    zoomControl._update();

    // Get the first layer ID from the style to ensure basemaps are at the bottom
    const style = map.getStyle();
    const firstLayerId = style.layers[0].id;

    // Handle URL parameters after map is loaded.
    // ?s= param: base64-encoded JSON state (preferred, set by internal share link).
    // ?lat=&lng=&zoom= params: legacy fallback so old links continue to work.
    let urlState = decodeMapState(getUrlParameter('s'));
    // Fall back to the outlet's configured default view (a bare share-state blob) when the
    // map is opened with no ?s= parameter. Strip the point marker so a default view never
    // drops a pin. An explicit ?s= link always takes precedence.
    if (!urlState && typeof DEFAULT_VIEW !== 'undefined' && DEFAULT_VIEW) {
        urlState = decodeMapState(DEFAULT_VIEW);
        if (urlState) delete urlState.p;
    }
    let targetLat, targetLng, targetZoom;
    if (urlState) {
        targetLat = urlState.a;
        targetLng = urlState.o;
        targetZoom = urlState.z;
        if (urlState.b) {
            const basemapSelect = document.getElementById('basemap-select');
            if (basemapSelect) basemapSelect.value = urlState.b;
        }
    } else if (urlLat && urlLng) {
        targetLat = parseFloat(urlLat);
        targetLng = parseFloat(urlLng);
        targetZoom = urlZoom ? parseFloat(urlZoom) : 14;
    }

    if (targetLat !== undefined && targetLng !== undefined) {
        const lat = targetLat;
        const lng = targetLng;
        const zoom = targetZoom !== undefined ? targetZoom : 14;
        if (!isNaN(lat) && !isNaN(lng) && lat >= -90 && lat <= 90 && lng >= -180 && lng <= 180) {
            const validZoom = !isNaN(zoom) && zoom >= 0 && zoom <= 22 ? zoom : 14;
            map.setCenter([lng, lat]);
            map.setZoom(validZoom);
            if (!urlState || urlState.p) addLocationMarker(lat, lng); // marker only for point links or legacy ?lat= links
        } else {
            console.warn('Invalid coordinates in URL parameters');
        }
    }

    // Remove loading overlay once all tiles are rendered
    map.once('idle', () => {
        document.getElementById('controls').classList.remove('loading');
    });

    map.addSource('satellite', SATELLITE_SOURCE);
    map.addSource('usgs', USGS_SOURCE);
    map.addSource('terrain', TERRAIN_SOURCE);
    map.addSource('shaded-relief', SHADED_RELIEF_SOURCE);
    
    // Add satellite layer before the first existing layer
    map.addLayer({
        'id': 'satellite-layer',
        'type': 'raster',
        'source': 'satellite',
        'paint': {
            'raster-opacity': 1.0
        }
    }, firstLayerId);

    // Add USGS layer before the first existing layer
    map.addLayer({
        'id': 'usgs-layer',
        'type': 'raster',
        'source': 'usgs',
        'paint': {
            'raster-opacity': 1.0
        }
    }, firstLayerId);

    // Add terrain layer before the first existing layer
    map.addLayer({
        'id': 'terrain-layer',
        'type': 'raster',
        'source': 'terrain',
        'paint': {
            'raster-opacity': 1.0
        }
    }, firstLayerId);

    // Add shaded relief layer before the first existing layer
    map.addLayer({
        'id': 'shaded-relief-layer',
        'type': 'raster',
        'source': 'shaded-relief',
        'paint': {
            'raster-opacity': 1.0
        }
    }, firstLayerId);
    
    // Initialize basemap switching
    initializeBasemapSwitching(map);

    // The COG protocol issues HTTP range requests, so it needs a real absolute
    // URL — but which host that is depends on where this page is being served
    // from (the box, or CloudFront). So the generator emits a relative path and
    // it is resolved here against the document, the same way the PMTiles
    // sources are. An already-absolute URL is passed through untouched.
    function resolveCogSource(sourceDef) {
        const url = sourceDef && sourceDef.url;
        if (typeof url !== 'string' || !url.startsWith('cog://')) return sourceDef;
        const rest = url.slice('cog://'.length);
        const hash = rest.indexOf('#');
        const path = hash === -1 ? rest : rest.slice(0, hash);
        const fragment = hash === -1 ? '' : rest.slice(hash);
        if (/^[a-z][a-z0-9+.-]*:\/\//i.test(path)) return sourceDef;
        return Object.assign({}, sourceDef, {
            url: 'cog://' + new URL(path, window.location.href).href + fragment
        });
    }

    // Add COG sources and layers dynamically (protocol requires post-load addition)
    if (typeof COG_SOURCES !== 'undefined') {
        for (const [sourceId, sourceDef] of Object.entries(COG_SOURCES)) {
            map.addSource(sourceId, resolveCogSource(sourceDef));
        }
        for (const layerDef of COG_LAYERS) {
            map.addLayer(layerDef, layerDef.before_layer_id || undefined);
        }
    }

    // Hide all basemaps then show the one matching the dropdown's selected value.
    // This has to run *after* the COG block above: an atlas whose basemap is a
    // COG gets `basemap-layer` added there, not in the style, so doing this
    // earlier would find no such layer — and the show call below is the one
    // that throws rather than being swallowed, taking the rest of init with it.
    const allBasemapLayerIds = ['basemap-layer', 'hillshade-layer', 'satellite-layer', 'usgs-layer', 'terrain-layer', 'shaded-relief-layer'];
    allBasemapLayerIds.forEach(id => {
        try { map.setLayoutProperty(id, 'visibility', 'none'); } catch(e) {}
    });
    const basemapValueToLayer = {
        'basemap': 'basemap-layer', 'hillshade': 'hillshade-layer',
        'satellite': 'satellite-layer', 'usgs': 'usgs-layer',
        'terrain': 'terrain-layer', 'shaded-relief': 'shaded-relief-layer'
    };
    const initialBasemap = document.getElementById('basemap-select').value;
    const initialBasemapLayer = basemapValueToLayer[initialBasemap];
    if (initialBasemapLayer && map.getLayer(initialBasemapLayer)) {
        map.setLayoutProperty(initialBasemapLayer, 'visibility', 'visible');
    } else if (initialBasemapLayer) {
        console.warn('Basemap option "' + initialBasemap + '" selects layer "' +
                     initialBasemapLayer + '", which this style does not have.');
    }

    // Restore layer visibility from ?s= state before legend initializes (so checkboxes render correctly)
    if (urlState && urlState.l) {
        const visibleSet = new Set(urlState.l);
        // Build group -> layer ids from the current style. Each legend entry points at
        // a single layer (the label layer for labeled features), but a layer's geometry
        // and label are separate map layers sharing a metadata.group. Relying on the
        // lazy window.LAYER_GROUPS / setLayoutProperty override is racy at load time, so
        // resolve the full group here and set visibility on every member directly.
        const groupMembers = {};
        map.getStyle().layers.forEach(l => {
            const g = l.metadata && l.metadata.group;
            if (g) (groupMembers[g] = groupMembers[g] || []).push(l.id);
        });
        for (const [layerId, layerName] of Object.entries(LEGEND_TARGETS)) {
            const vis = visibleSet.has(layerName) ? 'visible' : 'none';
            // Fall back to the legend target layer itself for ungrouped layers (e.g. COG).
            const ids = groupMembers[layerName] || [layerId];
            ids.forEach(id => {
                if (map.getLayer(id)) {
                    originalSetLayoutProperty.call(map, id, 'visibility', vis);
                }
            });
        }
    }

    // Option switcher: added before the legend so its outline layer is grouped with its layer
    setupOptionSwitcher();

    // Add legend after all layers exist (including dynamically-added COG layers)
    const legendControl = new MaplibreLegendControl.MaplibreLegendControl(LEGEND_TARGETS, {reverseOrder: false, title: 'Visibility'});
    map.addControl(legendControl, 'bottom-left');

    // Move the basemap picker into the Visibility panel, under its title. Moving the
    // node keeps the change listener initializeBasemapSwitching already attached.
    const basemapControl = document.getElementById('basemap-control');
    const legendTitle = legendControl.legendContainer &&
        legendControl.legendContainer.querySelector('.maplibregl-legend-title-label');
    if (basemapControl && legendTitle) {
        // The title is followed by a <br>; insert after it so the picker sits on its own line.
        const anchor = legendTitle.nextSibling || legendTitle;
        anchor.after(basemapControl);
    }
    if (basemapControl) basemapControl.style.display = '';

    // Collapse toggle, matching the nav panel's: the library's close button becomes
    // ▾ and the button it shows while collapsed becomes ▸ (in place of its legend icon).
    if (legendControl.closeButton) {
        legendControl.closeButton.textContent = '▾';
        legendControl.closeButton.title = 'Collapse panel';
    }
    if (legendControl.legendButton) {
        legendControl.legendButton.textContent = '▸';
        legendControl.legendButton.title = 'Expand panel';
    }
    if (legendTitle) {
        const visibilityHelp = document.createElement('a');
        visibilityHelp.href = '/local/documents/help/visibility_panel.html';
        visibilityHelp.target = '_blank';
        visibilityHelp.className = 'help-icon';
        visibilityHelp.title = 'Help: layers and basemaps';
        visibilityHelp.textContent = '?';
        legendTitle.after(visibilityHelp);
    }

    // layers we need to load dynamically follow:
    // {dynamic_layers}

    // Add click handler for features and coordinates
    map.on('click', (e) => {
        if (e.originalEvent.metaKey || e.originalEvent.altKey || e.originalEvent.ctrlKey) {
            openSharePopup(e.lngLat, true);
            return;
        }

        const features = map.queryRenderedFeatures(e.point);
        for (const feature of features) {
            if (feature.layer.metadata && feature.layer.metadata.conversations_enabled) {
                showConversationPopup(e.lngLat, feature);
                return;
            }
            if (feature.layer.metadata && feature.layer.metadata.show_attributes) {
                showAttributesPopup(e.lngLat, feature);
                return;
            }
            const url = feature.properties.URL;
            if (url && url.trim() !== '') {
                window.open(url, '_blank');
                return;
            }
        }
    });

    // On a Mac, Ctrl-click is delivered as a right-click (contextmenu), not a click.
    map.on('contextmenu', (e) => {
        if (e.originalEvent.ctrlKey) {
            e.originalEvent.preventDefault();
            openSharePopup(e.lngLat, true);
        }
    });

    function parseConversations(val) {
        if (!val) return [];
        if (Array.isArray(val)) return val;
        try { return JSON.parse(val); } catch(e) { return []; }
    }

    function renderConversationList(convos) {
        if (!convos.length) return '<p style="color:#888;font-size:0.85em;margin:4px 0">No comments yet.</p>';
        return convos.map(c => {
            const ts = c.ts ? new Date(c.ts).toLocaleString() : '';
            return `<div style="border-bottom:1px solid #eee;padding:6px 0;font-size:0.85em">
                <strong>${c.author || 'Anonymous'}</strong> <span style="color:#888">${ts}</span>
                <div>${c.text}</div>
            </div>`;
        }).join('');
    }

    function showConversationPopup(lngLat, feature) {
        const layerSource = feature.layer.source;
        const imageUrl = feature.properties.URL || '';
        const convos = parseConversations(feature.properties.conversations);
        const editableCols = (feature.layer.metadata && feature.layer.metadata.editable_columns) || [];

        const imageHtml = imageUrl
            ? `<a href="${imageUrl}" target="_blank"><img src="${imageUrl}" style="max-width:100%;max-height:120px;object-fit:cover;display:block"></a>`
            : '';

        const attrRows = editableCols
            .filter(col => { const v = feature.properties[col]; return v !== null && v !== undefined && v !== ''; })
            .map(col => `<div style="display:flex;gap:6px;padding:3px 0;border-bottom:1px solid #f0f0f0;font-size:0.85em">
                <span style="color:#888;min-width:60px;flex-shrink:0">${col}</span>
                <span>${feature.properties[col]}</span>
            </div>`).join('');

        let topHtml;
        if (imageHtml && attrRows) {
            topHtml = `<div style="display:flex;gap:8px;margin-bottom:8px">
                <div style="flex:1;min-width:0">${imageHtml}</div>
                <div style="flex:1;min-width:0;max-height:120px;overflow-y:auto">${attrRows}</div>
            </div>`;
        } else if (imageHtml) {
            topHtml = `<div style="margin-bottom:8px">${imageHtml}</div>`;
        } else if (attrRows) {
            topHtml = `<div style="margin-bottom:8px">${attrRows}</div>`;
        } else {
            topHtml = '';
        }

        const popupContent = `
            <div style="width:300px;font-family:sans-serif">
                ${topHtml}
                <div id="conv-list" style="max-height:200px;overflow-y:auto;margin-bottom:8px">
                    ${renderConversationList(convos)}
                </div>
                <div style="border-top:1px solid #ddd;padding-top:8px">
                    <textarea id="conv-text" placeholder="Add a comment..." style="width:100%;box-sizing:border-box;height:60px;resize:vertical;font-size:0.85em"></textarea>
                    <input id="conv-author" placeholder="Your name" style="width:100%;box-sizing:border-box;margin-top:4px;font-size:0.85em">
                    <button id="conv-submit" style="margin-top:6px;padding:4px 12px;cursor:pointer">Submit</button>
                    <span id="conv-status" style="font-size:0.8em;margin-left:8px;color:#666"></span>
                    <a href="/local/documents/help/conversations.html" target="_blank" class="help-icon" style="float:right;margin-top:6px" title="Help: conversations">?</a>
                </div>
            </div>`;

        const popup = new maplibregl.Popup({ maxWidth: '300px' })
            .setLngLat(lngLat)
            .setHTML(popupContent)
            .addTo(map);

        popup.getElement().querySelector('#conv-submit').addEventListener('click', async () => {
            const text = popup.getElement().querySelector('#conv-text').value.trim();
            const author = popup.getElement().querySelector('#conv-author').value.trim();
            const status = popup.getElement().querySelector('#conv-status');
            if (!text) { status.textContent = 'Please enter a comment.'; return; }
            if (!feature.properties.atlas_id) { status.textContent = 'This feature has no ID yet — try refreshing the map.'; return; }

            status.textContent = 'Saving...';
            try {
                const resp = await fetch(`${API_URL}/comment/${SWALENAME}/${layerSource}`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        text,
                        author: author || 'Anonymous',
                        atlas_id: feature.properties.atlas_id,
                        existing_conversations: convos
                    })
                });
                if (!resp.ok) throw new Error(await resp.text());
                const data = await resp.json();
                popup.getElement().querySelector('#conv-list').innerHTML =
                    renderConversationList(data.conversations);
                popup.getElement().querySelector('#conv-text').value = '';
                popup.getElement().querySelector('#conv-author').value = '';
                status.textContent = '';
            } catch(err) {
                status.textContent = 'Error saving comment.';
                console.error(err);
            }
        });
    }

    function showAttributesPopup(lngLat, feature) {
        const meta = feature.layer.metadata || {};
        const cols = optionColumns(feature.layer.source, meta.editable_columns || []);
        const props = feature.properties;

        const rawUrl = props.image_url || props.URL || '';
        const url = rawUrl && rawUrl.trim() ? rawUrl.trim() : null;
        let urlHtml = '';
        if (url) {
            const isImage = /\.(jpg|jpeg|png|gif|webp)(\?.*)?$/i.test(url);
            if (isImage) {
                urlHtml = `<a href="${url}" target="_blank"><img src="${url}" style="max-width:100%;max-height:120px;object-fit:cover;display:block;margin-bottom:8px;border-radius:3px"></a>`;
            } else {
                urlHtml = `<a href="${url}" target="_blank" style="display:block;margin-bottom:8px;font-size:0.8em;word-break:break-all">${url}</a>`;
            }
        }

        const nameHtml = props.name
            ? `<div style="font-weight:bold;margin-bottom:6px">${props.name}</div>`
            : '';

        const attrsHtml = cols.map(col => {
            const val = props[col];
            const display = (val !== null && val !== undefined && val !== '') ? val : '<span style="color:#bbb">—</span>';
            return `<div style="display:flex;gap:8px;padding:3px 0;border-bottom:1px solid #f0f0f0;font-size:0.85em">
                <span style="color:#888;min-width:70px;flex-shrink:0">${col}</span>
                <span>${display}</span>
            </div>`;
        }).join('');

        const popupContent = `
            <div style="width:220px;font-family:sans-serif;padding:2px">
                ${urlHtml}
                ${nameHtml}
                ${attrsHtml || '<span style="color:#aaa;font-size:0.85em">No attributes</span>'}
            </div>`;

        new maplibregl.Popup({ maxWidth: '260px' })
            .setLngLat(lngLat)
            .setHTML(popupContent)
            .addTo(map);
    }

    // Mobile long-press for location sharing
    let longPressTimer = null;
    let touchStartPos = null;
    let touchStartTime = null;
    let touchEndTime = null;
    let maxMovement = 0;
    const LONG_PRESS_DELAY = 800; // 800ms delay
    const MOVEMENT_THRESHOLD = 10; // 10px movement threshold

    // Add touch event listeners to the map container
    const mapContainer = map.getContainer();
    
    mapContainer.addEventListener('touchstart', (e) => {
        // Only handle single touch and don't start if already in progress
        if (e.touches.length !== 1 || longPressTimer !== null) return;
        
        const touch = e.touches[0];
        touchStartPos = {
            x: touch.clientX,
            y: touch.clientY
        };
        touchStartTime = Date.now();
        maxMovement = 0;
        
        console.log('Touch start at:', touchStartPos);
        
        // Start long-press timer
        longPressTimer = setTimeout(() => {
            console.log('Long press detected');
            
            if (!touchStartPos) {
                return;
            }
            
            // Get coordinates from the touch position
            try {
                // Convert screen coordinates directly to map coordinates
                const lngLat = map.unproject([touchStartPos.x, touchStartPos.y]);
                openSharePopup(lngLat, true);
            } catch (error) {
                console.error('Error in coordinate conversion:', error);
            }
            
            // Clear the timer since we successfully completed the long press
            longPressTimer = null;
        }, LONG_PRESS_DELAY);
    });
    
    mapContainer.addEventListener('touchmove', (e) => {
        // Cancel long-press if finger moves too much
        if (longPressTimer && touchStartPos) {
            const touch = e.touches[0];
            const currentPos = {
                x: touch.clientX,
                y: touch.clientY
            };
            
            const movement = Math.sqrt(
                Math.pow(currentPos.x - touchStartPos.x, 2) + 
                Math.pow(currentPos.y - touchStartPos.y, 2)
            );
            
            maxMovement = Math.max(maxMovement, movement);
            
            if (movement > MOVEMENT_THRESHOLD) {
                console.log('Touch movement detected, canceling long-press');
                clearTimeout(longPressTimer);
                longPressTimer = null;
            }
        }
    });
    
    mapContainer.addEventListener('touchend', (e) => {
        // Only process if we have a valid touch sequence
        if (!touchStartTime) return;
        
        // Cancel long-press on touch end
        if (longPressTimer) {
            console.log('Touch end, canceling long-press');
            clearTimeout(longPressTimer);
            longPressTimer = null;
        }
        touchStartPos = null;
        touchStartTime = null;
        touchEndTime = null;
        maxMovement = 0;
    });
    
    mapContainer.addEventListener('touchcancel', (e) => {
        // Only process if we have a valid touch sequence
        if (!touchStartTime) return;
        
        // Cancel long-press on touch cancel
        if (longPressTimer) {
            console.log('Touch cancel, canceling long-press');
            clearTimeout(longPressTimer);
            longPressTimer = null;
        }
        touchStartPos = null;
        touchStartTime = null;
        touchEndTime = null;
        maxMovement = 0;
    });
    
    // Add a global click listener to see if modifier-clicks are being captured elsewhere
    document.addEventListener('click', (e) => {
        if (e.metaKey || e.altKey || e.ctrlKey) {
            console.log('Global click listener detected modifier-click on:', e.target.tagName, e.target.className);
        }
    });

    // Share pop-up. Every share route lands here: the Share button (map centre, view
    // link) and modifier-click / long press (clicked point, link carries a pin marker).
    // shareTarget holds what the pop-up is sharing while it is open.
    const sharePopup = document.getElementById('share-popup');
    const shareFormatSelect = document.getElementById('share-format-select');
    const shareLinkText = document.getElementById('share-link-text');
    let shareTarget = null;

    function buildShareText(lngLat, isPoint, format) {
        if (format === 'json') {
            return JSON.stringify({latitude: lngLat.lat, longitude: lngLat.lng}, null, 2);
        }
        if (format === 'google') {
            return `https://www.google.com/maps?q=${lngLat.lat},${lngLat.lng}`;
        }
        // Internal map link
        const basemap = document.getElementById('basemap-select').value;
        const visibleLayers = [];
        for (const [layerId, layerName] of Object.entries(LEGEND_TARGETS)) {
            // MapLibre returns undefined for layers whose visibility was never
            // explicitly set; those are visible-by-default. Treat anything that
            // isn't explicitly 'none' as visible so default-on layers are captured.
            if (map.getLayer(layerId) && map.getLayoutProperty(layerId, 'visibility') !== 'none') {
                visibleLayers.push(layerName);
            }
        }
        const state = encodeMapState(lngLat.lat, lngLat.lng, map.getZoom(), basemap, visibleLayers, isPoint);
        return `https://${window.location.hostname}${window.location.pathname}?s=${state}`;
    }

    function renderShareText() {
        if (!shareTarget) return;
        shareLinkText.value = buildShareText(shareTarget.lngLat, shareTarget.isPoint, shareFormatSelect.value);
    }

    function openSharePopup(lngLat, isPoint = false) {
        shareTarget = {lngLat, isPoint};
        shareFormatSelect.value = 'internal';  // always the default; the others are rarely wanted
        document.getElementById('share-popup-title').textContent = isPoint ? 'Share pin' : 'Share view';
        renderShareText();
        sharePopup.style.display = 'flex';
    }

    shareFormatSelect.addEventListener('change', renderShareText);

    document.getElementById('share-copy-btn').addEventListener('click', () => {
        const textToCopy = shareLinkText.value;
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(textToCopy).then(() => {
                sharePopup.style.display = 'none';
                showSuccessNotification('Copied to clipboard!');
            }).catch(err => {
                // Leave the pop-up open with the text selected so it can be copied by hand
                console.error('Failed to copy to clipboard:', err);
                shareLinkText.select();
                showErrorPopup('Could not copy automatically &mdash; the link is selected in the share box; copy it from there.');
            });
        } else {
            shareLinkText.select();
            showErrorPopup('Clipboard not available &mdash; the link is selected in the share box; copy it from there.');
        }
    });

    // Share pop-up and go-to pop-up close on their x, a backdrop click, or Escape
    document.querySelectorAll('.map-popup').forEach(popup => {
        popup.addEventListener('click', (e) => {
            if (e.target === popup || e.target.hasAttribute('data-close-popup')) {
                popup.style.display = 'none';
            }
        });
    });
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            document.querySelectorAll('.map-popup').forEach(popup => { popup.style.display = 'none'; });
        }
    });

    // Function to go to location
    async function goToLocation() {
        const input = document.getElementById('location-input').value.trim();
        if (!input) {
            showErrorPopup('Please enter a location to go to.');
            return;
        }
        
        const coords = await parseDegreesFormat(input);
        if (!coords) {
            showErrorPopup(`Cannot parse location: "${input}"<br><br>Supported formats:<br>• Degrees: 40°14′18″ N 123°57′39″ W<br>• JSON: {"latitude": 37.7749, "longitude": -122.4194}<br>• Google Maps: https://maps.google.com/... (including shortened goo.gl links)<br>• Plain: 37.7749, -122.4194`);
            return;
        }
        
        // Validate coordinates
        if (!validateCoordinates(coords.lat, coords.lng)) {
            showErrorPopup(`Invalid coordinates: ${coords.lat}, ${coords.lng}<br><br>Latitude must be between -90 and 90<br>Longitude must be between -180 and 180`);
            return;
        }
        
        // Redirect to internal map
        const url = `https://${window.location.hostname}${window.location.pathname}?lat=${coords.lat}&lng=${coords.lng}`;
        console.log('Redirecting to:', url);
        window.location.href = url;
    }
    
    // Share button — same pop-up as modifier-click, but a view link from the map centre (no pin)
    document.getElementById('share-view-btn').addEventListener('click', () => {
        openSharePopup(map.getCenter());
    });

    // Go to button — opens the go-to pop-up
    const gotoPopup = document.getElementById('goto-popup');
    document.getElementById('goto-btn').addEventListener('click', () => {
        gotoPopup.style.display = 'flex';
        document.getElementById('location-input').focus();
    });

    // Regions dropdown — each option is a plain link, written at materialize
    // (map_style.regions_panel_html): a bare `?s=…` for a generated view, which
    // the browser resolves against this page (so a version's map stays in that
    // version), or a hand-set override's own URL.
    const regionsSelect = document.getElementById('regions-select');
    if (regionsSelect) {
        regionsSelect.addEventListener('change', () => {
            if (!regionsSelect.value) return;
            window.location.href = regionsSelect.value;
        });
    }

    // Add event listeners for the Go button and Enter key
    const goBtn = document.getElementById('go-location-btn');
    const locationInput = document.getElementById('location-input');
    
    if (goBtn) {
        goBtn.addEventListener('click', goToLocation);
    }
    
    if (locationInput) {
        locationInput.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') {
                goToLocation();
            }
        });
    }

    // Collapse toggle
    const collapseBtn = document.getElementById('nav-collapse-btn');
    if (collapseBtn) {
        collapseBtn.addEventListener('click', () => {
            const controls = document.getElementById('controls');
            const collapsed = controls.classList.toggle('collapsed');
            collapseBtn.textContent = collapsed ? '▸' : '▾';
            collapseBtn.title = collapsed ? 'Expand panel' : 'Collapse panel';
        });
    }

    // Everything above has run: the next idle means every layer the view shows has drawn.
    // A throw anywhere earlier skips this, so the slides renderer times out instead of
    // capturing a half-built map.
    map.once('idle', () => { window.atlasMapReady = true; });
    map.triggerRepaint(); // guarantees an idle follows even if nothing else changes
});

// ---------------------------------------------------------------------------
// Option switcher (webmap asset key `option_switcher`, land_clusters prototype).
// One layer carries a set of properties per option, named {prefix}_color,
// {prefix}_opacity, {prefix}_line_color, {prefix}_line_width; a dropdown picks
// which prefix the fill and an added outline layer paint from.
// ---------------------------------------------------------------------------
let currentOptionPrefix = null;

function setupOptionSwitcher() {
    if (typeof OPTION_SWITCHER === 'undefined' || !OPTION_SWITCHER) return;
    const sw = OPTION_SWITCHER;
    const fillId = `${sw.layer}-layer`;
    const lineId = `${sw.layer}-option-outline`;
    if (!map.getLayer(fillId)) return;

    map.addLayer({
        id: lineId, type: 'line', source: sw.layer,
        layout: {visibility: map.getLayoutProperty(fillId, 'visibility') || 'visible'},
        paint: {'line-color': '#555555', 'line-width': 0.5},
        metadata: {group: sw.layer, legend: {hidden: true}},
    });

    const panel = document.createElement('div');
    panel.className = 'control-panel option-switcher-panel';
    const label = document.createElement('label');
    label.htmlFor = 'option-switcher-select';
    label.textContent = sw.label || 'Option';
    const select = document.createElement('select');
    select.id = 'option-switcher-select';
    select.className = 'input-field';
    sw.options.forEach(o => {
        const opt = document.createElement('option');
        opt.value = o.prefix;
        opt.textContent = o.label;
        select.appendChild(opt);
    });
    panel.appendChild(label);
    panel.appendChild(select);
    if (sw.note) {
        const note = document.createElement('div');
        note.className = 'sharing-hint';
        note.textContent = sw.note;
        panel.appendChild(note);
    }
    const navBody = document.getElementById('nav-body');
    navBody.insertBefore(panel, navBody.querySelector('.sharing-panel'));

    function apply(prefix) {
        currentOptionPrefix = prefix;
        map.setPaintProperty(fillId, 'fill-color', ['get', `${prefix}_color`]);
        map.setPaintProperty(fillId, 'fill-opacity', ['get', `${prefix}_opacity`]);
        map.setPaintProperty(lineId, 'line-color', ['get', `${prefix}_line_color`]);
        map.setPaintProperty(lineId, 'line-width', ['get', `${prefix}_line_width`]);
    }
    select.addEventListener('change', () => apply(select.value));
    apply(sw.options[0].prefix);
}

// Popup columns for a switched layer: shared columns plus the current option's.
function optionColumns(source, cols) {
    if (typeof OPTION_SWITCHER === 'undefined' || !OPTION_SWITCHER ||
        OPTION_SWITCHER.layer !== source || !currentOptionPrefix) return cols;
    const prefixes = OPTION_SWITCHER.options.map(o => `${o.prefix}_`);
    return cols.filter(c => !prefixes.some(p => c.startsWith(p)) || c.startsWith(`${currentOptionPrefix}_`));
}
