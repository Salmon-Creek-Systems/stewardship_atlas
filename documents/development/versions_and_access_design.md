# Versions and Access: Design

**Status (2026-12-18):** steps 1–6 live on prod: SQL, the member cookie, the
router (`viewer_request.js` rule 9), publish's KeyValueStore entries
(`member_routes.py`), the STAC links and the CDK. Verified on grange: members
open its private console, webmap and layers at version URLs, signed-out
visitors get the login page. Left: the console merge (step 7) and the
Refresh pass over the other atlases (step 8). This replaces the
three-tier visibility model (public / internal / admin) with two tiers, and
makes a published version usable at every tier. Simplified on purpose; this is
not an implementation spec.

## What a version is

A **version** is a complete, usable snapshot of an atlas: every layer and
outlet as it stood at publish, **at every access tier**. Each audience can open
a version and use what it may see:

- **anyone** — the version's public layers and outlets;
- **a member of the atlas** — all of it, public and private.

Private data is part of the version, not an exception to it. It is often the
most important part. A version whose private data exists only as an archive
nobody can open is incomplete.

`staging` is the working copy. It is where changes are made and reviewed. It
is not a substitute for a version: a member should never need staging to see
published data.

This definition is repeated in [../data_architecture.md](../data_architecture.md)
(the canonical home), [../atlas_technical_architecture.md](../atlas_technical_architecture.md)
and [../architecture.md](../architecture.md). Any design that serves only part
of a version must say so and say why.

## Where we are (2026-12)

Publish **stores** all of a version: private layers and every outlet are
archived in the private bucket at version-stamped keys, and the version's STAC
catalog names them. But only the **public** part is **served**
(`{atlas}/current/`, `{atlas}/{version}/`). Nothing serves a version's private
part, so a member can see private data only in staging, unpublished edits and
all. The internal console has no published URL, and the public console's
Internal link 404s.

## Access model: two visibility tiers

| Tier | Who sees it | Config words that mean it |
|---|---|---|
| **public** | anyone | `public` |
| **members** | anyone in `{atlas}-internal` or `{atlas}-admin` (and `scs-admin`) | `internal`, `admin` |

**Admin is a capability, not a visibility tier.** Admins and members see the
same data. What admins have is the right to *change* it: config, layers,
publish, people. The API enforces that per route (`atlas_auth.ROUTE_ROLES`),
as it does today. There is no admin-only data.

- `admin` in an `access` list keeps meaning "members" (the data side already
  treats it as an alias for `internal`). It is phased out as configs are
  touched; nothing is forced.
- **Tools that change things are not part of a version.** Webedit and
  `config_edit` act on staging only. The `technical` role folds into admin
  (Scot, 2026-12-18); `technical` in an access list means admin.
- **Views of data are part of a version, whatever their complexity.** Keeping
  complicated things away from most people is a matter of where links appear,
  not of roles. SQL is the exception: members only (see *SQL query*).
- **Truly sensitive data** (rare: someone's private details) would be read
  through the API with a per-request check, not served as a file. Nothing needs
  that today.

What becomes member-visible: every layer and outlet now `admin`-only. From the
repo copies of the active configs (the live ones are in S3; re-check before
rollout): scvfd `regions`, `photos`, `private_notes`, `easement_986_236`,
`thp_haul_route`, the land-cluster layers (which load the made-up
`interest_FAKE.csv` and must say so or come out first), and others; westport
`private_notes`; `burns`/`processing_sites` on several biochar atlases;
mineralkinsey `internal_roads`; every `private_webmap`/`private_runbook`.

## SQL query

`sqlquery` is a view of the data for **members** (Scot, 2026-12-18: even
read-only, non-members don't run SQL on our system). Members see every layer,
so one database per version is enough.

- **Read-only for everyone, admins included:** the connection is opened
  `read_only=True`, so DuckDB itself refuses writes, and with
  `enable_external_access=false` plus `lock_configuration=true` (after loading
  spatial), so a query can't read files, attach other databases, install
  extensions or reach the network. `memory_limit` and `threads` keep a runaway
  query cheap. Nothing polices the query text.
- **Changing data through SQL** would bypass deltas, so it is not offered. If
  admins want SQL-driven edits later, a query's result becomes a delta.
- **Any version:** a query names the version it runs against, defaulting to
  `current`; staging is also available to members. The database is part of
  the version's private part.

## Consoles

The `internal` and `admin` console variants merge into one **members
console**, which keeps the `console/internal/` folder (old links into it keep
working; `console/admin/` goes away). It reads `/api/me` and shows change controls only to admins, and
only in staging. In a published version it is read-only, because a version is
immutable: its links stay inside that version, and an admin sees an **Edit in
staging** link instead of controls. The public console links members to the
members console of the same version (shown only when signed in).

The technical console stays a separate page for admins, in staging. Any member
can load it (it shows nothing they can't see, and the API refuses their
changes); the link to it appears only for admins, from `/api/me`'s per-atlas
roles.

## Serving a version's private part

**The requirement:** a version's private files are served at the version's own
URLs, `/{atlas}/{version}/…` and `/{atlas}/current/…`, to members only, with
**no change to any link** and **no new copy of anything**.

**An edge router.** The static behavior's viewer-request function (already
`cloudfront-js-2.0`, already run on every static request) decides per request.
It is not a running service: a few lines of JavaScript in CloudFront, plus a
KeyValueStore it reads.

```mermaid
flowchart LR
  R["GET /{atlas}/{v}/outlets/private_webmap/…"] --> F{"viewer function:<br/>path private?<br/>(KeyValueStore)"}
  F -- "no" --> P[("outlets bucket<br/>public files, as today")]
  F -- "yes" --> C{"member cookie<br/>valid for atlas?"}
  C -- "yes" --> V[("private bucket<br/>stamped archive key")]
  C -- "no" --> L["403 → login page"]
```

- **Which paths are private, and where they live:** at publish, write one
  KeyValueStore entry per private outlet or layer directory of the version and
  of `current`: `{atlas}/{v}/outlets/private_webmap` →
  `{tier, archive prefix}`. The function rewrites the request to the stamped
  archive key in the private bucket, where publish already put it. **No served
  copy is made for private files.** Public is the default, so entries are few.
  Stamped archive URLs (`/{atlas}/layers/{name}/{stamp}/…`, which the STAC
  catalog names) are routed the same way.
- **Who is a member:** at login the API also sets an HMAC-signed cookie with
  the user's roles per atlas, expiring with the session. CloudFront Functions
  can compute HMACs but cannot verify Cognito's RS256 tokens, and CloudFront's
  signed cookies are per behavior, so they cannot be required for only some
  requests. The function runs before the cache, so a cached private file is
  still checked on every request.
- **Public files are unchanged** (served copies at `current/` and `{v}/`).
  Phase 2, later, routes them through the same lookup and drops those copies,
  leaving every file in two places: staging and the stamped archive. Nothing
  in this work is undone to get there.
- **Staging is unchanged** for now (its own behavior and signed cookies). It
  could later use the member cookie, leaving one auth mechanism.
- **Rollback** (`set_current_version`) copies the chosen version's entries to
  `current`; a version published before this work has none, so `current`'s
  private part is emptied.
- **Limit accepted:** `{atlas}/layers` (for stamped URLs) maps a layer name to
  its tier today, so if a layer's access changed between versions, its older
  stamps route by today's tier.

Copies per file:

| | Before | After this work | After phase 2 |
|---|---|---|---|
| private | staging + archive, served nowhere | staging + archive, served to members | same |
| public | staging + archive + `current/` + one per version | unchanged | staging + archive |

**To verify first:** origin selection from a viewer function
(`cf.selectRequestOriginById` / `cf.updateRequestOrigin`) in our runtime, and
KeyValueStore size limits against entries × versions. If origin selection is
not available, the fallback is Lambda@Edge.

**Considered and rejected:**

- *A member subtree per version* (`/{atlas}/{v}/members/…`): every link to a
  public target must climb out of it, staging needs an alias for those links,
  and a full subtree would copy every public file again.
- *An admin-only subtree:* a signed cookie holds one wildcard resource, so it
  can't nest inside a member path; it needs a parallel tree and a second
  cookie. Dropped with admin-only data.
- *Members see staging only:* breaks the definition of a version.
- *Lambda@Edge:* can verify Cognito tokens, but adds cost and latency on every
  uncached request and has slow deploys. Only if the function's limits bind.
- *Private reads through the API:* every page's data loading would change,
  and the Lambda cold start falls on page views.

## STAC

- **Private layer links become HTTPS**, the stamped archive URL, served to
  members by the router (`atlas_catalog.set_layer_hrefs`; today `s3://`).
- **Outlet links become HTTPS**, the version's own URL
  `/{atlas}/{version}/outlets/{name}/…`, which never goes stale
  (`build_outlet_assets`; today `s3://` even for public outlets).
- **`alternate.s3` stays**, for Reset Staging, publish reuse and federation's
  server-side reads.
- **One catalog** lists every item, private ones marked by `atlas:access`,
  their links opening only for members (Scot, 2026-12-18; #289 stays open in
  case some private layer names are themselves sensitive). The STAC Browser is
  served from the same origin, so a signed-in member's cookie goes along.
- Older versions' catalogs keep their `s3://` links; readers handle both.

## Not done (Scot, 2026-12-18: not worth the work)

- **No backfill.** Versions published before rollout don't get their private
  part served; old consoles in old versions keep their broken links.
- **No config edits.** `admin` keeps meaning members and `technical` admin in
  access lists. `sqldb`, which declares no access, is treated as members.
- **SQL runs against `current` and staging** at first; older versions later.
- **Staging keeps its signed cookies** for now.

## Later: named groups

Finer access needs no subtrees and no copies: the KeyValueStore value names a
group (`board`, `landowners`) instead of "members", and the cookie lists the
user's groups per atlas (Cognito `{atlas}-{group}`, assigned in People). The
real work would be elsewhere: an outlet combining layers of different groups
is open only to people in all of them (#228 generalized), the members console
hides what a user can't open, and SQL needs a database per group. Admin stays
atlas-wide. This work keeps the door open by making the lookup value a string
and the cookie carry roles per atlas.

## Work, in order

1. **Definitions in the core docs** (done with this doc) and a CLAUDE.md
   decision, so later work is checked against them.
2. **SQL:** `/sql_query` to members; read-only connection with external access
   off and configuration locked.
3. **Verify the router's building blocks** on staging: origin selection and
   KeyValueStore reads from a viewer function.
4. **Member cookie:** the API sets it at login, refresh and logout
   (`atlas_auth`, `webapp_auth`); the secret in Secrets Manager and the
   KeyValueStore.
5. **Publish writes KeyValueStore entries** for each private outlet and layer
   directory of the version and of `current` (`atlas_store`); STAC links as
   above.
6. **Router:** viewer function and CDK (KeyValueStore, private-bucket origin
   and grant on the static behavior). Read `cdk diff` together; staging first.
7. **Members console:** merge the variants into `console/internal/`;
   role-gated controls; admin-only link to the technical console; the public
   console's link to the members console; version-list links.
8. **Audit and roll out:** check the live configs for `admin`-only layers
   (scvfd's land-cluster layers carry made-up data: label or remove them
   first), check each atlas's staging is fit to publish, then superadmin
   Refresh per atlas.

**Tests:** KeyValueStore entries per version (private directories only,
`internal`/`admin` included, tools excluded); STAC link rules; the member
cookie (sign, verify, expiry, wrong atlas); node tests for the router (public
path, private path with and without a valid cookie, staging untouched); SQL
refuses writes, `read_text` and `ATTACH`; a template test that no published
page links to a tool or to staging except the admins' Edit in staging link.
