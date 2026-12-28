# 구조와 결정 이유

```text
스튜디오 폴더 ──읽기만──▶ 사본 (Workspace/snapshots) ──▶ 별도의 Core (Workspace/core-home) ──▶ 작업, 결과물
                                                                                                │
Tests/Cases, Tests/Pipelines ──▶ harness ──▶ Workspace/runs, latest.json ◀──────────── 파일 내용 검사
                                                  │
                      analysis · issues · report ─┴─▶ CLI, MCP, Reports
```

## 결정

**Core를 다시 만들지 않는다.** 작업, 결과물, 재시도, 승인은 Core의 명령줄로 쓴다. `GAMESTUDIO_HOME`을 이 저장소 안으로 돌려서 사용자의 Core DB와 등록 정보에 닿지 않는다.

**사본에서 시험한다.** 스튜디오들이 개발 중이고 커밋이 없어서, 소스 파일만 복사해 고정된 상태를 만든다. 실행 환경(`.venv`)은 원본 것을 쓴다. Research, Art, World는 Core의 전용 adapter로만 쓸 수 있어 원본을 실행하고, 출력만 작업 폴더로 돌린다.

**버전은 소스 지문으로 가리킨다.** 커밋이 없으니 commit hash로는 무엇을 시험했는지 알 수 없다. 시험한 지문과 지금 지문이 다르면 그 결과는 `잠정(provisional)`이다.

**완료 상태를 믿지 않고 파일을 연다.** 작업이 `Completed`여도 PNG, WAV, GLB, JSON을 실제로 읽고, 앞 스튜디오의 값이 뒤 스튜디오의 파일에 있는지 확인한다.

**이슈의 해결 여부는 시험이 정한다.** `Improvements/issues.yaml`에는 원인과 제안만 적는다. 연결된 시험이 모두 통과하면 `Verified`, 다시 실패하면 `Open`이 된다.

**연결용 bridge는 임시다.** `Integration/Bridge`는 이름만 다른 결과물 type을 바꿔 전달해, 이름 문제와 내용 문제를 구분하게 해 준다. 스튜디오가 type을 맞추면 지운다. 모르는 조합은 거절한다.

## 시험 단계

| 단계 | 내용 | 명령 |
|---|---|---|
| 0 | 코드와 정의 파일의 정적 감사 | `test static` |
| 1 | 스튜디오 자체 시험 (엔진, 유료 AI 제외) | `test unit` |
| 2 | 작은 실제 작업, MCP 서버 | `test smoke`, `test mcp` |
| 3 | 스튜디오 사이의 전달 규약 | `test contract` |
| 4 | 둘 이상의 스튜디오를 잇는 실제 작업 | `test integration --slow` |
| 5 | 자연어 요청 → Orchestrator → 파일 | `test e2e` |
| 6 | 게임 제작 비교 | `benchmark run` (지금은 막힘) |
| 7 | 장애 대응 | `test reliability` |
| 8 | 바뀐 소스에 걸린 시험만 다시 | `test regression` |
