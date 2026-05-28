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

def write_file_for_game(target_data: dict, fallback_data: dict, path: Path=PATH_LOC/LANG_LOC_TARG, filename: str="global.ini", with_english: bool=False) -> str:
    """writes into file for game localized
    @with_english: if True, add English text in brackets for ship and location names.
    """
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
            if keyword in target_data and len(target_data[keyword]) > 0:
                if keyword in leading_trailing_space_info.keys():          # revert trimmed text to original text with leading/trailing spaces
                    leading_spaces, trailing_spaces = leading_trailing_space_info[keyword]
                    f.write(f"{keyword}=" + ' ' * leading_spaces + target_data[keyword] + ' ' * trailing_spaces + "\n")
                elif 'text_ui_currency_UEC' in keyword:          # CURRENCY mark have to SPACES AFTER text
                    f.write(f"{keyword}={target_data[keyword]}   \n")
                else:
                    if with_english:
                        if _is_shipname(keyword) and target_data[keyword]:
                            f.write("{}={} [{}]\n".format(keyword, target_data[keyword].strip().replace('\\n', ''), fallback_data[keyword].strip().replace('\\n', '')))
                        elif keyword in loc_data:
                            f.write("{}={} [{}]\n".format(keyword, target_data[keyword], loc_data[keyword].strip()))
                        else:
                            f.write("{}={}\n".format(keyword, target_data[keyword]))
                    else:
                        f.write("{}={}\n".format(keyword, target_data[keyword]))
            else:
                f.write("{}={}\n".format(keyword, fallback_data[keyword]))
    return str(path/filename)

def _is_shipname(context: str) -> bool:
    shipname_keywords = ("vehicle_Name","vehicle_name", "VehicleName")
    for keyword in shipname_keywords:
        if (context.startswith(keyword) and not context.endswith("_short"))\
            or (context.startswith("TheCollector_ShipMod") and keyword in context and not context.endswith("Short")):          # TheCollector_ShipMod_F7_Hornet_VehicleName
            return True
    return False

if __name__ == "__main__":
    print("library for make_sections, merge_sections\nUse them!")