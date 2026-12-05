#!/usr/bin/env python3
"""Land-protection clusters prototype, step 1: geometry -> parcel graph.

One-off prototype (documents/development/atlas-clustering-design.md §10.1).
Reads scvfd inputs from a local work directory and writes:

    WORK/graph.json            parcels with attributes, parcel-parcel and
                               parcel-reach edges, reaches and their adjacency
    WORK/parcels_base.geojson  the parcel polygons (EPSG:4326), keyed by pid
    WORK/protected_areas.geojson  CPAD holdings + CCED easements, tidied
    WORK/canopy_cover.tif      the canopy raster with a real nodata (255)
    WORK/roads_base.geojson    road segments (EPSG:4326), keyed by segment id

Inputs expected in WORK (fetched by hand, see README.md):
    humboldt_parcels.geojson  (s3://scs-atlas-private-prod/shared/)
    creeks.geojson, buildings.geojson, thp_boundaries.geojson, roads.geojson  (scvfd staging layers)
    tcc.tif   NLCD/USFS Tree Canopy Cover 2021, MRLC WCS clip, EPSG:5070
    cpad.geojson, cced.geojson  (CNRA ArcGIS REST bbox queries)

    .venv/bin/python3 scripts/land_clusters/build_graph.py WORK
"""
import json
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
import rasterio.mask
from shapely.geometry import Point, box, mapping

# scvfd's dataswale bbox
BBOX = (-123.99695934595182, 40.16, -123.83251148547124, 40.26)
METRIC = 3310            # California Albers, metres
MIN_SHARED_M = 20        # shorter shared boundaries (corners) are not neighbors
ADJOIN_TOL_M = 15        # assessor and CPAD lines don't coincide exactly
PROTECTED_FRAC = 0.5     # parcel counts as already protected above this overlap
PERENNIAL_FCODES = {46006, 55800}   # perennial stream, artificial path (mainstem through ponds)
ROAD_SNAP_M = 5          # road endpoints closer than this are one junction
EXIT_EDGE_M = 60         # a road end this close to (or past) the atlas edge is an exit
ACCESS_MAX_M = 400       # parcels farther than this from any road get no access road
COUNTY_ROADS = {'Local Roads', 'Minor Collectors', 'Major Collectors', 'Principal Arterials'}


def load_parcels(work):
    gdf = gpd.read_file(work / 'humboldt_parcels.geojson', bbox=BBOX)
    # Assessor numbers only: the file also has pid 'road' (road right-of-way).
    gdf = gdf[gdf['pid'].notna() & gdf['pid'].str.isdigit() & gdf.geometry.notna()]
    gdf = gdf.dissolve(by='pid', as_index=False)[['pid', 'geometry']]
    return gdf.to_crs(METRIC)


def load_protected(work):
    cpad = gpd.read_file(work / 'cpad.geojson').to_crs(METRIC)
    cpad = gpd.GeoDataFrame({
        'name': cpad['UNIT_NAME'],
        'holder': cpad['AGNCY_NAME'],
        'protection': 'fee',
        'source': 'CPAD',
    }, geometry=cpad.geometry, crs=METRIC)
    cced = gpd.read_file(work / 'cced.geojson').to_crs(METRIC)
    cced = gpd.GeoDataFrame({
        'name': cced['sitename'],
        'holder': cced['esmthldr'],
        'protection': 'easement',
        'source': 'CCED',
    }, geometry=cced.geometry, crs=METRIC)
    prot = gpd.GeoDataFrame(
        gpd.pd.concat([cpad, cced], ignore_index=True), crs=METRIC)
    prot['geometry'] = prot.geometry.buffer(0)
    return prot


def canopy_means(work, parcels):
    """Zonal mean of tree canopy cover (%) per parcel. Writes a copy of the
    raster with nodata 255: the source declares 0 as nodata, but 0 is a real
    'no canopy' value."""
    src_path = work / 'tcc.tif'
    out_path = work / 'canopy_cover.tif'
    with rasterio.open(src_path) as src:
        data = src.read(1)
        profile = src.profile | {'nodata': 255, 'driver': 'GTiff'}
        with rasterio.open(out_path, 'w', **profile) as dst:
            dst.write(data, 1)
    means = {}
    with rasterio.open(out_path) as src:
        geoms = parcels.to_crs(src.crs)
        for pid, geom in zip(geoms['pid'], geoms.geometry):
            try:
                arr, _ = rasterio.mask.mask(src, [mapping(geom)], crop=True,
                                            all_touched=False, filled=True)
            except ValueError:      # parcel outside the raster
                means[pid] = None
                continue
            vals = arr[0][arr[0] != 255]
            if vals.size == 0:      # sliver smaller than a pixel: take its centre
                arr, _ = rasterio.mask.mask(src, [mapping(geom)], crop=True,
                                            all_touched=True, filled=True)
                vals = arr[0][arr[0] != 255]
            means[pid] = round(float(vals.mean()), 1) if vals.size else None
    return means


def main(work):
    work = Path(work)
    parcels = load_parcels(work)
    parcels['acres'] = (parcels.area / 4046.8564224).round(2)
    print(f"{len(parcels)} parcels")

    creeks = gpd.read_file(work / 'creeks.geojson').to_crs(METRIC)
    creeks = creeks[creeks['fcode'].isin(PERENNIAL_FCODES)].reset_index(drop=True)
    creeks['seg'] = [f"r{i}" for i in range(len(creeks))]
    buildings = gpd.read_file(work / 'buildings.geojson').to_crs(METRIC)
    thp = gpd.read_file(work / 'thp_boundaries.geojson').to_crs(METRIC)
    prot = load_protected(work)

    # --- node attributes ---------------------------------------------------
    centroids = gpd.GeoDataFrame(geometry=buildings.geometry.representative_point(), crs=METRIC)
    bcount = gpd.sjoin(centroids, parcels[['pid', 'geometry']], predicate='within')
    parcels['building_count'] = parcels['pid'].map(bcount.groupby('pid').size()).fillna(0).astype(int)

    thp_union = thp.geometry.union_all()
    parcels['thp_dist_m'] = parcels.geometry.distance(thp_union).round(0)

    canopy = canopy_means(work, parcels)
    parcels['canopy_pct'] = parcels['pid'].map(canopy)

    # already protected (fee or easement over most of the parcel)
    prot_sindex = prot.sindex
    protected_by, adjoins_m, adjoins_names = {}, {}, {}
    for pid, geom in zip(parcels['pid'], parcels.geometry):
        hits = prot.iloc[prot_sindex.query(geom.buffer(ADJOIN_TOL_M), predicate='intersects')]
        best = None
        for _, row in hits.iterrows():
            frac = geom.intersection(row.geometry).area / geom.area
            if frac >= PROTECTED_FRAC and (best is None or frac > best[0]):
                best = (frac, row)
        if best is not None:
            protected_by[pid] = {'protection': best[1]['protection'], 'name': best[1]['name'],
                                 'holder': best[1]['holder']}
            adjoins_m[pid], adjoins_names[pid] = 0.0, []
            continue
        length, names = 0.0, set()
        for _, row in hits.iterrows():
            touch = geom.boundary.intersection(row.geometry.buffer(ADJOIN_TOL_M)).length
            if touch >= MIN_SHARED_M:
                length += touch
                names.add(row['name'])
        adjoins_m[pid], adjoins_names[pid] = round(length, 0), sorted(names)

    # --- parcel-parcel edges -------------------------------------------------
    p_sindex = parcels.sindex
    geoms = dict(zip(parcels['pid'], parcels.geometry))
    parcel_edges = []
    for pid, geom in geoms.items():
        for j in p_sindex.query(geom.buffer(2), predicate='intersects'):
            other = parcels['pid'].iloc[j]
            if other <= pid:
                continue
            shared = geom.boundary.intersection(geoms[other].buffer(2)).length
            if shared >= MIN_SHARED_M:
                parcel_edges.append([pid, other, round(shared, 0)])
    print(f"{len(parcel_edges)} shared-boundary edges")

    # --- parcel-reach edges (length of perennial creek inside the parcel) ------
    fronts = []
    c_sindex = creeks.sindex
    frontage = {}
    for pid, geom in geoms.items():
        total = 0.0
        for j in c_sindex.query(geom, predicate='intersects'):
            seg = creeks.iloc[j]
            length = seg.geometry.intersection(geom).length
            if length >= 1:
                fronts.append([pid, seg['seg'], round(length, 1)])
                total += length
        frontage[pid] = round(total, 0)
    print(f"{len(fronts)} parcel-reach edges")

    # --- reaches and their adjacency (shared endpoints, 1 m snap) -------------
    reaches, ends = {}, {}
    for _, seg in creeks.iterrows():
        g = seg.geometry
        if g.geom_type == 'MultiLineString':
            coords = [c for part in g.geoms for c in part.coords]
        else:
            coords = list(g.coords)
        reaches[seg['seg']] = {'length_m': round(g.length, 1),
                               'name': seg.get('gnis_name') or None}
        for c in (coords[0], coords[-1]):
            ends.setdefault((round(c[0]), round(c[1])), []).append(seg['seg'])
    reach_edges = sorted({tuple(sorted((a, b)))
                          for segs in ends.values() for a in segs for b in segs if a != b})
    print(f"{len(reaches)} perennial reaches, {len(reach_edges)} reach links")

    # --- roads: segments, junctions, exits, parcel access ----------------------
    roads = gpd.read_file(work / 'roads.geojson').to_crs(METRIC).reset_index(drop=True)
    roads['sid'] = [f"s{i}" for i in range(len(roads))]
    inner = gpd.GeoSeries([box(*BBOX)], crs=4326).to_crs(METRIC).iloc[0].buffer(-EXIT_EDGE_M)
    road_segs, exits = {}, set()
    for _, r in roads.iterrows():
        g = r.geometry
        coords = list(g.coords) if g.geom_type == 'LineString' else [c for part in g.geoms for c in part.coords]
        ends = []
        for c in (coords[0], coords[-1]):
            node = f"{round(c[0] / ROAD_SNAP_M)}_{round(c[1] / ROAD_SNAP_M)}"
            ends.append(node)
            if not inner.contains(Point(c)):
                exits.add(node)
        functional = r.get('FUNCTIONAL')
        name = r.get('FULLRDNAME')
        if not name or name == 'PRIVATE DR' or name.startswith('UNN'):
            name = None             # placeholders, not names
        road_segs[r['sid']] = {'length_m': round(g.length, 1), 'name': name.title() if name else None,
                               'functional': functional, 'county': functional in COUNTY_ROADS,
                               'ends': ends}
    # Access point: the parcel's largest building if it has one, else its centre.
    access_pt = {pid: geom.representative_point() for pid, geom in geoms.items()}
    by_parcel = bcount.assign(area=buildings.loc[bcount.index].area).sort_values('area')
    for idx, row in by_parcel.iterrows():
        access_pt[row['pid']] = centroids.geometry.loc[idx]
    r_sindex = roads.sindex
    access = {}
    for pid, pt in access_pt.items():
        j, dist = r_sindex.nearest(pt, return_distance=True)
        if dist[0] <= ACCESS_MAX_M:
            access[pid] = roads['sid'].iloc[j[1][0]]
    print(f"{len(road_segs)} road segments, {len(exits)} exit nodes, {len(access)} parcels with road access")

    # --- write ----------------------------------------------------------------
    nodes = {}
    for _, p in parcels.iterrows():
        pid = p['pid']
        nodes[pid] = {
            'acres': float(p['acres']),
            'canopy_pct': p['canopy_pct'],
            'building_count': int(p['building_count']),
            'creek_frontage_m': frontage[pid],
            'thp_dist_m': float(p['thp_dist_m']),
            'adjoins_protected_m': adjoins_m[pid],
            'adjoins_protected': adjoins_names[pid],
            'protected': protected_by.get(pid),
            'road': access.get(pid),
        }
    graph = {'parcels': nodes, 'parcel_edges': parcel_edges, 'fronts': fronts,
             'reaches': reaches, 'reach_edges': [list(e) for e in reach_edges],
             'roads': road_segs, 'exits': sorted(exits)}
    (work / 'graph.json').write_text(json.dumps(graph, indent=1))

    parcels[['pid', 'geometry']].to_crs(4326).to_file(work / 'parcels_base.geojson', driver='GeoJSON')
    roads[['sid', 'geometry']].to_crs(4326).to_file(work / 'roads_base.geojson', driver='GeoJSON')
    prot_out = prot.copy()
    prot_out['acres'] = (prot_out.area / 4046.8564224).round(1)
    prot_out = prot_out[prot_out.intersects(gpd.GeoSeries([box(*BBOX)], crs=4326).to_crs(METRIC).iloc[0].buffer(2000))]
    prot_out.to_crs(4326).to_file(work / 'protected_areas.geojson', driver='GeoJSON')
    print(f"wrote graph.json, parcels_base.geojson, protected_areas.geojson ({len(prot_out)}), canopy_cover.tif")


if __name__ == '__main__':
    main(sys.argv[1])
