# Evaluation documentation

Use the documents below for current execution and the separate research
background. Historical research does not establish implementation status.

## Current guides

- [Package usage and implementation status](../README.md): current CLI,
  configuration, pytest execution, and outputs.
- [Evaluation design](evaluation-design.md): implemented test/evaluation ownership,
  shared workflow drivers, prompt comparisons, coverage, and measurement rules.
- [Application flow](../../docs/application-flow.md): current production source
  walkthrough, kept with general application documentation.
- [Test suites](../../tests/DOCS.md): current layout and execution commands.
- [Configuration and credentials](../../tests/configuration.md): YAML readers,
  environment variables, shared E2E settings, and deployment proposal.
- [Standard tests](../../tests/ducks/standard_duck/README.md): workflow checks and
  fixed-prefix response evaluation.
- [Stats tests](../../tests/ducks/stats_duck/README.md): native pytest cases,
  stages, complete local workflows, numerical/artifact checks, and live variants.
- [Case plan](../../tests/case-plan.md): proposed tests from processed conversations.

## Research background

- [Research index](research-index.md): source catalog dated 2026-09-22.
- [Research synthesis](research-synthesis.md): evaluation concepts and trade-offs;
  its repository-specific observations are labeled as historical.
- [Paper source manifest](papers/source-manifest.yaml): provenance for downloaded
  PDFs. Downloaded PDFs remain ignored by Git.

External sources and package recommendations in the research snapshot have not
been revalidated during this repository documentation cleanup.
