# Stewardship Atlas Documentation

![atlas](../notebooks/atlas4.png)

**How it works**
* [System architecture](architecture.md): what runs where, sessions and jobs, where data lives (as built, 2026-12)
* [Data architecture](data_architecture.md): layers, assets, deltas, refresh, versions
* [Technical specification](atlas_technical_architecture.md): definitions and config fields (older; data_architecture wins where they differ)
* [Dataswale and assets diagram](atlas_architecture.mermaid)

**Working on it**
* [Developer's guide](developers_guide.md): creating atlases, adding data sources, configuration, the email pipeline
* [Cloud-native plan](cloud_native_plan.md): the migration, phase by phase, with its decision log
* [CDK runbook](../infrastructure/cdk/README.md): stacks, toolchain, deploys
* [Simplification review](development/simplification_review.md): what could be simpler now
* [Design documents](development/README.md)
* [Roadmap](roadmap.md)

**Using an atlas**
* [User manual](user_manual.md), [Administrator manual](admin_manual.md), [help pages](help/)
* [Interactions and use cases](data_interaction_guide.md)
* [QGIS outlets](qgis_outlets.md), [Game kit](game_kit.md), [Federation (v1)](federation-overview.md)

**Historical**
* [deployment/](deployment/): deploy runbooks for the retired EC2 box
