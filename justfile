# Windows: PowerShell (the 5.1 floor ships with every Windows; pwsh 7 is
# NOT assumed). Linewise recipes must stay PS-5.1-safe: no `&&` chains,
# `cd X; cmd` instead of `cd X && cmd`. Bash-only recipes use
# [script('bash')] and need Git Bash (or WSL) when actually run.
set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command", "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; $PSDefaultParameterValues['*:Encoding']='utf8';"]
set unstable
set lists
set dotenv-load

# Shared celestia-devtools recipes — staged into .just/ (gitignored) by
# `celestia-devtools init`. `import?` keeps this justfile parseable before
# staging, so a fresh clone works without the shared file.
import? "./.just/celestia-devtools.just"

default:
    @just --list

fmt:
    {{ if which("ruff") != "" { "ruff check --fix ." } else { "black ." } }}

sync source='all' providers='all':
    {{ if os_family() == "windows" { "python" } else { "python3" } }} scripts/update_models.py --source {{ source }} --entrypoint-mode --providers {{ providers }}

sync-individual source='all' providers='all':
    {{ if os_family() == "windows" { "python" } else { "python3" } }} scripts/update_models.py --source {{ source }} --entrypoint-mode --individual-models --providers {{ providers }}

# Propagate supports_vision flags from model cards into entrypoint entries.
sync-vision:
    python3 scripts/sync_supports_vision.py

# Build the publishable catalog index (dist/provider-registry-catalog.json).
catalog-index:
    python3 scripts/build_catalog_index.py

# Structural validation of the whole catalog (entrypoint/ + search/ + models/,
# parse of descriptors/) plus the publishable catalog index gate.
# This is the validator alone; the Catalog Validate job also runs the suites.
validate:
    python3 scripts/validate_catalog.py

# Structural validation of MDD descriptor TOML files (schema v1, plana types).
validate-descriptors:
    python3 scripts/validate_descriptors.py

# Verify the logos tree offline: manifest hashes, normalization invariants,
# coverage vs registry.toml (letter-fallback allowlist included).
validate-logos:
    python3 scripts/validate_logos.py

# Re-fetch official/simple-icons logo sources into logos/ (network).
fetch-logos provider='':
    python3 scripts/fetch_logos.py {{ if provider == "" { "" } else { "--only " + provider } }}

# Re-compose the combine lockups (network; needs fonttools — see
# scripts/fetch_logos_combines.py's header for the venv recipe).
fetch-combines provider='':
    python3 scripts/fetch_logos_combines.py {{ if provider == "" { "" } else { "--only " + provider } }}

# Regression tests for the validator rules and the index contract (stdlib
# only; test_fetch_logos_combines needs fonttools, see requirements.txt).
test:
    python3 scripts/test_update_models.py
    python3 scripts/test_validate_search.py
    python3 scripts/test_validate_descriptors.py
    python3 scripts/test_build_catalog_index.py
    python3 scripts/test_validate_logos.py
    python3 scripts/test_fetch_logos_combines.py
