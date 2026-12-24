# Stewardship Atlas: System Architecture (as built, 2026-12)

What runs where, and how data and work move through it, now that the cloud
migration is done. This describes the system as it is. For the plan and the
reasons behind it, see [cloud_native_plan.md](cloud_native_plan.md). For the
conceptual model (layers, deltas, refresh, versions), see
[data_architecture.md](data_architecture.md). For ideas on simplifying what's
here, see [development/simplification_review.md](development/simplification_review.md).

Everything below runs in the atlas AWS account (438886543302), in **us-east-1**,
twice: once as `prod` (fireatlas.org) and once as `staging` (a CloudFront
domain, login only). One CDK stack, `AtlasCloud-{env}`, holds almost all of it
(`infrastructure/cdk/atlas_cloud_stack.py`). There are no servers: the old EC2
box serves nothing and runs no jobs (it's kept for now as a general-purpose Unix
machine).

## 1. Components

```mermaid
flowchart LR
    user([Browser])
    phone([Phone email])
    gh([GitHub Actions])

    subgraph edge [CloudFront distribution]
        vrf[viewer-request function<br/>URL rules, old hosts, index.html]
    end

    subgraph auth [Cognito]
        pool[User pool<br/>Google SSO + passwords<br/>groups: atlas-admin, atlas-internal, scs-admin]
    end

    subgraph compute [Compute]
        api[API Lambda<br/>FastAPI, atlas-api image]
        jobsfn[Jobs Lambda<br/>same image]
        worker[Render worker<br/>ECS Fargate, atlas-worker image<br/>scales to zero]
        usage[Usage report<br/>hourly ECS task]
        email[Email Lambda<br/>zip, EmailPhotoStack]
    end

    subgraph queues [SQS]
        jq[atlas-jobs-env]
        rq[atlas-render-env]
    end

    subgraph storage [S3]
        priv[(scs-atlas-private-env<br/>staging, jobs, lock,<br/>private archive, shared/, usage/)]
        pub[(scs-atlas-outlets-env<br/>current/, version copies,<br/>catalog/, public archive, local/)]
        logs[(scs-atlas-logs-env<br/>CloudFront logs, 30 days)]
        ingress[(atlas-ingress<br/>raw SES mail)]
        data[(scs-atlas-data<br/>photos, COGs)]
    end

    user --> edge
    edge -- "public pages" --> pub
    edge -- "/{atlas}/staging/* (signed cookies)" --> priv
    edge -- "/api/* (+ origin token)" --> api
    edge -. "403 -> login page" .-> pool
    api -- "login callback sets cookies" --> pool

    api -- "light jobs" --> jq --> jobsfn
    api -- "runs_on: box jobs + ecs:UpdateService" --> rq --> worker
    api <--> priv
    jobsfn <--> priv
    jobsfn --> pub
    worker <--> priv
    worker --> pub
    worker --> data

    phone --> ses[SES] --> ingress --> email -- "POST /api/ingest/email_photo<br/>(service token)" --> edge
    email --> data

    edge --> logs --> usage --> priv

    gh -- "OIDC: push images, cdk deploy" --> compute
```

| Piece | What it is | Code |
|---|---|---|
| CloudFront | The only public entry point. Serves static outlets from S3, forwards `/api/*` to the API, and turns every 403 into the login page. A viewer-request function holds the old nginx URL rules. | `atlas_cloud_stack.py`, `infrastructure/cdk/functions/viewer_request.js` |
| Cognito | Users and groups. A login sets an ID-token cookie (for the API) and CloudFront signed cookies (for private pages) for every atlas in the user's groups. | `python/atlas_auth.py`, `python/webapp_auth.py` |
| API Lambda | `webapp.py` behind Mangum. Quick edits run in the request; anything slow becomes a job. Timeout 60 s. | `python/webapp.py`, `python/api_handler.py`, `infrastructure/api/Dockerfile` |
| Jobs Lambda | Same image, consumes the light-jobs queue: publish, most materializes and refreshes, layer add/edit/delete. | `python/jobs_handler.py`, `python/atlas_job_consumer.py` |
| Render worker | ECS Fargate service, 4 vCPU / 16 GB, desired count 0 when idle. QGIS, Chromium, GDAL, big inlets, `/create`. | `infrastructure/cdk/render_worker.py`, `infrastructure/worker/Dockerfile`, `scripts/atlas_worker.py` |
| Usage report | Hourly Fargate task from the worker image: CloudFront logs → cleaned logs → GoAccess report at `/api/usage/`. | `scripts/usage_report.py` |
| Email Lambda | SES mail → find the photos → POST each to the API, which queues it at `{atlas}/ingest/pending/` for an admin to review. | `infrastructure/lambda/email_photo_handler.py`, `email_photo_stack.py` |
| CI | Push to `main` (or a dispatch) builds the images, smoke-tests the worker image, and runs `cdk deploy`. Auth is OIDC; GitHub holds no AWS keys. | `.github/workflows/deploy-cloud.yml`, `github_oidc_stack.py` |
| Secrets Manager | Origin token, service token, Google service account (gspread/Slides), Google IdP secret. The Anthropic key is still missing (#249). | `python/lambda_env.py` |

## 2. How work runs: sessions and jobs

Every piece of compute that touches an atlas, wherever it runs, works the same
way: it opens a **session**. A session takes the atlas's S3 lock, **hydrates**
the files it needs from S3 into a local workspace laid out like the box's old
`{atlas}/staging/` directory, runs unchanged materializer code against real
files, **writes back** whatever changed, and releases the lock
(`atlas_session.py`, `atlas_workspace.py`, `atlas_lock.py`). Shared source data
(`local/`, such as the statewide NHD GeoPackage) is fetched on demand from
`shared/` (`atlas_shared.py`).

A request either does its work inside a session right away, or submits a
**job**:

```mermaid
sequenceDiagram
    participant B as Browser (console)
    participant A as API Lambda
    participant S3 as Private bucket
    participant Q as SQS (jobs or render)
    participant W as Jobs Lambda / Fargate worker

    B->>A: GET /api/refresh?swale=x&asset=runbook
    A->>S3: read config (read session, config only)
    A->>A: route by runs_on (lambda | box)
    A->>S3: write {atlas}/jobs/{id}.json (queued)
    A->>Q: send {atlas, id}
    opt render queue
        A->>A: ecs:UpdateService desired=1 (wake worker)
    end
    A-->>B: {job id}
    loop every few seconds
        B->>A: GET /api/job-status
        A->>S3: read job status
    end
    W->>Q: receive
    W->>S3: lock, hydrate, run, write back, unlock
    W->>S3: job status: running → progress → succeeded/failed
```

- **Which queue:** an asset or template with `runs_on: box` goes to the render
  queue; everything else goes to the jobs queue (`atlas_jobs.route`). The name
  "box" is historical; it means the Fargate worker now.
- **Job kinds:** `materialize`, `refresh_layer`, `publish`, `slides`,
  `add_layer`, `edit_layer`, `delete_layer`, `create_atlas`
  (`atlas_jobs.KINDS`, runners in `atlas_job_runners.py`).
- **Hydration differs by consumer.** The jobs Lambda hydrates only an asset's
  declared inputs (`asset_inputs.py`). The worker hydrates the whole atlas,
  and keeps the workspace for as long as its task lives.
- **Busy atlas:** a Lambda job finding the lock taken goes back on the queue
  after 60 s; the worker waits up to 10 minutes for it.
- **Worker lifecycle:** the API wakes it, it scales itself to zero after 10
  idle minutes, and a queue alarm wakes it if a wake was lost. A cold start
  takes about 1.5 minutes.

**What runs in the request instead of as a job:** `delta_upload` (webedit
saves, with a cheap refresh of one layer), `select_features`,
`move_features`, `comment`, `store`, the Google Sheets import and export,
`clear_layer`, `copy_layer`, `config_source` save, `set-current-version`,
`reset-staging`, `sql_query`, `sql_generate`, and the email and web photo
ingests. These have no job record; their only trace is the Lambda log.

## 3. Where data lives

```mermaid
flowchart TB
    subgraph private [scs-atlas-private-env]
        st["{atlas}/staging/<br/>atlas.geojson (source config)<br/>atlas_config.json (built)<br/>layers/, deltas/, outlets/"]
        jb["{atlas}/jobs/{id}.json"]
        lk["{atlas}/lock"]
        parch["{atlas}/layers/, {atlas}/outlets/<br/>(private layers and outlets of published versions)"]
        sh["shared/ (source data for file inlets, icons)"]
        us["usage/ (cleaned logs, report)"]
    end
    subgraph outlets [scs-atlas-outlets-env]
        cur["{atlas}/current/ (serving copy of the newest version)"]
        ver["{atlas}/{version}/ (serving copy of each version)"]
        cat["{atlas}/catalog/ (STAC: staging + every version)"]
        pt["{atlas}/current.json (pointer)"]
        pubarch["{atlas}/layers/ (public layers of published versions)"]
        loc["local/ (site CSS, JS, help pages, /create page)"]
    end
    st -- "publish: promote staging catalog,<br/>archive data, copy to version + current" --> cat
    st --> parch
    st --> pubarch
    cat --> ver
    cat --> cur
    cat --> pt
```

- **Staging** is the only editable copy, and it lives only in the private
  bucket. A webmap preview of staging is served from there, behind login.
- **The source config** is `{atlas}/staging/atlas.geojson` in S3, edited
  with `scripts/atlas_config.py` (pull/check/push). `atlas_config.json` beside
  it is a build artifact: the source merged with the `shared_*.json` templates
  baked into the image. The repo's `configuration/{atlas}.geojson` copies are
  due to be deleted (plan step 4d).
- **A published version** is a STAC catalog (`atlas_catalog.py`,
  `federation.py`), plus archived objects it refers to, plus two serving
  copies: `{version}/` and `current/`. Publish computes nothing; it promotes
  the staging catalog (`staging_catalog.py`, `versioning.publish_new_version`).
- **Photos and COGs** go to the older `scs-atlas-data` bucket, served
  directly from S3.

## 4. Access

- **Tiers:** `public`, `internal` and `admin` per layer and per outlet.
  `admin` aliases `internal` for data: each atlas has one private tier.
  Visibility has two tiers, public and members; admin is a capability (what
  you may change), not a tier of what you may see. A published version is
  meant to be usable at both tiers
  ([data_architecture.md](data_architecture.md#versions-and-publish)).
- **A version's private part** (since 2026-12-18): its private layers and
  outlets stay in the private bucket's stamped archive; publish writes where
  they are to the `atlas-member-routes-{env}` KeyValueStore
  (`member_routes.py`), and the viewer function serves them at the version's
  own URLs to holders of a valid member cookie, else the login page
  ([development/versions_and_access_design.md](development/versions_and_access_design.md)).
  Versions published before then serve only their public part.
- **Public** outlets of published versions are in the outlets bucket and need
  no login. Everything under `/{atlas}/staging/` needs that atlas's signed
  cookies.
- **The API** checks a role per route (`atlas_auth.ROUTE_ROLES`); an unlisted
  route is admin-only. Failures are 401, never 403.
- **Users** are Cognito users in `{atlas}-admin` / `{atlas}-internal` groups,
  or `scs-admin` for every atlas. Atlas admins manage them from the console's
  People panel (`atlas_users.py`); Google invites wait in
  `_people/invites.json` in the private bucket until a first sign-in.
- **Leftovers:** the code still writes `.htpasswd` files and `roles/` JSON
  (`atlas.add_htpasswds`). They were for the box's nginx and do nothing now.

## 5. Deploying and operating

- **Code:** push to `main` → CI builds `atlas-api-{env}` and (for envs in
  `WORKER_ENVS`) `atlas-worker-{env}` images tagged with the commit, then
  `cdk deploy`. `gh workflow run deploy-cloud.yml -f env_name=staging` deploys
  staging.
- **Infrastructure by hand:** `cd infrastructure/cdk && cdk deploy … --profile
  atlas`; stacks touching IAM need a terminal. See
  [infrastructure/cdk/README.md](../infrastructure/cdk/README.md). A local
  deploy of `AtlasCloud-{env}` must pass the live `api_image_tag` and
  `worker_image_tag`, or it replaces the API with a stub and removes the
  worker.
- **Running a job without a login:** `.venv/bin/python3 scripts/submit_job.py
  --env staging <atlas> <kind> k=v… [target=box]`.
- **Logs:** CloudWatch, one group each for the API Lambda, the jobs Lambda, the
  worker (`AtlasCloud-{env}-RenderWorkerLogs…`, streams `worker/` and
  `usage/`) and the email Lambda. Job status and progress are in
  `{atlas}/jobs/`.
- **Health:** `curl https://fireatlas.org/api/me` → 401 when logged out.

## 6. Other stacks

| Stack | Region | Contents |
|---|---|---|
| `AtlasCert-prod` | us-east-1 | ACM certificate for fireatlas.org (DNS validation in the personal account's Route 53) |
| `AtlasGithubOidc` | us-east-1 | GitHub OIDC provider and the deploy role |
| `AtlasEmailPhotoStack` | us-east-1 | SES receipt → `atlas-ingress` → email Lambda; `scs-atlas-data` |
| `AtlasBackup` | us-west-1 | DLM snapshots of the box's volume, which holds the pre-migration history |
| `KennedyDns`, `KennedySecurityGroup` | — | Box-era leftovers |
