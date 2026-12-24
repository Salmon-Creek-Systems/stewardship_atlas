# New Cloud City: How Stewardship Atlas Runs in the Cloud

A technical tour of the deployment as it stands (December 2026): where every
piece of an atlas is stored, how requests and data move in and out, and how
access control is layered over all of it. For the conceptual model (layers,
deltas, refresh, versions) see [data_architecture.md](data_architecture.md);
for what a version must be, see its "Versions and publish" section. For the
operating detail of each stack, see
[infrastructure/cdk/README.md](../infrastructure/cdk/README.md).

Everything runs in one AWS account (438886543302), in **us-east-1**, twice:
`prod` (fireatlas.org) and `staging` (a CloudFront domain, login only). There
are no servers to log in to: the API and light jobs run on Lambda, heavy jobs
on a Fargate task that scales to zero, and every page and data file is a
static object in S3 behind CloudFront. Nearly all of it is one CDK stack,
`AtlasCloud-{env}` (`infrastructure/cdk/atlas_cloud_stack.py`).

Contents:

1. [The big picture](#1-the-big-picture)
2. [The front door: CloudFront](#2-the-front-door-cloudfront)
3. [Where data lives](#3-where-data-lives)
4. [One atlas, broken out](#4-one-atlas-broken-out)
5. [Versions in storage](#5-versions-in-storage)
6. [How work runs: sessions and jobs](#6-how-work-runs-sessions-and-jobs)
7. [Data coming in](#7-data-coming-in)
8. [Data going out](#8-data-going-out)
9. [Publishing](#9-publishing)
10. [Security and access, layer by layer](#10-security-and-access-layer-by-layer)
11. [Deploying](#11-deploying)
12. [Quick reference](#12-quick-reference)

---

## 1. The big picture

```mermaid
flowchart LR
    browser(["Browser"])
    phone(["Phone: email a photo"])
    github(["GitHub Actions"])

    subgraph edge ["CloudFront (fireatlas.org)"]
        vf["Viewer function<br/>URL rules + member router"]
        kvs[("KeyValueStore<br/>member routes")]
    end

    cognito["Cognito user pool<br/>Google SSO + passwords"]

    subgraph compute ["Compute"]
        api["API Lambda<br/>FastAPI"]
        jobs["Jobs Lambda"]
        worker["Render worker<br/>Fargate, scales to 0"]
        emailfn["Email Lambda"]
        usage["Usage report<br/>hourly task"]
    end

    subgraph queues ["SQS"]
        jq["atlas-jobs"]
        rq["atlas-render"]
    end

    subgraph s3 ["S3"]
        pub[("outlets bucket<br/>public")]
        priv[("private bucket")]
        data[("scs-atlas-data<br/>photos, COGs")]
        ingress[("atlas-ingress<br/>raw email")]
        logs[("logs bucket")]
    end

    browser --> edge
    vf -.-> kvs
    edge -- "public pages" --> pub
    edge -- "staging, versions' private parts" --> priv
    edge -- "/api/*" --> api
    api <--> cognito
    api --> jq --> jobs
    api --> rq --> worker
    api <--> priv
    jobs <--> priv
    jobs --> pub
    worker <--> priv
    worker --> pub
    jobs -. "publish writes routes" .-> kvs
    worker -. "publish writes routes" .-> kvs
    phone --> ses["SES"] --> ingress --> emailfn
    emailfn -- "POST /api/ingest/email_photo" --> edge
    api --> data
    edge --> logs --> usage --> priv
    github -- "OIDC: images + cdk deploy" --> compute
```

The shape in one sentence: **CloudFront is the only way in; S3 holds
everything; compute is borrowed for the length of a request or a job.**

| Piece | Role | Code |
|---|---|---|
| CloudFront | The only public entry point. Serves static files from both buckets, forwards `/api/*`, shows the login page on any 403. | `atlas_cloud_stack.py` |
| Viewer function | Runs on every static request: old URLs, directory index pages, and the member router (rule 9). | `infrastructure/cdk/functions/viewer_request.js` |
| KeyValueStore `atlas-member-routes-{env}` | Where each published version's private files are, and the member cookie key. | `python/member_routes.py` |
| API Lambda | `webapp.py` (FastAPI) in a container. Quick work in the request; anything slow becomes a job. | `python/webapp.py`, `infrastructure/api/Dockerfile` |
| Jobs Lambda | Same image; light jobs (publish, most refreshes and materializes, layer changes). | `python/jobs_handler.py`, `python/atlas_job_consumer.py` |
| Render worker | Fargate, 4 vCPU / 16 GB: QGIS, Chromium, GDAL, tippecanoe, big inlets, `/create`. | `infrastructure/cdk/render_worker.py`, `infrastructure/worker/Dockerfile` |
| Cognito | Users, Google sign-in, and the groups that grant access. | `python/atlas_auth.py`, `python/webapp_auth.py` |
| Email Lambda | Turns each emailed photo into an API call. The photo then waits in the atlas's private review queue (`{atlas}/ingest/pending/`) until an admin uses it. | `infrastructure/lambda/email_photo_handler.py` |
| Usage report | Hourly: CloudFront logs → cleaned logs → GoAccess report at `/api/usage/`. | `scripts/usage_report.py` |

---

## 2. The front door: CloudFront

One distribution, three behaviors. Every request is matched to one, most
specific first:

```mermaid
flowchart TD
    req(["Request to fireatlas.org"]) --> which{"Path?"}
    which -- "/api/*" --> apib["API behavior<br/>no cache, all methods"]
    which -- "/{atlas}/staging/*" --> stb["Staging behavior<br/>signed cookies required"]
    which -- "anything else" --> defb["Default behavior<br/>cached"]

    apib --> tok["+ origin token header"] --> api["API Lambda<br/>function URL"]

    stb --> vf1["Viewer function<br/>URL rules"] --> privst[("private bucket<br/>{atlas}/staging/…")]

    defb --> vf2["Viewer function<br/>URL rules"] --> r9{"Rule 9:<br/>private file of a<br/>published version?<br/>(KeyValueStore)"}
    r9 -- "no" --> pubb[("outlets bucket")]
    r9 -- "yes, valid member cookie" --> arch[("private bucket<br/>stamped archive key")]
    r9 -- "yes, no valid cookie" --> refuse[("private bucket<br/>_member_required")]

    refuse -- "403" --> login["Login page<br/>(any 403, any origin)"]
    privst -. "403 without cookies" .-> login
```

**The viewer function** (CloudFront Functions, JS 2.0, under 10 KB) does what
nginx used to do, in order:

1. Old per-atlas hosts (`scvfd.fireatlas.org/x` → `fireatlas.org/scvfd/x`).
2. `/identify_as_scs` sets the cookie the usage report excludes.
3. Site pages: `/` → the landing page, `/create`, `/usage`, `/superadmin`, the favicon.
4. The ABI demo's short link.
5. A bare `/{atlas}` → that atlas's public console.
6. `/{atlas}/CURRENT/…` → `current/` (the box's symlink).
7. `…/outlets/html/…` → `…/outlets/console/…` (the retired console).
8. A directory URL → its `index.html`; without its trailing slash, a 301 to it.
9. **The member router:** a private outlet or layer of a published version is
   rewritten to its stamped archive key and sent to the private bucket, if the
   member cookie is valid for the atlas (see §10).

It runs before the cache, so rule 9's check applies to cached files too.

---

## 3. Where data lives

Five buckets, each with one job.

```mermaid
flowchart LR
    subgraph priv ["scs-atlas-private-{env} (versioned, 365 d)"]
        p1["{atlas}/staging/<br/>the working copy"]
        p2["{atlas}/layers/{name}/{stamp}/<br/>private layers of versions"]
        p3["{atlas}/outlets/{name}/{stamp}/<br/>every outlet of versions"]
        p4["{atlas}/jobs/ · {atlas}/lock<br/>{atlas}/deleted.json"]
        p5["shared/ · usage/ · _people/<br/>_onboarding/ · _member_required"]
    end
    subgraph pub ["scs-atlas-outlets-{env} (versioned, 90 d)"]
        o1["{atlas}/current/<br/>{atlas}/{version}/<br/>serving copies"]
        o2["{atlas}/layers/{name}/{stamp}/<br/>public layers of versions"]
        o3["{atlas}/catalog/<br/>STAC: staging + versions"]
        o4["{atlas}/current.json<br/>pointer"]
        o5["local/<br/>site: CSS, JS, help, /create"]
    end
    subgraph data ["scs-atlas-data (not versioned)"]
        d1["*/media/email_photos/*<br/>photos, public by URL"]
        d2["COGs: rasters for maps"]
    end
    subgraph ingress ["atlas-ingress (30 d)"]
        i1["incoming/ raw SES mail<br/>images/ large photos"]
    end
    subgraph logs ["scs-atlas-logs-{env} (30 d)"]
        l1["CloudFront access logs<br/>(with cookies)"]
    end
```

| Bucket | Readable by | Notes |
|---|---|---|
| private | CloudFront only for `*/staging/*`, `*/layers/*`, `*/outlets/*`, and only behind a cookie check; compute by IAM | The source of truth. Versioned: any object can be rolled back for a year. |
| outlets | CloudFront (OAC), so effectively anyone | Only what a version publishes publicly, plus site assets and catalogs. |
| scs-atlas-data | Anyone, for the photo prefix | Older bucket, kept so existing photo URLs work. A deleted photo is gone. |
| atlas-ingress | The email Lambda and the API | Raw mail; watched prefix `incoming/` triggers the Lambda. |
| logs | The usage task | Raw logs hold session cookies, hence the 30-day expiry. Cleaned logs (400 days) go to `usage/` in the private bucket. |

Neither atlas bucket is public in S3 terms: CloudFront reads them through
Origin Access Control, and the bucket policies name the distribution.

---

## 4. One atlas, broken out

Take one atlas, `scvfd`. Its data is spread across the two buckets by
**purpose**: work in progress, what each version is made of, and what is
served.

```mermaid
flowchart TB
    subgraph work ["Work in progress (private bucket)"]
        src["scvfd/staging/atlas.geojson<br/>source config (edited)"]
        built["scvfd/staging/atlas_config.json<br/>built config (artifact)"]
        sl["scvfd/staging/layers/{layer}/"]
        sd["scvfd/staging/deltas/{layer}/<br/>pending + work/ archive"]
        so["scvfd/staging/outlets/{outlet}/<br/>incl. console/{public,internal,admin,technical}"]
    end

    subgraph made ["What each version is made of (stamped, immutable)"]
        apriv["private: scvfd/layers/{layer}/{stamp}/<br/>private: scvfd/outlets/{outlet}/{stamp}/"]
        apub["outlets bucket: scvfd/layers/{layer}/{stamp}/<br/>(public layers)"]
        cat["outlets bucket: scvfd/catalog/{version}/<br/>STAC naming the stamps"]
    end

    subgraph served ["What is served"]
        cur["scvfd/current/ and scvfd/{version}/<br/>public outlets + public layers (copies)"]
        ptr["scvfd/current.json"]
        routes["KeyValueStore:<br/>scvfd/{version}/outlets, …/layers<br/>scvfd/current/…, scvfd/layers"]
    end

    src --> built
    sl --> sd
    work -- "publish" --> made
    made -- "public part: copied" --> cur
    made -- "private part: pointed at" --> routes
    cur --- ptr
```

- **Staging is the only thing that changes.** Edits, refreshes, rebuilt maps:
  all of it lands in `scvfd/staging/` in the private bucket.
- **A stamp is the version that last changed something.** An unchanged
  layer isn't stored again; the next version's catalog points at the old
  stamp.
- **The public part is copied into place** at `current/` and `{version}/`,
  because CloudFront can only serve a URL from a key with the same path.
- **The private part is not copied.** The KeyValueStore maps
  `scvfd/2026-12-19_01-46-21/outlets/private_webmap` to its stamp, and the
  viewer function rewrites the request to the stamped key.

What a URL becomes:

| URL | Served from |
|---|---|
| `/scvfd/current/outlets/webmap/` | outlets bucket, `scvfd/current/outlets/webmap/index.html` |
| `/scvfd/current/outlets/private_webmap/` | private bucket, `scvfd/outlets/private_webmap/{stamp}/index.html` (members) |
| `/scvfd/{version}/outlets/console/internal/` | private bucket, `scvfd/outlets/console/{stamp}/internal/index.html` (members) |
| `/scvfd/layers/private_notes/{stamp}/private_notes.geojson` (as STAC names it) | private bucket, same key (members) |
| `/scvfd/staging/outlets/console/admin/` | private bucket, `scvfd/staging/outlets/console/admin/index.html` (signed cookies) |
| `/local/documents/help/index.html` | outlets bucket, `local/…` |

---

## 5. Versions in storage

Three publishes of an atlas with one public layer (`roads`), one private
layer (`notes`) and a private map:

```mermaid
flowchart LR
    subgraph v1 ["version v1"]
        v1r["roads"]
        v1n["notes"]
        v1m["private_webmap"]
    end
    subgraph v2 ["version v2 (roads edited)"]
        v2r["roads"]
        v2n["notes"]
        v2m["private_webmap"]
    end
    subgraph v3 ["version v3 (notes edited)"]
        v3r["roads"]
        v3n["notes"]
        v3m["private_webmap"]
    end

    r1[("roads/v1<br/>outlets bucket")]
    r2[("roads/v2<br/>outlets bucket")]
    n1[("notes/v1<br/>private bucket")]
    n3[("notes/v3<br/>private bucket")]
    m1[("private_webmap/v1<br/>private bucket")]

    v1r --> r1
    v2r --> r2
    v3r --> r2
    v1n --> n1
    v2n --> n1
    v3n --> n3
    v1m --> m1
    v2m --> m1
    v3m --> m1
```

Each version's STAC catalog records exactly these arrows. Every version stays
browsable at `/{atlas}/{version}/`: its public files from the version copy,
its private ones through the router. `current/` is a copy of the newest
version's public part, plus `{atlas}/current/…` entries in the
KeyValueStore. A rollback (`set-current-version`) re-copies an older
version's public part and copies its routes to `current`.

Copies per file today:

| | Copies |
|---|---|
| private file | staging + stamped archive (served from the archive) |
| public file | staging + stamped archive + `current/` + one per version |

Serving public files through the same lookup (no copies) is the planned
phase 2 in
[development/versions_and_access_design.md](development/versions_and_access_design.md).

---

## 6. How work runs: sessions and jobs

Every piece of compute that touches an atlas opens a **session**: take the
atlas's S3 lock, **hydrate** the files it needs into a local workspace laid
out like `{atlas}/staging/`, run ordinary code against real files, **write
back** what changed, release the lock (`atlas_session.py`,
`atlas_workspace.py`, `atlas_lock.py`).

```mermaid
sequenceDiagram
    participant B as Browser (console)
    participant CF as CloudFront
    participant A as API Lambda
    participant P as Private bucket
    participant Q as SQS
    participant W as Jobs Lambda or Fargate worker

    B->>CF: GET /api/refresh_layer?swale=scvfd&layer=roads
    CF->>A: + origin token
    A->>A: check ID token + route role
    A->>P: write scvfd/jobs/{id}.json (queued)
    A->>Q: send {atlas, id} (render queue wakes the worker)
    A-->>B: job id
    W->>Q: receive
    W->>P: take lock, hydrate inputs
    W->>W: run (inlet, eddy, outlet)
    W->>P: write back changed files, release lock
    W->>P: job status: progress, succeeded or failed
    loop every few seconds
        B->>A: GET /api/job-status
        A->>P: read status
    end
```

- **Which queue:** `runs_on: box` (QGIS, Chromium, GDAL, big inlets) goes to
  the render queue and the Fargate worker; everything else to the jobs queue
  and the jobs Lambda. "box" is a historical name.
- **The worker** is woken by the API (`ecs:UpdateService`), scales itself to
  zero after 10 idle minutes, and takes about 1.5 minutes to start.
- **In the request instead:** webedit saves (`delta_upload`, with a cheap
  refresh of one layer), comments, photo ingest, Sheets import and export,
  SQL, config save, rollback, reset staging.

---

## 7. Data coming in

```mermaid
flowchart LR
    subgraph sources ["Sources"]
        ext["Open data on the web<br/>Overture (S3), OSM (Overpass),<br/>iNaturalist, USGS, OpenTopography,<br/>NRCS, LANDFIRE"]
        files["Files SCS staged<br/>scs-internal, shared/"]
        people(["People"])
    end

    subgraph paths ["Ways in"]
        inlet["Inlet jobs<br/>(jobs Lambda / worker)"]
        webedit["Webedit: draw, edit, reshape<br/>POST /api/delta_upload"]
        sheets["Google Sheets import<br/>POST /api/import_gsheet"]
        webphoto["Web photo upload<br/>POST /api/ingest/web_photo"]
        email["Email a photo<br/>SES → atlas-ingress → Email Lambda<br/>→ POST /api/ingest/email_photo"]
        comment["Comment on a feature<br/>POST /api/comment"]
        create["/create a new atlas<br/>create_atlas job"]
    end

    deltas[("{atlas}/staging/deltas/{layer}/<br/>one file per change, with its source")]
    layers[("{atlas}/staging/layers/{layer}/")]
    queue[("{atlas}/ingest/pending/<br/>photo queue, private")]
    photos[("scs-atlas-data<br/>photo files")]

    ext --> inlet
    files --> inlet
    people --> webedit
    people --> sheets
    people --> webphoto
    people --> email
    people --> comment
    people --> create
    inlet --> deltas
    webedit --> deltas
    sheets --> deltas
    webphoto --> queue
    email --> queue
    queue -- "an admin presses Use" --> deltas
    queue -- "an admin presses Use" --> photos
    deltas -- "refresh applies, in timestamp order" --> layers
    create --> layers
```

Every change to a layer is a **delta**: a file naming its source and the
version it was based on. A refresh applies pending deltas to the layer. An
inlet re-run writes a delta too, so nothing overwrites a layer directly
(see [data_architecture.md](data_architecture.md)).

The email path in detail, because it crosses the most pieces:

```mermaid
sequenceDiagram
    participant Ph as Phone
    participant SES as SES
    participant I as atlas-ingress
    participant L as Email Lambda
    participant CF as CloudFront
    participant A as API Lambda
    participant D as scs-atlas-data
    participant P as Private bucket

    Ph->>SES: mail to scvfd@fireatlas.org
    SES->>I: incoming/{message}
    I->>L: S3 event
    L->>L: find the photos, read subject and body (then, for each photo:)
    L->>I: large photo → images/{email}/{file}
    L->>CF: POST /api/ingest/email_photo + service token
    CF->>A: + origin token
    A->>P: queue it: ingest/pending/{id}/ (with or without GPS)
    Note over A,P: an admin reviews it in the console and presses Use
    A->>P: use_photo job (jobs Lambda)
    P->>D: photo file (public by URL)
    A->>P: delta on the chosen layer, refresh it
```

---

## 8. Data going out

```mermaid
flowchart LR
    subgraph atlas ["An atlas"]
        pubv["Published public part"]
        privv["Published private part"]
        stg["Staging"]
        catalog["STAC catalogs"]
    end

    anyone(["Anyone"])
    member(["Member"])
    admin(["Admin"])
    tools(["Mapping tools, scripts"])
    other(["Another atlas"])

    pubv -- "web map, 3D view, console,<br/>PDFs, downloads" --> anyone
    privv -- "same URLs, member cookie" --> member
    stg -- "signed cookies" --> member
    catalog -- "/local/stac/ browser,<br/>catalog.json" --> tools
    pubv -- "federation: read at build" --> other
    stg -- "Sheets export, SQL<br/>(API, role-checked)" --> member
    stg -- "Slides decks, exports" --> admin
```

- **Static first:** almost everything people read is a static file served by
  CloudFront. The API is needed only to change data or to answer a query.
- **STAC:** each version's catalog lists every layer and outlet. Public
  items link to public URLs; private items link to URLs only members can
  open; each keeps its `s3://` address as `alternate.s3` for server-side
  readers. The site catalog at `catalog/catalog.json` lists every atlas.
- **Federation** reads other atlases' published public layers when a layer
  is built.

---

## 9. Publishing

Publish turns staging into a version. It computes nothing: what was reviewed
in staging is what gets published. Order is the point: objects first, then
the documents that name them, then the things that make it live, so a
failure at any step leaves the previous version serving.

```mermaid
flowchart TD
    a["1. Describe the version<br/>staging catalog → STAC documents<br/>(reuse unchanged stamps)"] --> b
    b["2. Objects<br/>new layer stamps (by tier, to either bucket)<br/>outlet archive (private bucket)"] --> c
    c["3. Documents<br/>STAC catalog, site catalog"] --> d
    d["4. Member routes for the version<br/>KeyValueStore: {atlas}/{version}/…, {atlas}/layers"] --> e
    e["5. Version copy<br/>public part at {atlas}/{version}/"] --> f
    f["6. Make it current<br/>routes {atlas}/current/…,<br/>public mirror at current/, current.json"]
    f --> g(["New version live at both tiers"])
```

Which outlets are public: an outlet must declare `access` including
`public`. One that declares nothing isn't published publicly, which keeps
`sqldb` (every layer in one file) private. Tools that only act on staging
(webedit, the config editor) aren't part of a version at all.

---

## 10. Security and access, layer by layer

Two questions are answered in different places:

- **Who can *see* what** is decided at the edge, per file: public, or
  members of this atlas. There is no admin-only data.
- **Who can *change* what** is decided by the API, per route: public,
  member (`internal`), or admin.

```mermaid
flowchart TB
    subgraph id ["Identity"]
        user(["Person"]) --> cog["Cognito<br/>Google or password"]
        cog --> groups["Groups:<br/>{atlas}-admin, {atlas}-internal,<br/>scs-admin (every atlas)"]
    end

    subgraph login ["At login: /api/auth/callback sets"]
        c1["ID token cookie<br/>Path=/api"]
        c2["CloudFront signed cookies<br/>Path=/{atlas}/ (staging)"]
        c3["Member cookie atlas_member<br/>Path=/ (roles per atlas, HMAC)"]
    end

    groups --> login

    subgraph checks ["Where each is checked"]
        k1["API: verifies ID token,<br/>route role (ROUTE_ROLES)"]
        k2["CloudFront: /{atlas}/staging/*<br/>needs that atlas's signed cookies"]
        k3["Viewer function rule 9:<br/>member cookie valid for the atlas"]
    end

    c1 --> k1
    c2 --> k2
    c3 --> k3
```

Layer by layer, from the outside in:

| Layer | Control | Where |
|---|---|---|
| Entry | CloudFront is the only way in. Buckets are read through Origin Access Control; bucket policies name this distribution. | `atlas_cloud_stack.py` |
| Public files | Only outlets whose `access` includes `public`, and only public layers, are ever written to the outlets bucket. Role subfolders (`admin/`, `internal/`, `technical/`) are pruned from the copy. | `atlas_store.publishable_outlets`, `is_protected_path` |
| Staging | `/*/staging/*` requires CloudFront signed cookies whose policy names that atlas. | staging behavior, `atlas_auth.cloudfront_cookies` |
| Versions' private parts | The viewer function serves a listed private path only with a valid member cookie for the atlas; otherwise it fetches `_member_required`, which S3 refuses (403), and the login page appears. | rule 9, `atlas_auth.member_cookie_value` |
| What CloudFront may read privately | GetObject only on `*/staging/*`, `*/layers/*`, `*/outlets/*`; nothing else in the private bucket. | private bucket policy |
| The API | Its function URL is open, so the API refuses any request without CloudFront's origin token. Then every route has a role; unlisted means admin. Failures are 401, never 403 (a 403 would become the login page). | `webapp_auth.check_origin`, `atlas_auth.ROUTE_ROLES` |
| Service calls | The email Lambda presents a service token. | `/ingest/email_photo` |
| SQL | Members only; the connection is read-only with file, network and extension access off. | `sql_readonly.py` |
| Compute | Each Lambda and the worker has its own IAM role: bucket access, its queue, the KeyValueStore (publish and rollback). | CDK grants |
| Secrets | In Secrets Manager, read at cold start: CloudFront signing key, member cookie key, origin and service tokens, Google service account, Google IdP secret. | `lambda_env.py` |
| Deploys | GitHub Actions assumes a role through OIDC; GitHub holds no AWS keys. | `github_oidc_stack.py` |

Two things are public by design and worth remembering:

- **Photo files** in `scs-atlas-data` are readable by anyone with the URL
  (long and unguessable), even when the layer listing them is private.
- **Contributions:** anyone may email a photo or comment on a feature. A
  photo waits for an admin's approval; a comment lands in staging. Both reach
  a published map only when an admin publishes.

The user-facing version of all this is the help page
[Data Access: Public and Private, Reading and Writing](help/data_access.md).

A private request, end to end:

```mermaid
sequenceDiagram
    participant B as Browser
    participant VF as Viewer function
    participant K as KeyValueStore
    participant P as Private bucket
    participant L as Login page

    B->>VF: GET /grange/current/outlets/private_webmap/
    VF->>VF: rules 1-8: add index.html
    VF->>K: get grange/current/outlets
    K-->>VF: {"private_webmap": "2026-12-18_08-13-37", …}
    VF->>K: get _member_cookie_key
    VF->>VF: check atlas_member cookie (HMAC, expiry, grange role)
    alt member
        VF->>P: grange/outlets/private_webmap/2026-12-18_08-13-37/index.html
        P-->>B: 200
    else not a member
        VF->>P: _member_required
        P-->>L: 403
        L-->>B: "Log in required"
    end
```

---

## 11. Deploying

```mermaid
flowchart LR
    dev(["git push to main"]) --> gha["GitHub Actions<br/>deploy-cloud.yml"]
    gha -- "OIDC role" --> aws["AWS"]
    gha --> img1["build atlas-api image<br/>→ ECR"]
    gha --> img2["build atlas-worker image<br/>→ ECR, smoke test"]
    img1 --> cdk["cdk deploy AtlasCloud-prod<br/>(image tags = commit)"]
    img2 --> cdk
    cdk --> res["Lambdas, worker task,<br/>CloudFront + viewer function,<br/>buckets, KeyValueStore, IAM"]
```

- A push touching `python/`, `infrastructure/` or the worker deploys **prod**;
  staging is deployed by dispatch
  (`gh workflow run deploy-cloud.yml --ref main -f env_name=staging`).
- **Not deployed by CI:** site assets (`scripts/publish_site_assets.py`
  publishes `local/`: CSS, JS, help pages, release notes, `/create`); atlas
  configs (`scripts/atlas_config.py push`); the member cookie key into the
  store (`scripts/sync_member_cookie_key.py`, once per environment and after
  a rotation).
- **An atlas's pages** are baked when its outlets are materialized, so a
  template change reaches an atlas on its next rebuild and publish
  (superadmin **Refresh** does both for the console).

---

## 12. Quick reference

| Thing | Name |
|---|---|
| Stack | `AtlasCloud-{env}` (us-east-1) |
| Buckets | `scs-atlas-private-{env}`, `scs-atlas-outlets-{env}`, `scs-atlas-data`, `atlas-ingress`, `scs-atlas-logs-{env}` |
| Queues | `atlas-jobs-{env}`, `atlas-render-{env}` (+ dead-letter queues) |
| Worker | cluster `atlas-{env}`, service `atlas-worker-{env}` |
| KeyValueStore | `atlas-member-routes-{env}` |
| Secrets | `atlas/cloudfront-signing-key-{env}`, `atlas/member-cookie-key-{env}`, `atlas/origin-token-{env}`, `atlas/service-token-{env}`, `atlas/gspread-service-account`, `atlas/google-oauth-client-secret` |
| Cookies | `atlas_id_token` (Path=/api), CloudFront-Policy/Signature/Key-Pair-Id (Path=/{atlas}/), `atlas_member` (Path=/) |
| Logs | CloudWatch: API Lambda, jobs Lambda, `AtlasCloud-{env}-RenderWorkerLogs…`, email Lambda |
| Health | `curl https://fireatlas.org/api/me` → 401 when logged out |
| List atlases | `.venv/bin/python3 scripts/list_atlases.py [--published] [--env staging]` |
| Run a job | `.venv/bin/python3 scripts/submit_job.py --env staging <atlas> <kind> k=v…` |
