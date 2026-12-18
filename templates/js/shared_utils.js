// Auth (cloud, task 6): every API auth failure is a 401. "login_required" goes
// to the login page and comes back here; "forbidden" (logged in, lacking the
// role) just says so. Harmless where the API never sends 401s (the box).
// A caller that handles its own 401 passes { atlasAuthRedirect: false } in
// init, so leaving the page can't throw away what was typed (/create did).
(function () {
    const realFetch = window.fetch.bind(window);
    window.fetch = async function (input, init) {
        const response = await realFetch(input, init);
        if (init && init.atlasAuthRedirect === false) return response;
        if (response.status === 401) {
            let body = null;
            try { body = await response.clone().json(); } catch (e) { /* not ours */ }
            if (body && body.error === 'login_required') {
                window.location.href = '/api/auth/login?next=' +
                    encodeURIComponent(location.pathname + location.search + location.hash);
            } else if (body && body.error === 'forbidden') {
                const msg = 'You need ' + (body.required || 'more') + ' access' +
                    (body.atlas ? ' on ' + body.atlas : '') + ' to do that.';
                if (typeof showToast === 'function') showToast(msg, true);
                else if (typeof showErrorPopup === 'function') showErrorPopup(msg);
                else alert(msg);
            }
        }
        return response;
    };
})();

// Shared utilities for webmap and webedit interfaces

// Make a style's relative source URLs absolute, against `baseUrl` (the page,
// or the style.json the style came from), and register the pmtiles:// protocol
// when a source needs it. PMTiles range requests need a real URL, and which
// host that is depends on where the page is served from, so the generator
// writes them relative (map_style.tile_source). GeoJSON `data` paths are
// resolved too, so a style loaded from another directory (the /create map)
// still finds its layers. Modifies and returns `style`.
let pmtilesProtocolAdded = false;
function resolveStyleUrls(style, baseUrl) {
    const isAbsolute = (u) => /^[a-z][a-z0-9+.-]*:\/\//i.test(u);
    for (const source of Object.values((style && style.sources) || {})) {
        if (typeof source.url === 'string' && source.url.startsWith('pmtiles://')) {
            const path = source.url.slice('pmtiles://'.length);
            if (!isAbsolute(path)) source.url = 'pmtiles://' + new URL(path, baseUrl).href;
            if (!pmtilesProtocolAdded && typeof pmtiles !== 'undefined') {
                maplibregl.addProtocol('pmtiles', new pmtiles.Protocol().tile);
                pmtilesProtocolAdded = true;
            }
        } else if (source.type === 'geojson' && typeof source.data === 'string' && !isAbsolute(source.data)) {
            source.data = new URL(source.data, baseUrl).href;
        }
    }
    return style;
}

// Make visibility changes apply to a layer's whole `metadata.group`.
// outlets.py points the legend at a layer's *label* layer (so the legend can
// show its icon), so without this, unchecking `roads` hides only the road
// labels and leaves the lines drawn. Call it before adding the legend control.
// Returns the original setLayoutProperty, for callers that need to set one
// layer without touching its group.
function installLayerGroupVisibility(map) {
    map.on('styledata', () => {
        const groupedLayers = {};
        map.getStyle().layers.forEach(layer => {
            if (layer.metadata && layer.metadata.group) {
                if (!groupedLayers[layer.metadata.group]) {
                    groupedLayers[layer.metadata.group] = [];
                }
                groupedLayers[layer.metadata.group].push(layer.id);
            }
        });
        window.LAYER_GROUPS = groupedLayers;
    });

    const originalSetLayoutProperty = map.setLayoutProperty;
    map.setLayoutProperty = function(layerId, property, value) {
        if (property === 'visibility' && window.LAYER_GROUPS) {
            for (const layerIds of Object.values(window.LAYER_GROUPS)) {
                if (layerIds.includes(layerId)) {
                    layerIds.forEach(id => {
                        if (map.getLayer(id)) {
                            originalSetLayoutProperty.call(this, id, property, value);
                        }
                    });
                    return this;
                }
            }
        }
        return originalSetLayoutProperty.call(this, layerId, property, value);
    };
    return originalSetLayoutProperty;
}

// Function to show error popup
function showErrorPopup(message) {
    const popup = document.createElement('div');
    popup.className = 'error-popup';
    popup.innerHTML = `
        <h3>Error</h3>
        <p>${message}</p>
        <button onclick="this.parentElement.remove()" style="margin-top: 10px; padding: 5px 15px; border: none; border-radius: 4px; cursor: pointer;">OK</button>
    `;
    document.body.appendChild(popup);
}

// Function to show success notification
function showSuccessNotification(message, duration = 2000) {
    const notification = document.createElement('div');
    notification.className = 'success-notification';
    notification.textContent = message;
    document.body.appendChild(notification);
    
    // Remove notification after specified duration
    setTimeout(() => {
        notification.remove();
    }, duration);
}

// Escape a value for safe insertion into innerHTML.
function escapeHtml(value) {
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

// Render a feature's properties as a two-column table. editableCols are listed
// first and marked; every other property follows in stored order.
function renderPropertiesTable(props, editableCols = []) {
    props = props || {};
    const formatValue = (v) => {
        if (v === null || v === undefined || v === '') return '<span class="prop-empty">—</span>';
        if (typeof v === 'object') v = JSON.stringify(v);
        const text = String(v);
        if (/^https?:\/\/\S+$/.test(text.trim())) {
            const url = escapeHtml(text.trim());
            return `<a href="${url}" target="_blank" rel="noopener">${url}</a>`;
        }
        return escapeHtml(text);
    };
    const row = (key, editable) => `<tr class="${editable ? 'prop-editable' : ''}">
            <th>${escapeHtml(key)}${editable ? ' <span class="prop-editable-mark" title="editable">✎</span>' : ''}</th>
            <td>${formatValue(props[key])}</td>
        </tr>`;
    const otherKeys = Object.keys(props).filter(k => !editableCols.includes(k) && !k.startsWith('_sel_'));
    return `<table class="prop-table">
        ${editableCols.map(k => row(k, true)).join('')}
        ${otherKeys.map(k => row(k, false)).join('')}
    </table>`;
}

// Function to parse degrees format coordinates (async to handle URL dereferencing)
async function parseDegreesFormat(input) {
    console.log('Parsing input:', input);
    
    // Check if input looks like a URL (starts with http:// or https://)
    const urlPattern = /^https?:\/\//i;
    if (urlPattern.test(input.trim())) {
        // Check if it's a shortened Google Maps URL
        const shortenedPattern = /goo\.gl|maps\.app\.goo\.gl/i;
        if (shortenedPattern.test(input)) {
            console.log('Detected shortened Google Maps URL, dereferencing...');
            try {
                // Call backend to dereference the URL
                // Use API_URL if defined (webmap), EDIT_CONFIG.appUrl (edit_map), or fall back to relative path
                const apiBase = (typeof API_URL !== 'undefined' && API_URL) ? API_URL : 
                                (typeof EDIT_CONFIG !== 'undefined' && EDIT_CONFIG.appUrl) ? EDIT_CONFIG.appUrl : '';
                const response = await fetch(`${apiBase}/dereference_url`, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                    },
                    body: JSON.stringify({ url: input.trim() })
                });
                
                if (!response.ok) {
                    const error = await response.json();
                    console.error('Error dereferencing URL:', error);
                    return null;
                }
                
                const data = await response.json();
                console.log('Dereferenced URL, extracted coordinates:', data);
                return { lat: data.lat, lng: data.lng };
            } catch (error) {
                console.error('Failed to dereference URL:', error);
                return null;
            }
        }
        
        // Try to parse regular Google Maps link directly
        const googlePattern = /@(-?\d+\.\d+),(-?\d+\.\d+)/;
        const googleMatch = input.trim().match(googlePattern);
        if (googleMatch) {
            const [, lat, lng] = googleMatch;
            console.log('Parsed Google Maps format:', { lat: parseFloat(lat), lng: parseFloat(lng) });
            return { lat: parseFloat(lat), lng: parseFloat(lng) };
        }
    }
    
    // Try to parse degrees format: "40°14′18″ N  123°57′39″ W"
    const degreesPattern = /(\d+)°(\d+)′(\d+)″\s*([NS])\s*(\d+)°(\d+)′(\d+)″\s*([EW])/;
    const match = input.trim().match(degreesPattern);
    
    if (match) {
        const [, latDeg, latMin, latSec, latDir, lngDeg, lngMin, lngSec, lngDir] = match;
        
        // Convert to decimal degrees
        let lat = parseInt(latDeg) + parseInt(latMin) / 60 + parseInt(latSec) / 3600;
        let lng = parseInt(lngDeg) + parseInt(lngMin) / 60 + parseInt(lngSec) / 3600;
        
        // Apply direction
        if (latDir === 'S') lat = -lat;
        if (lngDir === 'W') lng = -lng;
        
        console.log('Parsed degrees format:', { lat, lng });
        return { lat, lng };
    }
    
    // Try to parse JSON format
    try {
        const jsonCoords = JSON.parse(input.trim());
        if (jsonCoords.latitude && jsonCoords.longitude) {
            console.log('Parsed JSON format:', jsonCoords);
            return { lat: jsonCoords.latitude, lng: jsonCoords.longitude };
        }
    } catch (e) {
        console.log('Not JSON format');
    }
    
    // Try to parse plain comma-separated coordinates
    const commaPattern = /(-?\d+\.\d+)\s*,\s*(-?\d+\.\d+)/;
    const commaMatch = input.trim().match(commaPattern);
    if (commaMatch) {
        const [, lat, lng] = commaMatch;
        console.log('Parsed comma format:', { lat: parseFloat(lat), lng: parseFloat(lng) });
        return { lat: parseFloat(lat), lng: parseFloat(lng) };
    }
    
    return null;
}

// Function to validate coordinates
function validateCoordinates(lat, lng) {
    return !isNaN(lat) && !isNaN(lng) && lat >= -90 && lat <= 90 && lng >= -180 && lng <= 180;
}

// Function to initialize enhanced progress tracking
function initializeProgressTracking(map, totalLayers) {
    const progressBar = document.getElementById('loading-progress');
    const progressFill = progressBar.querySelector('.progress-fill');
    const progressText = progressBar.querySelector('.progress-text');
    let loadedLayers = 0;

    const updateProgress = () => {
        loadedLayers++;
        const percent = (loadedLayers / totalLayers) * 100;
        progressFill.style.width = `${percent}%`;
        progressText.textContent = `Loading layers... ${Math.round(percent)}%`;
        
        if (loadedLayers === totalLayers) {
            setTimeout(() => {
                progressBar.style.display = 'none';
            }, 500);
        }
    };

    // Track layer loading
    map.on('sourcedata', (e) => {
        if (e.isSourceLoaded) {
            updateProgress();
        }
    });

    return updateProgress;
}

// Function to initialize basemap switching
function initializeBasemapSwitching(map) {
    const basemapSelect = document.getElementById('basemap-select');
    if (!basemapSelect) {
        console.warn('Basemap select element not found');
        return;
    }

    console.log('Initializing basemap switching');

    basemapSelect.addEventListener('change', (event) => {
        const selectedBasemap = event.target.value;
        console.log('Basemap selection changed to:', selectedBasemap);
        
        // Get all layer IDs for debugging
        const layers = map.getStyle().layers;
        const layerIds = layers.map(l => l.id);
        console.log('Available layers:', layerIds);
        
        // Hide all basemap layers first
        const basemapLayerIds = ['basemap-layer', 'hillshade-layer', 'satellite-layer', 
                                  'usgs-layer', 'terrain-layer', 'shaded-relief-layer'];
        
        for (const layerId of basemapLayerIds) {
            if (map.getLayer(layerId)) {
                try {
                    map.setLayoutProperty(layerId, 'visibility', 'none');
                    console.log('Hidden layer:', layerId);
                } catch (e) {
                    console.error('Error hiding layer', layerId, e);
                }
            }
        }
        
        // Show the selected basemap
        let targetLayer = null;
        switch (selectedBasemap) {
            case 'basemap':
            case 'hillshade':
                targetLayer = 'basemap-layer';
                break;
            case 'satellite':
                targetLayer = 'satellite-layer';
                break;
            case 'usgs':
                targetLayer = 'usgs-layer';
                break;
            case 'terrain':
                targetLayer = 'terrain-layer';
                break;
            case 'shaded-relief':
                targetLayer = 'shaded-relief-layer';
                break;
            case 'none':
                return;  // every basemap is already hidden
        }
        
        if (targetLayer && map.getLayer(targetLayer)) {
            try {
                map.setLayoutProperty(targetLayer, 'visibility', 'visible');
                console.log('Shown layer:', targetLayer);
            } catch (e) {
                console.error('Error showing layer', targetLayer, e);
            }
        } else {
            console.warn('Target layer not found:', targetLayer);
        }
    });
}

// Basemap sources and layers for edit pages (create/annotate and reshape),
// added under the first style layer, with the dropdown's initial choice shown.
// The *_SOURCE constants come from the edit_map.html template.
function addEditBasemaps(map, firstLayerId) {
    // Add sources
    map.addSource('satellite', SATELLITE_SOURCE);
    map.addSource('usgs', USGS_SOURCE);
    map.addSource('terrain', TERRAIN_SOURCE);
    map.addSource('shaded-relief', SHADED_RELIEF_SOURCE);

    // Add layers before the first existing layer to ensure they're at the bottom
    map.addLayer({
        'id': 'satellite-layer',
        'type': 'raster',
        'source': 'satellite',
        'layout': {
            'visibility': 'none'
        }
    }, firstLayerId);

    map.addLayer({
        'id': 'usgs-layer',
        'type': 'raster',
        'source': 'usgs',
        'layout': {
            'visibility': 'none'
        }
    }, firstLayerId);

    map.addLayer({
        'id': 'terrain-layer',
        'type': 'raster',
        'source': 'terrain',
        'layout': {
            'visibility': 'none'
        }
    }, firstLayerId);

    map.addLayer({
        'id': 'shaded-relief-layer',
        'type': 'raster',
        'source': 'shaded-relief',
        'layout': {
            'visibility': 'none'
        }
    }, firstLayerId);

    // Initialize basemap switching
    initializeBasemapSwitching(map);

    // Show the basemap matching the dropdown's initial selection on load.
    // Without this, all basemaps start hidden and only switch on a dropdown
    // 'change' event, leaving the edit map blank until the user interacts
    // (mirrors webmap.js behavior; see issue #134).
    const allBasemapLayerIds = ['basemap-layer', 'hillshade-layer', 'satellite-layer',
                                'usgs-layer', 'terrain-layer', 'shaded-relief-layer'];
    allBasemapLayerIds.forEach(id => {
        try { map.setLayoutProperty(id, 'visibility', 'none'); } catch (e) {}
    });
    const basemapValueToLayer = {
        'basemap': 'basemap-layer', 'hillshade': 'hillshade-layer',
        'satellite': 'satellite-layer', 'usgs': 'usgs-layer',
        'terrain': 'terrain-layer', 'shaded-relief': 'shaded-relief-layer'
    };
    const initialBasemap = document.getElementById('basemap-select').value;
    if (basemapValueToLayer[initialBasemap] && map.getLayer(basemapValueToLayer[initialBasemap])) {
        map.setLayoutProperty(basemapValueToLayer[initialBasemap], 'visibility', 'visible');
    }
}
