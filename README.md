# 소개
Weblate 플랫폼 전환 작업용 레포지토리입니다.
## 디렉토리 및 파일 설명
- Data/Localization
  - english/: 게임 원본 데이터, 영어 원문
  - korean_(south_korea)/: 게임 패치 데이터, 한국어 공개본
- Weblate
  - /en/global.ini: 전처리 후 데이터, weblate의 source string
  - /ko/global.ini: 번역 작업 데이터, weblate에서 작업한 target string
- tools: 작성한 스크립트 및 메타데이터 저장 장소
  - unp4k: 해당 [공개 레포지토리](https://github.com/dolkensp/unp4k) clone 필요, getter.py 참조하여 바이너리 경로 맞춰야함 (wsl 내부 실행 불가)
  - scini: 스크립트 내부 모듈
    - checker.py: weblate의 custome checker로, 변수 관련 포맷 체커
    - getter.py: data.p4k에서 텍스트 데이터를 추출하는 모듈
    - parser.py: 텍스트 데이터 전처리 및 후처리 함수 모듈
  - for_smartcat-make_tbx_from_xls.py: xls로 뽑은 데이터를 tbx로 변환
  - update_src.py: 게임 p4k에서 데이터 추출 및 전처리, 변환까지 올인원
    - locations.txt: 지명 목록 및 지명 영어명 지정 파일
    - manualinputs.txt: 임의로 추가하는 텍스트 목록 파일
  - make_sections.py: 이미 추출한 데이터를 weblate용으로 변환
  - merge_sections.py: weblate로 작업한 파일을 다시 게임용으로 변환하는 파일
  - sanitize_original.py: 영어로 채워진 내용을 제거

## 프로세스
1. ``update_src.py`` 실행 후 커밋 push
   - sc_channel로 추출할 채널 확인
   - use_autocommit 값으로 자동 커밋 설정 
2. git push
3. weblate 갱신 확인
4. weblate에서 label 추가
   - ``today or (changed:today and change_action:"Source string changed")``
5. 갱신된 내용 작업
6. git pull
7. ``merge_sections.py`` 실행하여 Data/Localization/korean_(south_korea)/global.ini 갱신
8. 최종 검수 후 릴리즈
### 상세 내용
1. 게임 데이터팩에서 (1)로 텍스트 데이터 추출
2. 데이터 전처리
   1. 섹션 분리
   2. Placeholder 제외, 수동 삽입
3. weblate 업데이트
4. 번역 작업
5. weblate push
6. (4)의 데이터 후처리, (2) 생성
   1. 섹션 병합
   2. 변수 검사
7. 패치 릴리즈
# 개발 계획
- 현재 Phase 3 일부 기능까지 완료
## Phase 1
### 필수 요구 기능 구현/설정, 프로세스 반자동 처리
#### 스크립트 제작
- 대사 파트를 [dialog] 섹션으로 분리(기존 파일 분리), 기본 섹션 [general] 삽입
  - weblate내 파일 처리 속도가 느리면 파일 분리도 고려  
- 섹션 분리된 파일을 다시 원본 .ini파일과 같은 형식으로 변환하는 스크립트
## Phase 2
### 프로세스 자동화
- tools/update_src.py
  - 데이터팩에서 파일 추출
  - 데이터 전처리
  - Weblate repo에 커밋
  - ~~업데이트 라벨링~~: 현재는 수동으로 해야함
## Phase 3
### fail-safe 및 부수 기능 추가
- 파일 정합성 테스트 추가
- 데이터 갱신할 때 추가 시점 정보 추가
- 기계번역, 검수 필요 등 다수의 번역 레이블 설정
- 사용자권한 설정
- 디스코드에 릴리즈 노티 봇 설정
