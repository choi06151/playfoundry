# 운영과 문제 해결

## 경로

순서대로 찾는다: 환경 변수(예: `ART_STUDIO_PATH`) → `Config/ecosystem.local.yaml` → Core의 `config/studios.yaml` → 이 폴더 옆의 폴더 이름.

```yaml
# Config/ecosystem.local.yaml (git에 올리지 않는다)
studios:
  art: {root_path: "D:/studios/art"}
limits: {min_free_disk_mb: 3000}
```

## 순서

1. `ecosystem doctor`: 상태가 `Healthy`가 아닌 스튜디오와 이유를 본다.
2. `ecosystem analyze impact`: 소스가 바뀌어 다시 돌려야 하는 시험을 본다.
3. `ecosystem test regression`: 그 시험만 돌린다. 엔진 시험은 `--slow`.
4. `ecosystem report generate`: `Reports/ecosystem.html`.
5. `ecosystem release validate --version 0.2.0`: 시험한 조합을 `Release/`에 기록한다. 커밋되지 않은 스튜디오나 실패가 있으면 `verified: false`로 남는다.

## 수정 제안 시험

`Improvements/Proposals/repairs.yaml`에 바꿀 글자를 적고 `ecosystem repair try <ID>`를 돌린다. 스튜디오의 사본에만 적용해서 연결된 시험과 그 스튜디오의 자체 시험을 돌리고, 결과를 `Improvements/Experiments/<ID>.json`에 남긴다. 보통 결과(`latest.json`)에는 섞이지 않으므로 이슈는 여전히 열려 있다. 원본에는 사용자가 승인한 뒤 그 스튜디오에서 적용하고, 여기서 `test regression`으로 확인한다.

## 걸리는 시간

Core를 거치는 시험은 시작할 때 모든 스튜디오를 등록하고 상태를 확인하느라 40~80초가 걸린다. 2026-12-28에 다른 작업과 함께 돌렸을 때: smoke 약 1분, 전달 규약 몇 초, 장애 약 2분, Orchestrator 전 과정 약 4분, 계약 시험 약 11분.

## 서비스

`ecosystem start --open`은 사용자의 Core(대시보드, 작업 실행)를 켜고 브라우저를 연다. 켜면 Core에 남아 있던 대기 작업이 실행될 수 있다. `ecosystem start orchestrator`는 Orchestrator가 쓰는 Core를 켠다. `ecosystem stop`은 이 도구가 켠 것만 끈다. 스튜디오의 MCP 서버는 에이전트가 부를 때 켜지므로 따로 시작하지 않는다.

## 문제 해결

| 증상 | 뜻과 할 일 |
|---|---|
| `DISK_LOW`, `RESOURCES_LOW` | 디스크나 메모리가 모자라 시작하지 않았다. 다른 Unity 빌드가 끝난 뒤 다시 한다. 기준은 `Config/ecosystem.yaml`의 `limits` |
| `HARNESS_BUSY` | 다른 시험이 같은 Core 폴더를 쓰고 있다. 끝나기를 기다린다 |
| 스튜디오가 `Unconfigured`나 `Development` | `STUDIO_MANIFEST.json`이나 `.venv`가 없다 |
| 결과가 `잠정` | 시험 뒤에 소스가 바뀌었다. `test regression` |
| 시험 하나의 근거를 보고 싶다 | `Workspace/runs/<run_id>/`에 결과와 원본 로그가 있다 |

`Workspace/`는 지워도 다시 만들어진다. 단, `latest.json`과 `runs/`를 지우면 시험 기록이 사라진다.
