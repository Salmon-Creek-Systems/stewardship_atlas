# Design documents

Internal specifications, work plans and handoffs. Most record a decision at
the time it was made. For how the system works *now*, start with
[../architecture.md](../architecture.md).

| Document | Status |
|---|---|
| [simplification_review.md](simplification_review.md) | **Current** (2026-12-04): simplification ideas after the migration; nothing started |
| [atlas-clustering-design.md](atlas-clustering-design.md) | **Current**: neighborhood clustering layer, draft 1 |
| [versions_and_access_design.md](versions_and_access_design.md) | **Current** (2026-12-18): two visibility tiers; serve a version's private part to members; design only |
| [federation_v2_design.md](federation_v2_design.md) | **Current**: design only, post-cloud (#224) |
| [homepage_design.md](homepage_design.md) | Overlook progress page; spike built for kennedy |
| [abi_demo.md](abi_demo.md) | Biochar suitability tool. Its API routes read the box's disk and need porting (see the simplification review, A3) |
| [cognito_identity_layer_design.md](cognito_identity_layer_design.md) | Historical: superseded by task 6 of the cloud plan (Cognito groups per atlas) |
| [cloud_migration_plan.md](cloud_migration_plan.md) | Historical: superseded by [../cloud_native_plan.md](../cloud_native_plan.md), now complete |
| [email_photo_inlet_design.md](email_photo_inlet_design.md) | Historical: the pipeline's original design; it now posts to the cloud API |
| [delete_feature_design.md](delete_feature_design.md) | Historical: implemented |
| [federation-claude-code-handoff.md](federation-claude-code-handoff.md) | Historical: federation v1, merged 2026-06 |
| [inaturalist-inlet-issue.md](inaturalist-inlet-issue.md) | Historical: implemented |
| [unified_webapp_migration.md](unified_webapp_migration.md) | Historical: the box's single webapp, now retired |
| [deployment_learnings.md](deployment_learnings.md) | Historical: box deployment lessons |
