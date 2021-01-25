# 3D 글꼴 글자 생성기
# filterkeyword.txt에 찾을 키워드를 줄로 구분해 넣어주세요.
#   i.e) interaction_ 가 파일에 적혀있다면 interaction_로 시작하는 글을 포함합니다.
# global.ini을 읽어 키워드로 시작되는 문자열을 읽습니다.
# 키워드에 해당하는 글자는 3dglyphlist.txt에 정리하고, 유니코드 목록 configoutput.xml를 생성합니다.

# config.xml 앞 부분이 하드코딩된 관계로, 앞 부분에 변경사항이 있는 경우 아래 코드를 수정해야 합니다.

import configparser
INIPATH="./data/Localization/Korean/global.ini"
with open(INIPATH, 'r') as f:
    config_string = '[DEFAULT]\n' + f.read()
config = configparser.ConfigParser(delimiters='=',strict=False)
config.optionxform=str
config.read_string(config_string)

targetfulllist=[]
s=set()
with open("filterkeyword.txt",'r') as ff:
    for keyword in ff.readlines():
        targetfulllist.append(keyword[:-1])
for key in config['DEFAULT']:
    for filt in targetfulllist: 
        if key.startswith(filt):
            for cha in config['DEFAULT'][key]:
                if ord('가') <= ord(cha) <= ord('힣') :
                    s.add(cha)
            break
orifrontface="""<?xml version="1.0" encoding="utf-8"?>
<Bugfix enabled="true">
  <StackCorruption1 />
</Bugfix>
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

fp = open("configoutput.xml",'w')
fp.write(orifrontface)
s=list(s)
s.sort()
with open("3dglyphlist.txt","w") as ttxt:
    for c in s:
        ttxt.write(c)
for c in s: fp.write('  <Letter code="%d" name="uni%04X"/>\t<!-- %s -->\n' % (ord(c),ord(c),c))
fp.write("\n</Font>")
fp.close()