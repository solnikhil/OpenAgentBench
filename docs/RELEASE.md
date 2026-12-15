# Before publishing a release

Start from the exact revision you intend to tag. Run the checks again for
that revision. The [November checklist](history/RELEASE-2026-11-20.md)
records what passed then.

## Check the checkout

- [ ] Run `python scripts/check_release_readiness.py` and the [project checks](../AGENTS.md).
      Keep the logs and record which platforms CI actually covered.
- [ ] Follow the [quickstart](QUICKSTART.md) in a clean checkout. Check the
      [dataset card](DATASET_CARD.md) against `python scripts/build_heldout.py inventory`.
- [ ] Resolve every [selection](TRACKS.md). Record task and manifest hashes.
      Keep the generators and schemas needed to reproduce them.
- [ ] If publishing private-seed results, run `python scripts/build_heldout.py check`.
      Stop if it fails. Follow the [private build procedure](HELD_OUT.md).

## Check what leaves the repository

- [ ] Review tracked files, history and proposed artifacts for credentials
      and personal data. Don't upload `runs/` or the private task tree.
- [ ] Check dependencies, assets and imported material against [LICENSE](../LICENSE)
      and [NOTICE](../NOTICE). Get maintainer sign-off on provenance and obligations.
- [ ] Confirm the private reporting channel in [SECURITY.md](../SECURITY.md)
      works and the maintainer contact is current.
- [ ] For any results, verify authorization, coverage, exclusions and costs.
      Include checksums and reproduction steps. State what evidence is missing,
      including human calibration. Follow the [results policy](RESULTS_POLICY.md).
- [ ] Review the final diff and tag the tested revision.
