# Create a New Atlas
<!-- audience: admin -->
<!-- section: managing -->

Start a new atlas at **https://fireatlas.org/create** — a neighborhood, a
parcel, a preserve, a field trip. Creating an atlas needs a Salmon Creek
Systems admin login: the page asks you to log in before you start.

1. Enter an **Atlas Name** (e.g. *Salmon Creek VFD*). An **Atlas ID** is filled
   in from it; this becomes part of the atlas's web address, so keep it short.
2. Pick a **Starter** — the kind of data the atlas starts with. Click it to see
   every starter with the layers it includes, then click one to choose it. For example,
   *Field Trip* comes with roads and creeks tuned for zooming in and out, recent
   iNaturalist sightings, and photos by email.
3. Mark the area, in one of three ways:
   - click **Draw Area** and drag a rectangle on the map,
   - type the corner coordinates, or
   - **upload a GeoJSON** boundary — a parcel, preserve or watershed outline.
4. Click **Create Atlas** and wait while it's built (progress is shown). You'll
   be taken to the atlas's console when it's ready.

## Starting from an invite link

If Salmon Creek Systems sent you an invite link, open it: the page walks you
through four numbered steps on the left.

1. **Name your atlas.** Keep the Atlas ID short and simple.
2. **Sign in** with Google, or make a username and password and then sign in
   with it. This account becomes your atlas's admin.
3. **Fill in the onboarding form.** It opens with your atlas name and link filled
   in; leave the link as it is. When you've submitted it, click **I've submitted it**.
4. **Mark your area, pick a starter and click Build my atlas.** When it's ready
   you're taken to your atlas's admin console, where you can add your own
   people ([Manage people](manage_people.md)).

An invite builds one atlas. If yours has expired, ask for a new one.

## What you get

- A web map, edit pages and a console
- An email address — *atlas-id*@fireatlas.org — for
  [sending in geotagged photos](email_photo_submission.md)
- The starter kit's layers, filled in for your area

Printable runbooks aren't built at creation; ask for them once the atlas is set
up.

## Uploading more than a boundary

An uploaded file can also carry features for the starter's layers: give each
feature a `layer` property naming the layer it belongs in (e.g. `regions`).
Features without one are only used for the atlas's outline.
