"""build.py ATLAS IN OUT: add the scvfd layers/outlets to a simple-starter source."""
import json,os,sys,copy
sys.path.insert(0,'python')
import config_checks,config_source
from pathlib import Path
S=Path(os.environ['WORK'])
atlas,src,out=sys.argv[1:4]
sp=json.load(open(S/'scvfd_src.geojson'))['features'][0]['properties']
SL,SA=sp['layers'],sp['assets']
doc=json.load(open(src)); p=doc['features'][0]['properties']; L,A=p['layers'],p['assets']
def layer(n):
    d=copy.deepcopy(SL[n]); d.pop('federate',None); L[n]=d
def imp(n):
    A[f'{n}_import']={"type":"inlet","out_layer":n,"config_def":"s3_geojson_inlet","s3_bucket":"scs-atlas-private-prod","s3_key":f"{atlas}/imports/{n}.geojson","bbox_filter":False}
# scvfd's roads and creeks: the moved layers were computed from them
for a in ('public_roads','public_creeks'): A.pop(a)
for n in ('roads','creeks'): layer(n); imp(n)
if atlas=='land_clusters':
    land=[n for n in SL if n.startswith('land_')]
    for n in ['contours','thp_boundaries','thp_haul_route','easement_986_236','protected_areas']+land: layer(n); imp(n)
    layer('basemap'); layer('canopy_cover')
    A['canopy_cover']={**SA['canopy_cover'],"s3_key":"land_clusters/imports/canopy_cover.tif"}
    A['canopy_cover_cog']=copy.deepcopy(SA['canopy_cover_cog'])
    w=copy.deepcopy(SA['land_webmap']); extra=['thp_boundaries','thp_haul_route','easement_986_236']
    w['in_layers']+=extra; w['hidden_layers']+=extra; A['land_webmap']=w
    A['3dview'].update(in_layers=['thp_boundaries','roads','creeks'],visible_layers=['thp_boundaries','roads','creeks'])
else:
    for n in ['buildings','poi','hazards','watertanks']: layer(n); imp(n)
    layer('safe_locations'); A['safe_exits']=copy.deepcopy(SA['safe_exits'])
    layer('lidar_basemap'); A['local_hillshade']=copy.deepcopy(SA['local_hillshade'])
    A['game_kit']=copy.deepcopy(SA['game_kit'])
    A['webedit']['in_layers']+=['buildings','watertanks','hazards','poi','safe_locations']
    A['3dview'].update(in_layers=['roads','creeks','buildings'],visible_layers=['roads','creeks'])
Path(out).write_text(json.dumps(doc,indent=2)+'\n')
print(atlas,'layers',len(L),'assets',len(A),'problems:',config_source.problems(doc,config_checks.load_shared(Path('configuration'))))
