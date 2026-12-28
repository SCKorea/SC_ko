# Translation tools

These instructions describe the current `NEWTRY` implementation so a new session can inspect, modify, and verify the toolchain without contradictions. See [../README.md](../README.md) for the project overview and [../WORKFLOW.md](../WORKFLOW.md) for the end-to-end maintainer workflow.

## Environment and data boundaries

This repository assumes **WSL (Linux)** execution. Run scripts from `NEWTRY/tools` with the repository virtual environment activated:

```bash
cd tools
source ../.venv/bin/activate
```

For a fresh setup, create `NEWTRY/.venv` from `NEWTRY` (`python3 -m venv .venv`), activate it, and install `tools/requirements.txt` (`GitPython`, `requests`, `lxml`). Do not assume `tools/venv` exists.

- `tools/sc_config.py` (tracked default; use `git update-index --skip-worktree tools/sc_config.py` locally to keep personal edits uncommitted) owns `SC_CHANNEL`, `USE_AUTOCOMMIT`, and `SKIP_DATACORE`. Preserve the user's local values; do not edit it to make a check pass. Use `make_release.py --channel <CHANNEL>` to override the channel for a single invocation.
- `tools/scini/getter.py` owns `SC_PATH` (default `/mnt/c/Games/StarCitizen`), `SC_Channel`, `STARBREAKER_BIN` (`tools/StarBreaker/target/release/starbreaker`), and `DATAFORGE_KEEP_SUBPATHS`.
- **Data boundary**: Do not open or dump raw game/translation INIs (`Data/Localization/*`, `Weblate/*`, `release/base/*`, `release/features/*`), DataForge XML trees, archives, or pickle caches into the agent context. Inspect code, small synthetic fixtures, metadata (`variants.json`, `build-manifest.json`), counts, and hashes. Authorized generation/verification scripts may process the real data without printing its text.
- **Secrets & ignored paths**: Do not read or print `tools/.weblate_token`, GitHub credentials, certificates, or login data. Do not commit local caches, tokens, `tools/sc_config.py`, `tools/external/`, `release/assets/`, `release/old_assets/`, or `release/local/`.

## Source and Weblate pipeline

- `python update_src.py`:
  - Fast-forwards the active branch's configured upstream **only when `USE_AUTOCOMMIT = True`** (`prepare_repository`).
  - Extracts English `global.ini` via StarBreaker to `Data/Localization/english/global.ini` and `archive/global_ref_<version>.ini` (returns early without updating if that version archive already exists and writes `_newer.ini`).
  - Extracts filtered DataForge XML subtrees to `Data/Datacore/archive/<version>/libs/foundry/records/` unless `SKIP_DATACORE = True` or already cached.
  - Writes sectioned `Weblate/en/global.ini` (`General`, `Dialog`, `Placeholder`) and saves spacing metadata to `tools/leading_trailing_space_info.pkl`.
  - When `USE_AUTOCOMMIT = True`, commits and pushes **only** `Weblate/en/global.ini` and `Data/Localization/english/global.ini` when their contents changed.
  - Do not run `update_src.py` merely to validate a release or compose translations.
- `python make_sections.py`: repeats English source parsing and writes sectioned `Weblate/en/global.ini` (and spacing pickle) without touching Data.p4k or Git.
- Weblate is self-hosted at `https://cat.galaxyhub.kr`. Label updates (`PTU` / `Recently Updated`) are currently manual using the search query printed by `update_src.py`. `add_weblate_label` uses `tools/.weblate_token` only when explicitly called; normal extraction/Git runs do not read it. `scini/checker.py` contains custom Weblate target checks (`SCVariableCheck`, `SCParameterCheck`).
- `python merge_sections.py`: writes the feature-free base translation to `Data/Localization/korean_(south_korea)/global.ini`. Passing `--features <ids...>`, dynamically derived convenience flags (`--<catalog_id>`, e.g. `--bp`, `--rep`, `--cd`, `--detail`, `--item_reward`, `--ship_en`, `--location_en`, `--comp`), or `--all` additionally composes a local test file at `release/local/global.ini`. New catalog IDs work with both `--features` and `--<id>` without editing `merge_sections.py`.

## Feature catalog and generation

`release/variants.json` is the schema-2 catalog (`schema_version: 2`). It defines `default_selection` (list of IDs) and `variants`, each requiring `id`, `name`, `description`, nonnegative 32-bit integer `prior`, and `generator` (plus `flags` for `mission` and `component_labels`). IDs match `[a-z0-9][a-z0-9_-]*`, are unique, and cannot be `base`. Empty `variants` and `default_selection` are valid.

Current independent features:

| ID | prior | generator | flags |
| --- | ---: | --- | --- |
| `bp` | 10 | `mission` | `bp` |
| `rep` | 20 | `mission` | `rep` |
| `cd` | 30 | `mission` | `cd` |
| `detail` | 40 | `mission` | `detail` |
| `item_reward` | 45 | `mission` | `item_reward` |
| `ship_en` | 50 | `ship_names` | — |
| `location_en` | 60 | `location_names` | — |
| `comp` | 70 | `component_labels` | `comp` |

Default selection is `["bp", "rep", "cd", "ship_en", "location_en"]`. `[]` produces the base translation only. `detail`, `item_reward`, and `comp` are independent and off by default. Do not reintroduce cumulative packs (`standard/bp/cd/all`) into schema 2.

`scini/feature_generators/` (see [scini/feature_generators/README.md](scini/feature_generators/README.md) for the quickstart guide):
- Specification & context (`base.py`): immutable `FeatureSpec` (`name`, `generate`, `requires_dataforge`, `allowed_flags`, `requires_flags`, `input_paths`, optional `validator`, `validate()`) and `GenerationContext` (shared `original`/`translated`/`dataforge_dir`/`repo_root`/`input_bytes`, `read_input()`/`read_input_text()`, per-run `get_or_compute()` cache, cached `base_ini`, and `require_dataforge()`).
- Explicit registry & orchestration (`__init__.py`): `GENERATORS` (explicitly built from `_BUILTIN_SPECS` via `build_registry()`), `validate_generators()`, `generate_features()`, `requires_dataforge()`, and `required_input_paths()`. Callers (`make_release.py`, `merge_sections.py`) query these helpers rather than hardcoding generator names.
- Modular generator implementations (each imports heavy dependencies like `lxml` lazily inside its generate function):
  - `mission.py` (`MISSION_SPEC`, `name="mission"`, `requires_dataforge=True`): maps `FIELDS` (`bp` → `blueprint_tag`, `blueprints`; `rep` → `reputation`; `cd` → `cooldown`; `detail` → `engagement_type`, `mission_type`, `difficulty`, `spawns`, `turrets`, `ace`; `item_reward` → `items`), passes both merged `context.base_ini` and `english_ini=context.original` to `scini.missions.build_mission_rewards`, and shares `PreparedMissionData` per run via `context.get_or_compute("mission:prepared", ...)`.
  - `component_labels.py` (`COMPONENT_LABELS_SPEC`, `name="component_labels"`, `requires_dataforge=True`, `flags`: `comp`): owns `build_component_labels`, `component_label_tag`, and `_SCItem`/underscore/`_short` sibling mirroring; shares pure-Python `COMPONENT_CLASSES`/regex constants from `scini/component_metadata.py` and cached `scitem_lookups` to emit append-only suffixes like `" [군용/S2/A]"`.
  - `ship_names.py` (`SHIP_NAMES_SPEC`, `name="ship_names"`): emits `" [<English>]"` suffixes for translated ship names, preserving short-name exclusions and never rewriting the Korean base.
  - `location_names.py` (`LOCATION_NAMES_SPEC`, `name="location_names"`): declares `input_paths=("tools/locations.txt",)` and reads it via `context.read_input_text()` to emit `" [<English>]"` suffixes, preserving comments, overrides, and translated-only eligibility.

### Mission enhancement internals (`scini/missions/`)

Adapted from `tools/external/smart-citizen/scripts/generate_enhancements_ini.py` (synced against `smart-citizen` v3.0.1 / `0d619d18`) while producing append-only suffixes scoped strictly to each feature's requested fields:

- Entry point: `missions.build_mission_rewards(dataforge_dir, base_ini, mdf=None, section_title=None, english_ini=None, prepared=None) -> dict[str, str]`; `feature_generators.generate_features()` calls `missions.prepare_mission_data()` once per run and reuses the shared `PreparedMissionData` across all `mission` features.
- **Loc-free XML fact caching** (`_xml_utils.py` `_LOOKUP_VERSIONS`): `scitem_lookups` (`v11`), `blueprint_pools` (`v13`), `standings` (`v3`), `factions` (`v1`), `reputation` (`v2`), `reputation_scopes` (`v1`), `contractgen_facts` (`v3`), `pu_missions_facts` (`v1`), and `legacy_missions_facts` (`v1`) cache raw XML facts under `Data/Datacore/archive/<version>/.lookups/` and resolve localized text/tags from `base_ini`/`english_ini` on each run so Weblate translation updates take effect immediately without stale pickles.
- **`bp` (`_blueprints.py`, `_entities.py`, `_contracts.py`, `_builder.py`)**:
  - `[BP]` title tag requires all variants to carry blueprints, every BP variant to have `bp_chance >= 1.0`, and no surviving BP-less `pu_missions` cargo/delivery descriptions; otherwise emits `[BP?]` when any variant awards blueprints.
  - Partial-BP chance headers and `? = ...` footnotes handle 0, 1, or multiple variant names.
  - Blueprint pools are accumulated per contract by rank label (`Rank N-M` / `Rank N`) and keyed in `mission_blueprints` by pool identity tuple (`tuple(sorted(label_uuids))`) so distinct unlabeled pools for the same title/system stay separated, sort deterministically, and disambiguate colliding headers (`<시스템>, <대표 아이템> 세트`).
  - Blueprint item names resolve via `entity_class` UUID (`CraftingProcess_Creation` via tag or `__polymorphicType`) → `displayName` → lowercased filename stem (`bp_craft_`/`bp_rewards_`/`bp_` stripped) → `item_Name_<stem>` → filename fallback with known CIG fuel-nozzle aliases (`Norfield`, `Marlin`, `Lindstrom`, `Harkin`, `RN-7s`, `Bendix`, `Torrez`, `Ezra`).
  - Component tags (`[MIL-S1-A]`, `[MIN-S0]`, `[FN]`, etc.) are parsed from `english_ini` (`Size: S?N`, `Grade:`, `Class:`, `Item Type: Fuel Nozzle`) and looked up by `entity_class` (with bare-type name fallback); combat `weapons` (except `SEntityComponentMiningLaserParams`) and typeless `[Sx-G]` tags are excluded.
- **`rep`**:
  - Scans all `reputation/rewards/` subdirectories (`missionrewards_reputation`, `factionreprewardvalues`, `guildreprewardvalues`), `reputation/scopes` (`reputationscope_guild`), and `factions/factionreputation` (faction display names), separating faction `success_xp` from guild `guild_xp` (even when guild blocks precede faction blocks) and rendering explicit negative-on-success opposing-faction penalties as `<EM4>성공 시 평판 감소:</EM4> -N (<팩션>)` instead of mislabeling them as `실패 패널티`.
  - Single-walk standings lookup yields both rank names and reputation tracks (`RepStanding_`/`RepScope_` prefix → `RepScope_<family>_Name`), rendered as `(<트랙>)` on reputation lines when distinct from the label.
  - `PointsToAward` guards `OverflowError`; zero-XP contractgen titles are logged split between dynamic `ContractResult_CalculatedReward` and static-none.
- **`cd`**:
  - Handler-level `defaultAvailability` (`hasPersonalCooldown`/`personalCooldownTime`, `abandonedCooldownTime`) with per-contract `ContractIntParam` overrides and per-description aggregation; suppresses completion cooldown for `튜토리얼`/`일회성` missions.
- **`detail`**:
  - Emits `전투 유형`, `미션 종류`, `난이도 (1-7)`, spawn breakdown (`적`/`아군`/`목표`, suppressing `알 수 없음`), `에이스 파일럿: 있음` + `[ACE]`/`[ACE?]` title tags, and `터렛` across both `pu_missions` and contractgen Phase 6.
  - Handler-level spawn and turret extraction passes `exclude_within=("CareerContract", "Contract")` so intro/sibling contract rosters never leak onto unrelated contracts.
  - Spawn counts accept whole floats (`"4.0"`) and log warnings on malformed values instead of crashing.
  - Single-pass `_scan_pu_missions` suppresses `SPAWN_HOSTILE` on shared `pu_missions` descriptions with conflicting hostile rosters while preserving consistent buckets.
- **`item_reward`**:
  - Extracts `ContractResult_Item` and `ItemAwardEntityClass`; sub-contracts inherit both parent blueprint pools and item rewards.
- **Contractgen safety (`_contracts.py`, `_builder.py`)**:
  - Inherits handler-level `<contractParams>` `Title`/`Description` fallbacks when a contract omits its own, scans `<introContracts><Contract>` under `ContractGeneratorHandler_Career` and `ContractGeneratorHandler_LinearSeries`, and resolves bare XML loc keys to `,P` placeholder keys present in `base_ini` via `resolve_base_key`.
  - Skips `notForRelease="1"` on both handlers and individual contracts.
  - Skips `desc_key == title_key` collisions so description blocks never overwrite title tags.
  - `_extract_system` handles dual-system (`Nyx/Stanton`) and intra-system `Region<X>` tokens.
  - Per-contract `try/except` commits blueprints/items only after variant creation and raises `ContractScanFailed` if skipped contracts exceed built contracts.
- **Suffix contract**: Mission blocks own their feature-specific heading (`section_title`), never repeat a generic mission-details heading, emit nothing when empty, and only return keys present in `base_ini`. `scan_entity_dir(..., append_only=True)` returns direct suffixes for existing base keys.

## Core APIs and composition contract

- `scini/parser.py`: `read_from_source_file(sectioned=...)`, `read_from_weblate_file()`, `write_file_for_weblate()`, `build_game_data(target_data, fallback_data)`, and `write_file_for_game(target_data, fallback_data)`.
- `scini/features.py`: zero XML/Git/third-party dependencies. Exposes `Catalog`, `Feature`, `ordered_selection`, `read_ini_bytes`, `ini_bytes`, `compose_bytes`, `zip_ini_bytes`, `read_ini_asset_bytes`, `sha256`, `validate_tag`, `validate_manifest`, and `atomic_write`.
- INI rules: strict UTF-8 (optional BOM, LF or CRLF input), split on LF only and partition on the first `=`, preserve entire key (including `,P`), extra `=`, all value spaces, Unicode separators, and literal `\n`. Reject malformed rows, duplicate keys, NUL/embedded CR, empty base INI, and unknown base keys in suffix files. Empty suffix files are valid.
- Canonical output: UTF-8 BOM + LF + trailing newline (empty suffix is BOM only). Base key order is preserved. Selected suffixes are appended in `(prior, ASCII id)` order; duplicate/unknown IDs fail; priority ties warn during final composition.

## Release preparation and verification

```bash
cd tools
source ../.venv/bin/activate

python make_release.py --tag <tag> --game-version <major.minor.patch> --expected-build <build>
python verify_release.py
python compose_release.py
python -m unittest discover -s tests -v
```

- `make_release.py` rejects tags already in Git, supports 3-, 4-, or 5-digit `raw_version` auto-parsing (`500` → `5.0.0`, `4102` → `4.10.2`), verifies staging before atomic promotion, moves any previous `release/assets/` to `release/old_assets/` (replacing any prior `release/old_assets/`), and backs up other replaced outputs (including legacy `release/variants`) under `release/local/backups/`. Generation is strictly local and never creates/pushes tags or publishes releases.
- `verify_release.py` checks catalog/manifest schemas, paths, entry counts, SHA-256 of canonical INIs and transport archives (`asset_sha256`), source/base key parity, canonical bytes, suffix subsets, stale/missing generated files or assets, current input hashes, and `()` / `default_selection` / all-feature compositions.
- `compose_release.py` uses its top-level `SELECTED_FEATURE_IDS` list, verifies the candidate (`check_inputs=False`), and atomically writes `release/local/global.ini` (preserving previous output on error).
- Unit test suite (`tools/tests/`): `test_feature_architecture.py` (`FeatureSpec`, explicit registry, decoupled requirements/inputs/CLI), `test_features.py` (shared Python/C# fixture `tests/fixtures/feature-compose.json` + feature & mission generation), `test_release_format.py` (packaging, ZIP/INI transport, verification, rollback), `test_prepare_release_assets.py` (CI asset reconstruction), `test_update_src_git.py` (fast-forward & change-only commit/push).

## Repository layout

```text
NEWTRY/
  README.md                                         # project overview & release contract
  WORKFLOW.md                                       # maintainer end-to-end workflow
  Weblate/en/global.ini, Weblate/ko/global.ini      # sectioned Weblate source & Korean translation
  Data/Localization/english/global.ini              # extracted English source
  Data/Localization/english/archive/                # ignored build snapshots
  Data/Datacore/archive/<version>/
    libs/foundry/records/                           # ignored filtered DataForge XML cache
    .lookups/                                       # ignored loc-free XML fact pickle cache
  Data/Localization/korean_(south_korea)/global.ini # base translation only
  release/variants.json                             # schema-2 feature catalog
  release/base/global.ini                           # candidate base translation
  release/features/<id>.ini                         # independent feature suffixes
  release/build-manifest.json                       # metadata, input & output checksums
  release/assets/                                   # ignored GitHub Release attachments
  release/old_assets/                               # ignored previous release/assets snapshot for comparison
  release/local/                                    # ignored local compositions & backups
  tools/
    AGENTS.md                                       # this file
    sc_config.py                                    # tracked default channel/autocommit/datacore config (skip-worktree locally)
    update_src.py, make_sections.py, merge_sections.py
    make_release.py, verify_release.py, compose_release.py
    scini/                                          # getter, parser, checker, features, component_metadata, feature_generators/, missions/
    tests/                                          # unittest suite & shared compose fixture
    external/smart-citizen/                         # ignored upstream reference checkout
```

## Patcher and Release transport contract

Attach `sc-ko-<tag>-base.zip`, all `sc-ko-<tag>-<id>.ini`, `sc-ko-<tag>-variants.json`, and `sc-ko-<tag>-build-manifest.json` from one verified candidate to one GitHub Release. `zip_ini_bytes` produces deterministic DEFLATE ZIPs containing a single `global.ini`. Schema-2 descriptors accept `.ini` or `.zip` for base and features: `path` stays an INI path, `sha256` hashes the canonical INI, and `.zip` descriptors require `asset_sha256` for the archive bytes (for direct `.ini`, `asset_sha256` is optional and must match `sha256` if present).

The patcher reads release metadata, verifies INI/ZIP transports in memory (single non-directory `.ini`, case-insensitive, 256 MiB ZIP / 150 MiB INI limits, never extracts archive paths to disk), composes locally, and packages only `data/Localization/korean_(south_korea)/global.ini`. A valid ZIP without an INI is treated as a missing file (fatal for base; warn and omit for a selected feature). Multiple INIs, corrupt archives/INIs, hash mismatches, or auth/network errors fail before installation. Never fall back to `master` metadata or infer legacy format from broken modern assets.
