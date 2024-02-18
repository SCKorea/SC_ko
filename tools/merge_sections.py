DATAPATH = "../Data/Localization/korean_(south_korea)/"
INPUT_FILENAME = "global_ref.ini"
OUTPUT_FILENAME = "global_out.ini"
## FOR DEBUG
#INPUT_FILENAME = "sample_med.ini"
#OUTPUT_FILENAME = "sample_fin.ini"


# reads from file
data = {}
with open(DATAPATH + INPUT_FILENAME, "r", encoding="utf​-8-sig") as f:
    tmp_str = f.read()

for line in tmp_str.splitlines():
    if line.startswith('['):        # exclude section name
        continue

    (context,text)=line.split('=',1)
    data[context] = text

# writes into file
with open(DATAPATH + OUTPUT_FILENAME, "w", encoding="utf​-8-sig") as f:
    for keyword in sorted(data.keys()):
        f.write(f"{keyword}={data[keyword]}\n")
