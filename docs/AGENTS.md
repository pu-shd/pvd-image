# Repository Map

## Overview

Public tooling to customize Windows desktop image VMs and manage access
to a published Azure Virtual Desktop application group from macOS or Linux.

## Architecture & Module Boundaries

- Root zsh drivers use shared configuration helpers in `common.sh`.
- `scripts/` contains PowerShell code that runs on Windows via Run Command.
- `access.sh` runs `access.py` on the operator machine. It needs no image VM.
- `docker-compose build` and `docker-compose run --rm tests` run the suites
  with mocked external services. Run `./tools/scrub-check.sh` after staging.

## Key Invariants

- Keep environment names, identifiers, credentials, and rosters private.
  Use a trusted untracked config or a private wrapper setting `AVD_CONFIG`.
- Never write during a dry run. Validate the exact target before applying.
- For access, preserve preview by default and verify changes by reading
  assignments back. Test with synthetic principals and a fake Azure CLI.
- Image commands require guest success markers and verified output.

## Deeper Docs

- [Setup and validation](../README.md)
- [Host pools](host-pools.md) and [desktop access](desktop-access.md)
- [Troubleshooting](troubleshooting.md)

## Out of Bounds

Keep shared VM login rights, directory membership, and unrelated desktops
outside the access driver. Publishing a host pool is a separate operation.
