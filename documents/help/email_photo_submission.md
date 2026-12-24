# Add a Location by Emailing a Geotagged Photo to the Atlas
<!-- audience: user -->
<!-- section: managing -->

You can add a geotagged photo to the atlas by emailing it from your smartphone. The photo's GPS location is automatically extracted, and once an atlas admin approves the photo it becomes a new point feature in the layer you specify.

[Video Demo](https://www.youtube.com/watch?v=dy-H-tFVqGc)

## Requirements

- An iPhone or Android phone with location services enabled for the camera app (see below)
- Anyone can send a photo. An atlas admin reviews each one before it is added

## How to Submit

1. **Take a photo** with your phone's camera outdoors, so your phone has a GPS fix.

2. **Send the photo as an email attachment** to your atlas's address, which is
   its ID followed by `@fireatlas.org` — for example `scvfd@fireatlas.org`.
   You can attach several photos to one email. Each is reviewed separately, and
   they share the email's subject and message.

3. **Write a subject line** describing what you're documenting. It becomes the
   feature's title:
   ```
   Locked gate on Miller Road
   ```

4. **Pick a layer, if you want to**, by putting its name in the message, on the
   first line or as `layer:`
   ```
   layer: hydrants
   ```
   Without one, the photo goes to the atlas's default photo layer.

5. **Send the email.** The photo waits in the atlas's
   [Photo Queue](photo_queue.md) until an admin approves it. There is no
   automatic reply, but an admin may email you if there's a problem with the photo.

## Making Sure Location Services Are On

The most common reason a submission fails is that the Camera app doesn't have permission to record your location. The photo looks normal but has no GPS coordinates.

**How to check on iPhone:**
1. Go to **Settings → Privacy & Security → Location Services**
2. Scroll down to **Camera** and tap it
3. It should say **While Using** — change it if it says Never or Ask Next Time

**How to verify before sending:**
- Open the photo in the **Photos app** and swipe up (or tap ⓘ)
- If a small map appears showing where the photo was taken, GPS is present ✓
- If no map appears, the photo has no location data, and an admin will have to place it by hand or ask you for another

**Android:**
- Go to **Settings → Apps → Camera → Permissions → Location** → set to "Allow while using"
- In Google Photos, check the photo details for a location

If location was off when you took the photo, retake it with location enabled — GPS cannot be added to an existing photo after the fact.

## What Gets Created

A new point feature is placed at the GPS coordinates from the photo, with:
- **name** — the title from your subject line
- **source** — "email"
- **sender** — your email address
- **timestamp** — when the photo was taken, or when the email was received if the photo doesn't say
- **URL** — a link to the stored photo (click the feature on the map to view it)

## Troubleshooting

**Nothing appeared**
- The photo may still be waiting for an admin to approve it
- Make sure the photo was sent as an attachment (not pasted inline)
- Check the layer name spelling in your message (case doesn't matter)

**The photo has no location**
- The photo doesn't have location data — an admin may place it by hand, or ask you for another. Follow the location services steps above, retake the photo, and resend.
- Note: some apps (WhatsApp, Slack) strip GPS when sharing — attach the photo directly from your Camera Roll or Photos app instead.

**The feature appeared but in the wrong place**
- Your phone may not have had a GPS fix when the photo was taken. Go outdoors with a clear view of the sky and try again.
