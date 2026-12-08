# Unity Project Auditor 코드 진단 전체 표

출처: `com.unity.project-auditor` 1.0.2 의 `Data/ApiDatabase.json`(184개)과 `Editor/InstructionAnalyzers/*.cs`.
`maximumVersion` 이 붙은 항목(예 PAC0000 `Camera.main`, 2019.4.8 까지만 문제)은 Unity 2020 이후 해당 없음이라 뺐다.

"프레임 경로"는 Auditor 가 critical context 로 보는 곳이다: `Update`·`LateUpdate`·`FixedUpdate`·`OnGUI`·`OnTriggerStay*`·`OnCollisionStay*`, 그리고 그것들이 매 프레임 부르는 메서드(틱 서비스 콜백, 매 프레임 이벤트 핸들러 포함).

## 1. 어디서든 금지(런타임 전체)

| ID | 패턴 | 해결 |
|---|---|---|
| PAC1000 + CI | `System.Linq` 전부 | for/foreach, 명시적 컬렉션. 아래 "LINQ 바꾸기" |
| PAC0192 + CI | `Debug.Log`·`Debug.LogFormat` | 프로젝트 로거. `[Conditional("UNITY_EDITOR"), Conditional("DEVELOPMENT_BUILD")]` 래퍼 또는 Geuneda `ModuleLogger` |
| PAC2001 | 빈 `Awake`·`Start`·`Update` 등 | 지운다(비어 있어도 엔진이 매번 부른다) |
| PAC0058 | `OnGUI` | uGUI·UI Toolkit |
| PAC0056·0057 | `SendMessage`·`BroadcastMessage` | 참조·인터페이스·이벤트 직접 호출 |

## 2. 초기화 1회만 허용, 결과는 캐시

| ID | 패턴 | 해결 |
|---|---|---|
| PAC0129·0234·0004 | `FindObjectOfType`·`FindObjectsOfType`·`Resources.FindObjectsOfTypeAll`, `GameObject.Find*` | 주입·직렬화 참조·등록 목록. 불가피하면 Awake 1회 |
| PAC1001 | 리플렉션(`GetMethod`·`GetField`·`GetTypes`·`Activator.CreateInstance`) | 직접 참조·등록 표. 남기면 결과 캐시 + IL2CPP 스트리핑 대비 `link.xml` |
| PAC1004 | `AppDomain.GetAssemblies` | 결과 캐시 |
| PAC0118·0120·0117·0119 | `Resources.LoadAll`·`AssetBundle.LoadAllAssets`·`LoadAssetWithSubAssets`·`GetAllAssetBundles` | 로딩 단계 1회, Addressables |
| PAC0227·0228 | `Shader.WarmupAllShaders`·`ShaderVariantCollection.WarmUp` | 필요한 변형만 작은 삼각형으로 미리 그린다 |
| PAC0193 | `Debug.LogWarning` | 실패 경로 진단에만. 정보성이면 프로젝트 로거 |

## 3. 프레임 경로 금지(할당·느림)

### 할당하는 API → NonAlloc·버퍼 오버로드

| ID | 패턴 | 해결 |
|---|---|---|
| PAC0007~0014 | `Physics.RaycastAll`·`SphereCastAll`·`CapsuleCastAll`·`BoxCastAll`·`OverlapSphere`·`OverlapBox`·`OverlapCapsule`, `Rigidbody.SweepTestAll` | `*NonAlloc` + 재사용 배열 |
| PAC0015~0025 | `Physics2D.*All`(Linecast·Raycast·CircleCast·BoxCast·CapsuleCast·GetRayIntersection·OverlapPoint·OverlapCircle·OverlapBox·OverlapArea·OverlapCapsule) | `ContactFilter2D` + 결과 `List`/배열 오버로드(2023 이후 NonAlloc 은 obsolete) |
| PAC0026~0029 | `GetComponentsInChildren/InParent()` 배열 반환 | `List<T>` 를 받는 오버로드에 재사용 리스트 |
| PAC0039·0084·0085 | `Renderer.material`·`materials`·`sharedMaterials` 읽기 | `sharedMaterial`, `MaterialPropertyBlock`, `GetSharedMaterials(list)` |
| PAC0060~0083 | 배열 프로퍼티: `Animator.parameters`, `AnimationCurve.keys`, `Camera.allCameras`, `Mesh.vertices/normals/tangents/uv*/colors*/triangles/boneWeights/bindposes` | `GetParameter(i)`, `GetAllCameras(arr)`, `Mesh.GetVertices(list)` 등 Get* 오버로드 |
| PAC0094·0095 | `Input.touches`·`accelerationEvents` | `Input.GetTouch(i)`·`GetAccelerationEvent(i)` |
| PAC0103·0104 | `Collision.contacts`·`Collision2D.contacts` | `GetContacts(buffer)` |
| PAC0059·0061·0062·0100·0110~0112 | `NavMeshPath.corners`, `ParentConstraint.*Offsets`, `GUISkin.customStyles`, `TerrainData.treeInstances/alphamapTextures`, `Font.characterInfo` | `GetCornersNonAlloc`, `Get*` 단건 접근 |
| PAC0139~0231 | 호출마다 새 배열을 주는 프로퍼티(`AnimationClip.events`, `*.animationClips`, `Gradient.colorKeys/alphaKeys`, `Screen.resolutions`, `QualitySettings.names`, `Material.shaderKeywords`, `SkinnedMeshRenderer.bones`, `SortingLayer.layers`, `TextAsset.bytes`, `Sprite.vertices/triangles/uv`, `EdgeCollider2D/PolygonCollider2D.points`, `DownloadHandler.data` 등) | 초기화에서 한 번 읽어 캐시 |
| PAC0223·0229 | `GameObject.tag`·`Component.tag` 비교 | `CompareTag` |
| PAC0231 | `Object.name` 읽기 | 초기화에서 캐시 |
| PAC0115·0116 | `Animator.GetCurrentAnimatorClipInfo`·`GetBehaviours` | 상태 해시 비교, 초기화 캐시 |

### 텍스처·인코딩

| ID | 패턴 | 해결 |
|---|---|---|
| PAC0001·0002·0005·0006·0122~0128 | `GetPixels`·`GetPixels32` | 프레임 밖에서 1회 읽어 캐시. 형식이 맞으면 `GetPixelData<T>`·`GetRawTextureData<T>`(NativeArray). 버퍼 오버로드는 `WebCamTexture.GetPixels32(Color32[])` 에만 있다 |
| PAC0052~0055 | `SetPixels` | `SetPixels32`·`GetRawTextureData` 후 `Apply` |
| PAC0132~0135·0121 | `EncodeToPNG/JPG/TGA/EXR`·`PackTextures` | 프레임 경로 밖에서 1회 |
| PAC0037 | `ImageConversion.LoadImage` | CPU 사본이 필요 없으면 `markNonReadable: true` |
| PAC0051 | `ComputeBuffer.GetData` | `AsyncGPUReadback` |

### 생성·컴포넌트

| ID | 패턴 | 해결 |
|---|---|---|
| PAC0224 | `Object.Instantiate` | 오브젝트 풀(프로젝트 풀 서비스, `UnityEngine.Pool.ObjectPool`) |
| PAC0225 | `AddComponent` | 프리팹에 미리 붙이고 켜고 끈다 |
| PAC0030~0036 | `OnTriggerStay*`·`OnCollisionStay*` | Enter/Exit 로 상태를 들고 Update 에서 처리, 내용 최소화 |

### C# 언어 할당(Auditor InstructionAnalyzer)

| ID | 패턴 | 해결 |
|---|---|---|
| PAC2000 | 박싱(값 형식 → `object`·인터페이스, `string.Format` 값 인자, enum `Equals`) | 제네릭·값 형식 오버로드, `EqualityComparer<T>.Default` |
| PAC2002 | 프레임 경로의 `new` 참조 형식 | 필드로 올려 재사용, 구조체 |
| PAC2003 | 클로저(지역 변수를 잡는 람다·익명 메서드) | 메서드 그룹을 필드에 캐시, `static` 람다, 상태는 인자로 |
| PAC2004 | 프레임 경로의 배열 생성 | 재사용 버퍼, `ArrayPool<T>`, `stackalloc`(Span) |
| PAC2005 | `params` 배열 호출 | 고정 인자 오버로드 |
| PAC1002 | 문자열 연결·보간 | 값이 바뀔 때만 만든다(이전 값 비교), `StringBuilder` 재사용 |
| PAC1003 | `DateTime.Now` | `Time.time`·`Time.realtimeSinceStartup`, 프로젝트 시간 서비스 |

## LINQ 바꾸기

| LINQ | 바꾸는 법 | 함정 |
|---|---|---|
| `OrderBy(...).ThenBy(...)` | `List<T>.Sort(Comparison)` | `OrderBy` 는 안정 정렬, `List.Sort` 는 불안정. 동순위가 남으면 원래 인덱스를 마지막 키로 넣거나 삽입 정렬. 키는 정렬 전에 한 번 계산한다(LINQ 도 원소당 1번). 실수 비교는 `>` 대신 `CompareTo` 로 해서 NaN 순서를 맞춘다 |
| `Select(f).ToArray()` | `new T[n]` + for | |
| `Where(p).ToList()` | `new List<T>()` + foreach + Add | `List<T>.ToArray()` 는 LINQ 가 아니다 |
| `Any(p)`·`All(p)` | 조기 반환하는 for, 또는 `List.Exists`·`Array.Exists`·`Array.TrueForAll` | |
| `Contains(x)` (배열) | `Array.IndexOf(arr, x) >= 0` | `List<T>.Contains`·`HashSet.Contains` 는 LINQ 가 아니다 |
| `SequenceEqual` | 길이 비교 + for | null 처리 순서를 원래와 맞춘다 |
| `Concat(b).ToArray()` | `new T[a.Length + b.Length]` + `Array.Copy` 2번 | |
| `Max()`·`Min()`·`Average()` | for 누적 | 값 형식의 빈 시퀀스에서 예외를 던진다. 바꾼 뒤 빈 입력 동작을 맞춘다 |
| `Sum()` | for 누적 | 빈 시퀀스면 0 을 돌려준다(예외 없음) |
| `Cast<int>()` (`Enum.GetValues`) | `(int[])Enum.GetValues(typeof(E))` 또는 for | |
| `arr.ToArray()` (복사) | `(T[])arr.Clone()` | |
| `First(p)`·`FirstOrDefault(p)` | for + 조기 반환 | `First` 는 없으면 예외. 원래 의미 유지 |
| `GroupBy`·`ToDictionary` | `Dictionary` + foreach | 키 중복 시 `ToDictionary` 는 예외 |

`Newtonsoft.Json.Linq`(`JObject`·`JArray`·`JToken`)는 System.Linq 가 아니다. 그 위에서 `.Select(`·`.All(` 를 부르면 System.Linq 다.
