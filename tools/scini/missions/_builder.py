"""Top-level orchestrator for mission reward enhancement generation.

``build_mission_rewards(dataforge_dir, base_ini) -> dict`` is the single
public entry point.  It phases the work into:

1. **Index**      — XML path index
2. **Lookups**    — scitem, reputation, standings
3. **Pools**      — Blueprint reward pools
4. **Contracts**  — Scan contract generators
5. **Missions**   — Scan pu_missions & legacy mission XMLs
6. **Augment**    — Build title/description patches
7. **Backfill**   — Add XP tags to pu-only missions
"""

import logging
import re
from pathlib import Path

from lxml import etree as ET

from . import _xml_utils as X
from . import _entities as ent
from . import _spawns as spawns
from . import _mission_xml as mxml
from . import _blueprints as bpools
from . import _contracts as contracts

logger = logging.getLogger(__name__)

# ── Feature gate ───────────────────────────────────────────────────────────────
# Fields to show in mission enhancement output. Comment/uncomment to tune.
# Full set: ["blueprint_tag", "engagement_type", "mission_type", "difficulty",
#            "spawns", "turrets", "reputation", "blueprints"]

_MDF = ["blueprint_tag", "reputation", "blueprints"]

# ── Short aliases for commonly-accessed config ─────────────────────────────────

_MH_EM = mxml._DEFAULT_MISSION_HEADER_EM_TAG
_HDR_DETAILS = mxml._DEFAULT_MISSION_HEADERS["details"]
_HDR_BLUEPRINTS = mxml._DEFAULT_MISSION_HEADERS["blueprints"]
_HDR_ITEMS = mxml._DEFAULT_MISSION_HEADERS["items"]
_REP_LABEL = mxml._DEFAULT_REP_XP_LABEL


# ────────────────────────────────────────────────────────────────────────────────
# Phase helpers
# ────────────────────────────────────────────────────────────────────────────────

def _build_reputation_lookup(rep_rewards_dir: Path) -> dict[str, int]:
    out: dict[str, int] = {}
    if not rep_rewards_dir.exists():
        return out
    for xml_file in rep_rewards_dir.rglob("*.xml"):
        try:
            root = ET.parse(xml_file).getroot()
            uuid = root.get("__ref")
            rep_amount = root.get("reputationAmount")
            if uuid and rep_amount:
                try:
                    out[uuid] = int(float(rep_amount))
                except (ValueError, TypeError):
                    pass
        except ET.ParseError:
            continue
    return out


def _build_standings_lookup(standings_dir: Path, base_ini: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    if not standings_dir.exists():
        return out
    for xml_file in standings_dir.rglob("*.xml"):
        try:
            root = ET.parse(xml_file).getroot()
            uuid = root.get("__ref")
            display_name = root.get("displayName", "")
            if uuid and display_name.startswith("@"):
                loc_key = display_name.lstrip("@")
                resolved = base_ini.get(loc_key, "")
                if resolved:
                    out[uuid] = resolved
        except ET.ParseError:
            continue
    return out


def _collect_pu_title_info(pu_missions_dir: Path, records: Path,
                           xml_path_index: dict,
                           reputation_lookup: dict[str, int]) -> tuple:
    """Single pass over pu_missions XMLs — collects title→desc mapping,
    cargo/delivery descs, and title→XP for backfill, all in one walk.
    """
    _pu_files: list[Path] = (
        X.index_rglob(xml_path_index, pu_missions_dir, records)
        if pu_missions_dir.exists()
        else []
    )
    pu_title_to_descs: dict[str, set[str]] = {}
    pu_cargo_delivery_descs: set[str] = set()
    pu_title_xps: dict[str, list[int]] = {}

    for xml_file in _pu_files:
        try:
            root = ET.parse(xml_file).getroot()
            title_attr = root.get("title", "")
            desc_attr = root.get("description", "")
            if not title_attr.startswith("@") or not desc_attr.startswith("@"):
                continue
            if X.is_sentinel_loc_ref(title_attr) or X.is_sentinel_loc_ref(desc_attr):
                continue
            title_key = title_attr.lstrip("@")
            desc_key = desc_attr.lstrip("@")
            pu_title_to_descs.setdefault(title_key, set()).add(desc_key)
            _parts = xml_file.parts
            _i = _parts.index("pu_missions") if "pu_missions" in _parts else -1
            if _i >= 0 and _i + 1 < len(_parts) and _parts[_i + 1] in ("cargo", "delivery"):
                pu_cargo_delivery_descs.add(desc_key)
            # XP gathering (for backfill)
            xp = mxml.extract_mission_xp(root, reputation_lookup)
            if xp > 0:
                pu_title_xps.setdefault(title_key, []).append(xp)
        except (ET.ParseError, Exception):
            continue

    return pu_title_to_descs, pu_cargo_delivery_descs, pu_title_xps


# ────────────────────────────────────────────────────────────────────────────────
# Main entry point
# ────────────────────────────────────────────────────────────────────────────────

def build_mission_rewards(dataforge_dir: Path, base_ini: dict) -> dict:
    """Return {loc_key: augmented_text} patches for mission titles and descriptions.

    Reads DataForge entity XMLs from *dataforge_dir*/libs/foundry/records/.
    *base_ini* is the flat English source dict (key → text).
    """
    records = dataforge_dir / "libs" / "foundry" / "records"
    if not records.exists():
        raise FileNotFoundError(
            f"DataForge records not found at {records}. "
            f"Run get_datacore() first."
        )

    # ── Phase 1: XML path index ────────────────────────────────────────────
    print("Building XML path index...")
    xml_path_index = X.cached_lookup(
        dataforge_dir, "xml_path_index",
        lambda: X.build_xml_path_index(records),
    )
    print(f"  {sum(len(v) for v in xml_path_index.values()):,} files across "
          f"{len(xml_path_index):,} dirs")

    # ── Phase 2: Lookups ───────────────────────────────────────────────────
    print("Building scitem lookups...")
    mag_lookup, entity_names, entity_names_by_filename, entity_name_tags = \
        X.cached_lookup(
            dataforge_dir, "scitem_lookups",
            lambda: ent.build_scitem_lookups(
                records / "entities" / "scitem", base_ini,
                xml_path_index=xml_path_index, records_dir=records,
                tag_config=None,
            ),
        )
    print(f"  Entity names: {len(entity_names)}, "
          f"filename fallback: {len(entity_names_by_filename)}, "
          f"name-tags: {len(entity_name_tags)}")

    print("Building reputation lookup...")
    rep_rewards_dir = records / "reputation" / "rewards" / "missionrewards_reputation"
    reputation_lookup = X.cached_lookup(
        dataforge_dir, "reputation",
        lambda: _build_reputation_lookup(rep_rewards_dir),
    )
    print(f"  {len(reputation_lookup)} reputation reward definitions")

    print("Building standings lookup...")
    standings_dir = records / "reputation" / "standings"
    standings_lookup = X.cached_lookup(
        dataforge_dir, "standings",
        lambda: _build_standings_lookup(standings_dir, base_ini),
    )
    print(f"  {len(standings_lookup)} reputation standing definitions")

    # ── Phase 3: Blueprint pools ───────────────────────────────────────────
    pool_dir = records / "crafting" / "blueprintrewards"
    bp_dir   = records / "crafting" / "blueprints" / "crafting"
    logger.info(f"Blueprint dirs: pool_dir={pool_dir} (exists={pool_dir.exists()}), bp_dir={bp_dir} (exists={bp_dir.exists()})")
    blueprint_pools, pool_names = X.cached_lookup(
        dataforge_dir, "blueprint_pools",
        lambda: bpools.build_blueprint_pool_lookup(
            pool_dir, bp_dir, entity_names,
            entity_names_by_filename=entity_names_by_filename,
            entity_name_tags=entity_name_tags,
            name_tag_placement="append",
        ),
    )
    logger.info(f"Blueprint pools built: {len(blueprint_pools)} pools, {len(pool_names)} pool names")
    for pool_uuid, pool_data in blueprint_pools.items():
        total_items = sum(len(items) for items in pool_data.values())
        logger.info(f"  Pool {pool_uuid} ({pool_names.get(pool_uuid, 'unknown')}): {len(pool_data)} labels, {total_items} total items")

    # ── Phase 4: Contract generators ───────────────────────────────────────
    contractgen_dir = records / "contracts" / "contractgenerator"
    logger.info(f"Contract generator dir: {contractgen_dir} (exists={contractgen_dir.exists()})")
    contractgen_missions, mission_blueprints, mission_bp_chance, mission_items = \
        contracts.scan_contract_generators(
            contractgen_dir, reputation_lookup, blueprint_pools, entity_names,
            xml_path_index=xml_path_index, records_dir=records,
            pool_names=pool_names, standings_lookup=standings_lookup,
        )
    logger.info(f"Processed {len(contractgen_missions)} contract generator mission variants")
    logger.info(f"Mission blueprints: {len(mission_blueprints)} titles with blueprints")
    for title_key, systems in list(mission_blueprints.items())[:5]:
        for sys_name, labels in systems.items():
            total = sum(len(items) for items in labels.values())
            logger.info(f"  {title_key} @ {sys_name}: {total} blueprint items across {len(labels)} pools")

    # ── Phase 5: Mission entity scanning ───────────────────────────────────
    print("Generating mission reward enhancements...")
    out: dict[str, str] = {}

    def _show(field: str) -> bool:
        return True if field in _MDF else False

    mission_sep = f"\\n\\n<{_MH_EM}>{_HDR_DETAILS}</{_MH_EM}>\\n"

    pu_missions_dir = records / "missionbroker" / "pu_missions"
    if pu_missions_dir.exists():
        out.update(ent.scan_entity_dir(
            pu_missions_dir,
            lambda root: mxml.enhancements_mission(root, reputation_lookup, rep_xp_label=_REP_LABEL, show_fn=_show),
            loc=base_ini, loc_key_fn=mxml.mission_loc_key,
            separator=mission_sep, capture_all=True,
            xml_path_index=xml_path_index, records_dir=records,
        ))

    # Scan legacy mission directories
    for mission_dir in [
        records / "entities" / "missions",
        records / "entities" / "contracts",
        records / "entities" / "jobterminal",
    ]:
        if mission_dir.exists():
            out.update(ent.scan_entity_dir(
                mission_dir,
                lambda root: mxml.enhancements_mission(root, reputation_lookup, rep_xp_label=_REP_LABEL, show_fn=_show),
                loc=base_ini, separator=mission_sep, capture_all=True,
                xml_path_index=xml_path_index, records_dir=records,
            ))

    logger.info(f"Finished missions scan ({len(out)} entries)")

    # ── Phase 6: Augment titles + descriptions from contractgen data ───────
    # Single-pass pu_missions collection (title→desc, cargo/delivery, XP)
    pu_title_to_descs, pu_cargo_delivery_descs, pu_title_xps = \
        _collect_pu_title_info(pu_missions_dir, records, xml_path_index, reputation_lookup)

    mission_titles_augmented = 0

    for title_key, variants in contractgen_missions.items():
        base_title = base_ini.get(title_key) or base_ini.get(title_key + ",P")
        # ,P placeholder keys: only proceed if there's actual text available
        if title_key.endswith(',P') and base_title is None:
            continue
        is_discovered_title = not base_title
        if is_discovered_title:
            base_title = X.humanize_key(title_key)

        # Unique XP tiers for this title
        seen_tiers: list[tuple[int, int, str]] = []
        for v in variants:
            tier = (v.success_xp, v.failure_xp, v.rank_name)
            if tier not in seen_tiers:
                seen_tiers.append(tier)

        unique_xp = sorted(set(sxp for sxp, _, _ in seen_tiers))
        has_blueprints = title_key in mission_blueprints
        _bp_variants = [v.has_bp for v in variants]
        _all_have_bp = has_blueprints and all(_bp_variants)

        _cg_desc_keys = {v.desc_key for v in variants if v.desc_key}
        _surviving_no_bp_cargo = bool(
            (pu_cargo_delivery_descs & pu_title_to_descs.get(title_key, set()))
            - _cg_desc_keys
        )

        desc_bucket_has_bp: dict[str, bool] = {}
        desc_bucket_count: dict[str, int] = {}
        for v in variants:
            dk = v.desc_key
            if not dk:
                continue
            desc_bucket_has_bp[dk] = desc_bucket_has_bp.get(dk, False) or v.has_bp
            desc_bucket_count[dk] = desc_bucket_count.get(dk, 0) + 1
        _total_bucketed = sum(desc_bucket_count.values())
        _any_variant_has_bp = any(_bp_variants)
        _has_dominant_no_bp_bucket = _total_bucketed > 0 and any(
            not desc_bucket_has_bp[dk]
            and desc_bucket_count[dk] / _total_bucketed > 0.5
            for dk in desc_bucket_has_bp
        )
        _bp_partial = (
            has_blueprints and _any_variant_has_bp and not _has_dominant_no_bp_bucket
        )

        # Augment title
        augmented_title = base_title
        if _show("blueprint_tag"):
            if _all_have_bp and not _surviving_no_bp_cargo:
                augmented_title += " <EM4>[BP]</EM4>"
            elif _bp_partial or (_all_have_bp and _surviving_no_bp_cargo):
                augmented_title += " <EM4>[BP?]</EM4>"
        nonzero_xp = [x for x in unique_xp if x > 0]
        if len(nonzero_xp) == 1:
            augmented_title += f" <EM4>[{nonzero_xp[0]:,} {_REP_LABEL}]</EM4>"
        elif len(nonzero_xp) > 1:
            augmented_title += f" <EM4>[{min(nonzero_xp):,}-{max(nonzero_xp):,} {_REP_LABEL}]</EM4>"
        if augmented_title != base_title:
            out[title_key] = augmented_title
            mission_titles_augmented += 1

        # Unique description keys
        unique_desc_keys: list[str] = []
        for v in variants:
            dk = v.desc_key
            if dk and dk not in unique_desc_keys:
                unique_desc_keys.append(dk)

        for desc_key in unique_desc_keys:
            base_desc = base_ini.get(desc_key)
            # ,P placeholder keys: only proceed if there's actual text available
            if desc_key.endswith(',P') and base_desc is None:
                continue
            desc_variants = [v for v in variants if v.desc_key == desc_key]
            base_desc = base_ini.get(desc_key) or base_ini.get(desc_key + ",P")
            if base_desc is None:
                contract_debug = next(
                    (v.bp_variant_name for v in desc_variants if v.bp_variant_name), ""
                )
                if contract_debug:
                    base_desc = X.humanize_key(contract_debug)
                else:
                    base_desc = X.humanize_key(desc_key)

            # Aggregate variant data
            all_flags: list[str] = []
            agg_spawns = spawns.empty_spawn_breakdown()
            all_difficulties: list[str] = []
            bp_variant_names: list[str] = []
            all_variants_have_bp = True
            any_variant_has_bp = False
            variant_bp_chance = 0.0
            desc_seen_tiers: list[tuple[int, int, str]] = []

            for v in desc_variants:
                for f in v.flags:
                    if f not in all_flags:
                        all_flags.append(f)
                spawns.merge_spawn_breakdowns_max(agg_spawns, v.spawn_counts)
                if v.difficulty and v.difficulty not in all_difficulties:
                    all_difficulties.append(v.difficulty)
                if v.has_bp:
                    any_variant_has_bp = True
                    variant_bp_chance = max(variant_bp_chance, v.bp_chance)
                    short_name = contracts.variant_label_short(v.bp_variant_name)
                    if short_name and short_name not in bp_variant_names:
                        bp_variant_names.append(short_name)
                else:
                    all_variants_have_bp = False
                tier = (v.success_xp, v.failure_xp, v.rank_name)
                if tier not in desc_seen_tiers:
                    desc_seen_tiers.append(tier)

            # Build description sections
            details_lines = []
            if _show("mission_type"):
                details_lines.append(f"<EM4>미션 종류 :</EM4> {', '.join(all_flags) if all_flags else '일반'}")
            if _show("difficulty") and all_difficulties:
                details_lines.append(f"<EM4>난이도 (1-7):</EM4> {all_difficulties[0]}")
            if _show("spawns"):
                details_lines.extend(spawns.format_spawn_lines(agg_spawns))
            nonzero_tiers = [(s, f, rn) for s, f, rn in desc_seen_tiers if s > 0]
            if _show("reputation"):
                if len(nonzero_tiers) == 1:
                    sxp, fxp, rn = nonzero_tiers[0]
                    details_lines.append(mxml.rep_reward_line(rn, f"+{sxp:,}", _REP_LABEL))
                    if fxp < 0:
                        details_lines.append(
                            mxml.rep_reward_line("실패 패널티", f"{fxp:,}", _REP_LABEL)
                        )
                elif len(nonzero_tiers) > 1:
                    for i, (sxp, fxp, rn) in enumerate(sorted(nonzero_tiers, key=lambda t: t[0]), 1):
                        line = mxml.rep_reward_line(rn if rn else f"Tier {i}", f"+{sxp:,}", _REP_LABEL)
                        if fxp < 0:
                            line += f" (실패: {fxp:,})"
                        details_lines.append(line)

            sections: list[str] = [base_desc]
            if any_variant_has_bp and has_blueprints and _show("blueprints"):
                chance_pct = int(variant_bp_chance * 100)
                if all_variants_have_bp:
                    bp_header = (
                        f"<EM4>청사진 확률:</EM4> {chance_pct}%"
                        if chance_pct < 100 else "<EM4>청사진 확률:</EM4> 확정"
                    )
                elif len(bp_variant_names) > 1:
                    variant_note = ", ".join(bp_variant_names)
                    bp_header = f"<EM4>청사진 확률:</EM4> {chance_pct}% ({variant_note} 한정)"
                else:
                    bp_header = ""

                if bp_header:
                    details_lines.append(bp_header)

                pools_by_system = mission_blueprints.get(title_key, {})
                desc_systems = {v.system_name for v in desc_variants if v.has_bp}
                desc_pools = {s: by_label for s, by_label in pools_by_system.items() if s in desc_systems}
                if not desc_pools:
                    desc_pools = pools_by_system
                unique_fps: dict = {}
                for sys_name, by_label in desc_pools.items():
                    for pool_label, items in by_label.items():
                        fp = tuple(items)
                        unique_fps.setdefault(fp, []).append((sys_name, pool_label))
                bp_body_parts: list[str] = []
                if len(unique_fps) == 1:
                    items = list(next(iter(unique_fps)))
                    only_keys = next(iter(unique_fps.values()))
                    only_labels = sorted({l for _, l in only_keys if l})
                    if only_labels:
                        only_systems = sorted({s for s, _ in only_keys})
                        header = f"{', '.join(only_systems)}, {', '.join(only_labels)}"
                        bp_body_parts.append(
                            f"<EM4>[{header}]</EM4>\\n" + "\\n".join(f"- {name}" for name in items)
                        )
                    else:
                        bp_body_parts.append("\\n".join(f"- {name}" for name in items))
                else:
                    for fp, keys in sorted(unique_fps.items(), key=lambda kv: sorted(kv[1])):
                        systems = sorted({s for s, _ in keys})
                        labels = sorted({l for _, l in keys if l})
                        sys_str = ", ".join(systems)
                        header = f"{sys_str}, {', '.join(labels)}" if labels else sys_str
                        bp_body_parts.append(
                            f"<EM4>[{header}]</EM4>\\n" + "\\n".join(f"- {name}" for name in fp)
                        )
                bp_body_separator = "\\n\\n" if len(bp_body_parts) > 1 else "\\n"
                sections.append(f"<{_MH_EM}>{_HDR_BLUEPRINTS}</{_MH_EM}>\\n" + bp_body_separator.join(bp_body_parts))

            if title_key in mission_items:
                item_list = "\\n".join(f"- {name}" for name in mission_items[title_key])
                sections.append(f"<{_MH_EM}>{_HDR_ITEMS}</{_MH_EM}>\\n{item_list}")

            details_block = "\\n".join(details_lines)
            if details_block:
                sections.append(f"<{_MH_EM}>{_HDR_DETAILS}</{_MH_EM}>\\n{details_block}")

            if any_variant_has_bp and has_blueprints and not all_variants_have_bp and _show("blueprints"):
                if len(bp_variant_names) > 1:
                    quoted = ", ".join(bp_variant_names)
                    sections.append(
                        f"<EM4>? = {quoted} 버전 임무 보상</EM4>"
                    )
                elif not len(bp_variant_names):
                    sections.append("<EM4>일부 버전의 임무만 청사진 보상 존재</EM4>")

            if len(sections) > 1:       # exclude base description-only case
                new_text = "\\n\\n".join(sections)
                new_has_bp = f"<{_MH_EM}>{_HDR_BLUEPRINTS}</{_MH_EM}>" in new_text
                existing = out.get(desc_key)
                if existing is None:
                    out[desc_key] = new_text
                elif new_has_bp and f"<{_MH_EM}>{_HDR_BLUEPRINTS}</{_MH_EM}>" not in existing:
                    logger.debug(
                        f"Upgrading desc_key {desc_key!r} — earlier title wrote "
                        f"without blueprints, title_key {title_key!r} has them"
                    )
                    out[desc_key] = new_text

    # ── Phase 7: Backfill XP for pu-only missions ──────────────────────────
    # Clean up orphan pu-only descs from BP-tagged titles
    orphans_dropped = 0
    for _title_key, _variants in contractgen_missions.items():
        if _title_key not in mission_blueprints:
            continue
        _cg_descs = {v.desc_key for v in _variants if v.desc_key}
        for _orphan in pu_title_to_descs.get(_title_key, set()) - _cg_descs:
            if _orphan in pu_cargo_delivery_descs:
                continue
            if out.pop(_orphan, None) is not None:
                orphans_dropped += 1
    if orphans_dropped:
        logger.info(
            f"Dropped {orphans_dropped} pu-only orphan desc entries "
            "from BP-tagged titles"
        )

    # Add XP tags to pu-only titles that contractgen missed
    xp_tag_re = re.compile(r"<EM4>\[\d[\d,]*(?:[–\-]\d[\d,]*)?\s*\w+\]</EM4>")
    for title_key, xps in pu_title_xps.items():
        base_title = base_ini.get(title_key)
        # ,P placeholder keys: only proceed if there's actual text available
        if title_key.endswith(',P') and base_title is None:
            continue
        if not base_title:
            base_title = X.humanize_key(title_key)
        current = out.get(title_key, base_title)
        if xp_tag_re.search(current):
            continue
        unique_xp = sorted(set(xps))
        if len(unique_xp) == 1:
            current += f" <EM4>[{unique_xp[0]:,} {_REP_LABEL}]</EM4>"
        else:
            current += f" <EM4>[{min(unique_xp):,}-{max(unique_xp):,} {_REP_LABEL}]</EM4>"
        out[title_key] = current
        mission_titles_augmented += 1

    logger.info(f"Augmented {mission_titles_augmented} mission titles")
    print(f"  {len(out)} mission entries generated")
    return out
