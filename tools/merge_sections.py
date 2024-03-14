INPUT_DATAPATH = "../Weblate/ko/"
ORIGIN_DATAPATH = "../Data/Localization/english/"
OUTPUT_DATAPATH = "../Data/Localization/korean_(south_korea)/"

INPUT_FILENAME = "global.ini"
ORIGIN_FILENAME = "global.ini"
OUTPUT_FILENAME = "global.ini"

# reads from translation file
translated_data = {}
with open(INPUT_DATAPATH + INPUT_FILENAME, "r", encoding="utf-8-sig") as f:
    tmp_str = f.read()

for line in tmp_str.splitlines():
    if line.startswith('['):        # exclude section name
        continue

    (context,text)=line.split('=',1)

    if context[-1] == ' ' and text[0] == ' ':       # WORKAROUND: weblate's new segment bug!!
        context,text=context[:-1],text[1:]

    translated_data[context] = text

original_data = {}
# reads from original file
with open(ORIGIN_DATAPATH + ORIGIN_FILENAME, "r", encoding="utf-8-sig", errors='ignore') as f:
    tmp_str = f.read()

for line in tmp_str.splitlines():
    (context,text)=line.split('=',1)
    original_data[context]=text

# workaround - exclude keywords related with 3d glyphs
exclude_keywords=[]
with open("3dkeywords.txt", "r", encoding="utf-8-sig", errors='ignore') as f:
    for line in f.readlines():
        exclude_keywords.append(line[:-1])
exclude_keywords = tuple(exclude_keywords)

# writes into file
with open(OUTPUT_DATAPATH + OUTPUT_FILENAME, "w", encoding="utf-8-sig") as f:
    for keyword in sorted(original_data.keys()):
        if keyword.startswith(exclude_keywords):    # workaround - exclude keywords related with 3d glyphs
            print(keyword)
            f.write(f"{keyword}={original_data[keyword]}\n")
        elif keyword in translated_data.keys() and len(translated_data[keyword])>0:
            f.write(f"{keyword}={translated_data[keyword]}\n")
        else:
            f.write(f"{keyword}={original_data[keyword]}\n")
#    for keyword in sorted(data.keys()):
#        f.write(f"{keyword}={data[keyword]}\n")
