# Public release checklist

This checklist records release gates, not claims that they have all passed.

- [ ] Tag the exact release revision; resolve every selection and record hashes.
- [ ] Run the full AGENTS.md checks and CI on supported platforms; retain logs.
- [ ] Validate schemas, manifests and generated reproducibility for shipped suites.
- [ ] Verify a clean source-checkout quickstart and documented installation scope.
- [ ] Review README, status and examples for current counts and evidence claims.
- [ ] Review Git history and proposed release assets for secrets and personal data.
- [ ] Review LICENSE, NOTICE and VULCANBENCH-NOTICE against all imported material.
- [ ] Check dependency and included asset provenance; document remaining obligations.
- [ ] Publish only reviewed result bundles with checksums and reproduction steps.
- [ ] Establish a maintainer contact and private vulnerability-reporting channel.
- [ ] State calibration limits and whether raw model/human evidence is available.

The current repository has Apache-2.0 licensing and attribution files. Their
presence alone does not complete a provenance or legal review. `runs/` is ignored;
`pilots/` contains configuration templates and must remain credential-free.
Do not put raw local run directories into a release by default. Preserve frozen
task assets and generator sources needed to reproduce published results.
