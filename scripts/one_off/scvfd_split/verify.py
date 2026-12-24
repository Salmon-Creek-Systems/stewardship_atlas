"""verify.py [ATLAS...]: compare the copied layers with scvfd's (counts, geometry, properties)."""
import json,sys,hashlib,boto3
from concurrent.futures import ThreadPoolExecutor
s3=boto3.Session(profile_name='atlas').client('s3'); P='scs-atlas-private-prod'
T={'land_clusters':['roads','creeks','contours','thp_boundaries','thp_haul_route','easement_986_236','protected_areas','land_parcels','land_forest','land_forest_keystones','land_riparian','land_riparian_keystones','land_burn','land_burn_keystones','land_egress','land_egress_keystones'],
'evac_game':['roads','creeks','buildings','poi','hazards','watertanks','safe_locations']}
SKIP={'atlas_id','webmap_url','id'}
def rd(a,n):
    try: return json.loads(s3.get_object(Bucket=P,Key=f'{a}/staging/layers/{n}/{n}.geojson')['Body'].read())['features']
    except Exception as e: return repr(e)[:80]
def sig(fs,props): return sorted(hashlib.md5(json.dumps([f['geometry'],{k:v for k,v in (f['properties'] or {}).items() if k not in SKIP} if props else 0],sort_keys=True).encode()).hexdigest() for f in fs)
def one(t):
    a,n=t; x,y=rd('scvfd',n),rd(a,n)
    if isinstance(x,str) or isinstance(y,str): return f'{a:14}{n:26} MISSING scvfd={x if isinstance(x,str) else len(x)} new={y if isinstance(y,str) else len(y)}'
    return f"{a:14}{n:26} scvfd {len(x):6} new {len(y):6} geometry {'same' if sig(x,0)==sig(y,0) else 'DIFFERENT'} properties {'same' if sig(x,1)==sig(y,1) else 'DIFFERENT'}"
with ThreadPoolExecutor(8) as ex:
    for r in ex.map(one,[(a,n) for a in (sys.argv[1:] or T) for n in T[a]]): print(r)
