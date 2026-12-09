# Security policy

## Supported versions

Security fixes go into the latest release.

| Version | Supported |
|---|---|
| latest 0.x | yes |
| older | no, please upgrade |

## Reporting a vulnerability

**Please do not open a public issue for a security problem.** Report it privately through GitHub:
**Security → Report a vulnerability** on this repository. That opens a private advisory that only the
maintainer can see.

Please include the version, what an attacker could do, and the steps to reproduce it, using synthetic data
only. You can expect an acknowledgement within 7 days and a fix or a plan within 30 days. You will be credited
in the release notes unless you prefer not to be.

## What GeoMinePlan does to limit risk

- The app listens on `127.0.0.1` only, makes no internet calls (three.js is bundled) and serves files only from
  its own static folder (path traversal is blocked).
- Uploaded files go only into the projects folder, under fixed names, and only with the expected extensions.
- Input files (block models, topographies) are never modified; Save writes the project YAML and keeps every
  earlier version in `saves/`.
- No credentials are stored or needed.

## Out of scope

- Problems that need an attacker who already controls the user's computer or account.
- Wrong results from wrong inputs or parameters. Please report those as ordinary bugs with a synthetic example.
