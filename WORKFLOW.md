# 번역 작업 및 배포 플로우

이 문서는 WSL 환경과 셀프 호스팅 Weblate(`cat.galaxyhub.kr`)를 연동해 **원문 갱신 → Weblate 반영 및 번역 → 번역 파일(릴리즈 후보) 생성·검증 → GitHub Release 발행**까지 수행하는 사용자 작업 절차를 정리합니다.

> **주의**: `Data/Localization/english/global.ini`, `Weblate/*/global.ini`, `Data/Datacore/` 등의 원본 데이터 파일은 크기가 매우 크므로 수동으로 전체를 열거나 출력하지 마십시오. 토큰(`tools/.weblate_token`), 인증서, 로컬 설정(`tools/sc_config.py`), 게임 캐시 및 `release/assets/`, `release/old_assets/`, `release/local/`은 커밋하지 않습니다.

---

## 0. 사전 준비 (최초 1회 및 작업 전 확인)

모든 Python 도구는 **WSL(Linux) 환경**에서 `NEWTRY/.venv` 가상환경으로 실행하는 것을 전제합니다.

1. **StarBreaker 바이너리 준비**: `tools/StarBreaker/target/release/starbreaker`가 실행 가능해야 합니다.
2. **가상환경 준비 (최초 1회)**:
   ```bash
   # NEWTRY 루트에서 실행
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r tools/requirements.txt
   ```
3. **도구 실행 환경 활성화 (매 작업 시)**:
   ```bash
   cd tools
   source ../.venv/bin/activate
   ```
4. **로컬 경로·채널 설정 확인**:
   - 게임 설치 경로: `tools/scini/getter.py`의 `SC_PATH` (기본값 `/mnt/c/Games/StarCitizen`)
   - 작업 채널·옵션: `tools/sc_config.py` (기본값은 Git 추적 유지; 로컬 변경을 커밋에서 제외하려면 `git update-index --skip-worktree tools/sc_config.py` 설정)
     - `SC_CHANNEL`: 대상 게임 채널 (`SC_Channel.LIVE`, `PTU`, `EPTU`, `TECHPREVIEW`, `HOTFIX`)
     - `USE_AUTOCOMMIT`: `True`이면 `update_src.py`가 upstream fast-forward 후 변경된 생성 원문만 자동 커밋·push합니다. `False`이면 로컬 파일만 갱신하며 Git 반영은 직접 수행합니다.
     - `SKIP_DATACORE`: `False`이면 미션 부가기능 생성용 DataForge XML도 함께 추출·캐시합니다.

---

## 1. 원문 갱신 (`update_src.py`)

게임 클라이언트가 업데이트되면 새 영문 원문과 DataForge 캐시를 추출해 Weblate용 원문 파일을 갱신합니다.

1. 스타 시티즌 게임 클라이언트를 대상 채널(`LIVE`/`PTU` 등)로 업데이트합니다.
2. `tools/sc_config.py`에서 `SC_CHANNEL`, `USE_AUTOCOMMIT`, `SKIP_DATACORE` 값을 확인합니다.
3. 로컬 작업 트리의 미커밋 변경 사항을 점검합니다 (`USE_AUTOCOMMIT = True`인 경우 브랜치에 upstream이 설정되어 있어야 합니다).
4. `tools/` 디렉터리에서 원문 갱신 스크립트를 실행합니다.
   ```bash
   python update_src.py
   ```
   - `USE_AUTOCOMMIT = True`일 때만 먼저 설정된 upstream을 `fetch` 및 `--ff-only` 병합합니다.
   - StarBreaker로 게임 `Data.p4k`에서 영문 `global.ini`를 추출해 `Data/Localization/english/global.ini`와 `Data/Localization/english/archive/global_ref_<version>.ini`에 저장합니다. (같은 버전의 아카이브가 이미 존재하면 `_newer.ini`로 저장하고 갱신을 종료합니다.)
   - `SKIP_DATACORE = False`이고 해당 버전 캐시가 없으면 `Data/Datacore/archive/<version>/libs/foundry/records/`에 필요한 DataForge 서브트리만 필터링해 저장합니다.
   - 추출된 원문을 `General`, `Dialog`, `Placeholder` 섹션으로 분류해 `Weblate/en/global.ini`에 기록하고, 원문 앞뒤 공백 정보(`tools/leading_trailing_space_info.pkl`)를 갱신합니다.
   - `USE_AUTOCOMMIT = True`이면 변경된 `Weblate/en/global.ini`와 `Data/Localization/english/global.ini`만 `Update source text to <version>` 메시지로 커밋·push합니다(내용 변화가 없으면 커밋·push하지 않음).
5. `USE_AUTOCOMMIT = False`로 실행했다면 변경된 `Data/Localization/english/global.ini`와 `Weblate/en/global.ini`를 검토한 뒤 직접 커밋·push합니다.

> **참고**: `Data/Localization/english/global.ini`를 수동으로 수정한 뒤 `Weblate/en/global.ini`만 다시 생성할 때는 `python make_sections.py`를 사용합니다.

---

## 2. Weblate 갱신 및 라벨 정리

원문 커밋이 원격 저장소에 반영되면 셀프 호스팅 Weblate(`https://cat.galaxyhub.kr`)에 변경을 반영합니다.

1. Weblate가 원격 저장소의 최신 원문 커밋을 가져왔는지 확인합니다(자동 웹훅 또는 Weblate 관리 화면의 저장소 업데이트). 연결 URL, 브랜치, 파일 마스크 설정은 운영 Weblate 관리 화면에서 관리합니다.
2. 게임 버전이 새로 올라갔다면 이전 버전에 붙어 있던 `PTU` 등 구버전 라벨을 정리합니다.
3. 갱신된 원문 문자열에 채널에 맞는 라벨(`PTU` 또는 `Recently Updated`)을 적용합니다.
   - 라벨 적용은 현재 수동이며, `update_src.py`가 출력하는 검색식을 Weblate에서 그대로 사용할 수 있습니다.
     ```text
     added:>=today or (changed:>=today and change_action:>="Source string changed")
     ```
   - `update_src.py`의 Weblate API 보조 함수(`add_weblate_label`)를 별도로 호출할 때만 `tools/.weblate_token` 파일이 필요하며, 일반 추출·Git 파이프라인에서는 토큰을 읽지 않습니다.

---

## 3. 번역 수행 및 로컬 저장소 반영

1. 번역 참여자들이 Weblate에서 `Weblate/ko/global.ini` 번역을 진행하고 검수합니다.
   - 필요 시 `tools/scini/checker.py`의 변수/파라미터 형식 검사 기준(`SCVariableCheck`, `SCParameterCheck`)에 맞춰 형식 오류를 확인합니다.
2. Weblate의 번역 커밋이 원격 Git 저장소에 push된 뒤, 로컬 작업 브랜치에서 `git pull`을 실행해 최신 `Weblate/ko/global.ini`를 가져옵니다.

---

## 4. 번역 파일(릴리즈 후보) 생성 및 검증

최신 원문(`Data/Localization/english/global.ini`), 번역(`Weblate/ko/global.ini`), DataForge 캐시(`Data/Datacore/archive/<version>/`)가 준비되면 `tools/`에서 릴리즈 후보를 생성하고 검증합니다. (릴리즈 검증이나 로컬 합성에는 `update_src.py`를 다시 실행할 필요가 없습니다.)

### 4.1 정식 릴리즈 후보 생성 및 검증

```bash
cd tools
source ../.venv/bin/activate

python make_release.py --tag <새_태그> --game-version <major.minor.patch> --expected-build <빌드번호_또는_version_build>
python verify_release.py
python compose_release.py
python -m unittest discover -s tests -v
```

- `--tag`: 새 단일 Release 태그(이미 존재하는 Git 태그는 재사용할 수 없습니다).
- `--game-version`: 표시할 게임 버전(예: `5.0.0`, `4.10.3`). 생략하면 `data_version` 앞부분에서 자동 해석합니다.
- `--expected-build`: 실제 게임 빌드 검증값(빌드 번호만 또는 `version_build` 전체 지정 가능).
- `--channel <채널>`: `tools/sc_config.py`를 수정하지 않고 이번 실행의 채널만 임시 지정합니다(예: `--channel LIVE`).
- `--output-root <경로>`: 현재 저장소의 입력을 사용해 별도 디렉터리에 격리된 후보를 생성합니다(검증 시 `python verify_release.py --root <경로> --input-root ..`).

`make_release.py`는 기본 번역 1개와 `release/variants.json` 카탈로그의 독립적인 부가기능 접미사 파일 N개를 임시 staging에서 생성·검증한 뒤 반영합니다. 이전에 생성한 `release/assets/`가 있으면 비교할 수 있도록 `release/old_assets/`로 이동(기존 `release/old_assets/`는 삭제)하며, 그 외 이전 생성 산출물은 `release/local/backups/`에 보관됩니다.

### 4.2 로컬 합성 확인 및 간이 테스트

- **검증된 후보 조합 확인 (`compose_release.py`)**:
  - `tools/compose_release.py` 상단의 `SELECTED_FEATURE_IDS` 목록을 원하는 기능 ID로 수정한 뒤 `python compose_release.py`를 실행하면 `release/local/global.ini`가 생성됩니다.
  - `SELECTED_FEATURE_IDS = []`로 두면 부가기능 없는 기본 번역과 동일한 파일이 생성됩니다.
  - `--root`, `--output` 옵션을 지원하며, 검증 실패 시 기존 출력 파일은 보존됩니다. 게임 설치나 네트워크 접속은 하지 않습니다.
- **간이 재생성 (`merge_sections.py`)**:
  - `python merge_sections.py`: 부가기능 없는 기본 번역만 `Data/Localization/korean_(south_korea)/global.ini`에 생성합니다.
  - `python merge_sections.py --features bp rep ship_en` 또는 개별 플래그(`--bp`, `--rep`, `--cd`, `--detail`, `--item_reward`, `--ship_en`, `--location_en`, `--comp`) 또는 `--all`: 기본 번역에 더해 선택한 부가기능을 합성한 테스트용 `release/local/global.ini`를 추가로 생성합니다. 정식 배포에는 반드시 `make_release.py` 후보를 사용합니다.

---

## 5. GitHub Release 발행

생성 스크립트는 Git 태그 생성·push나 원격 Release 발행을 자동으로 수행하지 않습니다. 대신 검증된 `release/` 산출물을 `master` 브랜치에 커밋·push하면 GitHub Actions(`.github/workflows/draft-release.yml`)가 자동으로 **Draft Release**를 생성·갱신하고 첨부 파일을 업로드합니다.

1. 검증된 산출물(`release/variants.json`, `release/base/global.ini`, `release/features/*.ini`, `release/build-manifest.json`, `Data/Localization/korean_(south_korea)/global.ini`)을 검토·커밋하고 `master`에 push합니다.
2. GitHub Actions가 `tools/prepare_release_assets.py`로 `release/assets/`를 재구성·검증한 뒤, `<tag> (for <target_game_version>-<game_channel>)` 형식의 Draft Release(`LIVE` 외 채널은 `prerelease: true`)에 아래 파일을 자동 첨부합니다.
   - `sc-ko-<tag>-base.zip` (`global.ini` 1개를 담은 재현 가능한 ZIP)
   - `sc-ko-<tag>-<id>.ini` (카탈로그의 모든 부가기능 파일)
   - `sc-ko-<tag>-variants.json`
   - `sc-ko-<tag>-build-manifest.json`
   - 같은 `<tag>`의 Draft Release가 이미 있으면 기존 첨부 파일을 교체하고 본문이 이미 수정되어 있는 경우 유지합니다. 이미 발행(published)된 `<tag>`는 덮어쓰지 않고 건너뜁니다.
3. **호환 패처가 먼저 배포된 상태인지 확인**한 뒤, GitHub에서 생성된 Draft Release의 본문(`## 번역 변경` 등)을 정리하고 공개(Publish)합니다. (필요 시 Actions 탭에서 `workflow_dispatch`로 수동 재실행할 수 있습니다.)
4. 이미 발행된 이전 태그나 첨부 파일은 덮어쓰지 않습니다.
