# Create a New Atlas
<!-- audience: admin -->
<!-- section: managing -->

Start a new atlas at **https://fireatlas.org/create** — a neighborhood, a
parcel, a preserve, a field trip. Creating an atlas needs a Salmon Creek
Systems admin login: the page asks you to log in before you start.

1. Enter an **Atlas Name** (e.g. *Salmon Creek VFD*). An **Atlas ID** is filled
   in from it; this becomes part of the atlas's web address, so keep it short.
2. Choose a **starting layers kit**: the data the atlas starts with. Click the
   choice to see every kit with the layers it includes, then click one to
   choose it. For example, *Field Trip* comes with roads and creeks tuned for
   zooming in and out, recent iNaturalist sightings, and photos by email.
3. Define the area. Find it with the **Current view** panel at the bottom left
   (go to a place, or change the basemap), then use one of:
   - **Draw area**: click **Draw Area**, then click the corners of your area on
     the map and click the first corner again to finish,
   - **Upload area**: a GeoJSON boundary, such as a parcel, preserve or
     watershed outline, or
   - **Enter area**: type the corner coordinates.
4. Click **Create Atlas** and wait while it's built (progress is shown). You'll
   be taken to the atlas's console when it's ready.

## Starting from an invite link

If Salmon Creek Systems sent you an invite link, open it: the page walks you
through five numbered steps on the right.

1. **Name your atlas.** Keep the Atlas ID short and simple.
2. **Sign in** with Google, or make a username and password and then sign in
   with it. This account becomes your atlas's admin. If someone from Salmon
   Creek Systems is setting the atlas up with you on a call, they sign in
   instead and choose **Someone else, by Google email** with your Gmail
   address; when the build is done they send you a link, and you sign in with
   that Google account to reach your atlas's admin console.
3. **Choose a starting layers kit.**
4. **Define the area** (draw it, upload it or enter it, as above), then click
   **Build my atlas**. The build takes a few minutes.
5. **Fill in the onboarding form** while it builds: it opens by itself, with
   your atlas name and link filled in. Leave the link as it is. When you've
   submitted it, click **I've submitted it**. Once your atlas is ready,
   closing the form takes you to its admin console, where you can add your
   own people ([Manage people](manage_people.md)).

An invite builds one atlas. If yours has expired, ask for a new one.

## What you get

- A web map, edit pages and a console
- An email address — *atlas-id*@fireatlas.org — for
  [sending in geotagged photos](email_photo_submission.md)
- The starting layers kit's layers, filled in for your area

Printable runbooks aren't built at creation; ask for them once the atlas is set
up.

## Uploading more than a boundary

An uploaded file can also carry features for the starter's layers: give each
feature a `layer` property naming the layer it belongs in (e.g. `regions`).
Features without one are only used for the atlas's outline.
