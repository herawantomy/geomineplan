# Contributing to GeoMinePlan

Thank you for helping. GeoMinePlan is maintained by one person in their own time, so small, focused changes are
easiest to review.

## Before you start

- For a bug, open an issue with the **Bug report** template. Include a small **synthetic** example that shows it
  (`geomineplan demo` writes a made-up deposit you can start from).
- For a new feature, open an issue first so we can agree the approach before you write code.
- **Never attach real company data** to an issue or pull request: no block models, topographies, pit designs,
  costs or coordinates of a real operation. Issues and pull requests are public.

## Development set-up

```bash
git clone https://github.com/herawantomy/geomineplan.git
cd geomineplan
python -m pip install -e .[dev]
ruff check src tests
pytest
```

The same checks run on every pull request (see `.github/workflows/ci.yml`). A pull request must pass all of them.

## Rules for code

- Tonnes are always mass-weighted and grades tonnage-weighted, never simple averages.
- Never modify an input file. Write outputs only to the folder the user names.
- Every new function has a docstring (Args / Returns / Raises) and tests. Numerical code needs a test against an
  independent result: a hand calculation, a textbook solution or a second implementation.
- Lines up to 110 characters; `ruff check` must pass.
- No numbers in the code are recommendations: costs, slopes and stability factors are user settings with
  clearly labelled placeholders.

## Pull requests

- One topic per pull request, with a short description of what changed and why.
- Add a line under **Unreleased** in [CHANGELOG.md](CHANGELOG.md).
- Keep demo data synthetic.

By contributing you agree that your contribution is licensed under the MIT licence of this project, and that
you have the right to contribute it (for example, it is not your employer's confidential work).

Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).
