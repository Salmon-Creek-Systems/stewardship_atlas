# Splitting land_clusters and evac_game out of scvfd (2026-12-22)

A record of one move, already run; not general code. The general version is
#299. Run from the repo root with `AWS_PROFILE=atlas` and
`WORK` set to a scratch directory.

1. Create the target atlas (`create_atlas` job, simple starter).
2. Pull scvfd's source to `$WORK/scvfd_src.geojson`, copy the layers' data to
   `{atlas}/imports/` in the private bucket, and put raster layer directories in
   `$WORK/rasters/`.
3. `load.sh ATLAS "rasters" "outlets"`: `build.py` adds the definitions, then it
   pushes, runs `rasters.py`, rebuilds each layer and builds the outlets.
4. `verify.py`: compares every copied layer with scvfd's. It only works while
   scvfd still has them.
5. `remove.py`, then `remove.py --commit`: deletes the moved layers from scvfd.
   It stops unless scvfd's source matches `$WORK/scvfd_edit.geojson`.

The paths were changed from a scratch directory to `WORK` when these were saved,
and they have not been run since.
