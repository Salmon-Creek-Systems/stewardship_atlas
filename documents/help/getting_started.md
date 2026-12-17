# Getting Started with Your New Atlas
<!-- audience: admin -->
<!-- section: managing -->

A first tour for someone who has just been given an atlas to look after. It
takes about 20 minutes: look around, make one change, and publish it.

In the addresses below, put your own atlas's ID in place of `ATLASNAME`.

## 1. Open your atlas

Go to `https://fireatlas.org/ATLASNAME`. This is your atlas's **console**, its
front page. The menu is on the left, and the map fills the rest.

![The console, with the Maps and Help menus on the left and Log in at the top right](../images/help/start_console.jpg)

- **Maps** opens each map full size.
- **Downloads**, if your atlas has any, lists files to take with you.
- **Help** has the how-to pages.

On a phone, the menu is a row of tabs along the bottom.

A brand-new atlas has nothing at this address until it's published for the first
time. If so, start at step 4.

## 2. Look around the map

Under **Maps**, choose **webmap**. Drag to move, and scroll or pinch to zoom.
Small roads and creeks only appear when you zoom in.

![The web map, with the Visibility panel at the bottom left and Share and 3D at the top right](../images/help/start_webmap.jpg)

Try the **Visibility** panel at the bottom left:

- Switch the **Basemap** to **Satellite**.
- Untick a layer to hide it, and tick it to bring it back.

Now find a place you know, and click **Share** at the top right.

![The Share window, with the Copy to clipboard button](../images/help/start_share.jpg)

Click **Copy to clipboard** and send the link to a friend. They'll see the same
spot with the same layers.

More: [Choose What the Map Shows](visibility_panel.md) ·
[Share a View or a Pin](share_location.md)

## 3. See the other maps

- **3D view:** click **3D** at the top right of the map. Hold the right mouse
  button and drag to tilt and turn. See [3D Terrain View](3d_terrain_view.md).
- **Runbook:** a printable map book, if your atlas has one, under
  **Downloads**. See [Printable Map Books](gazetteer.md).
- **Overlook:** a one-page summary of the atlas, if yours has one, under
  **Maps**.

## 4. Open the Admin Console

Go to `https://fireatlas.org/ATLASNAME/staging/outlets/console/admin/` and log
in. Bookmark this page: it's where you'll do all your work.

![The Admin Console, with Maps, Publish and People on the left and the list of layers on the right](../images/help/start_admin.jpg)

You're now in **staging**, your working copy. Only people with a login can see
it. The public sees the **published** version, and nothing you do here reaches
them until you publish.

- **Layers** are the atlas's data, such as roads, creeks and landmarks. Each has
  menus for changing it.
- **Build**, beside a map, makes that map again from the latest data. The web
  map picks up new features by itself; printed maps need building.
- **People** is where you choose who else can log in. See
  [Manage People](manage_people.md).

## 5. Make a change

Add a place you know to the **landmarks** layer. If your atlas doesn't have one,
use any layer of points.

On the **landmarks** row, choose **Alter**, then **Draw**.

![The Alter menu open on the landmarks layer, with Draw highlighted](../images/help/start_alter.jpg)

Click the spot on the map, type its name, and click **Save Features**.

![The edit map, with a new point, the name box and the Save Features button](../images/help/start_draw.jpg)

Go back to the Admin Console, open **webmap**, and find your new landmark.

To remove it, choose **Alter**, then **Edit**. Draw an area around the point and
click **Delete Features in Area**.

⚠️ Leave **Refresh → Rebuild from source** alone for now. It fetches the layer
again from its outside source, and your own changes to that layer are lost.

More: [Draw New Features](draw_vector.md) ·
[Edit Existing Features](editing_layer_data.md)

## 6. Publish it

In the Admin Console, under **Versions**, click **Publish**. It usually takes a
minute or two.

Then open `https://fireatlas.org/ATLASNAME` again. Your landmark is on the public
map.

If you publish something by mistake, **Rollback** takes the public back to the
previous version. See [Publish a New Version](publish_version.md).

## 7. Add a layer of your own

When you have data to add, such as a file of hydrants or trails, click **+**
beside **Layers** in the Admin Console. You can load a file, or start with an
empty layer and draw in it. See [Add a Layer](add_layer.md).

## Where to go next

- Every **?** in the atlas opens help for the screen you're on.
- [Add a Location by Emailing a Photo](email_photo_submission.md) puts field
  photos on the map.
- The [Administrator Manual](../admin_manual.md) covers everything else.
