# 부가기능(Feature Generator) 모듈 구조 가이드

이 패키지는 `release/variants.json`에 정의된 독립 부가기능 접미사 파일(`release/features/<id>.ini`)을 생성하는 모듈들의 진입점입니다.
Schema 2 계약상 모든 부가기능 출력은 **append-only 접미사**이며, 기본 번역을 덮어쓰지 않습니다.

## 디렉터리 구조

```text
tools/scini/feature_generators/
├── __init__.py          # 명시적 생성기 등록(GENERATORS) 및 검증/실행 헬퍼
├── base.py              # FeatureSpec 데이터클래스 및 실행 컨텍스트(GenerationContext)
├── ship_names.py        # 함선 영문 병기 (generator: "ship_names")
├── location_names.py    # 지명 영문 병기 (generator: "location_names")
├── component_labels.py  # 부품 등급/사이즈/클래스 라벨 (generator: "component_labels")
└── mission.py           # 미션 보상·평판·쿨다운·상세정보 (generator: "mission")
```

## 생성기 명세 (`FeatureSpec`)

각 부가기능은 `base.py`의 불변 데이터클래스 `FeatureSpec`으로 선언합니다.

| 필드 | 설명 | 기본값 |
| --- | --- | --- |
| `name` | `release/variants.json`의 `"generator"` 값과 일치하는 고유 이름 | (필수) |
| `generate` | `(feature, context) -> Mapping[str, str]` 순수 생성 함수 | (필수) |
| `requires_dataforge` | DataForge XML 캐시 필요 여부 | `False` |
| `allowed_flags` | 허용되는 `flags` 집합 (`variants.json`) | `frozenset()` |
| `requires_flags` | `flags` 최소 1개 필수 여부 | `False` |
| `input_paths` | `build-manifest.json`의 `inputs`에 해시를 기록할 추가 입력 파일(저장소 루트 기준 POSIX 경로 튜플) | `()` |
| `validator` | 플래그 검증 외 추가 카탈로그 항목 검증 콜백 `(feature) -> None` | `None` |

### 실행 규칙

- **append-only 접미사**: `generate()`는 `{loc_key: suffix}`를 반환하며, `context.original`에 없는 키를 반환하면 실패합니다.
- **추가 입력 파일 읽기**: `input_paths`에 선언한 파일은 `context.read_input("tools/...")` 또는 `context.read_input_text("tools/...")`로 읽습니다. `make_release.py`에서는 SHA-256 해싱 시 한 번 읽은 바이트(`context.input_bytes`)를 그대로 재사용합니다.
- **실행 내 공유 캐시**: 같은 실행에서 무거운 전처리 결과를 공유해야 하면 `context.get_or_compute("my_feature:key", factory)`를 사용합니다.
- **지연 임포트**: `lxml` 등 선택적 서드파티 의존성은 `generate()` 내부에서 지연 임포트해 패키지 임포트 자체는 표준 라이브러리만으로 동작하게 유지합니다.

## 새 부가기능 추가 방법

기존 `make_release.py`, `merge_sections.py`를 수정할 필요 없이 아래 세 단계로 새 부가기능을 추가합니다.

1. `tools/scini/feature_generators/<새_기능>.py` 파일을 만들고 `FeatureSpec`을 정의합니다.
   ```python
   from scini.features import Feature
   from .base import FeatureSpec, GenerationContext


   def generate_example(feature: Feature, context: GenerationContext) -> dict[str, str]:
       return {
           key: " [예시]"
           for key in context.original
           if key.startswith("example_") and context.translated.get(key)
       }


   EXAMPLE_SPEC = FeatureSpec(
       name="example",
       generate=generate_example,
       input_paths=(),  # 추가 입력 파일이 있다면 ("tools/example.txt",)
   )
   ```
2. `tools/scini/feature_generators/__init__.py`의 `_BUILTIN_SPECS` 튜플에 `EXAMPLE_SPEC`을 추가합니다.
3. `release/variants.json`에 `"generator": "example"` 항목을 추가합니다.

`make_release.py`와 `merge_sections.py`는 `GENERATORS`에 선언된 `requires_dataforge`, `input_paths`, 카탈로그 ID를 동적으로 반영합니다.
