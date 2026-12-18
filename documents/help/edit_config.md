# View and Edit Configuration
<!-- audience: admin -->
<!-- section: managing -->

The configuration editor lets an atlas's admins view and change its settings: layers, their styling, and the inlets, eddies and outlets that build and show them. It edits the atlas's *source* configuration, checks every change, and keeps a log of who changed what and why.

## Opening the editor

1. In the Admin or Technical Console, open **config_edit** from the list of
   maps and tools.
2. Or go straight to `https://fireatlas.org/ATLASNAME/staging/outlets/config_edit/`.

You need to be signed in. Anyone on the atlas can look; only its admins can save.

## Three tabs

- **Source — atlas.geojson (editable):** the atlas's own settings. This is
  what you change. The settings are under `features` → `0` → `properties`;
  the tree opens there.
- **Built — atlas_config.json (read-only):** what the atlas actually runs, the
  source merged with the shared templates. Use it to see the full, final value
  of a setting that comes from a template. It is rebuilt on every save.
- **Change log:** recent saves, newest first, with who saved and their note.

## Tree, Code and Text modes

The mode button at the top left of the Source tab (it reads **Tree ▾**) switches between three
ways of showing the same settings. All three can edit, and your changes carry
over when you switch.

**Tree** (the default) is the easiest way to find your way around.
- Click ▶ to open a section; the bar under the toolbar shows where you are,
  and you can click any part of that path to jump back up.
- Click a name or a value to edit it in place. Checkboxes switch true/false.
- The small square at the left of each row opens a menu: insert, duplicate,
  remove, or change a field's type (e.g. text to a list).
- Drag the dotted handle to move a field. **Ctrl+Z** undoes, **Ctrl+F** finds.

**Code** shows the settings as formatted JSON text with color, line numbers
and error markers. It is best for close work: reading a whole layer at once,
copying a block from another layer, or editing many lines in one go.
- Click the arrows beside the line numbers to fold or unfold a block.
- A red mark beside a line points at a JSON mistake (a missing comma or
  quote). You can't switch back to Tree, or save, until it's fixed. The wrench
  button tries to repair common mistakes.
- **Ctrl+F** finds, **Ctrl+I** reformats.

**Text** is the same JSON as plain text, with no color or folding. It's handy for
pasting in a large block.

**Moving between them keeps your place.** Click a field in Tree, then switch
to **Code**: the editor jumps to that field's lines and selects them. Put your
cursor in Code and switch back to **Tree**: the tree opens at that field. A
good way to work is to find the section in Tree, switch to Code to read or
edit it in detail, then switch back to Tree to move on.

The **Built** tab has two read-only modes: **View** (a tree) and **Preview**
(the text).

## Common tasks

**Change a layer's look:** Source → `properties` → `layers` → the layer, then
edit `color`, `add_labels`, `editable_columns` and so on.

**Change what a map or PDF shows:** Source → `properties` → `assets` → the
outlet (e.g. `webmap`, `runbook`), then edit `in_layers` or other settings.
(Runbooks always print Letter landscape; a `page_size` setting is ignored.)

A setting that isn't in the source comes from a shared template. To change it,
add the key to the layer or asset in the source: a key there replaces the
template's.

## Saving

1. Click **Review changes…**. The editor checks your change and shows:
   - problems the change would *add* (these block saving);
   - problems that were already there (shown, but they don't block saving);
   - which layers, assets and settings changed;
   - the exact lines that changed.
2. Type a short note saying what you changed and why. It goes in the change log.
3. Click **Save and rebuild**.

Saving writes the source, records the note, and rebuilds the built
configuration, all at once. Nothing is written if a check fails.

If someone else saved a change after you opened the page, the save is refused
so their change isn't lost. Copy your edits somewhere, click **Reload from
server**, and make them again.

## After saving

Saving changes the *settings* only:

- For a changed **layer**, refresh it from the console's Dataset section.
- For a changed **outlet** (a map, PDF or download), rebuild it.
- Then **Publish** to update the public version. Until you publish, changes
  show only in `staging`.

Changing the atlas's area (its geometry) changes its bounding box; inlet-fed
layers then need a rebuild, which drops hand edits. Ask SCS first.

## Undoing a change

Every saved version of the configuration is kept for a year. To undo a change,
make the opposite edit and save it, or ask SCS to restore an earlier version.

## About the editor

The editor is [JSONEditor](https://github.com/josdejong/jsoneditor) by Jos de
Jong (version 9.10.4, open source under the Apache 2.0 license). Its Code mode
uses the [Ace](https://ace.c9.io/) code editor.

- Documentation: [using the editor](https://github.com/josdejong/jsoneditor/blob/develop/docs/usage.md)
  and its [keyboard shortcuts](https://github.com/josdejong/jsoneditor/blob/develop/docs/shortcut_keys.md)
- Ace's own shortcuts, for Code mode: [Ace keyboard shortcuts](https://github.com/ajaxorg/ace/wiki/Default-Keyboard-Shortcuts)

Keeping your place between Tree and Code is added by the atlas, not part of
JSONEditor itself.
