# Federate a Layer
<!-- audience: admin -->
<!-- section: sharing -->

Federation lets one atlas include another atlas's published layer, so one
layer can combine features from several atlases. For example, a fire
department's `watertanks` layer could include the tanks each landowner
publishes in their own atlas.

**Federation is being built.** You can choose sources now, and they're saved
with the layer, but the layer doesn't include their features yet.

## Add a source

1. Open **Dataset → Federate…** on the layer.
2. Click **+ Add source**.
3. Choose an **Atlas**. The list shows every atlas that has published a
   version, except your own.
4. Choose a **Layer**. Only that atlas's public layers with the same kind of
   geometry (points, lines or polygons) are offered, as of its latest
   published version.
5. Optionally, click **+ Rename** to copy a column of theirs into one of yours.
   For example, their `gallons` could become your `capacity`. The source
   column list comes from a sample of their published layer, and you can
   also type a name.
6. Click **Add source**.

## Remove a source

Click **✕** beside the source in the list.

## Good to know

- You see only what the other atlas has **published**. Their later edits
  appear after they publish a new version.
- Federated features will be read-only in your atlas. Corrections go to the
  atlas they came from.
