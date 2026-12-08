---
name: unity-code-guard
description: Unity 런타임 C# 코드를 쓰거나 고칠 때 먼저 불러오는 금지 패턴 가드. CI 공통 규칙(LINQ 금지, Debug.Log 직접 호출 금지)과 Unity Project Auditor 코드 진단(할당 API, Find 계열, 리플렉션, tag 비교, Instantiate, 빈 MonoBehaviour 메서드, 박싱·클로저 등)을 해결책과 함께 담고, 바뀐 줄만 검사하는 스크립트로 커밋 전에 잡는다. 기능 구현·버그 수정·리팩터링 등 Assets 아래 .cs 를 바꾸는 모든 Unity 작업에 사용자가 말하지 않아도 사용한다. Editor 전용 코드·테스트·치트 코드만 바꿀 때는 생략한다.
---

# Unity 코드 가드

CI 리뷰 봇이 push 의 추가된 줄을 공통 규칙으로 검사해 High 를 낸다(1st-party 경로, `Editor`·테스트 폴더와 파일명에 `cheat` 가 든 .cs 는 제외). 같은 규칙과 Project Auditor 진단을 작성 단계에서 막는다.

## 절대 금지(런타임 코드 전체, Update 밖이어도)

1. `System.Linq`. `using System.Linq;` 를 넣지 않는다. 이미 있는 파일에서도 새 LINQ 호출을 쓰지 않는다. 초기화 1회 코드도 예외가 아니다.
2. `Debug.Log`·`Debug.LogFormat` 직접 호출. 프로젝트 로거를 쓴다.
3. 빈 MonoBehaviour 메서드(`Awake`·`Start`·`Update` 등), `OnGUI`, `SendMessage`·`BroadcastMessage`.

## 프레임 경로 금지(Update·LateUpdate·FixedUpdate·OnGUI·*Stay, 틱 콜백)

- 할당 API: `Physics*.…All`·`Overlap*`(NonAlloc·버퍼 오버로드), `GetComponents*()` 배열 반환(List 오버로드), `renderer.material(s)` 읽기(`sharedMaterial`·`MaterialPropertyBlock`), 배열 프로퍼티(`Input.touches`·`collision.contacts`·`mesh.vertices` 등).
- `tag ==` 비교(`CompareTag`), `Instantiate`(풀), `AddComponent`, `DateTime.Now`, `new WaitForSeconds`(캐시), `Find*`·리플렉션(초기화 1회 + 캐시).
- 문자열 조립·클로저·박싱·`new` 배열: 값이 바뀔 때만 만들고, 버퍼·메서드 그룹을 필드에 캐시한다.

전체 표(Auditor ID, 해결책, LINQ 바꾸는 법과 함정)는 `references/project-auditor.md` 다. 바꿀 LINQ 가 정렬·`Max`·`First`·`SequenceEqual` 이면 그 표의 "함정" 열을 먼저 읽는다(안정 정렬, 빈 시퀀스 예외).

## 절차

1. 위 금지 목록을 지켜 코드를 쓴다. 컬렉션 처리는 처음부터 for/foreach 로 쓴다.
2. 로그를 넣을 때만 먼저 프로젝트 로거를 찾는다: `git grep -nE -A3 'Conditional\("(UNITY_EDITOR|DEVELOPMENT_BUILD)"\)|ModuleLogger' -- '*.cs' | grep -iE 'void \w*(log|info|warn|debug|trace)\w*\(|ModuleLogger' | head -5`. 결과가 없으면 고치는 파일 주변 코드가 쓰는 로그 호출을 확인한다. 그래도 없으면 사용자에게 알리고 `[Conditional("UNITY_EDITOR"), Conditional("DEVELOPMENT_BUILD")]` 래퍼 하나를 만든다. 이 두 심볼만 붙은 `[Conditional]` 메서드 안의 `Debug.Log` 는 검사가 허용한다. 래퍼 본문은 `=>` 나 여러 줄 블록으로 쓴다(한 줄 `{ }` 본문은 허용 판정을 못 한다).
3. 저장소 안에서 검사한다.
   - 커밋 전 변경: `python3 -I ~/.claude/skills/unity-code-guard/scripts/check_unity_code.py`
   - 커밋한 변경·push 전: 같은 명령에 `--base '@{u}'`. 업스트림이 없으면 `--base origin/main` 처럼 대상 브랜치를 준다. 기준과 갈라진 지점 이후의 추가 줄을 본다. 작업 트리를 읽으므로 변경을 모두 커밋한 뒤 돌린다.
   - 출력: `ERROR|WARN 경로:줄 [규칙] 설명`, 규칙별 `해결` 한 줄, 마지막 줄에 합계. 여러 줄 문장에서 같은 LINQ 호출은 바뀐 첫 줄에 한 번만 나온다.
4. `ERROR` 를 0 으로 만든다. `MISSING`·`git 실패` 는 검사가 실패한 것이라 통과가 아니다.
5. `LINQ_TYPE`(`Contains`·`ToArray`·`Reverse`·`Append`·`Prepend`)은 수신자 형식을 직접 확인해 끝낸다. 배열·`IEnumerable` 이면 LINQ 라 바꾸고, `List<T>`·`StringBuilder` 인스턴스면 남긴다.
6. 나머지 `WARN` 은 해당 줄의 실행 빈도를 보고 판단한다. 남기면 이유를 최종 보고에 한 줄로 쓴다.
7. 컴파일을 확인하고, claude2 리뷰 요청에 검사 결과(ERROR·WARN 수와 남긴 WARN 이유)를 넣는다.

## 범위

- 검사 대상은 추가·수정한 줄이다. 건드리지 않은 기존 코드의 위반은 고치지 않고 보고에 "기존 위반 n건"으로만 쓴다. 단, 고치는 줄에 있던 LINQ 는 같이 바꾼다.
- 제외: `Editor`·`Tests`·`Test`·`Plugins`·`ThirdParty`·`Samples` 폴더, `.` 으로 시작하는 폴더(`.claude` 등), 파일명에 `cheat`, `*Tests.cs`, 패키지 캐시.
- LINQ 를 for 로 바꿀 때 동작을 바꾸지 않는다: 순서(안정 정렬), 빈 입력 처리, 예외 여부, double 누적 순서를 원래와 같게 둔다.

## 스크립트 한계

정규식 검사라 형식과 오버로드를 모른다. `ERROR 0` 은 Project Auditor 통과와 같지 않다. 프레임 경로 판정은 줄이 속한 메서드 이름만 본다(Update 에서 부르는 다른 메서드, 틱 서비스에 등록한 람다 안은 못 본다). 참조 형식 `new`(PAC2002)·박싱(PAC2000)·클로저 캡처(PAC2003)는 컬렉션·배열 생성만 잡는다. 이런 경로를 바꿨으면 표를 보고 직접 확인하고, 프로젝트에 `com.unity.project-auditor` 가 있으면 Code 분석을 돌린다. 자체 검사: `check_unity_code.py --self-test`.
