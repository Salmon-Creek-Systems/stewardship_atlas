"""rasters.py ATLAS LAYER...: put scvfd's raster files in ATLAS staging through a session."""
import os,sys,shutil,tempfile
from pathlib import Path
sys.path.insert(0,'python')
import atlas_session
S=Path(os.environ['WORK']); atlas,*names=sys.argv[1:]
keep={'atlas.geojson','atlas_config.json'}
with atlas_session.open_session(atlas,purpose='load rasters copied from scvfd',wait=120,
        workspace_root=tempfile.mkdtemp(prefix='ws_',dir=S),wanted=lambda r:r in keep) as s:
    for n in names:
        shutil.copytree(S/'rasters'/n,s.staging_dir/'layers'/n,dirs_exist_ok=True)
print('rasters written back',s.written)
