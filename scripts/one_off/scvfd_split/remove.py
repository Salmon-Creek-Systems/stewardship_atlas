"""remove.py [--commit]: delete the moved layers and outlets from scvfd in one session. Dry run by default."""
import os,sys,json,tempfile
from pathlib import Path
sys.path.insert(0,'python')
import atlas_session,atlas,config_source
S=Path(os.environ['WORK']); commit='--commit' in sys.argv
LAYERS=['mileage_markers','road_mileage','roads_lrs','lrs_markers','safe_locations','land_forest','land_forest_keystones','land_riparian','land_riparian_keystones','land_burn','land_burn_keystones','land_egress','land_egress_keystones','land_parcels','protected_areas','canopy_cover','thp_boundaries','thp_haul_route','easement_986_236']
OUTLETS=['land_webmap','game_kit']
keep={'atlas.geojson','atlas_config.json','config_changes.log'}
pre=tuple(f'{k}/{l}/' for l in LAYERS for k in('layers','deltas'))+tuple(f'outlets/{o}/' for o in OUTLETS)
class Dry(Exception): pass
try:
  with atlas_session.open_session('scvfd',purpose='remove moved layers',wait=60,workspace_root=tempfile.mkdtemp(prefix='ws_',dir=S),
        wanted=lambda r:r in keep or r.startswith(pre)) as s:
    src=s.staging_dir/'atlas.geojson'; old=src.read_text()
    assert old==(S/'scvfd_edit.geojson').read_text(),'source changed since my last push'
    assert atlas.source_geojson_path(s.config)==src,atlas.source_geojson_path(s.config)
    gj=json.loads(old); p=gj['features'][0]['properties']
    for o in OUTLETS: p['assets'].pop(o)
    v=p['assets']['3dview']; v['visible_layers']=[x for x in v['visible_layers'] if x not in LAYERS]
    atlas.write_source_geojson(src,gj)
    atlas.build_atlas_from_geojson(src,config_only=True,data_root=str(s.workspace_root))
    for l in LAYERS:
        c=json.loads((s.staging_dir/'atlas_config.json').read_text()); c['data_root']=str(s.workspace_root)
        r=atlas.delete_layer(c,l,run_materialize=False)
        print('REMOVED',l,'| assets',r['remove_assets'],'| lists',[f'{a}.{f}' for a,f in r['list_edits']],'| archived',bool(r['archived']))
    import shutil
    for o in OUTLETS: print('outlet files',o,sorted(x.name for x in (s.staging_dir/'outlets'/o).iterdir())); shutil.rmtree(s.staging_dir/'outlets'/o)
    new=src.read_text(); nl=json.loads(new)['features'][0]['properties']
    left=[l for l in LAYERS if f'"{l}"' in new]; print('REFS LEFT',left)
    print('LAYERS LEFT',len(nl['layers']),sorted(nl['layers'])); print('ASSETS LEFT',sorted(nl['assets']))
    import config_checks; probs=config_source.problems(json.loads(new),config_checks.load_shared(Path('configuration'))); print('PROBLEMS',probs)
    assert not left and not probs
    with open(s.staging_dir/'config_changes.log','a') as f: f.write(config_source.log_line('scvfd','moved land/THP layers to land_clusters and game to evac_game; dropped old mileage layers',old,new,'remove.py'))
    (S/('scvfd_after.geojson')).write_text(new)
    if not commit: raise Dry
  print('WRITTEN BACK',s.written)
except Dry: print('dry run: nothing written')
