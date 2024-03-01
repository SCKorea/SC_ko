# 소개
Weblate 플랫폼 전환 작업용 레포지토리입니다.
## 브랜치 계획
master, canary 삭제 예정 (임시 브랜치)
### orig
### working (default)
### nightly
### stable
## 디렉토리 구조
1. Data/Localization/english/: 게임 원본 데이터, 영어 원문
2. Data/Localization/korean_(south_korea)/: 게임 패치 데이터, 한국어 공개본
3. Weblate/en/global.ini: 전처리 후 데이터, weblate의 source string
4. Weblate/ko/global.ini: 번역 작업 데이터, weblate에서 작업한 target string
## 프로세스
1. 게임 데이터팩에서 (1)로 텍스트 데이터 추출
2. 데이터 전처리
   1. 섹션 분리
   2. Placeholder 제외, 수동 삽입
   3. 이전 버전과의 추가변경점 생성
3. weblate 업데이트
4. 번역 작업
5. weblate push
6. (4)의 데이터 후처리, (2) 생성
   1. 섹션 병합
   2. 변수 검사
7. 패치 릴리즈
# 개발 계획
## Phase 1
### 필수 요구 기능 구현/설정, 프로세스 반자동 처리
#### github repo 브랜치 설정
  - [ ] orig: 전처리된 원문 global.ini 업로드, pull branch로 설정
  - [ ] working: 번역 global.ini 업로드, push branch로 설정
  - [ ] ~~nightly~~: Phase 1에서는 고려하지 않음
  - [ ] stable: official release를 위한 후처리된 파일이 올라가는 브랜치
#### 스크립트 제작
- [x] 대사 파트를 [dialog] 섹션으로 분리(기존 파일 분리), 기본 섹션 [general] 삽입
  - weblate내 파일 처리 속도가 느리면 파일 분리도 고려  
- [x] 섹션 분리된 파일을 다시 원본 .ini파일과 같은 형식으로 변환하는 스크립트
## Phase 2
### 프로세스 자동화
- src 브랜치 자동화
  - 원본 파일 추출
  - 섹션 추가 전처리
  - src 브랜치에 푸시
- github actions 설정
  - work push 이벤트 트리거, 섹션 합쳐서 stable 브랜치로 업로드
## Phase 3
### fail-safe 및 부수 기능 추가
- nightly 브랜치와 stable 브랜치 분리
  - 파일 정합성 테스트 추가
- src 브랜치 푸시할 때 추가 시점 정보 추가
- 기계번역 스테이지등 다수의 번역 스테이지 설정
- 사용자권한 설정
- 디스코드에 릴리즈 노티 봇 설정
