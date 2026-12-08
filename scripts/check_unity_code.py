#!/usr/bin/env python3
import argparse
import codecs
import functools
import re
import subprocess
import sys
from pathlib import Path

EXCLUDED_DIRS = ("/Editor/", "/Tests/", "/Test/", "/Plugins/", "/ThirdParty/", "/Third Party/",
                 "/TextMesh Pro/", "/Samples/", "Library/", "PackageCache/")

FRAME_METHODS = re.compile(r"^(Update|LateUpdate|FixedUpdate|OnGUI|OnTriggerStay2?D?|OnCollisionStay2?D?|"
                           r"OnWillRenderObject|OnRenderObject|Tick|OnTick|LateTick|FixedTick)$")

LINQ_USING = re.compile(r"^\s*(global\s+)?using\s+(static\s+|\w+\s*=\s*)?System\.Linq(\.Enumerable)?\s*;")
LINQ_QUALIFIED = re.compile(r"\bSystem\.Linq\.Enumerable\b")
LINQ_CALL = re.compile(
    r"(?:(\.)?\b(\w+)\s*)?\.(Where|Select|SelectMany|OrderBy|OrderByDescending|ThenBy|ThenByDescending|Any|All|First|FirstOrDefault|"
    r"Last|LastOrDefault|Single|SingleOrDefault|Count|LongCount|Sum|Min|Max|MinBy|MaxBy|Average|Aggregate|Distinct|"
    r"DistinctBy|GroupBy|GroupJoin|Join|Zip|Skip|SkipLast|SkipWhile|Take|TakeLast|TakeWhile|Concat|Union|Intersect|"
    r"Except|SequenceEqual|ToList|ToArray|ToDictionary|ToHashSet|ToLookup|Cast|OfType|Reverse|DefaultIfEmpty|"
    r"ElementAt|ElementAtOrDefault|Contains|Append|Prepend|AsEnumerable|Chunk)\s*(<[^>()]*>)?\s*\(")
STATEMENT_END = re.compile(r"[;{}]\s*$")
AMBIGUOUS_LINQ = {"Contains", "ToArray", "Reverse", "Append", "Prepend"}
LINQ_FIX = "for/foreach 와 명시적 컬렉션으로 바꾼다"
ATTRIBUTES = re.compile(r"\s*((?:\[[^\]]*\]\s*)*)")
CONDITIONAL = re.compile(r"\bConditional(?:Attribute)?\s*\(\s*([^)]*?)\s*\)")
DEV_SYMBOLS = {'"UNITY_EDITOR"', '"DEVELOPMENT_BUILD"'}
LOG_RULES = {"DEBUG_LOG", "DEBUG_WARN"}
LITERAL = re.compile(r'\'(?:\\.|[^\'\\])\'|@"(?:[^"]|"")*"|"(?:\\.|[^"\\])*"')

STATIC_RECEIVERS = {"Math", "Mathf", "MathF", "math", "string", "String", "Array", "Enum", "Path", "File", "Directory",
                    "Task", "Interlocked", "Convert", "BitConverter", "Buffer", "Regex", "Vector2", "Vector3", "Vector4",
                    "Vector2Int", "Vector3Int", "Color", "Quaternion", "Rect", "Bounds", "Debug", "BigDouble", "BigInteger",
                    "base", "this"}
STATIC_SUFFIXES = ("Helper", "Helpers", "Util", "Utils", "Utility", "Formulas")

ALWAYS = [
    ("DEBUG_LOG", re.compile(r"\b(UnityEngine\.)?Debug\.Log(Format)?\s*\("),
     "Debug.Log 직접 호출(CI 공통 규칙, PAC0192)", "프로젝트 로거([Conditional] 래퍼, Geuneda ModuleLogger)로 바꾼다"),
    ("ONGUI", re.compile(r"\bvoid\s+OnGUI\s*\("), "OnGUI(PAC0058): 매 프레임 할당", "uGUI·UI Toolkit 으로 옮긴다"),
    ("SENDMESSAGE", re.compile(r"(?<!void )(?<!bool )(?<!Task )(?<![\w])(SendMessage|SendMessageUpwards|BroadcastMessage)\s*\("),
     "SendMessage(PAC0056·0057): 문자열 리플렉션 호출", "컴포넌트 참조·인터페이스·이벤트로 직접 부른다"),
]

WARN_ALWAYS = [
    ("DEBUG_WARN", re.compile(r"\b(UnityEngine\.)?Debug\.LogWarning(Format)?\s*\("),
     "Debug.LogWarning 은 릴리스에도 남는다(PAC0193)", "실패 경로 진단에만 남기고, 정보성 로그면 프로젝트 로거로 바꾼다"),
    ("REFLECTION", re.compile(r"^\s*using\s+System\.Reflection\s*;|\bActivator\.CreateInstance\b|\.GetMethod\s*\(|"
                              r"\.GetField\s*\(|\.GetProperty\s*\(|\.GetTypes\s*\(\)|AppDomain\.CurrentDomain\.GetAssemblies"),
     "리플렉션(PAC1001·PAC1004): 느리고 IL2CPP 스트리핑에 깨진다", "직접 참조·등록 표로 바꾼다. 남기면 link.xml 보존과 결과 캐시"),
    ("FIND", re.compile(r"\b(GameObject\.Find(WithTag|GameObjectsWithTag)?|(Object\.)?Find(Objects?OfType|FirstObjectByType|"
                        r"AnyObjectByType|ObjectsByType)|Resources\.FindObjectsOfTypeAll)\s*(<[^>()]*>)?\s*\("),
     "Find 계열(PAC0129·0234·0004): 씬 전체 검색·할당", "주입·직렬화 참조·등록 목록을 쓴다. 불가피하면 초기화 1회 후 캐시"),
]

HOT = [
    ("TAG_COMPARE", re.compile(r"\.tag\s*[!=]=|[!=]=\s*\w+\.tag\b"),
     "tag 비교(PAC0223·0229): 문자열 할당", "CompareTag 를 쓴다"),
    ("PHYSICS_ALLOC", re.compile(r"\bPhysics(2D)?\.(\w+CastAll|RaycastAll|LinecastAll|Overlap\w+All|GetRayIntersectionAll)\s*\(|"
                                 r"\bPhysics\.(OverlapSphere|OverlapBox|OverlapCapsule)\s*\("),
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
     "픽셀 배열 할당(PAC0005·0052·0132~0135)", "프레임 밖에서 1회 + 캐시. 형식이 맞으면 GetPixelData<T>·GetRawTextureData<T>"),
    ("ARRAY_NEW", re.compile(r"\bnew\s+[\w.]+(<[^>()]*>)?\s*\[\s*[^\]\s]|\bnew\s+[\w.]+(<[^>()]*>)?\s*\[\s*\]\s*\{|"
                             r"\bnew\s*\[\s*\]\s*\{"),
     "배열 생성(PAC2004)", "필드 버퍼 재사용, ArrayPool<T>, Span + stackalloc"),
    ("COLLECTION_NEW", re.compile(r"\bnew\s+(List|Dictionary|HashSet|Queue|Stack|LinkedList|SortedList|SortedDictionary|SortedSet)\s*<|"
                                  r"\bnew\s+StringBuilder\s*\("),
     "컬렉션 생성(PAC2002)", "필드로 올려 Clear 후 재사용"),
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
SIG_HEAD = re.compile(r"^\s*(?:\[[^\]]*\]\s*)*(?:(?:public|private|protected|internal|static|virtual|override|sealed|"
                      r"async|unsafe|new|extern|partial)\s+)*[\w<>\[\],.?()]+\s+(\w+)\s*(<[^>]*>)?\s*\(")
ARROW = re.compile(r"\s*=>")
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)")
CONTROL = re.compile(r"^\s*(if|else|for|foreach|while|do|switch|using|lock|catch|try|finally|return|case|fixed)\b")


def git(args, cwd):
    return subprocess.run(["git", "-c", "core.quotePath=false", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def excluded(path):
    norm = "/" + path.replace("\\", "/")
    return (not path.endswith(".cs") or "/." in norm or any(d in norm for d in EXCLUDED_DIRS)
            or "cheat" in Path(path).name.lower() or Path(path).name.endswith("Tests.cs"))


def header_path(raw):
    name = raw[len("+++ "):].split("\t")[0]
    if name == "/dev/null":
        return None
    if name.startswith('"') and name.endswith('"'):
        name = codecs.escape_decode(name[1:-1].encode("utf-8"))[0].decode("utf-8")
    if not name.startswith("b/"):
        raise ValueError(raw)
    return name[2:]


def parse_diff(diff):
    result, path, line, in_hunk = {}, None, 0, False
    for raw in diff.splitlines():
        if raw.startswith("diff --git "):
            path, in_hunk = None, False
        elif not in_hunk and raw.startswith("+++ "):
            path = header_path(raw)
        elif (hunk := HUNK.match(raw)):
            line, in_hunk = int(hunk.group(1)), True
        elif in_hunk and raw[:1] in ("+", " "):
            if path and raw[0] == "+":
                result.setdefault(path, set()).add(line)
            line += 1
    return result


def added_lines(base, root):
    tracked = parse_diff(git(["diff", "--merge-base", "-U0", "--inter-hunk-context=0", "--no-color", "--no-ext-diff",
                              "--src-prefix=a/", "--dst-prefix=b/", "--diff-filter=AMR", base, "--", "*.cs"], root))
    untracked = git(["ls-files", "-z", "--others", "--exclude-standard", "--", "*.cs"], root).split("\0")
    return {**tracked, **{path: None for path in untracked if path}}


@functools.lru_cache(maxsize=1024)
def strip_code(line):
    return re.sub(r"//.*$", "", LITERAL.sub(lambda match: match.group(0)[-1] * 2, line))


def linq_call(code):
    found = None
    for match in LINQ_CALL.finditer(code):
        member, receiver, name = match.group(1), match.group(2), match.group(3)
        static_type = receiver and not member and receiver[:1].isupper() and receiver.endswith(STATIC_SUFFIXES)
        if receiver and not member and (receiver in STATIC_RECEIVERS or static_type):
            continue
        if name not in AMBIGUOUS_LINQ:
            return name, True
        found = found or (name, False)
    return found


def expression_body(code):
    head = SIG_HEAD.match(code)
    if not head or CONTROL.match(code):
        return None
    depth = 0
    for i in range(head.end() - 1, len(code)):
        depth += {"(": 1, ")": -1}.get(code[i], 0)
        if depth == 0:
            arrow = ARROW.match(code, i + 1)
            return (head.group(1), arrow.end()) if arrow else None
    return None


def parent_lines(lines):
    parents, stack = [], []
    for index, text in enumerate(lines):
        bare = text.strip()
        if bare in ("", "{") or bare.startswith("#"):
            parents.append(None)
            continue
        indent = len(text) - len(text.lstrip())
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parents.append(stack[-1][1] if stack else None)
        stack.append((indent, index))
    return parents


def log_wrapper(lines, at):
    heads = [ATTRIBUTES.findall(lines[at])[0]]
    for above in range(at - 1, -1, -1):
        attribute = ATTRIBUTES.fullmatch(lines[above])
        code = strip_code(lines[above]).strip()
        if attribute and attribute.group(1):
            heads.append(attribute.group(1))
        elif code:
            if not STATEMENT_END.search(code):
                return False
            break
    symbols = CONDITIONAL.findall("".join(heads))
    return bool(symbols) and set(symbols) <= DEV_SYMBOLS


def empty_lifecycle(lines, index):
    match = LIFECYCLE.search(strip_code(lines[index]))
    if not match:
        return False
    if match.group(2):
        return True
    rest = [strip_code(t).strip() for t in lines[index + 1:index + 4]]
    rest = [t for t in rest if t]
    return rest[:2] == ["{", "}"] or (rest[:1] == ["{}"])


def statement_code(lines, index, limit=8):
    start = index
    while start > 0 and index - start < limit:
        prev = strip_code(lines[start - 1]).strip()
        if not prev or STATEMENT_END.search(prev):
            break
        start -= 1
    end = index
    while end + 1 < len(lines) and end - index < limit and not STATEMENT_END.search(strip_code(lines[end]).strip()):
        end += 1
    return start, end, " ".join(strip_code(lines[i]).strip() for i in range(start, end + 1))


def scan_file(path, text, changed=None):
    lines = text.splitlines()
    parents = parent_lines(lines)
    owners = {}

    def owner(at):
        chain = []
        while at is not None and at not in owners:
            chain.append(at)
            match = METHOD_SIG.match(lines[at]) or SIG_HEAD.match(lines[at])
            if match and not CONTROL.match(lines[at]):
                owners[at] = (match.group(1), log_wrapper(lines, at))
            else:
                at = parents[at]
        found = owners.get(at, (None, False))
        owners.update((line, found) for line in chain)
        return found

    has_linq = any(LINQ_USING.match(l) for l in lines)
    findings, covered = [], {}
    for number in (range(1, len(lines) + 1) if changed is None else sorted(changed)):
        if number > len(lines):
            continue
        code = strip_code(lines[number - 1])
        if not code.strip():
            continue
        sig = expression_body(code)
        method, wrapper = (sig[0], log_wrapper(lines, number - 1)) if sig else owner(parents[number - 1])
        frame = bool(method and FRAME_METHODS.match(method))
        where = f" [{method}]" if method else ""
        if LINQ_USING.match(code) or LINQ_QUALIFIED.search(code):
            findings.append(("ERROR", number, "LINQ", "System.Linq 추가(CI 공통 규칙, PAC1000)", LINQ_FIX))
        elif has_linq:
            start, end, statement = statement_code(lines, number - 1)
            call = linq_call(statement)
            seen = call and covered.get(call, -1) >= start
            if call:
                covered[call] = end
            if call and not seen:
                name, certain = call
                if certain:
                    findings.append(("ERROR", number, "LINQ", f"LINQ 호출 '.{name}('(using System.Linq 있는 파일)", LINQ_FIX))
                else:
                    findings.append(("WARN", number, "LINQ_TYPE", f"'.{name}(' 은 수신자 형식에 따라 LINQ 다",
                                     "배열·IEnumerable 이면 LINQ 라 바꾼다(arr.Clone()·Array.IndexOf). List·StringBuilder 인스턴스면 무관"))
        for rule, pattern, message, fix in ALWAYS:
            if pattern.search(code) and not (wrapper and rule in LOG_RULES):
                findings.append(("ERROR", number, rule, message, fix))
        for rule, pattern, message, fix in WARN_ALWAYS:
            if pattern.search(code) and not (wrapper and rule in LOG_RULES):
                findings.append(("ERROR" if frame else "WARN", number, rule, message + where, fix))
        body = code[sig[1]:] if sig else code
        for rule, pattern, message, fix in HOT:
            if frame and pattern.search(body):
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
        "        gameObject.SendMessage(\"Refresh\");",
        "        var z = damageHelper.ToArray() + BigDouble.Max(a, b) + sb.Append(1);",
        "        var w = items",
        "            .Where",
        "            (v => v);",
        "    }",
        "    void LateUpdate() => Physics.RaycastAll(ray);",
        "    public void Tick(float dt) => _single?.Tick(dt);",
        "    void FixedUpdate()",
        "    {",
        "        var buf = new int[16];",
        "        var n = Physics2D.OverlapBox(center, size, angle, filter, results);",
        "        var list = new List<int>();",
        "        var values = new int[] { 1 };",
        "        SendMessageUpwards(\"Refresh\");",
        "    }",
        "    void Awake() => SendMessage(\"Refresh\");",
        "    void Tick((float dt, int frame) args) => Physics.RaycastAll(ray);",
        "    void SendMessage(string text) { }",
        "    var q = items.Where",
        "        (x => x.Active);",
        "    void OnTriggerStay(Collider other)",
        "    {",
        "#if UNITY_EDITOR",
        "        var c = new List<int>();",
        "#endif",
        "        if (ch == '\"') Debug.Log(\"a\" + '\"');",
        "    }",
        "    [Conditional(\"UNITY_EDITOR\"), Conditional(\"DEVELOPMENT_BUILD\")]",
        "    public static void Info(string message) => Debug.Log(message);",
        "    [Conditional(\"UNITY_EDITOR\")]",
        "    static void Warn(string message)",
        "    {",
        "        Debug.LogWarning(message);",
        "        Debug.Log(message);",
        "    }",
        "    [Conditional(\"UNITY_EDITOR\")] static void EditorLog() => Debug.Log(\"editor\");",
        "    static void RuntimeLog() => Debug.Log(\"runtime\");",
        "    [Conditional(\"UNITY_EDITOR\"), Conditional(\"TRACE\")]",
        "    static void TraceLog(string message) => Debug.Log(message);",
        "    [Conditional(\"TRACE\")]",
        "",
        "    /// doc",
        "    [Conditional(\"UNITY_EDITOR\")]",
        "    static void SplitLog(string message) => Debug.Log(message);",
        "",
        "    /// doc",
        "    [Conditional(\"UNITY_EDITOR\")]",
        "    static void DocLog(string message) => Debug.Log(message);",
        "#if TRACE_LOG",
        "    [Conditional(\"TRACE\")]",
        "#endif",
        "    [Conditional(\"UNITY_EDITOR\")]",
        "    static void GuardedLog(string message) => Debug.Log(message);",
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
    assert (19, "SENDMESSAGE") in rules, got
    assert (20, "LINQ_TYPE") in rules and (20, "LINQ") not in rules, got
    assert (21, "LINQ") in rules and (22, "LINQ") not in rules, got
    assert (25, "PHYSICS_ALLOC") in rules, got
    assert (26, "LAMBDA") not in rules, got
    assert (29, "ARRAY_NEW") in rules and (30, "PHYSICS_ALLOC") not in rules and (31, "COLLECTION_NEW") in rules, got
    assert (32, "ARRAY_NEW") in rules and (33, "SENDMESSAGE") in rules, got
    assert (35, "SENDMESSAGE") in rules and (36, "PHYSICS_ALLOC") in rules and (37, "SENDMESSAGE") not in rules, got
    alias = "using L = System.Linq.Enumerable;\nclass B {\n    void M() { var r = L.Where(items, x => x); }\n}"
    assert {(f[2], f[3]) for f in scan_file("B.cs", alias, {3})} >= {(3, "LINQ")}
    assert (39, "LINQ") in {(f[2], f[3]) for f in scan_file("A.cs", sample, {39})}, "argument line only"
    assert (43, "COLLECTION_NEW") in rules and (45, "DEBUG_LOG") in rules, got
    assert got == scan_file("A.cs", sample), "untracked file scans every line"
    assert not {(48, "DEBUG_LOG"), (52, "DEBUG_WARN"), (53, "DEBUG_LOG"), (55, "DEBUG_LOG")} & rules, got
    assert (56, "DEBUG_LOG") in rules and (58, "DEBUG_LOG") in rules, got
    assert (63, "DEBUG_LOG") in rules and (67, "DEBUG_LOG") not in rules and (72, "DEBUG_LOG") in rules, got
    chain = ("using System.Linq;\nclass C {\n    void M()\n    {\n        var q = items\n            .Where(x =>\n"
             + "                x.A &&\n" * 7 + "                x.B);\n    }\n}")
    assert [f[2] for f in scan_file("C.cs", chain, {5, 14}) if f[3] == "LINQ"] == [5], "long statement once"
    deep = ("class D {\n    void Update()\n    {\n" + "".join(" " * (8 + i) + "//\n" for i in range(1500))
            + " " * 1600 + "var l = new List<int>();\n    }\n}")
    assert (1504, "COLLECTION_NEW") in {(f[2], f[3]) for f in scan_file("D.cs", deep, {1504})}, "deep nesting"
    diff = "\n".join(["diff --git a/X.cs b/X.cs", "--- a/X.cs", "+++ b/X.cs", "@@ -3,0 +4,2 @@", "+++ i;", "+Debug.Log(1);",
                      "diff --git a/A B.cs b/A B.cs", "--- a/A B.cs\t", "+++ b/A B.cs\t", "@@ -1,0 +2 @@", "+x",
                      'diff --git "a/\\354\\227\\220.cs" "b/\\354\\227\\220.cs"', '+++ "b/\\354\\227\\220.cs"', "@@ -0,0 +1 @@", "+y",
                      "diff --git a/Y.cs b/Y.cs", "--- a/Y.cs", "+++ b/Y.cs", "@@ -10,3 +10,3 @@", "-a", "+b", " keep", "-c", "+d"])
    assert parse_diff(diff) == {"X.cs": {4, 5}, "A B.cs": {2}, "\uc5d0.cs": {1}, "Y.cs": {10, 12}}, parse_diff(diff)
    assert excluded("Assets/Game/Editor/Tool.cs") and excluded("Assets/UI/Cheats/CheatMenu.cs")
    assert excluded(".claude/skills/tool/Gen.cs")
    assert not excluded("Assets/Game/Hunt/HuntField.cs")
    print("self-test ok")


def main():
    parser = argparse.ArgumentParser(description="Unity 런타임 C# 의 바뀐 줄에서 금지 패턴을 찾는다")
    parser.add_argument("--base", default="HEAD", help="비교 기준 ref. 기준과 갈라진 지점부터 본다 (기본 HEAD = 커밋 안 한 변경, 예: @{u}, origin/main)")
    parser.add_argument("--root", default=".", help="git 저장소 안의 경로")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    try:
        root = git(["rev-parse", "--show-toplevel"], args.root).strip()
        changes = added_lines(args.base, root)
    except subprocess.CalledProcessError as error:
        print(f"ERROR git 실패: {error.stderr.strip()}")
        return 1
    except ValueError as error:
        print(f"ERROR 해석할 수 없는 diff 헤더: {error}")
        return 1
    findings = []
    for path, changed in sorted(changes.items()):
        if excluded(path):
            continue
        full = Path(root) / path
        if not full.is_file():
            findings.append((path, "ERROR", 0, "MISSING", "변경 목록의 파일을 읽지 못했다", "경로 파싱을 확인한다"))
            continue
        findings += scan_file(path, full.read_text(encoding="utf-8-sig", errors="replace"), changed)
    for path, level, number, rule, message, _ in findings:
        print(f"{level} {path}:{number} [{rule}] {message}")
    for rule, fix in {f[3]: f[5] for f in findings}.items():
        print(f"해결 [{rule}] {fix}")
    errors = sum(1 for f in findings if f[1] == "ERROR")
    print(f"ERROR {errors}, WARN {len(findings) - errors} (base {args.base})")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
