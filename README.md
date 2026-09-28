# 스타 시티즌 한국어 번역 작업

샤타곤, MSF가 함께 진행하는 [스타 시티즌 유저 한국어 프로젝트](https://sc.galaxyhub.kr)의 작업 저장소입니다.

Weblate에서 편집한 번역을 게임용 `global.ini`로 만들고, 한 태그의 Release에 네 가지 variant를 제공하는 작업 저장소입니다. 사용자 설치 방법은 통합 저장소의 `INSTALLATION.md`를 참고합니다.

## 디렉터리

- `Weblate/en/global.ini`, `Weblate/ko/global.ini`: Weblate 원문과 한국어 작업 파일
- `Data/Localization/english/global.ini`: StarBreaker로 추출한 게임 원문
- `Data/Localization/english/archive/`: 빌드별 원문 비교용 로컬 보관 파일
- `Data/Datacore/archive/`: 미션 정보 생성에 쓰는 DataForge 로컬 캐시
- `Data/Localization/korean_(south_korea)/global.ini`: 기본(`standard`) 게임용 번역
- `release/variants.json`: 네 variant의 ID, 설명, 생성 플래그
- `release/variants/`, `release/build-manifest.json`: 태그에 포함할 결과와 입력·결과 해시
- `release/assets/`: GitHub Release에 첨부할 ZIP 네 개와 릴리즈 노트 초안. Git에서는 무시됩니다.

`Data`와 `data`를 저장소에 함께 두지 않습니다. ZIP 안의 설치 경로만 `data/Localization/korean_(south_korea)/global.ini`입니다.

## 준비

Linux/WSL에서 `tools/StarBreaker/target/release/starbreaker`를 빌드하고, `tools/requirements.txt`의 Python 패키지를 설치합니다. 스크립트는 `tools/`에서 실행합니다.

```bash
cd tools
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

`scini/getter.py`에서 StarBreaker 실행 파일과 게임 설치 경로를 확인합니다. 원문 업데이트를 자동 push할 때는 해당 Git 브랜치에 upstream이 필요합니다. Weblate API를 쓰는 경우에는 `tools/.weblate_token`을 로컬에 둡니다. 토큰, 게임 파일 캐시, ZIP 산출물은 커밋하지 않습니다.

## 원문 업데이트와 번역

1. 게임을 업데이트하고 `tools/sc_config.py`의 `SC_CHANNEL`을 LIVE/PTU 등 실제 설치 채널로 설정합니다. 추출, 미션 후처리, 릴리즈 생성이 이 값을 함께 사용합니다.
2. 원문 갱신 전 현재 브랜치의 추적 파일 변경을 정리합니다. `cd tools && python update_src.py`를 실행합니다. 이 명령은 upstream을 먼저 fast forward하고, StarBreaker로 원문과 DataForge를 추출하고, Weblate 원문 파일에 차이가 있을 때만 커밋·push합니다. 원문이 같으면 커밋하지 않습니다.
3. `Data/Localization/english/archive/`의 이전 빌드와 새 빌드를 비교하여 변경 문자열을 확인합니다. Weblate에서 기존 `Recently Updated` 라벨을 제거하고, **새 게임 버전**이면 기존 `PTU` 라벨도 제거합니다. 새로 추가·변경된 문자열에는 현재 작업 채널에 맞춰 `PTU` 또는 `Recently Updated` 라벨을 적용합니다. 라벨 부여는 현재 수동 작업입니다.
4. Weblate에서 번역을 진행하고 저장소로 push한 뒤, 작업 브랜치에서 pull합니다. 운영 Weblate의 Git URL, push 브랜치, 파일 마스크는 관리 화면에서 확인하고 저장소 전환 시 갱신합니다.

`python merge_sections.py`는 단일 `global.ini`를 수동 생성할 때 사용합니다. `--bp --rep`는 청사진과 평판, `--cd`는 쿨다운, `--detail`은 기타 미션 세부 정보를 추가합니다. 정식 릴리즈에는 아래 `make_release.py`를 사용하여 네 결과를 한 번에 만듭니다.

## 단일 릴리즈 준비

기존 태그와 중복되지 않는 태그를 정한 뒤 `tools/`에서 실행합니다.

```bash
python make_release.py --tag 0.69.0 --game-version 4.10.2 --expected-build 4100_12660092
python verify_release.py
```

| ID | 표시명 | 미션 정보 |
| --- | --- | --- |
| `standard` | 기본 | 없음 |
| `bp` | BP | 청사진·평판 |
| `cd` | BP + 쿨다운 | 청사진·평판·쿨다운 |
| `all` | 전체 | 모든 미션 정보 |

기본 선택은 `all`이고, 선택한 asset이 없으면 패쳐가 경고 후 같은 릴리즈의 `standard`를 시도합니다. 기본 asset도 없거나 ZIP이 잘못되면 설치 전에 실패합니다. 구형 릴리즈는 해당 태그의 기존 소스 ZIP을 사용합니다.

`verify_release.py`는 네 INI와 ZIP, ZIP 내부 경로, 기본 `global.ini`, 입력·결과 해시를 확인합니다. `release/assets/sc-ko-<tag>-release-notes.md`의 `[작성]`을 실제 번역 변경 사항으로 바꾼 뒤 결과 파일과 `release/build-manifest.json`을 검토합니다. 같은 검수된 커밋에 단일 태그를 붙이고 GitHub Release 하나에 `sc-ko-<tag>-{standard,bp,cd,all}.zip` 네 개를 첨부합니다. 릴리즈 전 호환 패쳐의 Windows 설치와 비공개 asset 다운로드를 검증합니다.

`--game-version`은 사용자에게 표시할 게임 버전이며, `--expected-build`는 실제 데이터팩의 버전·빌드 번호를 검증합니다. 위 예시는 대상 버전이 4.10.2이고 LIVE 데이터팩 기준이 4.10.0 / 12660092인 경우입니다.

전환 문제가 생기면 Weblate 연결을 이전 URL/브랜치로 복원하고 이전 SC_ko 태그를 계속 사용합니다. 발행한 태그나 asset은 덮어쓰지 않고 새 버전으로 다시 발행합니다.
