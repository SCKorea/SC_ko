import configparser

DATAPATH = "../Data/Localization/korean_(south_korea)/"
INPUT_FILENAME = "global_ref.ini"
OUTPUT_FILENAME = "global_out.ini"
## FOR DEBUG
#INPUT_FILENAME = "sample.ini"
#OUTPUT_FILENAME = "global_ref.ini"


# reads from file
data = configparser.ConfigParser(
    delimiters="=", strict=True, interpolation=None
)
data.optionxform = str
data.read(DATAPATH + INPUT_FILENAME,encoding="utf​-8-sig")


data.add_section("Dummy")

for section in data.sections():
    if section == "Dummy": continue
    data["Dummy"].update(data[section])
    data.remove_section(section)


# writes into file
with open(DATAPATH + OUTPUT_FILENAME, "w", encoding="utf​-8-sig") as f:
    for item in sorted(data["Dummy"]):
        f.write(f"{item}={data["Dummy"][item]}\n")

## strips empty lines
#with open(DATAPATH + OUTPUT_FILENAME, "r", encoding="utf​-8-sig") as f:
#    lines = f.readlines()
#    n_lines = ["%s" % line for line in lines if line.strip()]
#
#with open(DATAPATH + OUTPUT_FILENAME, "w", encoding="utf​-8-sig") as f:
#    f.write("".join(n_lines))

#if __name__ == "__main__":
#    print("It's tools library for make/merge-sections.py! please call those scripts.")