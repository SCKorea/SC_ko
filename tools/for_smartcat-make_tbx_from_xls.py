import xml.etree.ElementTree as ET
import openpyxl as xl

TBX_FILENAME = "sckorea_auroraES-glossary-ko.tbx"
TBX_OUTPUT_FILENAME = "sckorea_auroraES-glossary-ko_out.tbx"
XLS_FILENAME = "Star Citizen Korean Translation from Smartcat.xlsx"

tbx = ET.parse(TBX_FILENAME)
root = tbx.getroot()
items = root.find("text").find("body")

for item in items.iter():
    print(item.tag)

xls = xl.load_workbook(filename = XLS_FILENAME)
xlssheet = xls.worksheets[0]

for row in xlssheet.iter_rows():
    ET.indent(items,space = '\t',level = 2)
    newglossary = ET.SubElement(items,'termEntry')

    term_en = row[0].value
    term_ko = row[1].value
    term_note = None
    if row[2]:
        term_note = row[2].value
    
    glossary_en = ET.SubElement(newglossary,'langSet', attrib={"xml:lang":"en"})
    glossary_en = ET.SubElement(glossary_en,'tig')
    glossary_en = ET.SubElement(glossary_en,'term')
    glossary_en.text = term_en

    glossary_ko = ET.SubElement(newglossary,'langSet', attrib={"xml:lang":"ko"})
    glossary_ko = ET.SubElement(glossary_ko,'tig')
    glossary_ko = ET.SubElement(glossary_ko,'term')
    glossary_ko.text = term_ko

    if term_note:
        glossary_note = ET.SubElement(newglossary,'note', attrib={"from":"translator"})
        glossary_note.text = term_note
    # ET.dump(newglossary)
    # print(term_en,term_ko,term_note)
    

tbx.write(TBX_OUTPUT_FILENAME,encoding="UTF-8")