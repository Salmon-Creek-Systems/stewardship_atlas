# Data Access: Public and Private, Reading and Writing
<!-- audience: user -->
<!-- section: sharing -->

An atlas can hold data for everyone and data for its own team. This page
explains who can see what, who can change what, how to keep a layer off the
public web, and how published versions fit in.

## Two kinds of reader

- **Anyone** sees an atlas's *public* layers and maps, with no account.
- **Members** of an atlas also see its *private* layers and maps. A member
  is someone an admin has added to the atlas (see
  [Manage People](manage_people.md)). Members use the **Log in** link at the
  top of the console.

That's the whole list: there is no data that only admins can see. Being an
**admin** is about what you can *change*, not what you can read.

If a link takes you to a "Log in required" page, it points at something
private. Sign in as a member of that atlas and the link works. A login lasts
a day.

## Who can do what

| | Anyone | Member | Admin |
|---|---|---|---|
| View public maps and layers, in every published version | ✓ | ✓ | ✓ |
| View private maps and layers, in every published version | | ✓ | ✓ |
| View the working copy (staging) | | ✓ | ✓ |
| Download data, browse the data catalog | public data | ✓ | ✓ |
| Query the data with SQL | | ✓ | ✓ |
| Email in a photo, comment on a feature | ✓ | ✓ | ✓ |
| Draw, edit and move features; spreadsheet export and import | | ✓ | ✓ |
| Add, change or delete layers; change styling and settings | | | ✓ |
| Refresh, build maps, publish a version | | | ✓ |
| [Approve submitted photos](photo_queue.md) | | | ✓ |
| Add and remove people | | | ✓ |

Members can edit data, but their edits go into the working copy. Nobody sees
them in a published map until an admin publishes.

## Keeping data off the public web

Every layer, and every map or product built from layers, has an **access**
setting: *public*, or private to the atlas's members.

- **A layer added from the console starts public**, because it's added to
  the public web map. To keep one private, change its access and take it off
  the public web map (the atlas insists on both) before the next publish. A
  private web map for members can show it instead. A layer with no access
  setting at all is treated as private.
- **A public map can't show a private layer.** The atlas refuses that
  change, so marking a layer private can't leak through the public web map
  or 3D view.
- **Printed maps (PDFs) are the exception to watch.** A PDF has its layers
  drawn into it, so a public PDF that includes a private layer shows that
  layer to anyone who opens it. Publishing warns about this; keep private
  layers out of public PDFs.
- **Photo files are stored at public web addresses.** A photo emailed or
  uploaded to the atlas is kept at a long, hard-to-guess address that works
  without a login, even when the layer listing it is private. Don't send
  photos that must stay confidential.

An admin changes a layer's or product's access in
[View and Edit Configuration](edit_config.md) (the `access` setting), or asks
us to. The change applies to the next published version.

## Versions: the working copy and published snapshots

- **Staging** is the working copy. All edits go there, and only members and
  admins can see it.
- **Publishing** (an admin's job) takes a snapshot of staging as a new
  **version**, kept at its own address for good. See
  [Publish a New Version](publish_version.md).
- **Each published version has both parts.** Its public part is open to
  anyone, and its private part to the atlas's members, at the same
  addresses. Going back to an older version shows its data as it was then,
  private layers included.
- The newest version is also at `https://fireatlas.org/ATLASNAME/current/…`.
- Versions published before December 18, 2026 have only their public part
  online. Their private data is kept, but only the working copy shows it.

So members should use the published version for everyday work. It's what
the admins have reviewed, and it won't change under you while someone edits.
Staging is for making and checking changes before the next publish.
