# 이 저장소에서 일하는 에이전트에게

- 다른 스튜디오 폴더에 쓰지 않는다. 고칠 것은 `Improvements/issues.yaml`에 원인과 제안으로 적고 사용자 승인을 받는다.
- **스튜디오의 시험을 `Config/ecosystem.yaml`에 넣기 전에 그 `conftest.py`를 끝까지 읽는다.** 실제 DB, 유료 AI, 외부 서비스에 닿는 조건을 찾고, 닿을 수 없는 환경(`unit_env`)에서만 돌린다. 2026-12-28에 이를 건너뛰어 실제 Research DB가 오염됐다(ECO-002).
- 막힌 시험이나 mock 결과를 성공으로 바꾸지 않는다. 시험이 틀렸으면 시험을 고치고 이유를 남긴다.
- 실패의 원인을 스튜디오에 돌리기 전에 이 저장소의 실행 환경(사본, 환경 변수, 동시 실행)부터 의심한다.
- 작업 실행, 결과물 등록, 승인은 Core의 기능을 쓴다. 다시 만들지 않는다.
- 게임 엔진을 쓰는 시험은 한 번에 하나만 돌린다.

코드: `src/ecosystem`. `studios`(찾기, 사본) → `core`(Core 호출) → `harness`(시험) → `analysis`, `issues`, `report`(기록된 결과의 해석) → `actions` → `cli`, `mcp_server`.
시험 추가: `Tests/Cases/*.yaml`, `Tests/Pipelines/*.yaml`. 코드를 고치면 `uv run pytest`를 돌린다.
