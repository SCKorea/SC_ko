INPUT_DATAPATH = "../Data/Localization/english/"
OUTPUT_DATAPATH = "../Weblate/en/"

INPUT_FILENAME = "global.ini"
OUTPUT_FILENAME = "global.ini"


# originated from mconfig.ini, temporary configurations.
EXCLUDE_KEYWORDS=("[PH]","WIP","(PH)","*DELETE THIS*","DO NOT USE,PLACEHOLDER","[DEBUG]","placeholder","Placeholder","*DEPRECIATED*")
OCCASIONAL_KEYWORDS=("IAE2951","FleetWeek2950")
LINES_KEYWORDS=("PH_PU_","PU_","Dlg_SC_","SC_ac_","SC_lz_")

data = {'General':{},'Dialog':{}}
with open(INPUT_DATAPATH + INPUT_FILENAME, "r", encoding="utf-8-sig", errors='ignore') as f:
#with open(INPUT_DATAPATH + INPUT_FILENAME, "r", encoding="windows-1254") as f:
    tmp_str = f.read()


placeholder_cnt = 0
empty_cnt = 0
for line in tmp_str.splitlines():
    (context,text)=line.split('=',1)

    if (
        context.endswith(',P')                                                      # New Placeholder format since 3.20
        or text.startswith('@')                                                      # Old Placeholder format for very legacy
        or  any(exclude_keyword in text for exclude_keyword in EXCLUDE_KEYWORDS)    # Old Placeholder formats for legacy
    ):
        placeholder_cnt += 1
        continue                                    # exclude segments 
    if len(text) < 1:
        empty_cnt += 1
        continue

    if not context.startswith(LINES_KEYWORDS):      # split sections by LINES_KEYWORDS
        data['General'][context]=text
    else:
        data['Dialog'][context]=text


# writes into file
with open(OUTPUT_DATAPATH + OUTPUT_FILENAME, "w", encoding="utf-8-sig") as f:
    for section in data.keys():
        f.write(f'[{section}]\n')
        for keyword in data[section]:
            f.write(f'{keyword}={data[section][keyword]}\n')

print(f"Processed with excluding {placeholder_cnt} Placeholders, {empty_cnt} empty strings")