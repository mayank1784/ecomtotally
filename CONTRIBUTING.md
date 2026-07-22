# Contributing to ecomSetu

ecomSetu is proprietary software of MVNK Group; contributions are from the
internal/authorized team. Full engineering details are in
[docs/DEVELOPER.md](docs/DEVELOPER.md).

## Ground rules
- Keep `core/` free of UI concerns and heavy dependencies.
- Money is `Decimal`; tax is `round(taxable × rate)` per rate slab.
- Add a fixture-backed test for every parser or accounting-rule change.
- Never commit `secrets/` (the private signing key) or `*.lic` files.

## Commit & PR checklist
- [ ] `python -m pytest -q` passes.
- [ ] New/changed behavior covered by a test.
- [ ] Docs updated if a workflow, requirement, or interface changed.
- [ ] `CHANGELOG.md` updated under **[Unreleased]**.
- [ ] Version bumped in all four places if releasing (see [docs/BUILD.md](docs/BUILD.md) §4).

## Commit messages
Imperative summary line; a body explaining the *why*. Reference the affected
area (e.g. `parsers:`, `license:`, `ui:`, `packaging:`).
