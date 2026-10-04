# Translation tools

These instructions describe the current NEWTRY implementation. Follow the workspace `AGENTS.md` and the user's revised feature-select plan as well. Work in `SCKorea/NEWTRY`; the older `SCKorea/Weblate` checkout is superseded. Record each work unit in the workspace's `agent_doc/` using its required naming convention.

## Environment and data boundaries

Run scripts from `NEWTRY/tools` and always activate the repository's existing environment:

```bash
source ../.venv/bin/activate
```

For a new environment, create `NEWTRY/.venv` with `python3 -m venv .venv` from NEWTRY, then install `tools/requirements.txt`. Do not assume `tools/venv` exists.

`sc_config.py` owns `SC_CHANNEL`, `USE_AUTOCOMMIT` and `SKIP_DATACORE`. Preserve the user's local values; do not switch channels to make a check pass. `make_release.py --channel PTU` can override the channel for that invocation without editing the file. Extraction uses the native Linux StarBreaker binary at `tools/StarBreaker/target/release/starbreaker`.

Do not open or dump raw game/translation INIs, DataForge XML trees, archives or pickle cache contents into the agent context. These are data, not implementation source. Inspect code, small synthetic fixtures, metadata, counts and hashes. Authorized generation/verification scripts may process the real data without printing its text. Do not read or print `.weblate_token`, GitHub credentials, certificates or login data. Do not commit local caches, tokens or generated asset/local directories.

## Source and translation workflow

- `python update_src.py` fast-forwards the configured upstream before extraction, prepares English source and DataForge cache, and optionally commits/pushes only changed generated source files. It reads the shared configuration above. This command changes source files and may use the network; do not run it merely to validate a release or compose translations.
- `python make_sections.py` only repeats English source parsing and the sectioned Weblate source write. `General`, `Dialog` and `Placeholder` classification remains in `scini/parser.py`.
- Weblate translation work is external at `cat.galaxyhub.kr`. Label changes are currently manual; the source-update script prints the suggested query. Weblate API helpers require the local `.weblate_token` when called, but the normal extraction/Git pipeline does not read it.
- `python merge_sections.py` writes the feature-free base translation to `Data/Localization/korean_(south_korea)/global.ini`. Explicit `--features <ids...>` composes a local file at `release/local/global.ini`. Convenience flags are `--bp`, `--rep`, `--cd`, `--detail`, `--item_reward`, `--ship_en`, `--location_en`; `--all` selects every catalog entry. New IDs use `--features` without adding a CLI branch.

## Feature catalog and generation

`release/variants.json` is the schema-2 catalog. It contains a list `default_selection`, and a `variants` array whose entries require `id`, `name`, `description`, nonnegative 32-bit `prior` and `generator`. Use `description`; `descripion` is not an alias. IDs are lowercase ASCII letters/digits/underscore/hyphen, start with a letter/digit, are unique and cannot be `base`. Empty variants/default lists are valid.

The initial independent features are:

| ID | prior | generator | flags |
| --- | ---: | --- | --- |
| bp | 10 | mission | bp |
| rep | 20 | mission | rep |
| cd | 30 | mission | cd |
| detail | 40 | mission | detail |
| item_reward | 45 | mission | item_reward |
| ship_en | 50 | ship_names | — |
| location_en | 60 | location_names | — |

Default selection is `["bp", "rep", "cd", "ship_en", "location_en"]`. `[]` means base only. Do not reintroduce cumulative `standard/bp/cd/all` packs into schema 2. `item_reward` is independent of detail and is not selected by default.

`scini/feature_generators.py` registers algorithms in `GENERATORS`. Existing algorithms can serve any catalog ID; add/remove catalog entries and regenerate, without ID branches in the release generator, verifier or patcher. New algorithms require registration here. Validate unknown generators/flags before generation. Mission flag mapping is `bp → blueprint_tag, blueprints`, `rep → reputation`, `cd → cooldown`, `detail → engagement_type, mission_type, difficulty, spawns, turrets`, `item_reward → items`.

Ship-name detection and `tools/locations.txt` parsing live in the name generators, not parser postprocessing. Ship short-name exclusions, location overrides/comments and translated-only eligibility are preserved. Normalize the English suffix inside its generator; never trim or rewrite the Korean base when appending it.

Mission generators return suffixes only. Field selection gates title tags, descriptions, item rewards, blueprint notes, backfill and entity scans. Blocks own their feature-specific heading; do not repeat a generic mission-details heading. No-content blocks emit nothing. `scan_entity_dir(..., append_only=True)` returns a direct suffix for existing base keys; do not infer a suffix by slicing an augmented translation.

## APIs and composition contract

- `scini/parser.py`: `read_from_source_file(sectioned=...)`, `read_from_weblate_file()`, `write_file_for_weblate()`, `build_game_data(target_data, fallback_data)` and `write_file_for_game(target_data, fallback_data)` handle source/base output and the existing translation/fallback/spacing rules. The removed `with_english`, `bp`, `_parse_bp_file` and `write_mission_rewards_file` APIs must not be used.
- `scini/features.py` has no XML/Git/third-party dependencies. `Catalog.from_bytes`, `ordered_selection`, `read_ini_bytes`, `ini_bytes`, `compose_bytes`, `zip_ini_bytes`, `read_ini_asset_bytes`, `sha256`, `validate_manifest` and `atomic_write` are the common contract.
- INI is strict UTF-8, with an optional initial BOM and LF or CRLF input. Split physical lines on LF only and split each record at the first `=`. Preserve the entire key, including `,P`, extra equals, all value spaces, Unicode separators and literal `\n`. Reject malformed rows, duplicate keys, NUL/embedded CR and unknown base keys in suffix files. An empty suffix file is valid; an empty base is not.
- Canonical output is UTF-8 BOM + LF + final newline; a zero-entry suffix is just the BOM. Preserve base key order. Append selected suffixes sorted by `(prior, ASCII/ordinal id)`. Duplicate/unknown selected IDs fail. Selected priority ties emit a warning during final composition. Never deduplicate equal text or append to an already composed game file.
- `missions.build_mission_rewards(dataforge_dir, base_ini, mdf=None, section_title=None)` remains the DataForge entry point. Use `feature_generators` for catalog-driven releases. XML lookup caches, contract inheritance/cooldown rules and `,P` loc-reference fallback remain in the internal mission modules.

## Release preparation and checks

```bash
python make_release.py --tag 0.67.2 --game-version 4.10.2 --expected-build 4102_12839153
python verify_release.py
python compose_release.py
python -m unittest discover -s tests -v
```

The example is the 2026-10-03 PTU candidate, not a tag to reuse after publication. `--expected-build` accepts either the build number or complete `version_build`. `--output-root` creates a separate candidate while using this repository's inputs. `make_release.py` prepares one base and N suffixes, verifies staging, then replaces managed outputs. Previous generated files (including obsolete `release/variants`) are retained under ignored `release/local/backups/`. Preserve unrelated/user changes.

`verify_release.py` checks catalog/manifest IDs, paths, counts, SHA-256, source/base keys, canonical bytes, suffix subsets, matching extracted asset bytes, current input hashes, unexpected/stale generated files and empty/default/all composition. It accepts direct INI and ZIP transports. It uses metadata, not four hardcoded pack IDs. Fixture tests also verify rollback when candidate promotion fails.

`compose_release.py` reads the top-level hardcoded `SELECTED_FEATURE_IDS`, verifies the candidate and atomically writes `release/local/global.ini`. Edit that list for another combination. `--root` and `--output` are available. This script neither installs into the game nor contacts GitHub/Weblate; errors preserve the previous output.

```text
NEWTRY/
  Weblate/en/global.ini, Weblate/ko/global.ini       # raw source/translation
  Data/Localization/english/global.ini              # extracted source
  Data/Localization/english/archive/                 # ignored snapshots
  Data/Datacore/archive/<version>/libs/foundry/records/ # ignored XML cache
  Data/Datacore/.lookups/                             # derived pickle cache
  Data/Localization/korean_(south_korea)/global.ini   # base only
  release/variants.json                              # catalog
  release/base/global.ini                            # same base
  release/features/<id>.ini                          # suffixes only
  release/build-manifest.json                        # inputs/output hashes
  release/assets/                                   # ignored Release attachments
  release/local/                                    # ignored compositions/backups
```

Attach `sc-ko-<tag>-base.zip`, all `sc-ko-<tag>-<id>.ini`, `sc-ko-<tag>-variants.json` and `sc-ko-<tag>-build-manifest.json` from one verified candidate to one Release. The base ZIP contains a single `global.ini`; local `release/base/global.ini` and the game base remain uncompressed. `zip_ini_bytes` uses DEFLATE with fixed timestamp and permissions. Review the generated release-notes draft. Generation is local and does not create/push tags or publish. Preserve historical tags/assets. Deploy the compatible patcher before making the new feature release public.

Schema-2 base/feature descriptors accept the corresponding `.ini` or `.zip` asset name; the local `path` stays an INI path. `sha256` always hashes the canonical INI. ZIP descriptors additionally require `asset_sha256` for the downloaded archive, and both hashes must be checked. Existing direct INI descriptors need no new field; if supplied, their `asset_sha256` must equal `sha256`.

The patcher reads metadata from the selected release, verifies INI/ZIP files, composes locally, and creates a ZIP containing only `data/Localization/korean_(south_korea)/global.ini`. Read the sole non-directory INI in a ZIP in memory, accepting nested paths and a case-insensitive inner extension. Never extract archive paths to disk. A valid ZIP without an INI is treated exactly like a missing file: a base fails before installation; a selected feature warns and is omitted. Multiple INIs, corrupt ZIP/INI, download/hash/authentication failures are fatal. Enforce 256 MiB ZIP download and 150 MiB extracted INI limits, including streamed reads and cancellation. Local candidate verification fails for any missing attachment/inner INI. Legacy ZIP releases read `release/variants.json?ref=<selected-tag>` and permit exactly one pack; known historical assetless tags use source ZIPs. Do not fall back to master metadata or infer legacy format from broken modern assets; `base.zip` is modern-format evidence even when its metadata is missing.

Python's shared fixture is `tests/fixtures/feature-compose.json`. The C# package-free runner is `SCLauncher_dev/SCTools/SCTool_Redesigned/Tests/FeatureComposition`. Validate byte parity and meaningful download/migration failures, then build the WPF application with Windows .NET. Distinguish fake-HTTP, build and actual Windows/private-download/game-install checks in work records.
