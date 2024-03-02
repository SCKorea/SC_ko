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
  - [ ] translate: 전처리된 원문 global.ini 업로드, Repository branch로 설정
  - [ ] ~~nightly~~: Phase 1에서는 고려하지 않음
  - [ ] stable: official release를 위해 work에서 rebase 하는 브랜치
#### 스크립트 제작
- [x] 대사 파트를 [dialog] 섹션으로 분리(기존 파일 분리), 기본 섹션 [general] 삽입
  - weblate내 파일 처리 속도가 느리면 파일 분리도 고려  
- [x] 섹션 분리된 파일을 다시 원본 .ini파일과 같은 형식으로 변환하는 스크립트
## Phase 2
### 프로세스 자동화
- translate에 푸시
  - 원본 파일 추출 (1)
  - 섹션 추가 전처리 (2)
- github action: stable rebase
  - 데이터 후처리 (6)
## Phase 3
### fail-safe 및 부수 기능 추가
- 파일 정합성 테스트 추가
- 데이터 갱신할 때 추가 시점 정보 추가
- 기계번역, 검수 필요 등 다수의 번역 레이블 설정
- 사용자권한 설정
- 디스코드에 릴리즈 노티 봇 설정
