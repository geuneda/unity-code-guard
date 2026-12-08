#!/usr/bin/env python3
import argparse
import re
import subprocess
import sys
from pathlib import Path

EXCLUDED_DIRS = ("/Editor/", "/Tests/", "/Test/", "/Plugins/", "/ThirdParty/", "/Third Party/",
                 "/TextMesh Pro/", "/Samples/", "Library/", "PackageCache/")

FRAME_METHODS = re.compile(r"^(Update|LateUpdate|FixedUpdate|OnGUI|OnTriggerStay2?D?|OnCollisionStay2?D?|"
                           r"OnWillRenderObject|OnRenderObject|Tick|OnTick|LateTick|FixedTick)$")

LINQ_USING = re.compile(r"^\s*(global\s+)?using\s+(static\s+)?System\.Linq(\.Enumerable)?\s*;")
LINQ_QUALIFIED = re.compile(r"\bSystem\.Linq\.Enumerable\b")
LINQ_CALL = re.compile(
    r"(?:(\.)?\b(\w+)\s*)?\.(Where|Select|SelectMany|OrderBy|OrderByDescending|ThenBy|ThenByDescending|Any|All|First|FirstOrDefault|"
    r"Last|LastOrDefault|Single|SingleOrDefault|Count|LongCount|Sum|Min|Max|MinBy|MaxBy|Average|Aggregate|Distinct|"
    r"DistinctBy|GroupBy|GroupJoin|Join|Zip|Skip|SkipLast|SkipWhile|Take|TakeLast|TakeWhile|Concat|Union|Intersect|"
    r"Except|SequenceEqual|ToList|ToArray|ToDictionary|ToHashSet|ToLookup|Cast|OfType|Reverse|DefaultIfEmpty|"
    r"ElementAt|ElementAtOrDefault|Contains|Append|Prepend|AsEnumerable|Chunk)\s*(<[^>()]*>)?\s*\(")

STATIC_RECEIVERS = {"Math", "Mathf", "MathF", "math", "string", "String", "Array", "Enum", "Path", "File", "Directory",
                    "Task", "Interlocked", "Convert", "BitConverter", "Buffer", "Regex", "Vector2", "Vector3", "Vector4",
                    "Vector2Int", "Vector3Int", "Color", "Quaternion", "Rect", "Bounds", "Debug", "base", "this"}
STATIC_SUFFIXES = ("Helper", "Helpers", "Util", "Utils", "Utility", "Formulas")

ALWAYS = [
    ("DEBUG_LOG", re.compile(r"\b(UnityEngine\.)?Debug\.Log(Format)?\s*\("),
     "Debug.Log 직접 호출(CI 공통 규칙, PAC0192)", "프로젝트 로거([Conditional] 래퍼, Geuneda ModuleLogger)로 바꾼다"),
]

WARN_ALWAYS = [
    ("DEBUG_WARN", re.compile(r"\b(UnityEngine\.)?Debug\.LogWarning(Format)?\s*\("),
     "Debug.LogWarning 은 릴리스에도 남는다(PAC0193)", "실패 경로 진단에만 남기고, 정보성 로그면 프로젝트 로거로 바꾼다"),
    ("REFLECTION", re.compile(r"^\s*using\s+System\.Reflection\s*;|\bActivator\.CreateInstance\b|\.GetMethod\s*\(|"
                              r"\.GetField\s*\(|\.GetProperty\s*\(|\.GetTypes\s*\(\)|AppDomain\.CurrentDomain\.GetAssemblies"),
     "리플렉션(PAC1001·PAC1004): 느리고 IL2CPP 스트리핑에 깨진다", "직접 참조·등록 표로 바꾼다. 남기면 link.xml 보존과 결과 캐시"),
    ("ONGUI", re.compile(r"\bvoid\s+OnGUI\s*\("), "OnGUI(PAC0058): 매 프레임 할당", "uGUI·UI Toolkit 으로 옮긴다"),
    ("SENDMESSAGE", re.compile(r"\.(SendMessage|SendMessageUpwards|BroadcastMessage)\s*\("),
     "SendMessage(PAC0056·0057): 문자열 리플렉션 호출", "컴포넌트 참조·인터페이스·이벤트로 직접 부른다"),
    ("FIND", re.compile(r"\b(GameObject\.Find(WithTag|GameObjectsWithTag)?|(Object\.)?Find(Objects?OfType|FirstObjectByType|"
                        r"AnyObjectByType|ObjectsByType)|Resources\.FindObjectsOfTypeAll)\s*(<[^>()]*>)?\s*\("),
     "Find 계열(PAC0129·0234·0004): 씬 전체 검색·할당", "주입·직렬화 참조·등록 목록을 쓴다. 불가피하면 초기화 1회 후 캐시"),
]

HOT = [
    ("TAG_COMPARE", re.compile(r"\.tag\s*[!=]=|[!=]=\s*\w+\.tag\b"),
     "tag 비교(PAC0223·0229): 문자열 할당", "CompareTag 를 쓴다"),
    ("PHYSICS_ALLOC", re.compile(r"\bPhysics2?D?\.(\w+CastAll|RaycastAll|LinecastAll|OverlapSphere|OverlapBox|OverlapCapsule|"
                                 r"Overlap\w+All|GetRayIntersectionAll)\s*\("),
     "할당하는 물리 쿼리(PAC0007~0025)", "NonAlloc 또는 결과 배열·List 를 받는 오버로드를 쓴다"),
    ("GETCOMPONENTS_ALLOC", re.compile(r"GetComponents(InChildren|InParent)?\s*(<[^>()]*>)?\s*\(\s*(true|false)?\s*\)"),
     "GetComponents* 배열 반환(PAC0026~0029)", "List<T> 를 받는 오버로드에 재사용 리스트를 넘긴다"),
    ("MATERIAL_COPY", re.compile(r"\.materials?\b(?!\s*=[^=])"),
     "Renderer.material(s) 읽기(PAC0039·0084)는 재질을 복제한다", "sharedMaterial·MaterialPropertyBlock·GetSharedMaterials(list)"),
    ("ARRAY_PROPERTY", re.compile(r"\b(Input\.touches|\.contacts\b|Camera\.allCameras|\.vertices\b|\.triangles\b|\.normals\b|"
                                  r"\.uv\d?\b|\.colors(32)?\b|\.bones\b|\.keys\b(?=\s*[;.\[)])|Screen\.resolutions|"
                                  r"\.shaderKeywords|QualitySettings\.names|\.animationClips\b|\.parameters\b)"),
     "배열을 새로 만드는 프로퍼티(PAC0060~0112, 0139~0191)", "Get*(list)·GetTouch(i)·GetContacts(buffer) 를 쓰거나 초기화에서 캐시"),
    ("INSTANTIATE", re.compile(r"\b(Object\.)?Instantiate\s*(<[^>()]*>)?\s*\("),
     "Instantiate(PAC0224)", "오브젝트 풀(프로젝트 PoolService·UnityEngine.Pool.ObjectPool)"),
    ("ADDCOMPONENT", re.compile(r"\.AddComponent\s*(<[^>()]*>)?\s*\("),
     "AddComponent(PAC0225)", "프리팹에 미리 붙이고 켜고 끈다"),
    ("DATETIME_NOW", re.compile(r"\bDateTime\.(Now|UtcNow)\b"),
     "DateTime.Now(PAC1003)", "Time.time·Time.realtimeSinceStartup 또는 프로젝트 시간 서비스"),
    ("YIELD_NEW", re.compile(r"new\s+(WaitForSeconds|WaitForSecondsRealtime|WaitForEndOfFrame|WaitForFixedUpdate)\s*\("),
     "코루틴 대기 객체 매번 생성", "필드에 캐시해 재사용"),
    ("RESOURCES_LOADALL", re.compile(r"\bResources\.LoadAll\s*(<[^>()]*>)?\s*\(|\.LoadAllAssets\s*\("),
     "LoadAll(PAC0118·0120)", "초기화 1회 + 캐시, 가능하면 Addressables"),
    ("PIXELS", re.compile(r"\.(GetPixels|SetPixels|EncodeToPNG|EncodeToJPG|EncodeToTGA|EncodeToEXR|PackTextures)\s*\("),
     "픽셀 배열 할당(PAC0005·0052·0132~0135)", "GetPixels32/SetPixels32·GetRawTextureData, 프레임 경로 밖에서 1회"),
    ("STRING_FORMAT", re.compile(r"\bstring\.(Format|Concat|Join)\s*\(|\$\""),
     "문자열 조립(PAC1002·PAC2005 params 배열)", "값이 바뀔 때만 만들고 캐시하거나 StringBuilder 재사용"),
    ("LAMBDA", re.compile(r"=>|\bdelegate\s*\("),
     "람다·익명 메서드(PAC2003 클로저)", "지역 변수를 잡으면 프레임마다 할당된다. 메서드 그룹 캐시·정적 람다"),
]

SOFT_HOT = {"STRING_FORMAT", "LAMBDA"}

LIFECYCLE = re.compile(r"\bvoid\s+(Awake|Start|Update|LateUpdate|FixedUpdate|OnEnable|OnDisable|OnDestroy|OnGUI|"
                       r"OnApplicationPause|OnApplicationFocus|OnValidate|Reset)\s*\(\s*\)\s*(\{\s*\})?\s*$")
METHOD_SIG = re.compile(r"^\s*(?:\[[^\]]*\]\s*)*(?:(?:public|private|protected|internal|static|virtual|override|sealed|"
                        r"async|unsafe|new|extern|partial)\s+)*[\w<>\[\],.?]+\s+(\w+)\s*(<[^>]*>)?\s*\([^;]*$")
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)")
CONTROL = re.compile(r"^\s*(if|else|for|foreach|while|do|switch|using|lock|catch|try|finally|return|case|fixed)\b")


def git(args, cwd):
    return subprocess.run(["git", "-c", "core.quotePath=false", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def excluded(path):
    norm = "/" + path.replace("\\", "/")
    return (not path.endswith(".cs") or any(d in norm for d in EXCLUDED_DIRS)
            or "cheat" in Path(path).name.lower() or Path(path).name.endswith("Tests.cs"))


def added_lines(base, root):
    diff = git(["diff", "-U0", "--no-color", "--diff-filter=AMR", base, "--", "*.cs"], root)
    result, path, line = {}, None, 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            path = None if raw.endswith("/dev/null") else raw[6:]
        elif (hunk := HUNK.match(raw)):
            line = int(hunk.group(1))
        elif path and raw.startswith("+"):
            result.setdefault(path, set()).add(line)
            line += 1
    for path in git(["ls-files", "--others", "--exclude-standard", "--", "*.cs"], root).splitlines():
        count = len((Path(root) / path).read_text(encoding="utf-8", errors="replace").splitlines())
        result[path] = set(range(1, count + 1))
    return result


def strip_code(line):
    line = re.sub(r'@"(?:[^"]|"")*"|"(?:\\.|[^"\\])*"', '""', line)
    return re.sub(r"//.*$", "", line)


def linq_call(code):
    for match in LINQ_CALL.finditer(code):
        member, receiver, name = match.group(1), match.group(2), match.group(3)
        if receiver and not member and (receiver in STATIC_RECEIVERS or receiver.endswith(STATIC_SUFFIXES)):
            continue
        return name
    return None


def enclosing_method(lines, index):
    indent = len(lines[index]) - len(lines[index].lstrip())
    for i in range(index - 1, -1, -1):
        text = lines[i]
        if text.strip() in ("", "{"):
            continue
        own = len(text) - len(text.lstrip())
        if own < indent:
            indent = own
            match = METHOD_SIG.match(text)
            if match and not CONTROL.match(text):
                return match.group(1)
    return None


def empty_lifecycle(lines, index):
    match = LIFECYCLE.search(strip_code(lines[index]))
    if not match:
        return False
    if match.group(2):
        return True
    rest = [strip_code(t).strip() for t in lines[index + 1:index + 4]]
    rest = [t for t in rest if t]
    return rest[:2] == ["{", "}"] or (rest[:1] == ["{}"])


def scan_file(path, text, changed):
    lines = text.splitlines()
    has_linq = any(LINQ_USING.match(l) for l in lines)
    findings = []
    for number in sorted(changed):
        if number > len(lines):
            continue
        raw = lines[number - 1]
        code = strip_code(raw)
        if not code.strip():
            continue
        method = enclosing_method(lines, number - 1)
        frame = bool(method and FRAME_METHODS.match(method))
        where = f" [{method}]" if method else ""
        if LINQ_USING.match(code) or LINQ_QUALIFIED.search(code):
            findings.append(("ERROR", number, "LINQ", "System.Linq 추가(CI 공통 규칙, PAC1000)", "for/foreach 와 명시적 컬렉션으로 바꾼다"))
        elif has_linq and (call := linq_call(code)):
            findings.append(("ERROR", number, "LINQ", f"LINQ 호출 의심 '.{call}('(using System.Linq 있는 파일)",
                             "for/foreach 로 바꾼다. List<T> 인스턴스 메서드(Contains·ToArray·Reverse)면 오탐"))
        for rule, pattern, message, fix in ALWAYS:
            if pattern.search(code):
                findings.append(("ERROR", number, rule, message, fix))
        for rule, pattern, message, fix in WARN_ALWAYS:
            if pattern.search(code):
                findings.append(("ERROR" if frame else "WARN", number, rule, message + where, fix))
        for rule, pattern, message, fix in HOT:
            if frame and pattern.search(code):
                findings.append(("WARN" if rule in SOFT_HOT else "ERROR", number, rule, message + where, fix))
        if empty_lifecycle(lines, number - 1):
            findings.append(("ERROR", number, "EMPTY_LIFECYCLE", "빈 MonoBehaviour 메서드(PAC2001)", "지운다"))
    return [(path, *f) for f in findings]


def self_test():
    sample = "\n".join([
        "using System.Linq;",
        "using Newtonsoft.Json.Linq;",
        "class A : MonoBehaviour {",
        "    void Update()",
        "    {",
        "        var hits = Physics.RaycastAll(ray);",
        "        if (other.tag == \"Enemy\") { }",
        "        var x = list.Where(v => v > 0).ToList();",
        "        Debug.Log(\"a\");",
        "        DevLog.Info(\"Debug.Log( in string\");",
        "    }",
        "    void Start() { }",
        "    float M(float a) => Math.Max(a, 1f) + string.Join(\",\", n).Length + CurrencySourceHelper.Join(1);",
        "    int[] C(double[] d) => Carried.Select(c => 1).ToArray();",
        "    void Init()",
        "    {",
        "        var y = Instantiate(prefab);",
        "        Debug.LogWarning(\"w\");",
        "    }",
        "}",
    ])
    lines = sample.splitlines()
    got = scan_file("A.cs", sample, set(range(1, len(lines) + 1)))
    rules = {(f[2], f[3]) for f in got}
    assert (2, "LINQ") not in rules, got
    assert (1, "LINQ") in rules and (8, "LINQ") in rules, got
    assert (6, "PHYSICS_ALLOC") in rules and (7, "TAG_COMPARE") in rules, got
    assert (9, "DEBUG_LOG") in rules and (10, "DEBUG_LOG") not in rules, got
    assert (12, "EMPTY_LIFECYCLE") in rules, got
    assert (13, "LINQ") not in rules and (14, "LINQ") in rules, got
    assert (17, "INSTANTIATE") not in rules, got
    assert next(f for f in got if f[3] == "DEBUG_WARN")[1] == "WARN", got
    assert excluded("Assets/Game/Editor/Tool.cs") and excluded("Assets/UI/Cheats/CheatMenu.cs")
    assert not excluded("Assets/Game/Hunt/HuntField.cs")
    print("self-test ok")


def main():
    parser = argparse.ArgumentParser(description="Unity 런타임 C# 의 바뀐 줄에서 금지 패턴을 찾는다")
    parser.add_argument("--base", default="HEAD", help="비교 기준 ref (기본 HEAD = 커밋 안 한 변경, 예: origin/main)")
    parser.add_argument("--root", default=".", help="git 저장소 루트")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    root = git(["rev-parse", "--show-toplevel"], args.root).strip()
    findings = []
    for path, changed in sorted(added_lines(args.base, root).items()):
        if excluded(path):
            continue
        full = Path(root) / path
        if full.exists():
            findings += scan_file(path, full.read_text(encoding="utf-8", errors="replace"), changed)
    for path, level, number, rule, message, fix in findings:
        print(f"{level} {path}:{number} [{rule}] {message} -> {fix}")
    errors = sum(1 for f in findings if f[1] == "ERROR")
    print(f"ERROR {errors}, WARN {len(findings) - errors} (base {args.base})")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
