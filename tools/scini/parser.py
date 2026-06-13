from pathlib import Path
import pickle

# TODO: move these configs to .ini file
# originated from mconfig.ini, temporary configurations.
EXCLUDE_KEYWORDS=("[PH]","WIP","(PH)","*DELETE THIS*","DO NOT USE,PLACEHOLDER","[DEBUG]","placeholder","Placeholder","*DEPRECIATED*")
# OCCASIONAL_KEYWORDS=("IAE2951","FleetWeek2950")   # currently unused
LINES_KEYWORDS=("PH_PU_","PU_","Dlg_SC_","SC_ac_","SC_lz_")
PATH_WEBLATE = Path("../Weblate")
PATH_LOC = Path("../Data/Localization")
LANG_LOC_SRC = "english"
LANG_LOC_TARG = "korean_(south_korea)"
LANG_WLT_SRC = "en"
LANG_WLT_TARG = "ko"

LOCATION_FILENAME = "locations.txt"

# Default path for pre-generated mission-rewards BP patch file.
BP_INI_PATH = PATH_LOC / LANG_LOC_TARG / "mission_rewards_enhancements.ini"

def read_from_source_file(path: Path=PATH_LOC/LANG_LOC_SRC, filename: str="global.ini", sectioned: bool=True) -> dict:
    """read original source file
    @sectioned: split into sections by its prefixes, used for making a readable .ini file
    """

    with open(path / filename, "r", encoding="utf-8-sig", errors='ignore') as f:
        tmp_str = f.read()

    raw_data = {}
    leading_trailing_space_text = {}
    for line in tmp_str.splitlines():
        (context,text)=line.split('=',1)
        raw_data[context]=text

    if not sectioned:
        return raw_data

    sectioned_data = {'General':{},'Dialog':{},'Placeholder':{}}
    placeholder_cnt = 0
    empty_cnt = 0
    for context,text in raw_data.items():
        if len(text) < 1:                               # exclude empty segments
            empty_cnt += 1
            continue
        
        if text != text.strip():                        # Check for leading/trailing spaces
            lstripped = text.lstrip()
            rstripped = text.rstrip()
            leading_trailing_space_text[context] = (len(text) - len(lstripped), len(text) - len(rstripped))  # (leading_spaces, trailing_spaces)

        if (
            context.endswith(',P')                                                      # New Placeholder format since 3.20
            or text.startswith('@')                                                     # Old Placeholder format for very legacy
            or  any(exclude_keyword in text for exclude_keyword in EXCLUDE_KEYWORDS)    # Old Placeholder formats for legacy
        ):
            placeholder_cnt += 1
            sectioned_data['Placeholder'][context]=text
        elif not context.startswith(LINES_KEYWORDS):      # split sections by LINES_KEYWORDS
            sectioned_data['General'][context]=text
        else:
            sectioned_data['Dialog'][context]=text
    print(f"Processing with {placeholder_cnt} Placeholders, excluding {empty_cnt} empty strings")

    # Save leading/trailing space info for later use
    with open("leading_trailing_space_info.pkl", "wb") as f:
        pickle.dump(leading_trailing_space_text, f)

    return sectioned_data

def read_from_weblate_file(path: Path=PATH_WEBLATE/LANG_WLT_TARG, filename: str="global.ini") -> dict:
    """reads from weblate translation file"""
    result_data = {}
    with open(path / filename, "r", encoding="utf-8-sig") as f:
        tmp_str = f.read()

    for line in tmp_str.splitlines():
        if line.startswith('['):        # exclude section name
            continue
        elif len(line) < 1:             # exclude empty line
            continue
        try:
            (context,text)=line.split('=',1)
        except ValueError:
            print(f"ERROR! may be empty string at \"{line}\", ignore this")
        else:
            if len(text) == 0:
                # pass the empty strings
                continue
            context,text=context.strip(),text.strip()
            result_data[context] = text

    return result_data

def write_file_for_weblate(data: dict,path: Path=PATH_WEBLATE/LANG_WLT_SRC, filename: str="global.ini") -> str:
    # writes into file
    with open(path / filename, "w", encoding="utf-8-sig") as f:
        for section in data.keys():
            f.write(f'[{section}]\n')
            for keyword in data[section]:
                f.write(f'{keyword}={data[section][keyword]}\n')
    return str(path/filename)

def _parse_bp_file(bp_path: Path) -> dict:
    """Read a pre-generated mission-rewards BP INI file into a dict.

    Each line is ``key=value``; blank lines and ``;``-comment lines are skipped.
    Returns an empty dict if the file is missing.
    """
    if not bp_path.exists():
        return {}
    result = {}
    with open(bp_path, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.rstrip("\r\n")
            if not line.strip() or line.strip().startswith(";"):
                continue
            if "=" not in line:
                continue
            k, _, v = line.partition("=")
            look_key = k.strip().split(",")[0].strip()
            if look_key:
                result[look_key] = v.strip()
    return result


def write_file_for_game(target_data: dict, fallback_data: dict, path: Path=PATH_LOC/LANG_LOC_TARG, filename: str="global.ini", with_english: bool=False, bp: dict | Path | str | None=None) -> str:
    """writes into file for game localized
    @with_english: if True, add English text in brackets for ship and location names.
    @bp: if provided, path to a pre-generated mission_rewards_enhancements.ini
         whose key→value appendixes are appended to target_data for those keys
         (not overwritten).  Also accepts a pre-parsed dict for backwards
         compatibility.
    """
    # Resolve bp patches
    if bp is None:
        bp_patches: dict = {}
    elif isinstance(bp, dict):
        bp_patches = bp
    else:
        bp_patches = _parse_bp_file(Path(bp))

    loc_data = {}

    # load leading/trailing space info
    try:
        with open("leading_trailing_space_info.pkl", "rb") as f:
            leading_trailing_space_info = pickle.load(f)
    except FileNotFoundError:
        leading_trailing_space_info = {}

    if with_english:
        with open(LOCATION_FILENAME, "r", encoding="utf-8-sig") as f:
            # if there are '=' and data, use them. otherwise use fallback_data
            loc_data = {
                k: (v if sep else fallback_data[k])
                for line in f.read().splitlines()
                if line.strip() and not line.startswith('#')
                for k, sep, v in [line.partition('=')]
                if k in fallback_data   # only use keywords exists in fallback_data
            }

    with open(path / filename, "w", encoding="utf-8-sig") as f:
        for keyword in sorted(fallback_data.keys()):
            # Determine the base text (translated or English fallback)
            if keyword in target_data and len(target_data[keyword]) > 0:
                resolved_text = target_data[keyword]
            else:
                resolved_text = fallback_data[keyword]

            # Append mission enhancement appendix (tags, sections) without
            # overwriting the translation — so Weblate edits survive
            if keyword in bp_patches:
                resolved_text = resolved_text + bp_patches[keyword]

            if keyword in leading_trailing_space_info.keys():
                leading_spaces, trailing_spaces = leading_trailing_space_info[keyword]
                f.write(f"{keyword}=" + ' ' * leading_spaces + resolved_text + ' ' * trailing_spaces + "\n")
            elif 'text_ui_currency_UEC' in keyword:
                f.write(f"{keyword}={resolved_text}   \n")
            else:
                if with_english:
                    if _is_shipname(keyword) and resolved_text:
                        f.write("{}={} [{}]\n".format(keyword, resolved_text.strip().replace('\\n', ''), fallback_data[keyword].strip().replace('\\n', '')))
                    elif keyword in loc_data:
                        f.write("{}={} [{}]\n".format(keyword, resolved_text, loc_data[keyword].strip()))
                    else:
                        f.write("{}={}\n".format(keyword, resolved_text))
                else:
                    f.write("{}={}\n".format(keyword, resolved_text))
    return str(path/filename)

def _is_shipname(context: str) -> bool:
    shipname_keywords = ("vehicle_Name","vehicle_name", "VehicleName")
    for keyword in shipname_keywords:
        if (context.startswith(keyword) and not context.endswith("_short"))\
            or (context.startswith("TheCollector_ShipMod") and keyword in context and not context.endswith("Short")):          # TheCollector_ShipMod_F7_Hornet_VehicleName
            return True
    return False

def write_mission_rewards_file(dataforge_dir: Path,
                               original_data: dict,
                               translated_data: dict,
                               output_path: Path | str | None = None,
                               mdf: list[str] | None = None) -> dict:
    """Generate mission-rewards BP patches from DataForge XMLs.

    Uses *translated_data* (Korean) as the base text for mission entries,
    falling back to *original_data* (English) for untranslated keys.
    Writes the result as a flat ``key=value`` INI to *output_path*
    (default: ``BP_INI_PATH``) and returns the patches dict.

    *mdf* controls which enhancement fields appear in output.
    When None, defaults to ``["blueprint_tag", "reputation", "blueprints"]``.
    """
    import scini.missions

    if output_path is None:
        output_path = BP_INI_PATH
    output_path = Path(output_path)

    # Merge: Korean preferred, English fallback for untranslated keys
    base_ini = {**original_data, **translated_data}
    # Generate patches using Korean-base text
    patches = scini.missions.build_mission_rewards(dataforge_dir, base_ini, mdf=mdf)

    # Write as flat INI (for caching / inspection)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8-sig") as f:
        for k in sorted(patches.keys()):
            f.write(f"{k}={patches[k]}\n")

    print(f"Written {len(patches)} mission-reward entries → {output_path}")
    return patches


if __name__ == "__main__":
    print("library for make_sections, merge_sections\nUse them!")