# unity-code-guard

Unity 런타임 C# 코드의 금지 패턴을 작성 단계에서 막는 Claude Code 스킬이다.
규칙 문서(`SKILL.md`)와, git 에서 바뀐 줄만 검사하는 스크립트(`scripts/check_unity_code.py`)로 구성된다.

CI 공통 규칙(LINQ 금지, `Debug.Log` 직접 호출 금지)과 Unity Project Auditor 코드 진단을 같은 기준으로 본다.

## 설치

필요한 것: Python 3.8 이상, git 2.30 이상. 외부 패키지는 쓰지 않는다.

```sh
git clone https://github.com/geuneda/unity-code-guard ~/.claude/skills/unity-code-guard
python3 -I ~/.claude/skills/unity-code-guard/scripts/check_unity_code.py --self-test
```

Claude Code 는 `Assets` 아래 `.cs` 를 바꾸는 작업에서 이 스킬을 스스로 불러온다.

## 검사 실행

Unity 프로젝트 저장소 안에서 실행한다.

| 목적 | 명령 |
|---|---|
| 커밋 안 한 변경(추적 안 된 새 파일 포함) | `python3 -I ~/.claude/skills/unity-code-guard/scripts/check_unity_code.py` |
| 커밋한 변경, push 전 | 같은 명령에 `--base '@{u}'` 또는 `--base origin/main` |
| 다른 위치의 저장소 | 같은 명령에 `--root <경로>` |
| 스크립트 자체 검사 | 같은 명령에 `--self-test` |

`--base` 는 기준 브랜치와 갈라진 지점부터 본다. 기준 브랜치가 앞서 있어도 남이 바꾼 줄은 검사하지 않는다.

주의: 검사는 커밋이 아니라 작업 트리의 파일을 읽는다. push 전 검사는 변경을 모두 커밋한 뒤 실행한다. 커밋 안 한 수정이 있으면 push 되는 내용과 검사한 내용이 다르다.

## 출력

```text
ERROR Assets/Game/Enemy.cs:42 [LINQ] LINQ 호출 '.Where('(using System.Linq 있는 파일)
ERROR Assets/Game/Enemy.cs:57 [COLLECTION_NEW] 컬렉션 생성(PAC2002) [Update]
WARN Assets/Game/Spawner.cs:18 [FIND] Find 계열(PAC0129·0234·0004): 씬 전체 검색·할당 [Awake]
해결 [LINQ] for/foreach 와 명시적 컬렉션으로 바꾼다
해결 [COLLECTION_NEW] 필드로 올려 Clear 후 재사용
해결 [FIND] 주입·직렬화 참조·등록 목록을 쓴다. 불가피하면 초기화 1회 후 캐시
ERROR 2, WARN 1 (base HEAD)
```

- 한 줄은 `수준 경로:줄 [규칙] 설명 [메서드]` 형식이다.
- `해결` 줄은 규칙마다 한 번만 나온다.
- 종료 코드는 `ERROR` 가 0 이면 0, 아니면 1 이다. git 실패와 `MISSING` 도 1 이다.

## 규칙

| 수준 | 범위 | 규칙 |
|---|---|---|
| ERROR | 런타임 전체 | `LINQ`(`using System.Linq`, LINQ 호출), `DEBUG_LOG`, `ONGUI`, `SENDMESSAGE`, `EMPTY_LIFECYCLE` |
| WARN, 프레임 경로면 ERROR | 런타임 전체 | `DEBUG_WARN`, `REFLECTION`, `FIND` |
| WARN | 런타임 전체 | `LINQ_TYPE`(`Contains`·`ToArray`·`Reverse`·`Append`·`Prepend`, 수신자 형식을 직접 확인한다) |
| ERROR | 프레임 경로 | `TAG_COMPARE`, `PHYSICS_ALLOC`, `GETCOMPONENTS_ALLOC`, `MATERIAL_COPY`, `ARRAY_PROPERTY`, `INSTANTIATE`, `ADDCOMPONENT`, `DATETIME_NOW`, `YIELD_NEW`, `RESOURCES_LOADALL`, `PIXELS`, `ARRAY_NEW`, `COLLECTION_NEW` |
| WARN | 프레임 경로 | `STRING_FORMAT`, `LAMBDA` |

- 프레임 경로는 이름이 `Update`·`LateUpdate`·`FixedUpdate`·`OnGUI`·`OnTriggerStay*`·`OnCollisionStay*`·`OnWillRenderObject`·`OnRenderObject`·`Tick`·`OnTick`·`LateTick`·`FixedTick` 인 메서드의 본문이다.
- `[Conditional("UNITY_EDITOR")]`·`[Conditional("DEVELOPMENT_BUILD")]` 만 붙은 메서드 안의 `Debug.Log`·`Debug.LogWarning` 은 로거 래퍼로 보고 허용한다. 다른 심볼이 섞이거나 특성 전체를 읽지 못하면(전처리 지시문, 여러 줄 특성) 허용하지 않는다. 한 줄 `{ }` 본문 래퍼도 허용 판정을 못 하므로 `=>` 나 여러 줄 블록으로 쓴다.
- LINQ 호출은 `using System.Linq` 가 있는 파일에서만 찾는다. 여러 줄 문장에서 같은 호출은 바뀐 첫 줄에 한 번만 보고한다.
- 제외 경로: `Editor`·`Tests`·`Test`·`Plugins`·`ThirdParty`·`Samples`·`TextMesh Pro` 폴더, `.` 으로 시작하는 폴더, 파일명에 `cheat`, `*Tests.cs`, 패키지 캐시.

규칙별 Project Auditor ID, 해결책, LINQ 를 바꿀 때의 함정은 `references/project-auditor.md` 에 있다.

## 구성

| 파일 | 역할 |
|---|---|
| `SKILL.md` | Claude 가 읽는 금지 목록과 절차. 스킬을 부를 때마다 읽으므로 짧게 둔다 |
| `references/project-auditor.md` | 전체 규칙 표. 필요할 때만 읽는다 |
| `scripts/check_unity_code.py` | 바뀐 줄 검사기. 표준 라이브러리만 쓴다 |

## 한계

- 정규식 검사다. 형식과 오버로드를 모른다. `ERROR 0` 은 Project Auditor 통과와 같지 않다.
- 프레임 경로 판정은 줄이 속한 메서드의 이름만 본다. `Update` 가 부르는 다른 메서드와, 틱 서비스에 등록한 람다 안은 보지 못한다.
- 메서드 판정은 들여쓰기를 따른다. 들여쓰기가 어긋난 파일에서는 판정이 틀릴 수 있다.
- 여러 줄 블록 주석(`/* */`)과 여러 줄 문자열 안의 코드도 검사한다.
- 박싱(PAC2000)·참조 형식 `new`(PAC2002)·클로저 캡처(PAC2003)는 컬렉션·배열 생성과 람다 표기만 잡는다.

## 수정할 때

1. `scripts/check_unity_code.py` 의 규칙 표(`ALWAYS`·`WARN_ALWAYS`·`HOT`)를 고친다.
2. `self_test()` 에 잡아야 하는 줄과 잡으면 안 되는 줄을 넣는다.
3. `--self-test` 를 통과시킨다.
4. 규칙 이름이나 범위가 바뀌면 `SKILL.md` 와 `references/project-auditor.md` 를 같이 고친다.
