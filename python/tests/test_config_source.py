"""config_source: the checks and save path behind the web config editor."""
import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import config_checks  # noqa: E402
import config_source  # noqa: E402

CONFIG_DIR = Path(__file__).parent.parent.parent / 'configuration'
SHARED = config_checks.load_shared(CONFIG_DIR)
SOURCE_TEXT = (CONFIG_DIR / 'kennedy.geojson').read_text()


def session_with(tmp_path, text=SOURCE_TEXT):
    staging = tmp_path / 'kennedy' / 'staging'
    staging.mkdir(parents=True)
    (staging / config_source.SOURCE_REL).write_text(text)
    return SimpleNamespace(atlas_name='kennedy', staging_dir=staging, workspace_root=tmp_path)


def edited(change):
    doc = json.loads(SOURCE_TEXT)
    change(doc['features'][0]['properties'])
    return doc


def test_detect_indent():
    assert config_source.detect_indent('{\n  "a": 1\n}') == 2
    assert config_source.detect_indent('{\n    "a": 1\n}') == 4
    assert config_source.detect_indent('{}') == 4


def test_unchanged_doc_has_no_diff_whatever_the_formatting():
    doc = json.loads(SOURCE_TEXT)
    result = config_source.check(SOURCE_TEXT, doc, SHARED, 'kennedy')
    assert not result['changed'] and result['diff'] == ''


def test_check_reports_a_layer_change():
    def recolor(props):
        name = next(iter(props['layers']))
        props['layers'][name]['color'] = [1, 2, 3]
    doc = edited(recolor)
    result = config_source.check(SOURCE_TEXT, doc, SHARED, 'kennedy')
    assert result['changed']
    assert result['changes']['layers'] == [next(iter(doc['features'][0]['properties']['layers']))]
    assert result['changes']['assets'] == [] and not result['changes']['geometry']
    assert '+' in result['diff'] and result['introduced'] == []


def test_introduced_problem_refuses_save_and_writes_nothing(tmp_path):
    session = session_with(tmp_path)
    doc = edited(lambda p: p.__setitem__('app_url', 'http://box:9000'))
    with pytest.raises(config_source.ConfigRefused) as exc:
        config_source.save(session, doc, 'break it', 'tester', shared=SHARED, rebuild=False)
    assert exc.value.problems
    assert (session.staging_dir / 'atlas.geojson').read_text() == SOURCE_TEXT
    assert not (session.staging_dir / 'config_changes.log').exists()


def test_save_writes_source_and_log(tmp_path):
    session = session_with(tmp_path)
    doc = edited(lambda p: p.__setitem__('logo_url', 'https://example.com/new.png'))
    base = config_source.text_hash(SOURCE_TEXT)
    result = config_source.save(session, doc, 'new\nlogo', 'admin@example.com',
                                base_hash=base, shared=SHARED, rebuild=False)
    assert result['saved'] and result['changes']['settings'] == ['logo_url']
    written = (session.staging_dir / 'atlas.geojson').read_text()
    assert json.loads(written) == doc
    assert config_source.detect_indent(written) == config_source.detect_indent(SOURCE_TEXT)
    log = (session.staging_dir / 'config_changes.log').read_text().splitlines()
    assert len(log) == 1
    when, who, atlas, hashes, message = log[0].split('\t')
    assert (who, atlas, message) == ('admin@example.com', 'kennedy', 'new logo')
    assert hashes == f"{base} -> {result['hash']}"
    assert config_source.recent_log(session) == log


def test_stale_base_refuses(tmp_path):
    session = session_with(tmp_path)
    doc = edited(lambda p: p.__setitem__('logo_url', 'https://example.com/x.png'))
    with pytest.raises(config_source.StaleBase):
        config_source.save(session, doc, 'm', 'w', base_hash='000000000000',
                           shared=SHARED, rebuild=False)


def test_note_required(tmp_path):
    session = session_with(tmp_path)
    with pytest.raises(ValueError):
        config_source.save(session, json.loads(SOURCE_TEXT), '  ', 'w', shared=SHARED, rebuild=False)


def test_no_change_is_not_saved(tmp_path):
    session = session_with(tmp_path)
    result = config_source.save(session, copy.deepcopy(json.loads(SOURCE_TEXT)), 'noop', 'w',
                                shared=SHARED, rebuild=False)
    assert not result['saved']
    assert not (session.staging_dir / 'config_changes.log').exists()
