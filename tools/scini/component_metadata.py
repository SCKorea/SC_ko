"""Shared pure-Python ship component classification metadata.

Kept free of XML/third-party imports so both ``scini.feature_generators`` and
``scini.missions`` can share the same class/size/grade definitions without
creating package cycles or forcing ``lxml`` at import time.
"""

import re

COMPONENT_CLASSES: dict[str, str] = {
    "Military": "군용",
    "Industrial": "산업",
    "Civilian": "민간",
    "Competition": "경기",
    "Stealth": "스텔스",
    "Cooler": "쿨러",
    "Shield": "실드",
    "PowerPlant": "파워",
    "QuantumDrive": "퀀텀드라이브",
    "Radar": "레이더",
    "MissileLauncher": "미사일",
    "WeaponDefensive": "실드",
    "FuelTank": "연료탱크",
    "FuelIntake": "연료흡입",
    "WeaponGun": "기총",
    "Turret": "터렛",
    "TurretBase": "터렛",
    "MiningLaser": "채광",
    "SalvageLaser": "샐비징",
    "BombRack": "폭탄",
    "Bomb": "폭탄",
    "EMP": "EMP",
    "TractorBeam": "트랙터",
    "Seat": "SEAT",
    "Bed": "BED",
    "Scanner": "SCAN",
    "SelfDestruct": "자폭",
}

SIZE_ABBREV: dict[str, str] = {
    "00": "S00",
    "0": "S0",
    "1": "S1",
    "2": "S2",
    "3": "S3",
    "4": "S4",
    "5": "S5",
    "6": "S6",
    "7": "S7",
    "8": "S8",
    "9": "S9",
}

GRADE_ABBREV: dict[str, str] = {"A": "A", "B": "B", "C": "C", "D": "D"}

SIZE_RE = re.compile(r"Size:\s*S?(\d+)")
GRADE_RE = re.compile(r"Grade:\s*([A-Da-d])")
CLASS_RE = re.compile(r"Class:\s*(\w+)")
ITEM_TYPE_RE = re.compile(r"Item Type:\s*([^\r\n\\]+)")
