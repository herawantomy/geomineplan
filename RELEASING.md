# Releasing GeoMinePlan

A release is a git tag `vX.Y.Z` on a commit of `main` whose CI run is green. Pushing the tag runs
[.github/workflows/release.yml](.github/workflows/release.yml), which:

1. checks that the tag, the `version` in `pyproject.toml` and a `## X.Y.Z - YYYY-MM-DD` section of `CHANGELOG.md` agree;
2. builds the wheel and the source archive, runs `twine check`, installs the wheel in a fresh environment and
   runs the whole test suite against it;
3. creates the GitHub Release with the changelog section as notes, the wheel, the source archive and
   `SHA256SUMS.txt`, plus a signed build-provenance attestation
   (`gh attestation verify <file> --repo herawantomy/geomineplan` checks it);
4. publishes to PyPI with trusted publishing, only when the repository variable `PUBLISH_TO_PYPI` is `true`.

## Steps

1. Move the `Unreleased` entries of `CHANGELOG.md` under `## X.Y.Z - YYYY-MM-DD` and set the same version in
   `pyproject.toml` and `src/geomineplan/__init__.py`.
2. `pytest` and `ruff check src tests`.
3. Commit, push, wait for CI to be green on every job.
4. `git tag -a vX.Y.Z -m "GeoMinePlan X.Y.Z"` and `git push origin vX.Y.Z`.
5. Check the GitHub Release page.

## One-time setup

- **Code security** (Settings → Code security): private vulnerability reporting (used by
  [SECURITY.md](SECURITY.md)), Dependabot alerts, secret scanning and push protection.
- **Branch protection** for `main` (Settings → Rules → Rulesets), optional: require the CI jobs and block force
  pushes and deletion.
- **PyPI**, optional: create the `geomineplan` project on PyPI, add a trusted publisher for this repository,
  workflow `release.yml`, environment `pypi`; create the `pypi` environment in GitHub with a required reviewer;
  then set the repository variable `PUBLISH_TO_PYPI` to `true`.
