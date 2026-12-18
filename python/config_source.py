"""Checking and saving an atlas's source config (``staging/atlas.geojson``).

One place for what a config change goes through, whoever makes it: the web
config editor (``webapp_config``) and ``scripts/atlas_config.py push``.

    check(old_text, new_doc, shared)   -> problems, introduced problems, diff, what changed
    log_line(atlas, message, old, new, who)
    save(session, new_doc, message, who, base_hash=None)

``atlas_config.json`` is never edited: it is rebuilt from the source
(``config_only``), so a change survives the next rebuild and every change goes
through ``config_checks`` and ``config_changes.log``.

Import-light on purpose (no geopandas etc.): the API Lambda imports it.
"""
import difflib
import hashlib
import json
from datetime import datetime, timezone

import config_checks

SOURCE_REL = 'atlas.geojson'
CONFIG_REL = 'atlas_config.json'
LOG_REL = 'config_changes.log'
FILES = frozenset({SOURCE_REL, CONFIG_REL, LOG_REL})


class ConfigRefused(ValueError):
    """The change would add config problems; nothing was written."""

    def __init__(self, problems):
        super().__init__("config change refused: " + "; ".join(problems))
        self.problems = problems


class StaleBase(ValueError):
    """The stored source changed since the editor loaded it."""


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:12] if text else '-'


def detect_indent(text: str, default: int = 4) -> int:
    """The indent of the first indented line, so a save keeps the file's style."""
    for line in text.splitlines()[1:]:
        stripped = line.lstrip(' ')
        if stripped and len(stripped) != len(line):
            return len(line) - len(stripped)
    return default


def dump(doc, indent: int) -> str:
    return json.dumps(doc, indent=indent, ensure_ascii=False) + "\n"


def problems(doc, shared) -> list:
    try:
        props = doc['features'][0]['properties']
    except (KeyError, IndexError, TypeError):
        return ["not a single-feature atlas GeoJSON"]
    if doc.get('type') != 'FeatureCollection':
        return ["not a FeatureCollection"]
    return config_checks.atlas_config_problems(props, shared)


def _props(doc):
    try:
        return doc['features'][0]['properties'] or {}
    except (KeyError, IndexError, TypeError):
        return {}


def changes(old_doc, new_doc) -> dict:
    """Which layers, assets and other settings differ: what to refresh after."""
    old, new = _props(old_doc), _props(new_doc)

    def keyed(name):
        a, b = old.get(name) or {}, new.get(name) or {}
        if not isinstance(a, dict) or not isinstance(b, dict):
            return [name] if a != b else []
        return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))

    other = sorted(k for k in set(old) | set(new)
                   if k not in ('layers', 'assets') and old.get(k) != new.get(k))
    try:
        geometry = old_doc['features'][0].get('geometry') != new_doc['features'][0].get('geometry')
    except (KeyError, IndexError, TypeError, AttributeError):
        geometry = False
    return {'layers': keyed('layers'), 'assets': keyed('assets'),
            'settings': other, 'geometry': geometry}


def check(old_text: str, new_doc, shared, atlas: str = '') -> dict:
    """Everything a reviewer needs before saving; writes nothing.

    Only problems the change *introduces* block a save (the rule console layer
    actions follow, ``atlas.write_source_geojson``), so an atlas with an older,
    unrelated problem can still be edited; ``problems`` lists them all.
    The diff compares both sides re-serialized the same way, so it shows real
    changes, not formatting.
    """
    try:
        old_doc = json.loads(old_text) if old_text else None
    except ValueError:
        old_doc = None
    indent = detect_indent(old_text) if old_text else 4
    new_text = dump(new_doc, indent)
    old_norm = dump(old_doc, indent) if old_doc is not None else ''
    found = problems(new_doc, shared)
    before = problems(old_doc, shared) if old_doc is not None else []
    diff = ''.join(difflib.unified_diff(
        old_norm.splitlines(True), new_text.splitlines(True),
        f"{atlas}/staging/{SOURCE_REL} (stored)", f"{atlas}/staging/{SOURCE_REL} (edited)", n=3))
    return {
        'problems': found,
        'introduced': [p for p in found if p not in before],
        'diff': diff,
        'changed': bool(diff),
        'changes': changes(old_doc or {}, new_doc),
        'new_text': new_text,
    }


def log_line(atlas: str, message: str, old: str, new: str, who: str) -> str:
    when = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    message = ' '.join(str(message).split())  # one line, whatever was typed
    return f"{when}\t{who}\t{atlas}\t{text_hash(old)} -> {text_hash(new)}\t{message}\n"


def save(session, new_doc, message: str, who: str, base_hash: str = None,
         shared=None, rebuild: bool = True) -> dict:
    """Check, write the source, log it and rebuild ``atlas_config.json``.

    ``session`` is a write session that hydrated at least ``FILES``.
    ``base_hash`` is the ``text_hash`` of the source the editor loaded; if the
    stored source has changed since, raise ``StaleBase`` rather than overwrite
    someone else's change. Raises ``ConfigRefused`` without writing.
    """
    if not str(message or '').strip():
        raise ValueError("a short note saying what changed is required")
    if shared is None:
        import atlas
        shared = config_checks.load_shared(atlas.shared_config_directory())
    atlas_name = session.atlas_name
    src = session.staging_dir / SOURCE_REL
    old = src.read_text() if src.exists() else ''
    if base_hash is not None and base_hash != text_hash(old):
        raise StaleBase("the configuration was changed by someone else since you "
                        "loaded it; reload, then make your change again")
    result = check(old, new_doc, shared, atlas_name)
    if result['introduced']:
        raise ConfigRefused(result['introduced'])
    if not result['changed']:
        return {**result, 'saved': False, 'hash': text_hash(old)}
    new = result['new_text']
    src.write_text(new)
    with open(session.staging_dir / LOG_REL, 'a') as f:
        f.write(log_line(atlas_name, message, old, new, who))
    if rebuild:
        import atlas
        atlas.build_atlas_from_geojson(src, config_only=True,
                                       data_root=session.workspace_root)
    return {**result, 'saved': True, 'hash': text_hash(new)}


def recent_log(session, lines: int = 15) -> list:
    path = session.staging_dir / LOG_REL
    if not path.exists():
        return []
    return path.read_text().splitlines()[-lines:][::-1]
