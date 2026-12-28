# 스타 시티즌 유저 한국어 프로젝트

[스타 시티즌 유저 한국어 프로젝트](https://sc.galaxyhub.kr)의 번역 저장소입니다. 번역은 셀프 호스팅 Weblate(`https://cat.galaxyhub.kr`)에서 진행하며, 기여 방법은 관리자에게 문의하십시오.

게임용 번역은 **기본 번역 1개와 독립적인 부가기능 부분 파일**로 생성합니다. 패처는 선택한 릴리즈의 기본 번역과 사용자가 체크한 부가기능만 내려받아 우선순위 순서로 연결하고, 완성된 `global.ini` 하나를 설치합니다. 모든 빌드·추출 도구는 **WSL(Linux) 환경**을 전제로 동작합니다.

## 관련 문서

| 문서 | 내용 |
| --- | --- |
| [WORKFLOW.md](WORKFLOW.md) | 원문 갱신 → Weblate 반영·번역 → 릴리즈 후보 생성·검증 → 발행까지의 전체 작업 플로우 |
| [tools/AGENTS.md](tools/AGENTS.md) | 도구 아키텍처, 부가기능 생성·합성 계약, 데이터 경계 및 유지보수 지침 |
| [INSTALLATION.md](INSTALLATION.md) | 유저 한국어 패치 설치 안내 |
| [QNA.md](QNA.md) | 자주 묻는 질문 |
| [CREDIT.md](CREDIT.md) | 저작권·라이선스 및 크레딧 |

## 디렉터리 구조

| 경로 | 용도 |
| --- | --- |
| `Weblate/en/global.ini`, `Weblate/ko/global.ini` | Weblate 원문과 한국어 작업 파일 |
| `Data/Localization/english/global.ini` | StarBreaker로 추출한 게임 영문 원문 |
| `Data/Localization/english/archive/` | 빌드별 로컬 영문 원문 보관 (Git 무시) |
| `Data/Datacore/archive/<version>/` | 미션 부가기능 생성용 로컬 DataForge 캐시 및 `.lookups/` (Git 무시) |
| `Data/Localization/korean_(south_korea)/global.ini` | 부가기능 없는 기본 번역 |
| `release/variants.json` | 부가기능 카탈로그(표시명·설명·우선순위·기본 선택·생성 설정) |
| `release/base/global.ini` | 배포 후보의 기본 번역 |
| `release/features/<id>.ini` | 기능별 접미사만 담은 부분 파일 |
| `release/build-manifest.json` | 빌드 정보, 입력·산출물 해시와 항목 수 |
| `release/assets/` | GitHub Release 첨부 후보 (Git 무시) |
| `release/old_assets/` | 직전 릴리즈 후보 `release/assets/` 비교용 보관 (Git 무시) |
| `release/local/` | 로컬 합성 결과와 이전 산출물 백업 (Git 무시) |
| `tools/` | 원문 추출, 부가기능 생성, 릴리즈 패키징·검증 스크립트 및 테스트 |

실행 환경 준비와 단계별 명령은 [WORKFLOW.md](WORKFLOW.md)를 참조하십시오.

## 독립적인 부가기능

| ID | 표시명 | prior | 생성기 | 내용 |
| --- | --- | ---: | --- | --- |
| `bp` | 청사진 | 10 | `mission` | 청사진 태그(`[BP]`/`[BP?]`), 확률, 보상 풀 목록(풀별 구분·부품 태그) |
| `rep` | 평판 | 20 | `mission` | 평판 태그, 획득량·실패 패널티 및 평판 트랙 표시 |
| `cd` | 쿨다운 | 30 | `mission` | 완수·파기 후 재수행 대기 시간 |
| `detail` | 미션 상세 정보 | 40 | `mission` | 전투 유형, 미션 종류, 난이도, 스폰, 에이스 파일럿(`[ACE]`/`[ACE?]`), 터렛 |
| `item_reward` | 아이템 보상 | 45 | `mission` | 일반 아이템 보상 목록 |
| `ship_en` | 함선 영문 이름 | 50 | `ship_names` | 번역된 함선 이름의 영문 병기 |
| `location_en` | 지명 영문 이름 | 60 | `location_names` | 번역된 지명의 영문 병기 |
| `comp` | 부품 | 70 | `component_labels` | 부품 이름에 클래스·사이즈·등급 표시(예: `[군용/S2/A]`) |

- 기본 선택은 `["bp", "rep", "cd", "ship_en", "location_en"]`입니다. 모든 체크를 해제한 `[]`는 기본 번역만 설치합니다. `item_reward`, `detail`, `comp`는 기본 선택에 포함되지 않습니다.
- `release/variants.json`은 `schema_version: 2`를 사용합니다. 각 항목에는 `id`, `name`, `description`, 음이 아닌 32비트 정수 `prior`, `generator`가 필요하며 `mission`과 `component_labels` 생성기는 `flags`도 사용합니다. 작은 `prior`부터 연결하며 동률은 ASCII ID 순서를 사용하고 최종 합성 시 경고합니다.
- 기존 생성기를 이용하는 기능은 `variants.json`을 수정하고 릴리즈를 다시 생성하면 패처 목록과 첨부 목록에 자동 반영됩니다(삭제한 ID는 `default_selection`에서도 제거). 새 알고리즘은 `tools/scini/feature_generators.py`의 `GENERATORS`에 등록하며, 패처에는 ID별 코드를 추가하지 않습니다.
- 부분 파일은 본문을 반복하지 않고 접미사만 담습니다. 예를 들어 기본에 `vehicle_NameRSI_Aurora_MR=RSI 오로라 Mk I MR`, `ship_en`에 `vehicle_NameRSI_Aurora_MR= [RSI Aurora Mk I MR]`가 있으면 최종 값은 `RSI 오로라 Mk I MR [RSI Aurora Mk I MR]`입니다. 접미사의 선행 공백, 전체 키(`,P` 포함), 리터럴 `\n`을 보존하며 결과는 UTF-8 BOM, LF, 마지막 줄바꿈으로 통일합니다.

## Release 형식과 패처 계약

단일 GitHub Release에는 검증된 후보의 아래 파일을 함께 첨부합니다.

- `sc-ko-<tag>-base.zip`: `global.ini` 하나를 압축한 기본 번역 (고정 타임스탬프·권한으로 재현 가능)
- `sc-ko-<tag>-<id>.ini`: 카탈로그의 모든 기능 파일
- `sc-ko-<tag>-variants.json`
- `sc-ko-<tag>-build-manifest.json`

패처와 검증기의 공통 규칙:

- 기본·기능 첨부물 모두 manifest에 지정된 `.ini` 또는 `.zip`을 지원합니다. `path`는 로컬 INI 경로, `sha256`은 압축 해제된 정규 INI의 해시이며 ZIP은 다운로드 파일 자체의 `asset_sha256`도 필수로 검증합니다.
- ZIP 안의 INI는 위치·대소문자와 관계없이 단일 파일만 메모리에서 읽습니다(디스크 추출 금지). INI가 없으면 파일 누락으로 처리해 기본 번역은 설치를 중단하고 선택 기능은 경고 후 제외합니다. INI가 여러 개이거나 ZIP/INI가 손상되면 오류로 처리합니다. ZIP 다운로드는 256 MiB, 압축 해제된 INI는 150 MiB까지 지원합니다.
- 실제 설치 ZIP에는 `data/Localization/korean_(south_korea)/global.ini`만 들어갑니다. 기본/메타데이터 누락, 해시 불일치, 인증·통신 실패는 설치 전에 중단하며 로컬 후보 검증에서는 어떤 첨부물이든 누락되면 실패합니다.
- 기존 선택은 업데이트 시 유지하며 새 기능을 자동으로 체크하지 않습니다. 제거된 저장 ID는 안내 후 제외하고, `InstalledFeatures: null`과 명시적 기본 선택 `[]`을 구분합니다. 구형 4-ZIP 릴리즈는 해당 태그의 카탈로그로 1개 팩만 선택하며, 손상된 신형 메타데이터를 구형 형식으로 대체하거나 `master` 카탈로그로 폴백하지 않습니다.
- Python/C# 합성 바이트 일치 픽스처는 `tools/tests/fixtures/feature-compose.json`에서 관리합니다.
