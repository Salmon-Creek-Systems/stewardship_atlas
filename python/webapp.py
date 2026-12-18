from fastapi import FastAPI, HTTPException, Request, logger
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import json
from datetime import datetime
import os
import shutil
from typing import Dict, Any, Optional
import asyncio
import logging
import traceback
import requests
import re
from urllib.parse import urlparse, parse_qs
from pathlib import Path
import base64
import boto3

import sys
#webapp_conf = json.load(open("webapp_conf.json"))

SWALES_ROOT = os.environ['SWALES_ROOT']
ATLAS_SHARED_DIR = os.environ.get('ATLAS_SHARED_DIR', '/root/data')
print(f"Serving all atlases from {SWALES_ROOT}")

# Boring Imports
import sys, os, subprocess, time, json, string, random, math


# our Imports|
import atlas
import atlas_lock
import asset_inputs
import atlas_create
import atlas_jobs
import atlas_worker_scale
import atlas_session
import atlas_store
import atlas_workspace
import dataswale_geojson
import outlets
import versioning
import deltas_geojson
import delta_provenance
import geojson_import
import utils
import vector_inlets
import email_inlet
import atlas_logs
import superadmin
from biochar_routes import biochar_router
import webapp_auth
import webapp_people
import webapp_onboarding
from fastapi import Depends

# Every route passes webapp_auth.enforce first: a required role per route
# (atlas_auth.ROUTE_ROLES), admin when unlisted. ATLAS_AUTH=off for tests only.
#
# redirect_slashes off: Starlette's add/remove-the-slash redirect is absolute,
# built from the Host header, which behind CloudFront is the function URL's
# own host. A browser sent there gets not_via_cloudfront on every request
# (found on staging 2026-11-28 via /usage). A mismatched slash is a 404 instead.
app = FastAPI(dependencies=[Depends(webapp_auth.enforce)], redirect_slashes=False)
logger.logger.setLevel(0)


# --- S3-backed sessions (Phase 3 Step 3, #159) -------------------------------
#
# Handlers no longer read atlas_config.json from a local path. They open a
# session, which takes the atlas's lease, hydrates a workspace from S3, hands
# over the config with data_root repointed at it, and writes back what changed
# when the body returns.
#
# wait=0 throughout: a busy atlas answers "busy" at once rather than holding a
# request open behind a five-minute render. Contention is per atlas now, so a
# job on kennedy no longer blocks scvfd.
from fastapi import Request
from fastapi.responses import JSONResponse


def write_session(swalename: str, purpose: str, **kwargs):
    """A session that may modify the atlas: lease held, changes written back."""
    return atlas_session.open_session(swalename, purpose=purpose, **kwargs)


def read_session(swalename: str, purpose: str, **kwargs):
    """A session for queries and status: no lease, nothing written back."""
    return atlas_session.open_session(swalename, purpose=purpose, read_only=True, **kwargs)


# Handlers here mostly end in `except Exception -> 500`, which would turn a
# perfectly ordinary "the atlas is busy" into a server error and bury the
# holder's name. Converted handlers re-raise these first, so the exception
# handlers above map them to 409/404/503.
SESSION_ERRORS = (atlas_lock.AtlasLocked, atlas_lock.LeaseLost,
                  atlas_session.AtlasNotSeeded, atlas_workspace.WritebackConflict)


@app.exception_handler(webapp_auth.AuthRequired)
async def _auth_required_handler(request: Request, exc: webapp_auth.AuthRequired):
    return webapp_auth.auth_required_response(exc, request)


@app.exception_handler(atlas_lock.AtlasLocked)
async def _atlas_locked_handler(request: Request, exc: atlas_lock.AtlasLocked):
    # 409 rather than 500: nothing went wrong, the atlas is busy. The holder is
    # named so the UI can say what is running.
    return JSONResponse(status_code=409, content={
        "status": "busy", "atlas": exc.atlas_name,
        "holder": exc.holder.get("owner"), "purpose": exc.holder.get("purpose"),
        "detail": str(exc)})


@app.exception_handler(atlas_session.AtlasNotSeeded)
async def _atlas_not_seeded_handler(request: Request, exc: atlas_session.AtlasNotSeeded):
    return JSONResponse(status_code=404, content={"status": "error", "detail": str(exc)})


@app.exception_handler(atlas_workspace.WritebackConflict)
async def _writeback_conflict_handler(request: Request, exc: atlas_workspace.WritebackConflict):
    return JSONResponse(status_code=409, content={"status": "conflict", "detail": str(exc)})


@app.exception_handler(atlas_lock.LeaseLost)
async def _lease_lost_handler(request: Request, exc: atlas_lock.LeaseLost):
    return JSONResponse(status_code=503, content={"status": "error", "detail": str(exc)})

# CORS middleware configuration
app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

# Serve templates directory for the create-atlas UI
_templates_dir = versioning.atlas_path(local_path='templates', version='app')
app.mount("/templates", StaticFiles(directory=str(_templates_dir)), name="templates")
app.include_router(biochar_router)
app.include_router(webapp_auth.router)
app.include_router(webapp_people.router)
app.include_router(webapp_onboarding.router)


class JSONPayload(BaseModel):
    data: Dict[str, Any]

class PinToPOIPayload(BaseModel):
    url: str
    poi_type: str
    asset: str

class SQLQueryPayload(BaseModel):
    query: str
    return_format: str = 'csv'  # Default to CSV format

class NLSQLPayload(BaseModel):
    natural_language: str

class BBox(BaseModel):
    west: float
    east: float
    north: float
    south: float

class CreateAtlasRequest(BaseModel):
    name: str   # display name (e.g. "Salmon Creek VFD")
    slug: str   # atlas ID / directory name (e.g. "scvfd")
    bbox: Optional[BBox] = None          # drawn rectangle, or derived from boundary
    boundary: Optional[Dict[str, Any]] = None   # uploaded GeoJSON (see geojson_import)
    starter: str = "simple"   # starter bundle key (configuration/{starter}_starter.json)
    # Onboarding only (/onboarding/create): the new atlas's admin by Google email,
    # when someone else (an SCS admin on a call) is driving the page.
    admin_email: Optional[str] = None


class BoundaryPreviewRequest(BaseModel):
    """What /create-preview needs to say what a create would do."""
    boundary: Dict[str, Any]
    starter: str = "simple"

class MovePayload(BaseModel):
    source_layer: str
    target_layer: str
    selection: Dict[str, Any]  # GeoJSON Feature or FeatureCollection of selection polygon(s)

class SelectPayload(BaseModel):
    layer: str
    selection: Dict[str, Any]  # GeoJSON Feature or FeatureCollection of drawn shape(s)

class CommentPayload(BaseModel):
    text: str
    author: str
    atlas_id: str
    existing_conversations: list = []

def extract_coordinates_from_url(url: str) -> tuple[float, float]:
    """Extract latitude and longitude from a Google Maps URL."""
    import re
    try:
        # Handle short URLs by following redirects
        if 'goo.gl' in url or 'maps.app.goo.gl' in url:
            response = requests.get(url, allow_redirects=True)
            url = response.url
            print(f"Dereferenced URL to: {url}")

        # Parse the URL
        parsed = urlparse(url)
        print(f"Parsing URL - netloc: {parsed.netloc}, path: {parsed.path}, query: {parsed.query}")
        
        # Handle both old maps.google.com and new www.google.com/maps formats
        if 'google.com' in parsed.netloc and ('/maps' in parsed.path or 'maps.google.com' in parsed.netloc):
            
            # Try multiple extraction methods
            
            # Method 1: @lat,lng format (most common after redirect)
            if '@' in url:
                # Format: https://www.google.com/maps/@37.7749,-122.4194,15z
                # or: https://www.google.com/maps/place/Name/@37.7749,-122.4194,15z
                match = re.search(r'@(-?\d+\.?\d*),(-?\d+\.?\d*)', url)
                if match:
                    lat, lon = float(match.group(1)), float(match.group(2))
                    print(f"Extracted from @ format: {lat}, {lon}")
                    return lat, lon
            
            # Method 2: ?q=lat,lng format
            query = parse_qs(parsed.query)
            if 'q' in query:
                q_value = query['q'][0]
                # Try to parse as coordinates
                coord_match = re.match(r'(-?\d+\.?\d*),\s*(-?\d+\.?\d*)', q_value)
                if coord_match:
                    lat, lon = float(coord_match.group(1)), float(coord_match.group(2))
                    print(f"Extracted from ?q= format: {lat}, {lon}")
                    return lat, lon
            
            # Method 3: /place/lat,lng or /search/lat,lng format (coordinates in path)
            # Handle optional + or space before longitude
            path_match = re.search(r'/(-?\d+\.?\d*),\+?(-?\d+\.?\d*)', parsed.path)
            if path_match:
                lat, lon = float(path_match.group(1)), float(path_match.group(2))
                print(f"Extracted from path: {lat}, {lon}")
                return lat, lon
            
            # Method 4: ll= parameter
            if 'll' in query:
                coords = query['ll'][0].split(',')
                lat, lon = float(coords[0]), float(coords[1])
                print(f"Extracted from ll= format: {lat}, {lon}")
                return lat, lon
            
            raise ValueError(f"Could not find coordinates in URL: {url}")
        else:
            raise ValueError(f"Not a valid Google Maps URL: {url}")

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error extracting coordinates: {str(e)}")

@app.get("/layer_view/{swalename}/{version}/{layer}")
def layer_view_page(swalename: str, version: str, layer: str, request: Request):
    """One vector layer on a basemap, rendered now and never stored (layer_view.py)."""
    import layer_view
    from fastapi.responses import HTMLResponse
    try:
        layer_view.check_request(version, layer)
        with _config_session(swalename, "layer view") as session:
            config = session.config
            webapp_auth.require(request, layer_view.required_role(config, layer, version), swalename)
            html = layer_view.render(config, layer, version)
    except layer_view.LayerViewError as e:
        raise HTTPException(status_code=e.status, detail=e.message)
    return HTMLResponse(html, headers={'Cache-Control': 'private, no-store'})


@app.get("/status")
async def get_status():
    print("STATUS GET")
    return {
        "status": "success",
        "message": "Getting Status via API",
        "filename": "None",
        "path": "none"}

@app.post("/dereference_url")
async def dereference_url(payload: dict):
    """
    Dereference a shortened Google Maps URL and extract coordinates.
    Accepts: {"url": "https://goo.gl/maps/..."}
    Returns: {"lat": 37.7749, "lng": -122.4194, "full_url": "https://..."}
    """
    try:
        url = payload.get('url', '').strip()
        if not url:
            raise HTTPException(status_code=400, detail="URL is required")
        
        # Check if it's a shortened URL
        if 'goo.gl' not in url and 'maps.app.goo.gl' not in url:
            # Not a shortened URL, try to extract coordinates directly
            lat, lon = extract_coordinates_from_url(url)
            return {
                "status": "success",
                "lat": lat,
                "lng": lon,
                "full_url": url
            }
        
        # Follow redirects for shortened URLs
        response = requests.get(url, allow_redirects=True, timeout=10)
        full_url = response.url
        
        # Extract coordinates from the full URL
        lat, lon = extract_coordinates_from_url(full_url)
        
        return {
            "status": "success",
            "lat": lat,
            "lng": lon,
            "full_url": full_url
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error dereferencing URL: {str(e)}")

    
@app.post("/import_gsheet/{swalename}/{layer_name}")
async def import_gsheet(swalename: str, layer_name: str):
    try:
        with write_session(swalename, f"import_gsheet {layer_name}",
                           inputs=lambda c: asset_inputs.layer_refresh_inputs(layer_name)) as session:
            ac = session.config
            layer_fc = outlets.import_gsheet(ac, 'spreadsheet_import', layer_name)

            # store the geojson
            outpath = str(deltas_geojson.write_delta(ac, layer_name, layer_fc, "create",
                                                      source="gsheet_import"))

            res = dataswale_geojson.refresh_vector_layer(ac, layer_name)
        return {
            "status": "success",
            "message": f"Data stored successfully, refreshed: {res}",
            "filename": os.path.basename(outpath),
            "path": str(outpath)}
    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/export_gsheet/{swalename}/{layer_name}")
async def export_gsheet(swalename: str, layer_name: str):
    try:
        # A write session: the export stamps spreadsheet URLs back into the
        # config, and that edit has to reach S3.
        with write_session(swalename, f"export_gsheet {layer_name}",
                           inputs=lambda c: asset_inputs.layer_refresh_inputs(layer_name)) as session:
            ac = session.config
            ac['assets']['spreadsheet_export']['in_layers'] = [layer_name]
            outlets.gsheet_export(ac, 'spreadsheet_export', layer_name)

            config_path = session.staging_dir / "atlas_config.json"
            with open(config_path, "w") as f:
                json.dump(ac, f)
            spreadsheets = ac['spreadsheets']

        return {
            "status": "success",
            "message": f"Data stored successfully, refreshed: {spreadsheets}",
            "filename": os.path.basename(config_path),
            "path": str(config_path)}
    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        print(e)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/import_sheet/{swalename}/{layer_name}")
async def import_sheet_endpoint(swalename: str, layer_name: str):
    """Import data from Google Sheet and refresh the layer."""
    try:
        with write_session(swalename, f"import_sheet {layer_name}",
                           inputs=lambda c: asset_inputs.layer_refresh_inputs(layer_name)) as session:
            ac = session.config

            # Call vector_inlets.import_sheet to get delta paths
            delta_paths = vector_inlets.import_sheet(ac, layer_name)

            # Refresh the layer to overwrite with new data
            res = dataswale_geojson.refresh_vector_layer(ac, layer_name, deltas_geojson.apply_deltas_overwrite)

        return {
            "status": "success",
            "message": f"Sheet imported and layer refreshed: {res}",
            "delta_paths": [str(p) for p in delta_paths],
            "layer": layer_name
        }
    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        logging.error(f"Error importing sheet for {layer_name}: {str(e)}")
        logging.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e))

    
@app.get("/clear_layer/{swalename}/{layer_name}")
async def clear_layer(swalename: str, layer_name: str):
    try:
        with write_session(swalename, f"clear_layer {layer_name}",
                           inputs=lambda c: asset_inputs.layer_refresh_inputs(layer_name)) as session:
            dataswale_geojson.clear_vector_layer(session.config, layer_name)
        return {
            "status": "success",
            "message": f"Layer cleared successfully",
            "layer_name": layer_name}
    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/copy_layer/{swalename}/{layer_name}")
async def copy_layer(swalename: str, layer_name: str, new_name: str):
    try:
        with write_session(swalename, f"copy_layer {layer_name} -> {new_name}",
                           inputs=lambda c: asset_inputs.layer_refresh_inputs(layer_name)) as session:
            atlas.copy_layer(session.config, layer_name, new_name)
        return {
            "status": "success",
            "message": (f"Layer '{layer_name}' copied to '{new_name}'. "
                        f"Rematerialize webmap/webedit/html on the server for it to appear."),
            "old_name": layer_name,
            "new_name": new_name}
    except (HTTPException, *SESSION_ERRORS):
        raise
    except (ValueError, FileExistsError, FileNotFoundError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/add_layer/{swalename}/{layer_name}")
async def add_layer(swalename: str, layer_name: str, s3_url: str = None,
                    s3_key: str = None, s3_bucket: str = "scs-internal",
                    color: str = None, geometry: str = "point"):
    """Add a new S3-backed vector layer (issue: layer import). The GeoJSON must
    already be uploaded to S3 (default s3://scs-internal/{atlas}/imports/
    {layer}.geojson). s3_url accepts a full 's3://bucket/key' or a bare key;
    color is a hex string like '#FFAA33'. Registers layer + inlet, wires
    consumers, rebuilds config, materializes. Synchronous — can take a while."""
    try:
        # s3_url convenience: split 's3://bucket/key', else treat as a bare key.
        if s3_url:
            if s3_url.startswith("s3://"):
                bucket, _, key = s3_url[len("s3://"):].partition("/")
                if bucket:
                    s3_bucket = bucket
                s3_key = key
            else:
                s3_key = s3_url
        # A job: the import and the rebuilt webmaps/console outlast a request.
        with _config_session(swalename, f"validate add_layer {layer_name}") as session:
            config = session.config
        job = submit_job(config, 'add_layer', layer=layer_name, s3_key=s3_key,
                         s3_bucket=s3_bucket, color=color, geometry_type=geometry)
        return _started(job, layer=layer_name)
    except (HTTPException, *SESSION_ERRORS):
        raise
    except (ValueError, FileExistsError, FileNotFoundError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logging.error(f"add_layer failed for {swalename}/{layer_name}: {e}")
        logging.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e))


# Uploads are parsed in the browser (the form reads them anyway, to offer the
# file's properties as label/colour choices) and sent as JSON, so no multipart
# dependency. 50 MB is well above any hand-collected layer we have.
ADD_LAYER_MAX_BYTES = 50 * 1024 * 1024
# The private data bucket, not scs-internal: scs-internal is public-read, and an
# upload may well be admin-only data. The box's role already reads and writes
# here (the publish path uses it), so no IAM change was needed. Same override
# as atlas_store, so the staging substrate uses its own bucket.
ADD_LAYER_UPLOAD_BUCKET = os.environ.get('ATLAS_PRIVATE_BUCKET', 'scs-atlas-private-prod')


@app.post("/add_layer/{swalename}/{layer_name}")
async def add_layer_post(swalename: str, layer_name: str, request: Request):
    """Add a layer from the console's Add Layer form.

    JSON body: geometry ('point'|'linestring'|'polygon'), source ('upload'|
    'empty'), and optional color ('#rrggbb'), opacity (0-1), width (px), icon,
    label_field, colormap ({palette, property, min, max}), and data (the
    GeoJSON FeatureCollection, required for source='upload').

    An upload is validated, written to s3://{ADD_LAYER_UPLOAD_BUCKET}/{atlas}/
    imports/{layer}.geojson, and imported through the same s3_geojson inlet as
    the GET endpoint. Synchronous (#154), but run off the event loop.
    """
    size = int(request.headers.get('content-length') or 0)
    if size > ADD_LAYER_MAX_BYTES:
        raise HTTPException(status_code=413, detail=(
            f"Upload is {size // (1024 * 1024)} MB; the limit is "
            f"{ADD_LAYER_MAX_BYTES // (1024 * 1024)} MB."))
    try:
        body = await request.json()
        atlas.validate_layer_name(layer_name)
        geometry = body.get('geometry', 'point')
        source = body.get('source', 'upload')
        if source not in ('upload', 'empty'):
            raise ValueError(f"Unknown source {source!r}; expected 'upload' or 'empty'.")

        s3_key = None
        if source == 'upload':
            data = body.get('data')
            n = atlas.validate_layer_upload(data, geometry)
            s3_key = f"{swalename}/imports/{layer_name}.geojson"
            boto3.client('s3').put_object(
                Bucket=ADD_LAYER_UPLOAD_BUCKET, Key=s3_key,
                Body=json.dumps(data).encode('utf-8'),
                ContentType='application/geo+json')
            logging.info(f"add_layer: uploaded {n} features to "
                         f"s3://{ADD_LAYER_UPLOAD_BUCKET}/{s3_key}")

        # The upload is validated and stored here; the import and the rebuilt
        # webmaps/console run as a job (Phase 4) and the console polls it.
        with _config_session(swalename, f"validate add_layer {layer_name}") as session:
            config = session.config
        job = submit_job(
            config, 'add_layer', layer=layer_name,
            s3_key=s3_key, s3_bucket=ADD_LAYER_UPLOAD_BUCKET,
            geometry_type=geometry,
            source='s3' if source == 'upload' else 'empty',
            color=body.get('color'), width=body.get('width'),
            label_property=body.get('label_property') or None,
            label_field=body.get('label_field') or None,
            icon=body.get('icon') or None,
            opacity=body.get('opacity'),
            polygon_shape=body.get('polygon_shape') or None,
            colormap=body.get('colormap') or None)
        return _started(job, layer=layer_name)
    except SESSION_ERRORS:
        raise
    except (ValueError, FileExistsError, FileNotFoundError, KeyError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logging.error(f"add_layer (POST) failed for {swalename}/{layer_name}: {e}")
        logging.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/edit_layer/{swalename}/{layer_name}")
async def edit_layer_post(swalename: str, layer_name: str, request: Request):
    """Restyle an existing layer from the console's Edit Layer form.

    JSON body carries any of: color ('#rrggbb'), opacity (0-1), width (px),
    icon (a name from templates/icons, point layers only), add_labels (bool),
    label_field (property to label from), colormap ({palette, property, min,
    max}) or colormap: null to go back to a flat colour. Absent keys are left
    alone. Cannot rename a layer — that is rename_layer's job.

    Rebuilds the config and re-materializes the webmaps showing the layer; the
    PDF outlets honour the same styling but are slow, so they are not rebuilt.
    """
    try:
        body = await request.json()
        atlas.validate_layer_name(layer_name)

        with _config_session(swalename, f"validate edit_layer {layer_name}") as session:
            config = session.config
        if layer_name not in [l.get('name') for l in config.get('dataswale', {}).get('layers', [])]:
            raise ValueError(f"No layer '{layer_name}' in atlas '{swalename}'")
        job = submit_job(config, 'edit_layer', layer=layer_name, changes=body)
        return _started(job, layer=layer_name,
                        note="PDF and other slow outlets keep their old styling until rebuilt.")
    except SESSION_ERRORS:
        raise
    except (ValueError, FileNotFoundError, KeyError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logging.error(f"edit_layer failed for {swalename}/{layer_name}: {e}")
        logging.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/delete_layer/{swalename}/{layer_name}")
async def delete_layer_post(swalename: str, layer_name: str, request: Request):
    """Delete a layer and every reference to it, from the console.

    JSON body: {"dry_run": true} returns the plan (assets removed, lists edited,
    blockers) and changes nothing. A real delete needs {"confirm": layer_name} —
    the name typed back — and is refused (400) while the plan has blockers.
    Data is archived under staging/deleted_layers/, not removed.
    """
    try:
        body = await request.json()
        atlas.validate_layer_name(layer_name)
        # The plan reads only the config and the source atlas.geojson.
        with _config_session(swalename, f"delete_layer {layer_name} (plan)") as session:
            config = session.config
            plan = atlas.delete_layer(config, layer_name, dry_run=True)
        if body.get('dry_run'):
            return {"status": "success", "dry_run": True, "plan": plan}
        if body.get('confirm') != layer_name:
            raise ValueError(f"Type the layer name ('{layer_name}') to confirm.")
        if plan.get('blockers'):
            raise ValueError(f"'{layer_name}' cannot be deleted yet: {plan['blockers']}")
        return _started(submit_job(config, 'delete_layer', layer=layer_name), layer=layer_name)
    except SESSION_ERRORS:
        raise
    except (ValueError, FileNotFoundError, KeyError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logging.error(f"delete_layer failed for {swalename}/{layer_name}: {e}")
        logging.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e))


# ── Federation v2: choosing sources (#224) ───────────────────────────────
# The console's Federate… form. Admin-only (not in atlas_auth.ROUTE_ROLES).
# Reads only STAC documents, and the one column sample, never other config.

def _federation_layer(swalename: str, layer_name: str):
    """(resolved layer config, its source entry's federate list)."""
    atlas.validate_layer_name(layer_name)
    with _config_session(swalename, f"federation {layer_name}") as session:
        config = session.config
        resolved = next((l for l in config.get('dataswale', {}).get('layers', [])
                         if l.get('name') == layer_name), None)
        if resolved is None:
            raise ValueError(f"No layer '{layer_name}' in atlas '{swalename}'")
        path = atlas.source_geojson_path(config)
        federate = []
        if path is not None:
            layers = json.load(open(path))['features'][0]['properties'].get('layers') or {}
            federate = (layers.get(layer_name) or {}).get('federate') or []
    return config, resolved, federate


def _federation_errors(fn, what: str):
    try:
        return fn()
    except SESSION_ERRORS:
        raise
    except (ValueError, FileNotFoundError, KeyError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logging.error(f"{what} failed: {e}")
        logging.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/federation/{swalename}/{layer_name}")
async def federation_get(swalename: str, layer_name: str):
    """The layer's federated sources, and the atlases it could add one from."""
    import federation_sources

    def run():
        _, resolved, federate = _federation_layer(swalename, layer_name)
        atlases = [a for a in federation_sources.read_site_atlases()
                   if a['id'] != swalename]
        return {"status": "success", "layer": layer_name,
                "geometry_type": resolved.get('geometry_type'),
                "federate": federate, "atlases": atlases}
    return _federation_errors(run, f"federation {swalename}/{layer_name}")


@app.get("/federation/{swalename}/{layer_name}/sources")
async def federation_sources_get(swalename: str, layer_name: str, atlas: str):
    """Layers of ``atlas`` this layer may federate: public, vector, same geometry."""
    import federation_sources

    def run():
        _, resolved, _ = _federation_layer(swalename, layer_name)
        offered = federation_sources.federatable_layers(
            federation_sources.read_source_layers(atlas), resolved.get('geometry_type'))
        return {"status": "success", "atlas": atlas,
                "layers": federation_sources.sort_for_layer(offered, resolved.get('layer_def'))}
    return _federation_errors(run, f"federation sources {swalename}/{layer_name} <- {atlas}")


@app.get("/federation/{swalename}/{layer_name}/columns")
async def federation_columns_get(swalename: str, layer_name: str, atlas: str, source_layer: str):
    """Column names of one offered source layer, for the rename rows."""
    import federation_sources

    def run():
        _federation_layer(swalename, layer_name)
        found = federation_sources.read_source_columns(atlas, source_layer)
        return {"status": "success", **found}
    return _federation_errors(run, f"federation columns {atlas}/{source_layer}")


@app.post("/federation/{swalename}/{layer_name}")
async def federation_post(swalename: str, layer_name: str, request: Request):
    """Add or remove one source: ``{action: add|remove, atlas, layer,
    alterations?}``. A config-only job; nothing reads ``federate`` yet."""
    import federation_sources
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="expected a JSON object")

    def run():
        config, _, federate = _federation_layer(swalename, layer_name)
        action = body.get('action')
        entry = {k: body[k] for k in ('atlas', 'layer', 'alterations') if k in body}
        # Refuse here what the job would refuse, so the form hears at once.
        _, changed = federation_sources.plan_federate_change(
            federate, action, entry, own_atlas=swalename)
        if action == 'add':
            offered = federation_sources.federatable_layers(
                federation_sources.read_source_layers(entry['atlas']))
            if entry['layer'] not in [o['name'] for o in offered]:
                raise ValueError(f"{entry['atlas']} / {entry['layer']} is not a "
                                 f"published public vector layer")
        if not changed:
            return {"status": "success", "unchanged": True, "federate": federate}
        job = submit_job(config, 'set_federation', layer=layer_name,
                         action=action, entry=entry)
        return _started(job, layer=layer_name)
    return _federation_errors(run, f"federation change {swalename}/{layer_name}")


def _delta_feature_collection(delta_package: Dict[str, Any]) -> Dict[str, Any]:
    """The delta as a FeatureCollection, keeping its other members (layer,
    action). 400 if it isn't GeoJSON, has no features, or one isn't a Feature."""
    if delta_package.get('type') == 'FeatureCollection' and isinstance(
            delta_package.get('features'), list):
        fc = delta_package
    else:
        body = {k: v for k, v in delta_package.items()
                if k not in ('layer', 'action', 'apply', 'source')}
        try:
            features = geojson_import.as_features(body)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=f"not GeoJSON: {e}")
        # apply and source are transport fields, popped from the package below.
        fc = {k: v for k, v in delta_package.items() if k in ('layer', 'action')}
        fc.update({'type': 'FeatureCollection', 'features': features})
    if not fc['features']:
        raise HTTPException(status_code=400, detail="no features to store")
    bad = [i for i, f in enumerate(fc['features'])
           if not isinstance(f, dict) or f.get('type') != 'Feature']
    if bad:
        raise HTTPException(status_code=400,
                            detail=f"features {bad[:5]} are not GeoJSON Features")
    return fc


@app.post("/delta_upload/{swalename}")
async def json_upload(payload: JSONPayload, swalename: str):
    """Store a delta, and apply it when the atlas is free.

    The delta goes straight to S3 without taking the lease (#159). A field edit
    must never queue behind a five-minute render, and a delta file is new,
    uniquely named and append-only, so writing one races with nothing.

    Applying it does need the lease. If the atlas is busy the delta simply
    stays pending and the next refresh of that layer picks it up — which is
    exactly what `apply: false` already meant. #179 covers showing "pending"
    in the UI, since until then the editor sees no confirmation on the map.
    """
    try:
        delta_package = payload.data
        layer = delta_package.get('layer')
        action = delta_package.get('action')
        if not layer or not action:
            raise HTTPException(status_code=400, detail="delta needs 'layer' and 'action'")
        # Store a FeatureCollection whatever arrived: an uploaded file may be a
        # single Feature or a bare geometry (as /create accepts), and a delta
        # without 'features' breaks every later refresh of its layer. Refused
        # here, before anything is written.
        fc = _delta_feature_collection(delta_package)
        # Auto-apply is keyed on the source (issue #131, C7): interactive
        # sources default to immediate apply; bulk sources send apply=False
        # to accumulate. Transport flag only — not persisted in the delta.
        apply_now = bool(delta_package.pop('apply', True))
        # Provenance (#G3): the client names itself — webedit, reshape,
        # console_upload, ... A client that doesn't is recorded as 'api', never
        # as an anonymous delta. Like `apply`, a transport field; it is stored
        # in the delta's provenance member, not on the features.
        source = delta_package.pop('source', None) or 'api'
        try:
            delta_provenance.validate_source(source)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        # No workspace here, so no atlas_config.json: provenance needs only
        # the atlas name (its base_version comes from the catalog).
        doc = deltas_geojson.delta_document(
            {'name': swalename}, layer, fc, action, source)
        body = json.dumps(doc, default=utils.json_serial).encode('utf-8')
        bucket = atlas_store.cloud_settings({})['private_bucket']
        client = atlas_store._s3()
        timestamp = deltas_geojson.delta_timestamp()
        # Two edits to one layer in the same second (#180): the create-only PUT
        # refuses the second name, so retry with the _cNNN suffix that local
        # writes use. Bounded — a hundred collisions in one second is a bug.
        for collision in range(100):
            rel = deltas_geojson.delta_relpath(layer, source, action, timestamp, collision)
            try:
                key = atlas_workspace.put_staging_object(client, bucket, swalename, rel, body)
                break
            except atlas_workspace.StagingObjectExists:
                continue
        else:
            raise HTTPException(status_code=409, detail=f"delta name collision for {layer}")
        print(f"delta_upload: {action} for {layer} -> s3://{bucket}/{key} (apply={apply_now})")

        applied = False
        message = "Data stored successfully, apply deferred"
        if apply_now:
            try:
                # Cheap update-refresh of the target layer only, no cascade.
                with write_session(swalename, f"apply delta {layer}",
                                   inputs=lambda c: asset_inputs.layer_refresh_inputs(layer)) as session:
                    res = dataswale_geojson.refresh_vector_layer(session.config, layer)
                applied = True
                message = f"Data stored successfully, refreshed: {res}"
            except atlas_lock.AtlasLocked as exc:
                # Stored, not lost: the next refresh of this layer applies it.
                logging.info(f"delta for {swalename}/{layer} stored but not applied: {exc}")
                message = "Data stored successfully; atlas busy, apply deferred"

        return {
            "status": "success",
            "message": message,
            "applied": applied,
            "filename": os.path.basename(rel),
            "key": key,
            "path": rel}
    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        print(f"ERROR in json_upload. {e}")
        traceback_str = ''.join(traceback.format_tb(e.__traceback__))
        print(traceback_str)
        raise HTTPException(status_code=500, detail=str(e))


def _selection_to_fc(sel: Dict[str, Any]) -> Dict[str, Any]:
    """Normalise a drawn selection (Feature or FeatureCollection) to a FeatureCollection."""
    if sel.get("type") == "Feature":
        return {"type": "FeatureCollection", "features": [sel]}
    if sel.get("type") == "FeatureCollection":
        return sel
    raise HTTPException(status_code=400, detail="selection must be a GeoJSON Feature or FeatureCollection")


@app.post("/select_features/{swalename}")
async def select_features(payload: SelectPayload, swalename: str):
    """Preview which features of a layer a drawn selection hits.

    Read-only. Uses the same predicate (extract_intersecting_features,
    ST_Intersects against any drawn shape) as annotate, delete and move, so
    the webedit highlight shows exactly what those actions would touch.
    """
    try:
        sel_fc = _selection_to_fc(payload.selection)
        # Just the config and this layer: a full hydrate of a large atlas
        # (scvfd ~600 MB) outlasts the API Lambda's 30 s.
        with read_session(swalename, "select_features",
                          wanted=asset_inputs.wanted(asset_inputs.ALWAYS + (f"layers/{payload.layer}/",))) as session:
            ac = session.config
            layer_path = versioning.atlas_path(ac, "layers") / payload.layer / f"{payload.layer}.geojson"
            if not layer_path.exists():
                raise HTTPException(status_code=404, detail=f"layer not found: {payload.layer}")
            if not sel_fc.get("features"):
                return {"type": "FeatureCollection", "features": []}

            selected = deltas_geojson.extract_intersecting_features(layer_path, sel_fc)
            return json.loads(json.dumps(
                {"type": "FeatureCollection", "features": [dict(f) for f in selected]},
                default=utils.json_serial))
    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        traceback_str = ''.join(traceback.format_tb(e.__traceback__))
        print(f"ERROR in select_features: {e}\n{traceback_str}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/move_features/{swalename}")
async def move_features(payload: MovePayload, swalename: str):
    try:
        purpose = f"move_features {payload.source_layer} -> {payload.target_layer}"
        with write_session(swalename, purpose) as session:
            ac = session.config

            source_path = versioning.atlas_path(ac, "layers") / payload.source_layer / f"{payload.source_layer}.geojson"

            sel_fc = _selection_to_fc(payload.selection)

            moved = deltas_geojson.extract_intersecting_features(source_path, sel_fc)
            if not moved:
                return {"moved": 0,
                        "source_remaining": len(json.loads(source_path.read_text())["features"])}

            # The hand-written rollback is gone: a session writes nothing back
            # when the body raises, so a half-done move is discarded with the
            # workspace rather than unwound file by file (#159).
            create_fc = {"type": "FeatureCollection", "layer": payload.target_layer, "action": "create", "features": [dict(f) for f in moved]}
            target_delta = deltas_geojson.write_delta(
                ac, payload.target_layer, create_fc, "create", source="move",
                detail={"from_layer": payload.source_layer})
            dataswale_geojson.refresh_vector_layer(ac, payload.target_layer)

            delete_fc = dict(sel_fc)
            delete_fc["layer"] = payload.source_layer
            delete_fc["action"] = "delete"
            source_delta = deltas_geojson.write_delta(
                ac, payload.source_layer, delete_fc, "delete", source="move",
                detail={"to_layer": payload.target_layer})
            dataswale_geojson.refresh_vector_layer(ac, payload.source_layer)

            source_remaining = len(json.loads(source_path.read_text())["features"])

        return {"moved": len(moved), "source_remaining": source_remaining}

    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        traceback_str = ''.join(traceback.format_tb(e.__traceback__))
        print(f"ERROR in move_features: {e}\n{traceback_str}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/comment/{swalename}/{layer_name}")
async def add_comment(payload: CommentPayload, swalename: str, layer_name: str):
    try:
        existing = payload.existing_conversations
        if isinstance(existing, str):
            try:
                existing = json.loads(existing)
            except Exception:
                existing = []

        new_comment = {
            "text": payload.text,
            "author": payload.author,
            "ts": datetime.utcnow().isoformat() + "Z"
        }
        updated = list(existing) + [new_comment]

        delta_fc = {
            "type": "FeatureCollection",
            "layer": layer_name,
            "action": "match",
            "features": [{
                "type": "Feature",
                "geometry": None,
                "properties": {
                    "atlas_id": payload.atlas_id,
                    "conversations": json.dumps(updated)
                }
            }]
        }
        with write_session(swalename, f"comment {layer_name}",
                           inputs=lambda c: asset_inputs.layer_refresh_inputs(layer_name)) as session:
            ac = session.config
            deltas_geojson.write_delta(ac, layer_name, delta_fc, "match", source="comment")

            dataswale_geojson.refresh_vector_layer(ac, layer_name)

        return {"status": "success", "conversations": updated}
    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        traceback_str = ''.join(traceback.format_tb(e.__traceback__))
        print(f"ERROR in add_comment: {e}\n{traceback_str}")
        raise HTTPException(status_code=500, detail=str(e))


# TODO do we use this anywhere? And why is delta_upload different?
@app.post("/store/{swalename}")
async def store_json(swalename: str, payload: JSONPayload):
    try:
        logger.logger.info("Storing JSON payload")
        # Get layer and version from payload
        layer = payload.data.get('layer', 'unknown')
        print(f"storing delta for  {layer} in {swalename}")
        # version = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # Create versioned path

        #outpath = outpath_template.format(layer=layer, version=version)

        with write_session(swalename, f"store {layer}",
                           inputs=lambda c: asset_inputs.layer_refresh_inputs(layer)) as session:
            ac = session.config
            outpath = deltas_geojson.write_delta(ac, layer, dict(payload.data), "create",
                                                 source="api_store")
            logger.logger.info(f"Successfully stored JSON data at: {outpath}")

            res = dataswale_geojson.refresh_vector_layer(ac, layer)

        # Refresh parent layer if it exists
        #res2 = "No Res2"
        #if layer.endswith("_deltas"):
        #    print(f"refreshing {layer}")
       #     parent = layer.split("_deltas")[0]
       #     print(f"Also refershing parent: {parent}")
       #     res2 = atlas.asset_materialize(ac, dc, ac['assets'][parent])
        
        return {
            "status": "success",
            "message": f"Data stored successfully, refreshed: {res}",
            "filename": os.path.basename(outpath),
            "path": outpath
        }
    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        # logger.error(f"Error storing JSON data: {str(e)}")
        print(f"Error storing JSON data: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))
    
# --- Jobs (Phase 4, task 4) ------------------------------------------------------
#
# On Lambda a FastAPI background task never runs: the container freezes once the
# response is sent. So everything that answers "started" and is polled afterwards
# is a job (atlas_jobs): a status object in S3, a message on the light-jobs queue
# (consumed by the jobs Lambda) or the render queue (the box worker), and one
# /job-status endpoint the console polls.

JOBS_QUEUE_ENV = {'lambda': 'ATLAS_JOBS_QUEUE_URL', 'box': 'ATLAS_RENDER_QUEUE_URL'}


def _job_clients():
    import boto3
    queue_urls = {target: os.environ.get(env) for target, env in JOBS_QUEUE_ENV.items()}
    missing = [JOBS_QUEUE_ENV[t] for t, url in queue_urls.items() if not url]
    if missing:
        raise HTTPException(status_code=503, detail=f"job queues not configured: {missing}")
    sqs = boto3.client('sqs', region_name=os.environ.get('ATLAS_JOBS_REGION', 'us-east-1'))
    return atlas_store._s3(), sqs, atlas_store.cloud_settings({})['private_bucket'], queue_urls


def _config_session(swale: str, purpose: str):
    """A read session over just the config: enough to validate and route a job."""
    return read_session(swale, purpose, wanted=asset_inputs.wanted(asset_inputs.ALWAYS))


def submit_job(config: dict, kind: str, **params) -> dict:
    job = atlas_jobs.new_job(config['name'], kind, **params)
    target = atlas_jobs.route(config, job, layer_inlets=asset_inputs.layer_inlets)
    job = _submit(job, target)
    logging.info(f"job {job['atlas']}/{job['id']} {kind} {params} -> {target}")
    return job


def _submit(job: dict, target: str, clients=None) -> dict:
    """Queue a job and, for the box queue, start the render worker.

    The only caller of ``atlas_jobs.submit`` in this module
    (``tests/test_job_endpoints.py`` checks): the Fargate worker sits at zero
    tasks, so a box job queued without a wake waits for nothing. /create_atlas
    did exactly that (#268).
    """
    s3, sqs, bucket, queue_urls = clients or _job_clients()
    job = atlas_jobs.submit(s3, sqs, bucket, queue_urls, job, target)
    if target == 'box':
        _wake_render_worker()
    return job


def _wake_render_worker():
    """Start the Fargate render worker, which sits at zero tasks (Phase 5b)."""
    worker = atlas_worker_scale.worker_service()
    if worker:
        import boto3
        ecs = boto3.client('ecs', region_name=os.environ.get('ATLAS_JOBS_REGION', 'us-east-1'))
        atlas_worker_scale.wake(ecs, worker)


def _started(job: dict, **extra) -> dict:
    return {"status": "started", "job_id": job["id"], "target": job["target"],
            "swale": job["atlas"], "submitted_at": job["submitted_at"], **extra}


# The usage report (scripts/usage_report.py --source cloudfront, a box cron)
# writes these to usage/ in the private bucket. Not in ROUTE_ROLES and naming
# no atlas, so only scs-admin may read them. The viewer function sends
# /usage to /api/usage/index.html. No "/usage/" route: behind the function URL
# the trailing slash arrives stripped, and FastAPI's slash redirect then loops.
USAGE_PAGES = ('index.html', 'report.html')


@app.get("/usage")
@app.get("/usage/{page}")
async def usage_page(page: str = 'index.html'):
    if page not in USAGE_PAGES:
        raise HTTPException(status_code=404, detail=f"no usage page {page!r}")
    try:
        obj = atlas_store._s3().get_object(
            Bucket=atlas_store.cloud_settings({})['private_bucket'], Key=f"usage/{page}")
    except Exception as exc:
        if atlas_store.s3_error_code(exc) in atlas_store.MISSING_ERROR_CODES:
            raise HTTPException(status_code=404, detail="the usage report has not run yet")
        raise
    return Response(content=obj['Body'].read(), media_type='text/html; charset=utf-8',
                    headers={'Cache-Control': 'no-store'})


# The superadmin page (superadmin.py): deployment-wide, for SCS developers and
# operators. Like /usage, these name no atlas and are not in ROUTE_ROLES, so
# only scs-admin may load them. The viewer function sends /superadmin here.
# No trailing-slash routes, for the same reason as /usage.
@app.get("/superadmin")
async def superadmin_page():
    page = versioning.atlas_path(local_path='templates/superadmin.html', version='app')
    return FileResponse(str(page), media_type='text/html; charset=utf-8',
                        headers={'Cache-Control': 'no-store'})


@app.get("/superadmin/atlases")
async def superadmin_atlases():
    """Every atlas in this deployment, with its published version."""
    settings = atlas_store.cloud_settings({})
    atlases = await asyncio.to_thread(
        superadmin.list_atlases, atlas_store._s3(),
        settings['private_bucket'], settings['outlets_bucket'])
    return {'atlases': atlases,
            'env': os.environ.get('ATLAS_ENV', ''),
            'private_bucket': settings['private_bucket'],
            'outlets_bucket': settings['outlets_bucket']}


class DeleteAtlasRequest(BaseModel):
    confirm: str = ''


@app.post("/superadmin/atlases/{atlas}/delete")
async def superadmin_delete_atlas(atlas: str, payload: DeleteAtlasRequest, request: Request):
    """Delete an atlas: take it offline and mark it deleted, keeping its data
    (atlas_delete.soft_delete). The body must repeat the name.

    The path parameter is ``atlas``, not ``swalename``, on purpose: the auth
    then sees a route that names no atlas, so only scs-admin may call it, and
    an atlas's own admins can't. A large atlas answers ``done: false``; call
    again until it says ``done: true``. The same goes for /purge and /restore.
    """
    import atlas_delete
    who = _superadmin_actor(request, payload, atlas)
    try:
        result = await asyncio.to_thread(atlas_delete.soft_delete, atlas, atlas_store._s3(),
                                         deleted_by=who)
    except atlas_delete.DeleteError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))
    logging.warning(f"superadmin: {who} deleted atlas {atlas} (kept): {result}")
    return result


@app.post("/superadmin/atlases/{atlas}/purge")
async def superadmin_purge_atlas(atlas: str, payload: DeleteAtlasRequest, request: Request):
    """Delete a deleted atlas permanently (atlas_delete.delete_atlas)."""
    import atlas_delete
    who = _superadmin_actor(request, payload, atlas)
    try:
        result = await asyncio.to_thread(atlas_delete.delete_atlas, atlas, atlas_store._s3())
    except atlas_delete.DeleteError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))
    logging.warning(f"superadmin: {who} permanently deleted atlas {atlas}: {result}")
    return result


@app.post("/superadmin/atlases/{atlas}/restore")
async def superadmin_restore_atlas(atlas: str, request: Request):
    """Unmark a deleted atlas (atlas_delete.restore); publish puts it back online."""
    import atlas_delete
    claims = webapp_auth.session_claims(request) or {}
    who = claims.get('email') or claims.get('cognito:username') or 'unknown'
    try:
        result = await asyncio.to_thread(atlas_delete.restore, atlas, atlas_store._s3())
    except atlas_delete.DeleteError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))
    logging.warning(f"superadmin: {who} restored atlas {atlas}")
    return result


@app.post("/superadmin/atlases/{atlas}/refresh")
async def superadmin_refresh_atlas(atlas: str, request: Request):
    """Rebuild the atlas's console and publish a new version, as a job
    (atlas_job_runners.run_refresh_console): the console picks up the outlets
    and versions there are now, and publishing puts it live with the atlas's
    STAC catalog and the site catalog. Poll /job-status?swale={atlas}."""
    import atlas_delete
    try:
        deleted = atlas_delete.deleted_info(atlas, atlas_store._s3())
    except Exception as exc:
        logging.warning(f"refresh {atlas}: could not read the deleted marker: {exc}")
        deleted = None
    if deleted is not None:
        raise HTTPException(status_code=409, detail=f"{atlas} is deleted. Restore it first.")
    with _config_session(atlas, "refresh console") as session:
        config = session.config
    claims = webapp_auth.session_claims(request) or {}
    logging.info(f"superadmin: {claims.get('email') or claims.get('cognito:username')} "
                 f"refreshed {atlas}")
    return _started(submit_job(config, 'refresh_console'))


def _superadmin_actor(request: Request, payload: DeleteAtlasRequest, atlas: str) -> str:
    """Who is asking, after checking the body repeats the atlas name."""
    if payload.confirm != atlas:
        raise HTTPException(status_code=400, detail=f"Type the atlas name ({atlas}) to confirm.")
    claims = webapp_auth.session_claims(request) or {}
    return claims.get('email') or claims.get('cognito:username') or 'unknown'


@app.get("/job-status")
async def job_status(swale: str, id: str):
    """A job's status: state queued|running|succeeded|failed, result, error."""
    s3, _sqs, bucket, _urls = _job_clients()
    job = atlas_jobs.read_status(s3, bucket, swale, id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"no job {id} for atlas {swale}")
    return job


@app.get("/refresh")
async def refresh(swale: str, asset: str):
    """Re-materialize one asset, as a job (the same as /materialize_asset):
    even a light outlet can outlast the API's request timeout on a cold
    hydrate. Poll /job-status with the returned job_id."""
    try:
        with _config_session(swale, f"validate refresh {asset}") as session:
            config = session.config
        if asset not in config.get('assets', {}):
            raise HTTPException(status_code=400, detail=f"No asset '{asset}' in atlas '{swale}'")
        return _started(submit_job(config, 'materialize', asset=asset), asset=asset)
    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        print(f"ERROR refreshing. {e}")
        traceback_str = ''.join(traceback.format_tb(e.__traceback__))
        print(traceback_str)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/refresh_layer")
async def refresh_layer_endpoint(swale: str, layer: str, mode: str = "update",
                                 cascade: bool = True):
    """Refresh one layer through the Dagster asset graph (issue #131, T5), as a job.

    mode=update|rebuild, cascade=true|false — see atlas_dagster.refresh_layer.
    Poll /job-status?swale=&id= with the returned job_id.
    """
    if mode not in ("update", "rebuild"):
        raise HTTPException(status_code=400, detail=f"Unknown refresh mode: {mode!r}")
    with _config_session(swale, f"validate refresh_layer {layer}") as session:
        config = session.config
    layer_names = [l.get('name') for l in config.get('dataswale', {}).get('layers', [])]
    if layer not in layer_names:
        raise HTTPException(status_code=400, detail=f"No layer '{layer}' in atlas '{swale}'")
    job = submit_job(config, 'refresh_layer', layer=layer, mode=mode, cascade=cascade)
    return _started(job, layer=layer, mode=mode, cascade=cascade)


@app.get("/materialize_asset")
async def materialize_asset_endpoint(swale: str, asset: str):
    """Build one asset (typically an outlet, e.g. runbook) through the
    Dagster graph (issue #131, T6), as a job. No cascade — exactly this asset.
    Poll /job-status?swale=&id= with the returned job_id.
    """
    with _config_session(swale, f"validate materialize {asset}") as session:
        config = session.config
    if asset not in config.get('assets', {}):
        raise HTTPException(status_code=400, detail=f"No asset '{asset}' in atlas '{swale}'")
    return _started(submit_job(config, 'materialize', asset=asset), asset=asset)



@app.get("/publish")
async def publish(swale: str):
    """Publish a new version, as a job: it promotes the staging catalog in S3
    (server-side copies), so it runs on the jobs Lambda. Poll /job-status."""
    # Publish is a pure snapshot (issue #131, C8): no inlet, eddy, or outlet
    # materialization. Outlets are kept current by refresh cascades before publish.
    # An unknown atlas fails fast here: AtlasNotSeeded (404).
    import atlas_delete
    try:
        deleted = atlas_delete.deleted_info(swale, atlas_store._s3())
    except Exception as exc:   # a guard, not the gate: publish needs S3 anyway
        logging.warning(f"publish {swale}: could not read the deleted marker: {exc}")
        deleted = None
    if deleted is not None:
        # A deleted atlas stays offline until it is restored (superadmin).
        raise HTTPException(status_code=409, detail=f"{swale} is deleted. Restore it on the "
                                                    "superadmin page before publishing.")
    with _config_session(swale, "validate publish") as session:
        config = session.config
    return _started(submit_job(config, 'publish'), publishing=True)

@app.get("/create")
async def create_page():
    create_html = versioning.atlas_path(local_path='templates/create_atlas.html', version='app')
    return FileResponse(str(create_html))


def _starter_dir() -> Path:
    """Directory holding {key}_starter.json files in the app checkout."""
    return atlas_create.starter_dir()


def _load_starter(key: str) -> dict:
    """Load a single starter bundle; raises 400 if missing/invalid."""
    try:
        return atlas_create.load_starter(key)
    except FileNotFoundError as e:
        raise HTTPException(status_code=400, detail=str(e))



@app.post("/create-preview")
async def preview_boundary(payload: BoundaryPreviewRequest):
    """What a create would do with an uploaded GeoJSON, without creating anything.

    Lets the create page show the extent and the per-layer feature counts before
    you commit — a mismatch found here costs nothing, where the same mismatch
    found after a create leaves a half-built atlas behind.

    Under the /create prefix for the same nginx reason as /create-starters.
    """
    try:
        starter = _load_starter(payload.starter)
    except (FileNotFoundError, json.JSONDecodeError) as e:
        raise HTTPException(status_code=400, detail=f"starter '{payload.starter}': {e}")
    try:
        return geojson_import.summarize(payload.boundary, starter.get('layers', {}).keys())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"boundary geojson: {e}")


@app.get("/create-starters")
async def list_starters():
    """List available starter bundles for the /create dropdown.

    Routed under the /create prefix so the existing nginx location block
    (^/(create|create_atlas|create-status|templates/)) proxies it to the
    webapp; a bare /starters path would fall through to the atlas-slug
    redirect and 302 instead.

    Returns [{key, label, description, layers}], with 'simple' first when present.
    """
    starters = []
    for path in sorted(_starter_dir().glob("*_starter.json")):
        key = path.name[:-len("_starter.json")]
        try:
            with open(path) as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            logging.warning(f"Skipping unreadable starter {path.name}: {e}")
            continue
        layers = data.get("layers") or {}
        starters.append({
            "key": key,
            "label": data.get("label", key),
            "description": data.get("description", ""),
            # Names only, in the starter's order, for the picker's summary line.
            "layers": list(layers) if isinstance(layers, dict)
                      else [layer.get("name") for layer in layers if isinstance(layer, dict)],
        })
    starters.sort(key=lambda s: (s["key"] != "simple", s["label"]))
    return {"status": "success", "starters": starters}


@app.post("/create_atlas")
async def create_atlas_endpoint(payload: CreateAtlasRequest, request: Request):
    """Start creating an atlas, as a box job (atlas_create). Poll /job-status
    with swale={slug}; the status's progress lists each step. scs-admin only;
    a partner with an invite uses /onboarding/create/{token}."""
    claims = webapp_auth.session_claims(request) or {}
    slug = _check_new_slug(payload.slug)
    job, clients = _create_job(payload, slug, claims.get('cognito:username'))
    return _submit_create(job, clients, payload)


@app.post("/onboarding/create/{token}")
async def onboarding_create(token: str, payload: CreateAtlasRequest, request: Request):
    """/create_atlas for a partner holding an invite (onboarding.py).

    PUBLIC in ROUTE_ROLES; the invite is the permission. Needs a login and,
    by default, an onboarding-form response naming the slug. The partner
    becomes the atlas's first admin here, in the request, because the render
    worker has no Cognito permissions.
    """
    import onboarding
    claims = webapp_auth.session_claims(request)
    if not claims:
        raise webapp_auth.AuthRequired({'error': 'login_required'})
    username = claims['cognito:username']
    admin_email = (payload.admin_email or '').strip()
    try:
        if admin_email:
            import atlas_users
            try:
                admin_email = atlas_users.normalize_email(admin_email)
            except atlas_users.PeopleError as exc:
                raise onboarding.OnboardingError(str(exc), 400)
        invite = onboarding.open_invite(token)
        slug = _check_new_slug(payload.slug)
        if not onboarding.form_submitted(onboarding.load_settings(), slug):
            raise onboarding.OnboardingError(
                f"There's no onboarding form response for '{slug}' yet. "
                "Submit the form with that Atlas ID first.", 409)
    except onboarding.OnboardingError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))
    job, clients = _create_job(payload, slug, username)
    # Used before it is queued: a second build racing this one finds it used.
    onboarding.mark_used(invite, slug, job['id'], username)
    try:
        started = _submit_create(job, clients, payload)
    except Exception:
        invite.update(status=onboarding.OPEN, atlas=None, job_id=None)
        onboarding.save_invite(invite)
        raise
    if admin_email:
        # Someone else is driving (an SCS admin on a call): the admin is the
        # Google account typed in step 2, now if it has signed in before, else
        # at its first Google sign-in (atlas_users' pending invites).
        admin = onboarding.grant_admin_by_email(slug, admin_email, invited_by=username)
        invite['admin_email'] = admin_email
        onboarding.save_invite(invite)
        logging.info(f"onboarding: {admin_email} ({admin}) is the first admin of {slug}, "
                     f"set up by {username} (invite {token[:6]}…)")
    else:
        onboarding.grant_admin(slug, username)
        admin = {'username': username}
        logging.info(f"onboarding: {username} is the first admin of {slug} (invite {token[:6]}…)")
    return {**started, 'admin': admin}


def _check_new_slug(slug: str) -> str:
    """The slug, if a new atlas may take it; else an HTTPException."""
    slug = slug.strip()
    if not re.match(r'^[a-zA-Z][a-zA-Z0-9_]*$', slug):
        raise HTTPException(status_code=400, detail="slug must start with a letter and contain only letters, numbers, and underscores")
    if slug.lower() in atlas_store.RESERVED_SITE_SEGMENTS:
        raise HTTPException(status_code=400, detail=f"'{slug}' is reserved by the site; choose another name")
    # Existence is a question about S3, not about this machine's disk: a
    # leftover workspace directory would refuse a name that is genuinely free,
    # and an atlas created elsewhere would not be seen at all.
    if atlas_workspace.is_seeded(atlas_store._s3(),
                                 atlas_store.cloud_settings({})['private_bucket'],
                                 slug):
        raise HTTPException(status_code=409, detail=f"Atlas '{slug}' already exists")
    # A retired atlas can be gone from S3 while its configuration/{slug}.geojson
    # is still in git. The new atlas's staging/atlas.geojson would shadow it
    # (atlas.source_geojson_path), so refuse rather than leave two sources.
    if (atlas.shared_config_directory() / f"{slug}.geojson").exists():
        raise HTTPException(status_code=409, detail=f"A config for '{slug}' already exists in configuration/")

    return slug


def _create_job(payload: CreateAtlasRequest, slug: str, requested_by):
    """The create_atlas job for ``payload`` (not queued yet), and the clients."""
    _load_starter(payload.starter)

    if payload.bbox is not None:
        bbox = {"west": payload.bbox.west, "east": payload.bbox.east,
                "north": payload.bbox.north, "south": payload.bbox.south}
    elif payload.boundary is not None:
        # Every feature contributes to the extent, so an upload that is only a
        # boundary and one that also carries regions both land here.
        try:
            bbox = geojson_import.boundary_bbox(payload.boundary)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=f"boundary geojson: {e}")
    else:
        raise HTTPException(status_code=400,
                            detail="a bbox or a boundary geojson is required")

    # The live SES rule belongs to prod: staging's creates leave it alone. An
    # anonymous create (not allowed yet) would leave it off too.
    register_email = os.environ.get('ATLAS_ENV') == 'prod' and requested_by is not None

    job = atlas_jobs.new_job(slug, 'create_atlas', requested_by=requested_by,
                             slug=slug, name=payload.name, starter=payload.starter,
                             bbox=bbox,
                             default_h3_resolution=atlas_create.default_h3_resolution(bbox),
                             register_email=register_email)
    clients = _job_clients()
    s3, sqs, bucket, queue_urls = clients
    if payload.boundary is not None:
        # Beside the job, not in it: the status is polled every second or two.
        key = atlas_create.boundary_key(slug, job['id'])
        s3.put_object(Bucket=bucket, Key=key, Body=json.dumps(payload.boundary).encode(),
                      ContentType='application/geo+json')
        job['params']['boundary_key'] = key
    return job, clients


def _submit_create(job: dict, clients, payload: CreateAtlasRequest) -> dict:
    job = _submit(job, atlas_jobs.route({}, job), clients)
    slug = job['atlas']
    logging.info(f"job {slug}/{job['id']} create_atlas starter={payload.starter} "
                 f"by {job.get('requested_by')} -> {job['target']}")
    return _started(job, atlas_slug=slug,
                    expected_steps=atlas_create.expected_steps(_load_starter(payload.starter)))



@app.post("/sql_query/{swalename}")
async def execute_sql_query(swalename: str, payload: SQLQueryPayload):
    try:
        print(f"SQL Query [{swalename}]: {payload.query}")
        # A read session: a query takes no lease, so it never queues behind a
        # render, and nothing it touches is written back.
        with read_session(swalename, "sql_query") as session:
            result = outlets.sql_query(
                config=session.config,
                outlet_name='sqlquery',
                query=payload.query,
                return_format=payload.return_format
            )

        return {
            "status": "success",
            "result": result
        }
    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        print(f"ERROR executing SQL query. {e}")
        traceback_str = ''.join(traceback.format_tb(e.__traceback__))
        print(traceback_str)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/sql_generate/{swalename}")
async def generate_sql_from_nl(swalename: str, payload: NLSQLPayload):
    """Generate SQL from natural language using Claude."""
    api_key = os.environ.get('ANTHROPIC_API_KEY')
    if not api_key:
        raise HTTPException(status_code=503, detail="NL SQL generation not configured")
    try:
        # Read session: this only inspects the database's schema.
        with read_session(swalename, "sql_generate") as session:
            ac = session.config

            # Find the db used by the sqlquery outlet (mirrors outlets.outlet_sqlquery logic)
            sqlquery_cfg = ac.get('assets', {}).get('sqlquery', {})
            db_outlet_name = sqlquery_cfg.get('config', sqlquery_cfg).get('db_outlet', 'sqldb')
            db_path = versioning.atlas_path(ac, "outlets") / db_outlet_name / "atlas.db"

            # Build schema description for the prompt
            schema_lines = []
            if db_path.exists():
                import duckdb as _duckdb
                with _duckdb.connect(str(db_path), read_only=True) as conn:
                    tables = [r[0] for r in conn.execute(
                        "SELECT table_name FROM information_schema.tables WHERE table_schema='main'"
                    ).fetchall()]
                    for table in sorted(tables):
                        cols = [r[0] for r in conn.execute(
                            f"SELECT column_name FROM information_schema.columns WHERE table_name='{table}'"
                        ).fetchall()]
                        schema_lines.append(f"  {table}({', '.join(cols)})")
            schema_text = '\n'.join(schema_lines) if schema_lines else '  (schema unavailable)'

        prompt = f"""You are a SQL assistant for a geospatial fire atlas database (DuckDB with spatial extension).

Available tables:
{schema_text}

Write a DuckDB SQL query for the following request. Return ONLY the SQL query, no explanation or markdown.

Request: {payload.natural_language}"""

        import anthropic as _anthropic
        client = _anthropic.Anthropic(api_key=api_key)
        message = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=512,
            messages=[{"role": "user", "content": prompt}]
        )
        sql = message.content[0].text.strip()

        return {"sql": sql, "original_nl": payload.natural_language}
    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        print(f"ERROR generating SQL: {e}")
        traceback_str = ''.join(traceback.format_tb(e.__traceback__))
        print(traceback_str)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/save_config/{swalename}")
async def save_config(swalename: str, payload: JSONPayload):
    """Save the atlas configuration file."""
    try:
        config_data = payload.data
        
        # Validate basic structure
        if not config_data.get('name'):
            raise ValueError("Configuration must have a 'name' property")
        if not config_data.get('dataswale'):
            raise ValueError("Configuration must have a 'dataswale' property")
        
        with write_session(swalename, "save_config") as session:
            config_path = session.staging_dir / "atlas_config.json"

            # Create backup of existing config. It sits in staging, so it is
            # written back to S3 alongside the config it backs up.
            if config_path.exists():
                backup_path = config_path.parent / f"atlas_config.backup.{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
                shutil.copy(config_path, backup_path)
                logging.info(f"Created backup at {backup_path}")

            # Save the new configuration
            with open(config_path, 'w') as f:
                json.dump(config_data, f, indent=2)

            logging.info(f"Saved configuration to {config_path}")

        return {
            "status": "success",
            "message": "Configuration saved successfully",
            "path": str(config_path)
        }

    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        logging.error(f"Error saving configuration: {str(e)}")
        traceback_str = ''.join(traceback.format_tb(e.__traceback__))
        logging.error(traceback_str)
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/set-current-version/{swalename}")
async def set_current_version(swalename: str, version: str = None):
    """Serve an already-published version — rollback, by default to the previous one.

    Was: repoint the local CURRENT symlink at a sibling version directory.
    There are no version directories now, so this is a server-side copy of the
    target version's archived objects into `{atlas}/current/` and a moved
    pointer. Runs under a write session because it changes what the atlas
    publishes.
    """
    try:
        with write_session(swalename, "set current version") as session:
            return versioning.set_current_version(session.config, version=version)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        logging.error(f"Error setting current version: {str(e)}")
        logging.error(''.join(traceback.format_tb(e.__traceback__)))
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/reset-staging/{swalename}")
async def reset_staging(swalename: str):
    """Reset staging to the version currently being served.

    The restore happens in the session's workspace and the write-back carries
    it to S3, so the previous staging state is recoverable from the private
    bucket's own object versions rather than from a local backup directory.
    """
    try:
        with write_session(swalename, "reset staging") as session:
            return versioning.reset_staging(session.config)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        logging.error(f"Error resetting staging: {str(e)}")
        logging.error(''.join(traceback.format_tb(e.__traceback__)))
        raise HTTPException(status_code=500, detail=str(e))


class EmailPhotoPayload(BaseModel):
    subject: str
    sender: str
    atlas_name: str
    image_data: str | None = None   # base64-encoded image bytes (the box's form)
    image_key: str | None = None    # or a key staged in the ingress bucket
    filename: str
    received_at: str
    body_text: str | None = None


class WebPhotoPayload(BaseModel):
    atlas_name: str
    layer_name: str
    image_data: str       # base64-encoded image bytes
    filename: str
    fallback_lat: float | None = None
    fallback_lon: float | None = None


def _send_bounce(from_addr: str, to_addrs, subject: str, body: str):
    """Send a bounce/notification email via SES. Silently logs on failure.

    to_addrs may be a single address string or a list of address strings.
    Handles "Name <email>" format automatically.
    """
    def extract(addr):
        addr = addr.strip()
        return addr.split("<")[1].rstrip(">") if "<" in addr else addr

    if isinstance(to_addrs, str):
        to_addrs = [to_addrs]
    recipients = [extract(a) for a in to_addrs if a]

    try:
        import boto3 as _boto3
        ses = _boto3.client("ses", region_name="us-east-1")
        ses.send_email(
            Source=from_addr,
            Destination={"ToAddresses": recipients},
            Message={
                "Subject": {"Data": subject},
                "Body": {"Text": {"Data": body}},
            },
        )
        logging.info(f"Bounce sent to {recipients}")
    except Exception as e:
        logging.warning(f"Could not send bounce email: {e}")


@app.get("/log/{swalename}")
async def get_log(swalename: str, n: int = 3):
    """Return recent pipeline log entries as use_cases for the technical console."""
    invocations = atlas_logs.fetch_email_invocations(n=n)
    return {"useCases": atlas_logs.format_as_use_cases(invocations)}


def _email_photo_bytes(payload, s3):
    """The image, from the staged key or the inline base64."""
    if payload.image_key is not None:
        if not email_inlet.staged_image_key_ok(payload.image_key):
            raise HTTPException(status_code=400, detail="image_key is not a staged image")
        bucket = os.environ.get("ATLAS_INGRESS_BUCKET", email_inlet.DEFAULT_INGRESS_BUCKET)
        return s3.get_object(Bucket=bucket, Key=payload.image_key)["Body"].read()
    if payload.image_data is not None:
        return base64.b64decode(payload.image_data)
    raise HTTPException(status_code=400, detail="Send image_data or image_key")


@app.post("/ingest/email_photo")
async def ingest_email_photo(payload: EmailPhotoPayload):
    try:
        # Config without a lease: everything up to the delta write is parsing
        # and an S3 photo upload, and the atlas need not be held for that. The
        # write below takes the lease just for itself.
        with _config_session(payload.atlas_name, "ingest email_photo (config)") as session:
            ac = session.config

        # No sender restriction — anyone can submit photos via email.
        # See issue #61 for splitting photo-submission auth from admin_emails.
        admin_emails = ac.get("admin_emails", [])

        # Parse subject — now just the title; layer comes from body or config default
        default_layer = ac.get("email_photo_default_layer", "processing_sites")
        title = email_inlet.parse_subject(payload.subject)

        layer_names = [l["name"] for l in ac["dataswale"]["layers"]]

        # Pre-scan body: if the first non-empty line names a layer, use that
        # layer's editable_columns; otherwise fall back to the default layer's.
        layer_set_lower = {n.lower() for n in layer_names}
        body_lines = [l.strip() for l in payload.body_text.splitlines() if l.strip()]
        prescan_layer = body_lines[0].lower() if body_lines and body_lines[0].lower() in layer_set_lower else None
        editable_columns_source = prescan_layer or default_layer
        editable_layer_cfg = next(
            (l for l in ac["dataswale"]["layers"] if l["name"] == editable_columns_source), {}
        )
        editable_columns = editable_layer_cfg.get("editable_columns", [])
        body = email_inlet.parse_body(payload.body_text, layer_names, editable_columns)

        # Layer resolution: body > config default
        layer_name = body["layer"] or default_layer
        if layer_name not in layer_names:
            logging.warning(
                f"Unknown layer '{layer_name}' for atlas '{payload.atlas_name}'; "
                f"falling back to '{default_layer}'"
            )
            layer_name = default_layer
        if layer_name not in layer_names:
            raise HTTPException(status_code=400, detail=f"Unknown layer: {layer_name}")

        # Decode image and extract GPS
        import boto3
        s3 = boto3.client("s3")
        image_bytes = _email_photo_bytes(payload, s3)
        gps = email_inlet.extract_gps(image_bytes)
        if gps is None:
            atlas_addr = f"{payload.atlas_name}@fireatlas.org"
            # _send_bounce disabled — was causing cascade spam during no-GPS quarantine loop
            # _send_bounce(
            #     from_addr=atlas_addr,
            #     to_addrs=[payload.sender] + admin_emails,
            #     subject=f"Re: {payload.subject or '(no subject)'}",
            #     body=(
            #         f"Hi,\n\n"
            #         f"Your photo was received but could not be added to the atlas because "
            #         f"it doesn't contain GPS location data.\n\n"
            #         f"To fix this, please enable location access for the Camera app:\n"
            #         f"  iOS: Settings → Privacy & Security → Location Services → Camera → While Using\n\n"
            #         f"Once enabled, retake the photo and resend it to {atlas_addr}.\n\n"
            #         f"— {payload.atlas_name} Atlas"
            #     ),
            # )
            raise HTTPException(status_code=400, detail="No GPS data found in image EXIF")

        # Upload image to S3
        bucket = os.environ.get("ATLAS_DATA_BUCKET")
        if not bucket:
            raise HTTPException(status_code=500, detail="ATLAS_DATA_BUCKET env var not set")
        timestamp_str = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        s3_key = f"{payload.atlas_name}/media/email_photos/{timestamp_str}_{payload.filename}"
        import mimetypes
        content_type = mimetypes.guess_type(payload.filename)[0] or "application/octet-stream"
        s3.put_object(Bucket=bucket, Key=s3_key, Body=image_bytes,
                      ContentType=content_type, ContentDisposition="inline")
        image_url = f"https://{bucket}.s3.amazonaws.com/{s3_key}"
        logging.info(f"S3 upload: {s3_key} content_type={content_type} content_disposition=inline")

        extra_props = {k: v for k, v in gps.items() if k not in ("lat", "lon")}

        body_props = dict(body["props"])
        if body["raw"]:
            body_props["email_body"] = body["raw"]

        # Build feature and write delta
        feature = email_inlet.build_feature(
            lat=gps["lat"],
            lon=gps["lon"],
            title=title,
            sender=payload.sender,
            timestamp=payload.received_at,
            image_url=image_url,
            body_props=body_props,
            extra_props=extra_props,
        )
        fc = {"type": "FeatureCollection", "features": [feature]}
        with write_session(payload.atlas_name, f"ingest email_photo {layer_name}",
                           inputs=lambda c: asset_inputs.layer_refresh_inputs(layer_name)) as session:
            deltas_geojson.write_delta(session.config, layer_name, fc, "create",
                                       source="email_photo")
            # Refresh layer
            dataswale_geojson.refresh_vector_layer(session.config, layer_name)

        return {
            "status": "ok",
            "layer": layer_name,
            "lat": gps["lat"],
            "lon": gps["lon"],
            "image_url": image_url,
            "content_type": content_type,
        }

    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        logging.error(f"Error in ingest_email_photo: {e}")
        traceback_str = "".join(traceback.format_tb(e.__traceback__))
        logging.error(traceback_str)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/ingest/web_photo")
async def ingest_web_photo(payload: WebPhotoPayload):
    try:
        # Config without a lease; the write below takes it just for itself.
        with _config_session(payload.atlas_name, "ingest web_photo (config)") as session:
            ac = session.config

        # Validate layer exists
        layer_names = [l["name"] for l in ac["dataswale"]["layers"]]
        if payload.layer_name not in layer_names:
            raise HTTPException(status_code=400, detail=f"Unknown layer: {payload.layer_name}")

        # Decode image and extract GPS
        image_bytes = base64.b64decode(payload.image_data)
        gps = email_inlet.extract_gps(image_bytes)

        if gps is None:
            if payload.fallback_lat is None or payload.fallback_lon is None:
                raise HTTPException(status_code=400, detail="No GPS data found in image and no fallback location provided")
            lat = payload.fallback_lat
            lon = payload.fallback_lon
            extra_props = {}
        else:
            lat = gps["lat"]
            lon = gps["lon"]
            extra_props = {k: v for k, v in gps.items() if k not in ("lat", "lon")}

        # Upload image to S3
        import boto3
        s3 = boto3.client("s3")
        bucket = os.environ.get("ATLAS_DATA_BUCKET")
        if not bucket:
            raise HTTPException(status_code=500, detail="ATLAS_DATA_BUCKET env var not set")
        timestamp_str = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        s3_key = f"{payload.atlas_name}/media/email_photos/web_{timestamp_str}_{payload.filename}"
        import mimetypes
        content_type = mimetypes.guess_type(payload.filename)[0] or "application/octet-stream"
        s3.put_object(Bucket=bucket, Key=s3_key, Body=image_bytes,
                      ContentType=content_type, ContentDisposition="inline")
        image_url = f"https://{bucket}.s3.amazonaws.com/{s3_key}"

        title = Path(payload.filename).stem
        feature = email_inlet.build_feature(
            lat=lat,
            lon=lon,
            title=title,
            sender="web_upload",
            timestamp=datetime.utcnow().isoformat(),
            image_url=image_url,
            extra_props=extra_props,
        )
        fc = {"type": "FeatureCollection", "features": [feature]}
        with write_session(payload.atlas_name, f"ingest web_photo {payload.layer_name}",
                           inputs=lambda c: asset_inputs.layer_refresh_inputs(payload.layer_name)) as session:
            deltas_geojson.write_delta(session.config, payload.layer_name, fc, "create",
                                       source="web_photo")
            dataswale_geojson.refresh_vector_layer(session.config, payload.layer_name)

        return {
            "status": "ok",
            "layer": payload.layer_name,
            "lat": lat,
            "lon": lon,
            "image_url": image_url,
        }

    except (HTTPException, *SESSION_ERRORS):
        raise
    except Exception as e:
        logging.error(f"Error in ingest_web_photo: {e}")
        traceback_str = "".join(traceback.format_tb(e.__traceback__))
        logging.error(traceback_str)
        raise HTTPException(status_code=500, detail=str(e))
