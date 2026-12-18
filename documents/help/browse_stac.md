# Browse the Atlas's STAC Catalog
<!-- audience: user -->
<!-- section: sharing -->

Every time an atlas is published, it writes a catalog of its layers and
products in [STAC](https://stacspec.org/), a standard format for describing
geospatial data. Mapping tools and scripts can read it, and you can browse it.

1. Open the atlas's internal or admin console. The catalog appears there once
   the atlas has been published at least once.
2. In the **Data** section, click **Browse STAC Catalog**. It opens in a new tab.
3. The page lists the atlas's layers and products, each with its extent on a
   map and the dates it covers. **Version History** links to the catalog of each
   published version.

The catalog's own address is `https://fireatlas.org/ATLASNAME/catalog/catalog.json`.
Give it to anyone who wants to read the catalog with their own tools, such as
QGIS's STAC data source or Python's `pystac`.

Put your atlas's ID in place of `ATLASNAME`.

The catalog lists every layer, including ones kept for members and
administrators. Anyone can see that those layers exist, but opening their data
still needs a login.
