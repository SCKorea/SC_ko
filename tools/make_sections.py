import configparser

DATAPATH = "../Data/Localization/korean_(south_korea)/"
INPUT_FILENAME = "global.ini"
OUTPUT_FILENAME = "global_reff.ini"
## FOR DEBUG
#INPUT_FILENAME = "sample.ini"
#OUTPUT_FILENAME = "global_ref.ini"


# originated from mconfig.ini, temporary configurations.
EXCLUDE_KEYWORDS=["[PH]","WIP","(PH)","*DELETE THIS*","DO NOT USE,PLACEHOLDER","[DEBUG]","placeholder","Placeholder","@","*DEPRECIATED*"]
EXCLUDE_SEGMENTS=["IAE2951","FleetWeek2950"]
LINES_KEYWORDS=("PH_PU_","PU_","Dlg_SC_","SC_ac_","SC_lz_")

# reads from file with [DEFAULT] dummy section
with open(DATAPATH + INPUT_FILENAME, "r", encoding="utf​-8-sig") as f:
    tmp_str = "[DEFAULT]\n" + f.read()
data = configparser.ConfigParser(
    delimiters="=", strict=True, interpolation=None
)
data.optionxform = str
data.read_string(tmp_str)
for line in tmp_str.splitlines():
    if line.startswith("journal_shopAlerts_itemAboveThreshold"):
        print(f"""\'{line}\'""")
print(f"""\'{data["DEFAULT"]["journal_shopAlerts_itemAboveThreshold"]}\'""")

newdata = configparser.ConfigParser(
    delimiters="=", strict=True, interpolation=None
)
newdata.optionxform = str

newdata.add_section("General")
newdata.add_section("Lines")

for keyword in data["DEFAULT"]:
    if not keyword.startswith(LINES_KEYWORDS):
        newdata.set("General",keyword,data["DEFAULT"][keyword])
    else:
        newdata.set("Lines",keyword,data["DEFAULT"][keyword])


# writes into file
with open(DATAPATH + OUTPUT_FILENAME, "w", encoding="utf​-8-sig") as f:
    newdata.write(f,space_around_delimiters=False)

# strips empty lines
#with open(DATAPATH + OUTPUT_FILENAME, "r", encoding="utf​-8-sig") as f:
#    lines = f.readlines()
#    n_lines = ["%s" % line for line in lines if line.strip()]
#
#with open(DATAPATH + OUTPUT_FILENAME, "w", encoding="utf​-8-sig") as f:
#    f.write("".join(n_lines))

#if __name__ == "__main__":
#    print("It's tools library for make/merge-sections.py! please call those scripts.")