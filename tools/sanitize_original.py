"""
원본 텍스트를 제외합니다.
"""
INPUT_DATAPATH = "../Weblate/ko/"
INPUT_ORIGINAL_DATAPATH = "../Data/Localization/english/"
OUTPUT_DATAPATH = "../Weblate/ko/"

INPUT_FILENAME = "global.ini"
OUTPUT_FILENAME = "global_out.ini"


# originated from mconfig.ini, temporary configurations.
EXCLUDE_KEYWORDS=("[PH]","WIP","(PH)","*DELETE THIS*","DO NOT USE,PLACEHOLDER","[DEBUG]","placeholder","Placeholder","@","*DEPRECIATED*")
OCCASIONAL_KEYWORDS=("IAE2951","FleetWeek2950")
LINES_KEYWORDS=("PH_PU_","PU_","Dlg_SC_","SC_ac_","SC_lz_")

srcdata = {}
with open(INPUT_ORIGINAL_DATAPATH + INPUT_FILENAME, "r", encoding="utf-8-sig") as f:
    tmp_str = f.read()

# read original file
for line in tmp_str.splitlines():
    #if line.count('=') == 1 and line.endswith('='):
    #    (context,text)=line[:-1],""
    #    # print(f"Warning: empty text at {line}")
    (context,text)=line.split('=',1)

    srcdata[context.strip()]=text

# reads from processed file
data = {'General':{},'Dialog':{}}
with open(INPUT_DATAPATH + INPUT_FILENAME, "r", encoding="utf-8-sig") as f:
    tmp_str = f.read()

for line in tmp_str.splitlines():
    if line.startswith('['):        # exclude section name
        section = line[1:-1]
        continue

    if line.count('=') == 1 and line.endswith('='):
        #(context,text)=line[:-1],""
        print(f"Warning: empty text at {line}")
    (context,text) = line.split('=',1)
    data[section][context] = text

origin_cnt = 0
# writes into file
with open(OUTPUT_DATAPATH + OUTPUT_FILENAME, "w", encoding="utf-8-sig") as f:
    for section in data.keys():
        f.write(f'[{section}]\n')
        for keyword in data[section]:
            if srcdata[keyword] == data[section][keyword]:
                origin_cnt += 1
                continue
            f.write(f'{keyword}={data[section][keyword]}\n')

print(f"Processed with excluding {origin_cnt} original texts")