from pathlib import Path
import pickle

# TODO: move these configs to .ini file
# originated from mconfig.ini, temporary configurations.
EXCLUDE_KEYWORDS=("[PH]","WIP","(PH)","*DELETE THIS*","DO NOT USE,PLACEHOLDER","[DEBUG]","placeholder","Placeholder","*DEPRECIATED*")
# OCCASIONAL_KEYWORDS=("IAE2951","FleetWeek2950")   # currently unused
LINES_KEYWORDS=("PH_PU_","PU_","Dlg_SC_","SC_ac_","SC_lz_")
ROOT = Path(__file__).resolve().parents[2]
PATH_WEBLATE = ROOT / "Weblate"
PATH_LOC = ROOT / "Data/Localization"
SPACING_FILE = Path(__file__).resolve().parent.parent / "leading_trailing_space_info.pkl"
LANG_LOC_SRC = "english"
LANG_LOC_TARG = "korean_(south_korea)"
LANG_WLT_SRC = "en"
LANG_WLT_TARG = "ko"

from .features import atomic_write, ini_bytes, read_ini_bytes

def read_from_source_file(path: Path=PATH_LOC/LANG_LOC_SRC, filename: str="global.ini", sectioned: bool=True) -> dict:
    """read original source file
    @sectioned: split into sections by its prefixes, used for making a readable .ini file
    """

    raw_data = read_ini_bytes((path / filename).read_bytes(), label="English source")
    leading_trailing_space_text = {}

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
    with open(SPACING_FILE, "wb") as f:
        pickle.dump(leading_trailing_space_text, f)

    return sectioned_data

def parse_weblate_bytes(data: bytes) -> dict:
    """Parse a sectioned Weblate translation INI from raw UTF-8/BOM bytes."""
    result_data = {}
    tmp_str = data.decode("utf-8-sig")

    for line in tmp_str.splitlines():
        if line.startswith('['):        # exclude section name
            continue
        elif len(line) < 1:             # exclude empty line
            continue
        try:
            (context, text) = line.split('=', 1)
        except ValueError:
            print(f"ERROR! may be empty string at \"{line}\", ignore this")
        else:
            if len(text) == 0:
                # pass the empty strings
                continue
            context, text = context.strip(), text.strip()
            result_data[context] = text

    return result_data


def read_from_weblate_file(path: Path=PATH_WEBLATE/LANG_WLT_TARG, filename: str="global.ini") -> dict:
    """reads from weblate translation file"""
    return parse_weblate_bytes((path / filename).read_bytes())

def write_file_for_weblate(data: dict,path: Path=PATH_WEBLATE/LANG_WLT_SRC, filename: str="global.ini") -> str:
    # writes into file
    with open(path / filename, "w", encoding="utf-8-sig") as f:
        for section in data.keys():
            f.write(f'[{section}]\n')
            for keyword in data[section]:
                f.write(f'{keyword}={data[section][keyword]}\n')
    return str(path/filename)

def build_game_data(target_data: dict, fallback_data: dict,
                    leading_trailing_space_info: dict | None = None) -> dict:
    """Resolve the base translation without applying any optional feature."""
    if leading_trailing_space_info is None:
        try:
            with SPACING_FILE.open("rb") as stream:
                leading_trailing_space_info = pickle.load(stream)
        except FileNotFoundError:
            leading_trailing_space_info = {}

    result = {}
    for keyword in sorted(fallback_data):
        translated = bool(target_data.get(keyword))
        text = target_data[keyword] if translated else fallback_data[keyword]
        if keyword in leading_trailing_space_info and translated:
            leading, trailing = leading_trailing_space_info[keyword]
            text = " " * leading + text + " " * trailing
        elif "text_ui_currency_UEC" in keyword:
            text += "   "
        result[keyword] = text
    return result


def write_file_for_game(target_data: dict, fallback_data: dict,
                        path: Path = PATH_LOC / LANG_LOC_TARG,
                        filename: str = "global.ini") -> str:
    """Write only the base game translation. Features are generated separately."""
    destination = Path(path) / filename
    atomic_write(destination, ini_bytes(build_game_data(target_data, fallback_data)))
    return str(destination)


if __name__ == "__main__":
    print("Library for make_sections and merge_sections")
