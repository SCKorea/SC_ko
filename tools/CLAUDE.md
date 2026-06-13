# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

This is a toolset for the SCKorea Weblate localization project — extracting, processing, and publishing Korean translations of Star Citizen's `global.ini` localization file. Scripts run from the `tools/` directory (this repo root) and operate on sibling directories: `../Data/Localization/` (game files) and `../Weblate/` (translation files).

## Setup

```bash
# Activate the virtual environment (always required)
source venv/bin/activate

# Install dependencies (if needed)
pip install -r requirements.txt
```

The `.weblate_token` file in the repo root holds the Weblate API token. It must exist for `update_src.py`.

## Key Scripts and Their Role

**Source update pipeline** (run in order when a new SC patch releases):

1. `python update_src.py` — Extracts `global.ini` from the game's `Data.p4k` archive via `unp4k`, writes source strings to `../Weblate/en/global.ini`, and generates a git commit message. Also extracts DataForge entity XMLs (via `unforge.cli.exe` → `../Data/Datacore/`). Set `sc_channel` and `use_autocommit` at the top of the file.


**Translation export pipeline** (run when building a game-ready Korean file):

2. `python merge_sections.py` — Reads the Weblate Korean translation (`../Weblate/ko/global.ini`) and English source, then writes `../Data/Localization/korean_(south_korea)/global.ini` for use in-game. Uses `leading_trailing_space_info.pkl` to restore original spacing. Pass `with_english=True` in the function call to append English names in brackets for ships/locations.

   **Mission reward enhancement flags** (combine freely; without any flag, no patches are applied):
   - `--bp` — blueprint reward tags (`[BP]`) and blueprint lists (`blueprint_tag` + `blueprints`)
   - `--rep` — reputation XP tags and lines (`reputation`)
   - `--detail` — engagement type, mission type, difficulty, spawns, turrets
   - `--all` — all eight fields at once
   - Default (when flags are given): the `build_mission_rewards` function defaults to `["blueprint_tag", "reputation", "blueprints"]` when no `mdf` is passed. The legacy equivalent is `--bp --rep`.
   - Flags are mapped to an `mdf` list in `merge_sections.py` and threaded through `write_mission_rewards_file` → `build_mission_rewards` → `MissionTextBuilder`.

**Utilities:**

- `python sanitize_original.py` — Removes untranslated (identical to English source) strings from the Korean Weblate file, outputting `global_out.ini`.
- `for_smartcat-make_tbx_from_xls.py` — One-off script to convert an Excel glossary export from Smartcat into TBX format.
- `pretranslate/ollama-pretranslate.py` — Stub for Ollama-based pre-translation (incomplete).

## Architecture

### `scini/` package

The core library. All scripts above import from it.

- **`getter.py`** — Extracts raw data from `Data.p4k` using bundled binaries in `unp4k/win_release/`. Handles WSL↔Windows path conversion.
  - `get_global(sc_channel)` — extracts `global.ini` from p4k. Archives versioned snapshots, copies to active location.
  - `get_datacore(sc_channel)` —  using `get_datacore_raw` and `unforge_datacore`, make filtered cache at `DATAFORGE_PATH/archive/<version>/`. Skips if version directory already exists.
  - `get_datacore_raw(sc_channel, out_dir)` — extracts DataForge entity XMLs: `unp4k.exe .dcb` at `DATAFORGE_PATH/extracted`
  - `unforge_datacore(dcb_path)` — use `unforge.cli.exe` to extract dcb file to xml 
  - `is_datacore_processed(sc_channel)` — datacore version check.
  - `DATAFORGE_PATH` / `DATAFORGE_KEEP_SUBPATHS` — cache location and subtree filter.
- **`parser.py`** — Reads/writes `.ini` files and orchestrates BP generation. Key functions:
  - `read_from_source_file()` — parses `global.ini`, splits into `General`/`Dialog`/`Placeholder` sections, saves spacing metadata
  - `read_from_weblate_file()` — reads the translated Weblate `.ini`
  - `write_file_for_weblate()` — writes the sectioned source for Weblate ingestion
  - `write_file_for_game(bp=...)` — merges Korean + English fallbacks for game use; `bp` accepts a path to `mission_rewards_enhancements.ini` (or a pre-parsed dict) whose **appendixes are appended** to the translated text (not overwritten). Restores leading/trailing spaces, optionally appends `[English]` labels. Untranslated keys get the appendix appended to the English fallback.
  - `write_mission_rewards_file(dataforge_dir, original_data, translated_data, output_path, mdf)` — merges Korean over English as base text, calls `missions.build_mission_rewards()`, writes flat `key=value` INI, returns patches dict. *mdf* is an optional list of field names (e.g. `["blueprint_tag", "blueprints", "reputation"]`) controlling which enhancement fields appear; defaults to `["blueprint_tag", "reputation", "blueprints"]`.
  - `_parse_bp_file(path)` — reads a BP INI file into a dict
  - `BP_INI_PATH` — default path (`../Data/Localization/mission_rewards_enhancements.ini`)
- **`missions/`** package — Mission-reward enhancement generator (adapted from external/smart-citizen). No external dependencies beyond `lxml`. Public API through `__init__.py`:
  - `build_mission_rewards(dataforge_dir, base_ini, mdf=None) -> dict` — returns `{loc_key: augmented_text}` patches. Reads DataForge XMLs, builds lookups (scitem, reputation, standings, blueprint pools), scans contract generators, augments mission titles with `[BP]`/`[N XP]` tags and descriptions with `MISSION DETAILS`/`POTENTIAL BLUEPRINTS`/`ITEM REWARDS` sections. *mdf* is an optional list of field names controlling which enhancements appear; defaults to `["blueprint_tag", "reputation", "blueprints"]`.
  - `append_enhancements(existing_value, enhancements_block, separator=...) -> str` — append enhancement blocks to existing text, stripping old markers
  - Internal modules (all `_`-prefixed, not for external use):
    - `_xml_utils.py` — Generic XML helpers (`find_el`, `loc_key`, `is_sentinel_loc_ref`, etc.) and pickle-cached lookup infrastructure (`cached_lookup`, `build_xml_path_index`). `is_sentinel_loc_ref` uses `_SENTINEL_LOC_KEYS` frozenset (8 CIG LOC_* sentinels) + `_SENTINEL_EXTRA` frozenset (observed non-LOC sentinels like `@Test`, `@default`, `@null`, etc.), with `lstrip("@")` so both `@LOC_UNINITIALIZED` and bare `LOC_UNINITIALIZED` are rejected.
    - `_spawns.py` — Spawn classification (80+ keyword table), counting, formatting, turret extraction
    - `_entities.py` — `scan_entity_dir` (generic entity XML → enhancement scanner), `build_scitem_lookups` (with `_resolve_key` helper for `,P` two-level loc-key fallback), `component_name_tag`
    - `_mission_xml.py` — Mission-specific XML analysis: `enhancements_mission`, difficulty/XP/flags/engagement extraction
    - `_blueprints.py` — Blueprint pool resolution (`build_blueprint_pool_lookup`). Accepts `loc` (base_ini) for `,P`-aware loc-key resolution. Name chain: UUID→entity_class→displayName→filename-stem→`item_Name_<stem>` loc key→`_name_from_blueprint_filename`.
    - `_contracts.py` — Contract generator scanning with `MissionVariant` dataclass. Key structural details (deviations from mission entity XML conventions):
      • **XP**: `ContractResult_LegacyReputation` → child element `contractResultReputationAmounts` (reward UUID; positive=success, negative=failure), with `ContractResult_ScenarioProgress` → `PointsToAward` fallback.
      • **Flags**: Chain/Unique come from **handler-level** elements (`defaultAvailability/onceOnly`, `ContractPrerequisite_CompletedContractTags`), not from contract attributes. Starter detected via `debugName` "Intro".
      • **Templates**: Resolved via `template` attribute (not `templateReference`); produces `(title_key, desc_key)` tuples from `LocID` children, filling EITHER missing key.
      • **Rank name**: Resolved from `minStanding` (a standing UUID) via `standings_lookup`.
      • **Sub-contracts**: Inherit parent XP/flags/spawns/difficulty/BP data, including blueprint pool entries.
      • **Sentinel filtering**: `LOC_UNINITIALIZED` / `LOC_EMPTY` etc. rejected for title/desc keys.
    - `_builder.py` — `build_mission_rewards` orchestrator (phases: index → lookups → pools → contracts → missions → augment → backfill). Contains `MissionTextBuilder` class (one method per text section: `build_title`, `build_description`, `build_blueprint_section`, `build_details_section`, `build_items_section`, etc.), `_MissionContext` and `AggregatedVariantData` dataclasses (pre-computed state for the builder), and helpers `_build_mission_context()` + `_aggregate_variant_data()`.
- **`checker.py`** — Django/Weblate check classes deployed to the Weblate server to validate SC-specific variable and parameter formats.

### BP feature — mission reward enhancements

When enabled, mission title and description keys in the game `global.ini` are augmented with gameplay metadata derived from DataForge entity XMLs:

- **Titles** get inline tags: `<EM4>[BP]</EM4>` (blueprint rewards available), `<EM4>[N Rep]</EM4>` (XP range)
- **Descriptions** get appended sections: Engagement Type, Mission Type (Chain/Starter/Unique), Difficulty, Hostiles/Friendlies/Objectives, Turrets, Reputation XP, Blueprint Reward chance, plus a `POTENTIAL BLUEPRINTS` bullet list per-system/rank-tier

**Workflow:**
1. `update_src.py` runs → extracts DataForge XMLs
2. `merge_sections.py --bp --rep` (or with `--detail` / `--all`) generates BP INI and patches the game output

### Directory layout (relative to `tools/`)

NEVER ATTEMPTS READ those files and their files at directories. they don't have codes and provides the raw texts for the codes.

```
../Data/Localization/english/global.ini               # Game source (English)
../Data/Localization/english/archive/                 # Versioned source snapshots
../Data/Localization/korean_(south_korea)/            # Output for game
../Data/Localization/mission_rewards_enhancements.ini # BP patch file (pre-generated by update_src.py)
../Data/Datacore/archive/<version>/libs/foundry/records/            # Cached DataForge entity XMLs
../Data/Datacore/.lookups/                            # Pickle-cached derived lookups
../Weblate/en/global.ini                              # Source for Weblate (sectioned)
../Weblate/ko/global.ini                              # Korean translations from Weblate
```

### Section classification rules (`parser.py`)

- **Placeholder**: key ends with `,P`, value starts with `@`, or value contains any `EXCLUDE_KEYWORDS`
- **Dialog**: key starts with `PH_PU_`, `PU_`, `Dlg_SC_`, `SC_ac_`, or `SC_lz_`
- **General**: everything else

### `locations.txt`

List of in-game location keys whose English names should appear in brackets in the Korean output. Lines with `key=value` override the English; plain lines use the source value; lines starting with `#` are comments.

### `unp4k/`

Submodule/copy of the [unp4k](https://github.com/dolkensp/unp4k) tool. The compiled Windows binaries (`win_release/unp4k.exe`, `win_release/unforge.cli.exe`) are invoked via `subprocess` from WSL with Windows-format paths.

### Rust stubs

`rust_make_sections/` and `rust_merge_sections/` are placeholder Rust rewrites of the Python scripts — currently only contain `Hello, world!` and are not used.


### future plans for ai aided pre-translation

This directory is not used currently. don't refer them.

- pretranslate/