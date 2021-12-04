# 3D 글꼴 글자 생성기
# filterkeyword.txt에 찾을 키워드를 줄로 구분해 넣어주세요.
#   i.e) interaction_ 가 파일에 적혀있다면 interaction_로 시작하는 글을 포함합니다.
# global.ini을 읽어 키워드로 시작되는 문자열을 읽습니다.
# manualinput.txt로는 수동으로 글자를 추가할 수 있습니다.
# 키워드에 해당하는 글자는 3dglyphlist.txt에 정리하고, 유니코드 목록 configoutput.xml를 생성합니다.
## config.xml로 이름을 수정해 적용합니다.
# .dat파일을 위한 fontdim.xml 도 생성합니다.

# => 1. .dae 파일을 cgf converter로 .cga, .cgam 파일 생성
# => 2. configoutput.xml을 /data/config.xml로 넣기
# => 3. fontdim.xml을 fontdimensionseditor로 orbitron-light.dat로 변환해 \data\UI\GlyphMetrics 에 넣기
# => 4.

# config.xml 앞 부분이 하드코딩된 관계로, 앞 부분에 변경사항이 있는 경우 아래 코드를 수정해야 합니다.
def isfortrans(cha):
    if ord('가') <= ord(cha) <= ord('힣'): return True
    else: return False

import os
import configparser
INIPATH="./data/Localization/Korean/global.ini"

if os.path.exists("3dglyphlist.txt"):
    os.rename('3dglyphlist.txt','3dglyphlist_old.txt')

with open(INIPATH, 'r') as f:
    config_string = '[DEFAULT]\n' + f.read()
config = configparser.ConfigParser(delimiters='=',strict=True)
config.optionxform=str
config.read_string(config_string)

targetfulllist=[]

s=set()
m=set()
with open("filterkeyword.txt",'r') as ff:
    for keyword in ff.readlines():
        targetfulllist.append(keyword[:-1])
for key in config['DEFAULT']:
    for filt in targetfulllist: 
        if key.startswith(filt):
            for cha in config['DEFAULT'][key]:
                if isfortrans(cha) :
                    s.add(cha)
            break
with open("manualinput.txt",'r') as ff:
    manin=ff.read()
    for ch in manin:
        if isfortrans(ch) : m.add(ch)


orifrontface="""<?xml version="1.0" encoding="utf-8"?>
<Font enabled="true">
  <Letter code="33" name="exclamation mark" />
  <Letter code="34" name="quotation mark" />

  <Letter code="36" name="dollar" />
  <Letter code="37" name="percent" />
  <Letter code="38" name="and" />
  <Letter code="39" name="apostrophe" />
  <Letter code="40" name="open bracket" />
  <Letter code="41" name="closed bracket" />
  <Letter code="42" name="asterisk" />
  <Letter code="43" name="plus" />
  <Letter code="44" name="comma" />
  <Letter code="45" name="hyphen" />
  <Letter code="46" name="full stop" />
  <Letter code="47" name="forward slash" />
  <Letter code="48" name="0" />
  <Letter code="49" name="1" />
  <Letter code="50" name="2" />
  <Letter code="51" name="3" />
  <Letter code="52" name="4" />
  <Letter code="53" name="5" />
  <Letter code="54" name="6" />
  <Letter code="55" name="7" />
  <Letter code="56" name="8" />
  <Letter code="57" name="9" />
  <Letter code="58" name="colon" />
  <Letter code="59" name="semicolon" />
  <Letter code="60" name="less than" />
  <Letter code="61" name="equal" />
  <Letter code="62" name="greater than" />
  <Letter code="63" name="question mark" />
  <Letter code="64" name="at" />
  <Letter code="65" name="A" />
  <Letter code="66" name="B" />
  <Letter code="67" name="C" />
  <Letter code="68" name="D" />
  <Letter code="69" name="E" />
  <Letter code="70" name="F" />
  <Letter code="71" name="G" />
  <Letter code="72" name="H" />
  <Letter code="73" name="I" />
  <Letter code="74" name="J" />
  <Letter code="75" name="K" />
  <Letter code="76" name="L" />
  <Letter code="77" name="M" />
  <Letter code="78" name="N" />
  <Letter code="79" name="O" />
  <Letter code="80" name="P" />
  <Letter code="81" name="Q" />
  <Letter code="82" name="R" />
  <Letter code="83" name="S" />
  <Letter code="84" name="T" />
  <Letter code="85" name="U" />
  <Letter code="86" name="V" />
  <Letter code="87" name="W" />
  <Letter code="88" name="X" />
  <Letter code="89" name="Y" />
  <Letter code="90" name="Z" />
  <Letter code="91" name="open square bracket" />
  <Letter code="92" name="back slash" />
  <Letter code="93" name="closed square bracket" />

  <Letter code="95" name="underscore" />
  <Letter code="96" name="grave accent" />
  <Letter code="97" name="lowercase a" />
  <Letter code="98" name="lowercase b" />
  <Letter code="99" name="lowercase c" />
  <Letter code="100" name="lowercase d" />
  <Letter code="101" name="lowercase e" />
  <Letter code="102" name="lowercase f" />
  <Letter code="103" name="lowercase g" />
  <Letter code="104" name="lowercase h" />
  <Letter code="105" name="lowercase i" />
  <Letter code="106" name="lowercase j" />
  <Letter code="107" name="lowercase k" />
  <Letter code="108" name="lowercase l" />
  <Letter code="109" name="lowercase m" />
  <Letter code="110" name="lowercase n" />
  <Letter code="111" name="lowercase o" />
  <Letter code="112" name="lowercase p" />
  <Letter code="113" name="lowercase q" />
  <Letter code="114" name="lowercase r" />
  <Letter code="115" name="lowercase s" />
  <Letter code="116" name="lowercase t" />
  <Letter code="117" name="lowercase u" />
  <Letter code="118" name="lowercase v" />
  <Letter code="119" name="lowercase w" />
  <Letter code="120" name="lowercase x" />
  <Letter code="121" name="lowercase y" />
  <Letter code="122" name="lowercase z" />
  <Letter code="123" name="open curly bracket" />
  <Letter code="124" name="vertical bar" />
  <Letter code="125" name="closed curly bracket" />
  <Letter code="126" name="tilde" />

  <Letter code="163" name="pound" />
  <Letter code="223" name="sharp s" />
  <Letter code="952" name="conversation bubble" />
"""
dimfrontface="""<?xml version="1.0" encoding="utf-8"?>
<fontDimentions fileVersion="2">
  <maxGlyphDimension value="1.254 0.72 1.011" />
  <glyphsTable>
    <glyph index="32" dimentions="0.2169059 0 0.2169059" />
    <glyph index="33" dimentions="0.1754386 0.04625199 0.06379585" />
    <glyph index="34" dimentions="0.2966507 0.04704944 0.06060606" />
    <glyph index="36" dimentions="0.6283892 0.02711324 0.02073365" />
    <glyph index="37" dimentions="0.7703349 0.03827751 0.02711324" />
    <glyph index="38" dimentions="0.7480064 0.04226475 0.01913876" />
    <glyph index="39" dimentions="0.1786284 0.04704944 0.0661882" />
    <glyph index="40" dimentions="0.2208931 0.04146731 0.05980861" />
    <glyph index="41" dimentions="0.2216906 0.0446571 0.05741627" />
    <glyph index="42" dimentions="0.3915471 0.0199362 0.03269538" />
    <glyph index="43" dimentions="0.345295 0.01355662 0.02073365" />
    <glyph index="44" dimentions="0.1539075 0.0430622 0.04545455" />
    <glyph index="45" dimentions="0.4122807 0.04704944 0.05422648" />
    <glyph index="46" dimentions="0.1706539 0.0430622 0.06220096" />
    <glyph index="47" dimentions="0.4154705 0.004784689 0.007177033" />
    <glyph index="48" dimentions="0.6650718 0.04545455 0.03987241" />
    <glyph index="49" dimentions="0.3118022 0.0007974482 0.07097289" />
    <glyph index="50" dimentions="0.661882 0.04545455 0.03668262" />
    <glyph index="51" dimentions="0.61586922 0.04226475 0.03588517" />
    <glyph index="52" dimentions="0.5821372 0.004784689 0.02232855" />
    <glyph index="53" dimentions="0.661882 0.04545455 0.03668262" />
    <glyph index="54" dimentions="0.61539075 0.04545455 0.02870813" />
    <glyph index="55" dimentions="0.5263158 0.002392344 0.0446571" />
    <glyph index="56" dimentions="0.6650718 0.04545455 0.03987241" />
    <glyph index="57" dimentions="0.6602871 0.04066985 0.03907496" />
    <glyph index="58" dimentions="0.1706539 0.0430622 0.06220096" />
    <glyph index="59" dimentions="0.1539075 0.04066985 0.04784689" />
    <glyph index="60" dimentions="0.377193 0.003987241 0.05263158" />
    <glyph index="61" dimentions="0.508772 0.04704944 0.04944178" />
    <glyph index="62" dimentions="0.3787879 0.04704944 0.01116427" />
    <glyph index="63" dimentions="0.5406699 0.02472089 0.007177033" />
    <glyph index="64" dimentions="0.6626794 0.04545455 0.03748006" />
    <glyph index="65" dimentions="0.6666667 0.04625199 0.04625199" />
    <glyph index="66" dimentions="0.6634769 0.04704944 0.04226475" />
    <glyph index="67" dimentions="0.61555024 0.0446571 0.03827751" />
    <glyph index="68" dimentions="0.6650718 0.04625199 0.0446571" />
    <glyph index="69" dimentions="0.6108453 0.04625199 0.04066985" />
    <glyph index="70" dimentions="0.576555 0.04625199 0.006379585" />
    <glyph index="71" dimentions="0.661882 0.0446571 0.0430622" />
    <glyph index="72" dimentions="0.6786284 0.04545455 0.0446571" />
    <glyph index="73" dimentions="0.1754386 0.04545455 0.06539075" />
    <glyph index="74" dimentions="0.6220096 0.003189793 0.0446571" />
    <glyph index="75" dimentions="0.6355662 0.04545455 0.04226475" />
    <glyph index="76" dimentions="0.6212121 0.04545455 0.001594896" />
    <glyph index="77" dimentions="0.7400319 0.0446571 0.04146731" />
    <glyph index="78" dimentions="0.6634769 0.0446571 0.0446571" />
    <glyph index="79" dimentions="0.6602871 0.0430622 0.0430622" />
    <glyph index="80" dimentions="0.6307815 0.0446571 0.01196172" />
    <glyph index="81" dimentions="0.7049442 0.0430622 0.01275917" />
    <glyph index="82" dimentions="0.61578947 0.04385965 0.03987241" />
    <glyph index="83" dimentions="0.61555024 0.04066985 0.04066985" />
    <glyph index="84" dimentions="0.6052632 0.01594896 0.01515152" />
    <glyph index="85" dimentions="0.6602871 0.0430622 0.0430622" />
    <glyph index="86" dimentions="0.7998405 0.02791069 0.03269538" />
    <glyph index="87" dimentions="0.9401914 0.02791069 0.02472089" />
    <glyph index="88" dimentions="0.6475279 0.03668262 0.0446571" />
    <glyph index="89" dimentions="0.6427432 0.01355662 0.03668262" />
    <glyph index="90" dimentions="0.61547049 0.04066985 0.03987241" />
    <glyph index="91" dimentions="0.2192982 0.0430622 0.05661882" />
    <glyph index="92" dimentions="0.4146731 0.003987241 0.007177033" />
    <glyph index="93" dimentions="0.2200957 0.04066985 0.05980861" />
    <glyph index="96" dimentions="0.1698565 0.02551834 0.05263158" />
    <glyph index="97" dimentions="0.553429 0.04146731 0.04066985" />
    <glyph index="98" dimentions="0.5318979 0.0430622 0.01754386" />
    <glyph index="99" dimentions="0.5542265 0.04066985 0.04226475" />
    <glyph index="100" dimentions="0.5318979 0.01834131 0.04226475" />
    <glyph index="101" dimentions="0.5518341 0.04066985 0.03987241" />
    <glyph index="102" dimentions="0.3245614 0.04226475 0.01674641" />
    <glyph index="103" dimentions="0.5446571 0.03269538 0.04146731" />
    <glyph index="104" dimentions="0.5326954 0.0430622 0.01834131" />
    <glyph index="105" dimentions="0.1658692 0.04146731 0.05901117" />
    <glyph index="106" dimentions="0.1905901 -0.1491228 0.04704944" />
    <glyph index="107" dimentions="0.5151515 0.0430622 0.01116427" />
    <glyph index="108" dimentions="0.2408293 0.04146731 0.02472089" />
    <glyph index="109" dimentions="0.7799043 0.0430622 0.02950558" />
    <glyph index="110" dimentions="0.5550239 0.0430622 0.04066985" />
    <glyph index="111" dimentions="0.5518341 0.04066985 0.03987241" />
    <glyph index="112" dimentions="0.5295056 0.0430622 0.01515152" />
    <glyph index="113" dimentions="0.5295056 0.01594896 0.04226475" />
    <glyph index="114" dimentions="0.4082935 0.04146731 0.01036683" />
    <glyph index="115" dimentions="0.5470495 0.03827751 0.03748006" />
    <glyph index="116" dimentions="0.3269537 0.04226475 0.01913876" />
    <glyph index="117" dimentions="0.5542265 0.04226475 0.04066985" />
    <glyph index="118" dimentions="0.6299841 0.01674641 0.02631579" />
    <glyph index="119" dimentions="0.854067 0.02791069 0.0199362" />
    <glyph index="120" dimentions="0.5518341 0.03668262 0.04226475" />
    <glyph index="121" dimentions="0.546252 0.03349282 0.04226475" />
    <glyph index="122" dimentions="0.5566188 0.0430622 0.04226475" />
    <glyph index="123" dimentions="0.2304625 0.01834131 0.05502392" />
    <glyph index="124" dimentions="0.1706539 0.0430622 0.06220096" />
    <glyph index="125" dimentions="0.2304625 0.04066985 0.03349282" />
    <glyph index="126" dimentions="0.3221691 0.01913876 0.03269538" />
    <glyph index="163" dimentions="0.585327 0.03110048 0.03429027" />
    <glyph index="223" dimentions="0.6642743 0.04545455 0.03907496" />

"""
print("manual input only: ")
for c in sorted(list(m-s)): print(c,end='')
print('')
s=list(s.union(m))
s.sort()

with open("configoutput.xml",'w') as fp:
    fp.write(orifrontface)
    for c in s: fp.write('  <Letter code="%d" name="uni%04X"/>\t<!-- %s -->\n' % (ord(c),ord(c),c))
    fp.write("\n</Font>")


with open("3dglyphlist.txt","w") as ttxt:
    for c in s:
        ttxt.write(c)

with open("fontdim.xml","w") as ttxt:   #<glyph index="0xac00" dimentions="0.6 0.05 0.025" />
    ttxt.write(dimfrontface)
    for c in s:
        ttxt.write('    <glyph index="0x%04x" dimentions="0.615 0.05 0.025" />\n' % ord(c))
    ttxt.write('\n  </glyphsTable>\n</fontDimentions>')