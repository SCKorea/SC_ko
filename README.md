# 스타 시티즌 유저 한국어 프로젝트

[스타 시티즌 유저 한국어 프로젝트](https://sc.galaxyhub.kr)의 번역 저장소입니다. 번역은 Weblate에서 진행하며 기여 방법은 관리자에게 문의하십시오.

게임용 번역은 **기본 번역 1개와 독립적인 부가기능 부분 파일**로 생성합니다. 패처는 선택한 릴리즈의 기본 번역과 체크한 기능만 내려받아 우선순위 순서로 연결하고, 완성된 `global.ini` 하나를 설치합니다.

## 디렉터리와 준비

| 경로 | 용도 |
| --- | --- |
| `Weblate/en/global.ini`, `Weblate/ko/global.ini` | Weblate 원문과 한국어 작업 파일 |
| `Data/Localization/english/global.ini` | StarBreaker로 추출한 원문 |
| `Data/Localization/english/archive/` | 빌드별 로컬 원문 보관 |
| `Data/Datacore/archive/` | 미션 정보 생성용 로컬 DataForge 캐시 |
| `Data/Localization/korean_(south_korea)/global.ini` | 부가기능 없는 기본 번역 |
| `release/variants.json` | 표시명·설명·우선순위·기본 선택·생성 설정 |
| `release/base/global.ini` | 배포 후보의 기본 번역 |
| `release/features/<id>.ini` | 기능별 접미사만 담은 부분 파일 |
| `release/build-manifest.json` | 빌드 정보, 입력/산출물 해시와 항목 수 |
| `release/assets/` | GitHub Release 첨부 후보; Git 무시 |
| `release/local/` | 로컬 합성 결과와 이전 산출물 백업; Git 무시 |

Linux/WSL에서 `tools/StarBreaker/target/release/starbreaker`를 준비하고 NEWTRY의 가상환경을 사용합니다.

```bash
# NEWTRY에서 최초 준비
python3 -m venv .venv
source .venv/bin/activate
pip install -r tools/requirements.txt

# 이후 도구 실행
cd tools
source ../.venv/bin/activate
```

게임 경로는 `scini/getter.py`, 작업 채널과 자동 커밋 여부는 `tools/sc_config.py`에서 확인합니다. 토큰·인증서·게임 캐시·첨부 후보는 커밋하지 않습니다.

## 원문 갱신과 번역

1. 게임을 업데이트하고 `SC_CHANNEL`을 실제 설치 채널인 LIVE/PTU 등으로 설정합니다. 추출과 릴리즈 생성이 이 값을 함께 사용합니다.
2. 현재 작업 변경을 검토한 뒤 `python update_src.py`를 실행합니다. 설정된 upstream을 먼저 fast forward하고 StarBreaker로 원문/DataForge를 추출합니다. 자동 커밋이 켜졌으면 변경된 생성 원문만 커밋·push하며, 원문이 같으면 커밋하지 않습니다. upstream 설정이 필요합니다.
3. 새 게임 버전이면 Weblate의 이전 PTU 라벨을 정리하고, 갱신된 원문에는 작업 채널에 맞는 `PTU` 또는 `Recently Updated` 라벨을 적용합니다. 라벨 처리는 현재 수동이며 스크립트가 변경 문자열 검색식을 안내합니다. Weblate API 보조 함수를 사용할 때는 `tools/.weblate_token`이 필요합니다.
4. Weblate 번역이 저장소로 push된 뒤 작업 브랜치에서 pull합니다. 연결 URL, 브랜치와 파일 마스크는 운영 Weblate 관리 화면에서 확인합니다.

`python make_sections.py`는 추출된 원문을 Weblate용 섹션으로 다시 쓰는 명령입니다. 릴리즈 검증이나 로컬 합성에는 원문 갱신 명령을 실행할 필요가 없습니다.

## 독립적인 부가기능

| ID | 표시명 | prior | 내용 |
| --- | --- | ---: | --- |
| `bp` | 청사진 | 10 | 청사진 태그, 보상 목록과 확률 |
| `rep` | 평판 | 20 | 평판 태그, 획득량과 실패 패널티 |
| `cd` | 쿨다운 | 30 | 완수·파기 후 재수행 대기 시간 |
| `detail` | 미션 상세 정보 | 40 | 미션 유형·난도·교전·대상 등의 상세 정보 |
| `item_reward` | 아이템 보상 | 45 | 일반 아이템 보상 목록 |
| `ship_en` | 함선 영문 이름 | 50 | 번역된 함선 이름의 영문 병기 |
| `location_en` | 지명 영문 이름 | 60 | 번역된 지명의 영문 병기 |

최초 기본 선택은 `["bp", "rep", "cd", "ship_en", "location_en"]`입니다. 모든 체크를 해제한 `[]`는 기본 번역만 설치합니다. 아이템 보상은 상세 정보와 별개이며 기본 선택에 포함되지 않습니다.

`variants.json`은 `schema_version: 2`를 사용합니다. 각 항목에는 `id`, `name`, `description`, `prior`, `generator`가 필요하며 미션 생성기는 `flags`도 사용합니다. `default_selection`은 ID 목록입니다. 작은 `prior`부터 연결하며 동률은 ASCII ID 순서를 사용하고 최종 합성 시 경고합니다.

기존 생성기를 이용하는 기능은 JSON에 추가·삭제한 뒤 릴리즈를 다시 생성하면 패처 목록과 첨부 목록에 자동 반영됩니다. 삭제한 ID는 기본 선택에서도 제거합니다. 새 알고리즘은 `tools/scini/feature_generators.py`의 `GENERATORS`에 등록합니다. 패처에는 ID별 코드를 추가하지 않습니다.

부분 파일은 본문을 반복하지 않습니다. 예를 들어 기본에 `vehicle_NameRSI_Aurora_MR=RSI 오로라 Mk I MR`, `ship_en`에 `vehicle_NameRSI_Aurora_MR= [RSI Aurora Mk I MR]`가 있으면 최종 값은 `RSI 오로라 Mk I MR [RSI Aurora Mk I MR]`입니다. 접미사의 선행 공백, 전체 키와 리터럴 `\n`을 보존합니다. 결과는 UTF-8 BOM, LF와 마지막 줄바꿈으로 통일합니다.

## 후보 생성과 합성 확인

`tools/`에서 실행합니다. 아래는 2026-10-03 PTU `4102_12839153`을 대상으로 한 `0.67.2` 후보 예시입니다. 발행된 태그는 재사용하지 않습니다.

```bash
python make_release.py --tag 0.67.2 --game-version 4.10.2 --expected-build 4102_12839153
python verify_release.py
python compose_release.py
python -m unittest discover -s tests -v
```

`--game-version`은 표시할 게임 버전, `--expected-build`는 실제 빌드 검증값입니다. 빌드 번호만 지정해도 됩니다. `--channel PTU`는 설정 파일을 바꾸지 않고 이번 실행의 채널을 지정하며, `--output-root <경로>`는 별도 후보를 만듭니다.

생성기는 기본 1개와 기능 N개를 staging에서 검증한 뒤 반영합니다. 기본 번역의 로컬 INI는 유지하고 Release용으로 `global.ini` 하나를 담은 ZIP을 만듭니다. ZIP의 timestamp와 권한은 고정하여 같은 입력의 첨부물이 재현되도록 합니다. 이전 생성물은 `release/local/backups/`에 보관하고, 삭제된 기능이나 구형 전체 결과가 새 첨부 후보에 섞이지 않게 합니다. 검증기는 카탈로그/manifest, 키 집합·중복·형식, 항목 수·입력/결과 해시, 압축 해제된 첨부 파일의 바이트, 오래된 산출물과 기본/기본 선택/전체 조합을 검사합니다.

스탠드얼론 `compose_release.py`는 파일 상단의 `SELECTED_FEATURE_IDS`를 읽어 `release/local/global.ini`를 만듭니다. 목록을 수정하면 다른 조합을 확인할 수 있고 `[]`는 기본과 같습니다. `--root`와 `--output`도 지원합니다. 검증 실패 시 기존 출력은 보존되며 게임 설치나 네트워크 접속은 하지 않습니다.

원문/번역에서 간단히 재생성하려면 `python merge_sections.py`로 기본 번역을 만듭니다. `python merge_sections.py --features bp rep ship_en`, 개별 `--bp --rep` 등의 플래그, 또는 `--all`을 주면 로컬 합성 결과를 추가로 만듭니다. 정식 배포에는 `make_release.py` 후보를 사용합니다.

Python/C#의 공통 기대 바이트는 `tools/tests/fixtures/feature-compose.json`에서 검증합니다. 패처의 테스트 실행 방법은 `SCLauncher_dev/SCTools/SCTool_Redesigned/Tests/FeatureComposition/README.md`를 참조하십시오.

## Release 첨부와 패처 동작

같은 검증 후보의 다음 파일을 **단일 Release**에 첨부합니다.

- `sc-ko-<tag>-base.zip`: `global.ini` 하나를 압축한 기본 번역
- `sc-ko-<tag>-<id>.ini`: 카탈로그의 모든 기능 파일
- `sc-ko-<tag>-variants.json`
- `sc-ko-<tag>-build-manifest.json`

`release/assets/sc-ko-<tag>-release-notes.md`를 실제 변경 내용으로 정리하고 검수된 커밋에 태그를 붙입니다. 생성 스크립트는 태그 생성이나 원격 발행을 자동으로 하지 않습니다. **호환 패처를 먼저 배포한 뒤 새 번역 Release를 공개**합니다. 이전 태그·asset은 덮어쓰지 않습니다.

패처와 검증기는 기본·기능 첨부물 모두 manifest에 지정된 `.ini` 또는 `.zip`을 지원합니다. `path`는 계속 로컬 INI 경로이며, `sha256`은 압축 해제된 INI의 해시입니다. ZIP은 다운로드 파일 자체의 `asset_sha256`도 필수로 기록합니다. 기존 직접 INI 릴리즈는 추가 필드 없이 지원합니다.

패처는 선택한 태그의 metadata를 읽고 기본 파일과 선택한 접미사의 해시·INI를 검증한 뒤 로컬에서 합성합니다. ZIP 안의 INI는 위치나 대소문자와 관계없이 하나만 읽고 메모리에서 압축을 풉니다. INI가 없으면 파일 누락으로 처리하여 기본 번역은 설치를 중단하고 선택 기능은 경고 후 제외합니다. INI가 여러 개이거나 ZIP/INI가 손상되면 오류로 처리합니다. ZIP 다운로드는 256 MiB, 압축 해제된 INI는 150 MiB까지 지원합니다. 실제 설치 ZIP에는 `data/Localization/korean_(south_korea)/global.ini`만 들어갑니다. 기본/metadata 누락, 해시 불일치, 인증·통신 실패는 설치 전에 중단합니다. 로컬 후보 검증에서는 어떤 첨부물이든 누락되면 실패합니다.

기존 선택은 업데이트 때 유지하며 새 기능을 자동으로 체크하지 않습니다. 제거된 저장 ID는 안내 후 제외합니다. `InstalledFeatures: null`과 명시적 기본 선택 `[]`를 구분하고, 성공 후에만 실제 적용 목록을 저장합니다. 구형 `bp/cd/all` 기록을 이관할 때는 당시 항상 포함됐던 아이템 보상도 복원합니다.

구형 네 ZIP Release는 해당 태그의 카탈로그를 읽어 체크박스로 팩 하나만 선택합니다. 구형 카탈로그가 404이고 기본 ZIP이 확인되면 안내와 함께 기본 번역만 제공합니다. 등록된 역사적 asset 없는 태그는 기존 소스 ZIP을 사용합니다. 손상된 신형 metadata를 구형 형식으로 바꾸거나 master 카탈로그로 대체하지 않습니다.
