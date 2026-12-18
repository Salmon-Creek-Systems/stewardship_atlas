"""The config editor's API: read, check and save an atlas's source config.

    GET  /config_source/{swalename}         source text + hash, built config, recent log
    POST /config_source/{swalename}/check   {doc}                      -> problems, diff
    POST /config_source/{swalename}/save    {doc, message, base_hash}  -> saved, diff

Saving edits ``staging/atlas.geojson`` and rebuilds ``atlas_config.json`` from it
(``config_source.save``), exactly as ``scripts/atlas_config.py push --rebuild``
does; it never edits the built config. Every route needs admin on the atlas it
names: they are deliberately not in ``atlas_auth.ROUTE_ROLES``.
"""
import json
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import atlas
import atlas_session
import config_checks
import config_source
import webapp_auth

logger = logging.getLogger(__name__)

router = APIRouter()


class CheckRequest(BaseModel):
    doc: dict


class SaveRequest(BaseModel):
    doc: dict
    message: str = ''
    base_hash: str = ''


def _wanted(rel):
    return rel in config_source.FILES


def _shared():
    return config_checks.load_shared(atlas.shared_config_directory())


def _actor(request: Request):
    claims = webapp_auth.session_claims(request) or {}
    return claims.get('email') or claims.get('cognito:username') or 'unknown'


def _public(result):
    return {k: v for k, v in result.items() if k != 'new_text'}


@router.get('/config_source/{swalename}')
async def config_source_get(swalename: str):
    with atlas_session.open_session(swalename, purpose='config editor: read',
                                    read_only=True, wanted=_wanted) as session:
        src = session.staging_dir / config_source.SOURCE_REL
        built = session.staging_dir / config_source.CONFIG_REL
        text = src.read_text() if src.exists() else ''
        try:
            built_doc = json.loads(built.read_text()) if built.exists() else None
        except ValueError:
            built_doc = None
        log = config_source.recent_log(session)
    if not text:
        return JSONResponse(status_code=404, content={
            'detail': f"{swalename} has no staging/atlas.geojson to edit"})
    return {'atlas': swalename, 'source': text, 'hash': config_source.text_hash(text),
            'built': built_doc, 'log': log}


@router.post('/config_source/{swalename}/check')
async def config_source_check(swalename: str, payload: CheckRequest):
    with atlas_session.open_session(swalename, purpose='config editor: check',
                                    read_only=True, wanted=_wanted) as session:
        src = session.staging_dir / config_source.SOURCE_REL
        old = src.read_text() if src.exists() else ''
    result = config_source.check(old, payload.doc, _shared(), swalename)
    return {**_public(result), 'hash': config_source.text_hash(old)}


@router.post('/config_source/{swalename}/save')
async def config_source_save(swalename: str, payload: SaveRequest, request: Request):
    who = _actor(request)
    try:
        with atlas_session.open_session(swalename, purpose=f'config editor: {payload.message}'[:200],
                                        wanted=_wanted) as session:
            result = config_source.save(session, payload.doc, payload.message, who,
                                        base_hash=payload.base_hash or None, shared=_shared())
    except config_source.ConfigRefused as exc:
        return JSONResponse(status_code=400, content={'detail': str(exc), 'problems': exc.problems})
    except config_source.StaleBase as exc:
        return JSONResponse(status_code=409, content={'detail': str(exc)})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={'detail': str(exc)})
    if result['saved']:
        logger.info(f"config editor: {who} saved {swalename}: {payload.message}")
    return _public(result)
