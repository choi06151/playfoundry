# PlayFoundry

아이디어를 부으면 게임이 나오는 공장. 시장 조사부터 기획, 그림, 맵, 화면, 소리, Unity·Unreal 게임 빌드, 시험, 홍보물까지 만드는 **11개 AI 스튜디오를 한 번에 설치하고 이어서 쓰는 작업장**입니다. Windows에서 돌아갑니다.

*PlayFoundry is a Windows workshop of 11 cooperating AI studios that research, design, build, test and promote Unity and Unreal games. The documentation is in Korean.*

- 스튜디오마다 따로 쓸 수도 있고, 결과물을 다음 스튜디오에 넘길 수도 있습니다.
- 맵, 화면, 소리, 게임 조립과 빌드, 시험은 **AI 비용 없이** 이 컴퓨터에서 돌아갑니다. 기획, 코드 작성, 말로 배경 만들기처럼 에이전트가 일하는 것만 Claude를 씁니다.
- 명령줄, 대시보드, Claude Code(말로 시키기) 가운데 편한 것을 쓰면 됩니다.

## 1. 설치

PowerShell을 열고 그대로 붙여 넣습니다. 여유 공간 40GB(Unity 포함)와 메모리 16GB 이상을 권합니다.

```powershell
mkdir C:\PlayFoundry; cd C:\PlayFoundry
git clone https://github.com/choi06151/playfoundry.git master
cd master
Set-ExecutionPolicy -Scope Process Bypass
.\setup.ps1
```

git이 없으면 먼저 `winget install Git.Git`을 실행하고 PowerShell을 새로 엽니다. `setup.ps1`은 빠진 프로그램(Unity, Blender 등)을 물어본 뒤 설치하고, 스튜디오 11곳을 내려받아 준비하고, 사람이 할 일(Unity 라이선스, Claude 로그인)을 끝에 알려 줍니다. 여러 번 실행해도 됩니다. **Unreal은 설치해 주지 않습니다.** 쓰려면 [3번](#3-unreal로-만들기-무료)을 봅니다.

확인: `.\ecosystem.ps1 doctor` (약 1분). 문제로 `Master Orchestrator: Development` 하나만 나오면 정상이고, 이때도 맨 위에는 `ok: False`라고 나옵니다. 자세한 내용과 문제 해결은 [설치 안내](Docs/INSTALL.md)에 있습니다.

## 2. 첫 게임 만들기 (무료, 약 15분)

3D 액션 게임에 새로 만든 맵, 화면, 소리를 넣고 실행 파일까지 만듭니다. 모든 명령은 `master` 폴더에서 실행합니다.

```powershell
# 게임의 뼈대: 3인칭 전투가 되는 프로젝트
.\studio.ps1 development starterkit create --kit action3d --project my_game --title "My First Arena"

# 재료: 맵, 화면, 소리
.\studio.ps1 world generate --type combat_arena --seed 7 --name My_Arena
.\studio.ps1 ui spec create --input kit:BossRush --project-id my_ui
.\studio.ps1 audio spec create --input "어두운 던전에서 칼로 싸우는 액션 게임" --project my_sound --output my_sound.json
.\studio.ps1 audio batch generate --spec my_sound.json

# 게임에 넣기
.\studio.ps1 development level integrate --project my_game --level My_Arena
.\studio.ps1 development ui integrate --project my_game --ui my_ui
.\studio.ps1 development audio integrate --project my_game --audio my_sound

# 시험하고, 빌드하고, 직접 해 보기
.\studio.ps1 development test run --project my_game
.\studio.ps1 development build --project my_game --platform windows
.\studio.ps1 development engine run --project my_game --stay-open
```

![만든 맵, UI Studio의 화면, Audio Studio의 소리가 들어간 Action3D 게임](Docs/images/first-game.png)

위 그림은 이렇게 만든 Windows 게임의 실제 화면입니다. 캐릭터는 임시 도형이고, `art`로 만든 모델로 바꾸는 것은 그다음 일입니다.

결과에 `맞는 소리가 없는 사건`이나 `게임이 주지 않는 값` 같은 `warnings`가 나와도 계속하면 됩니다. 그 소리나 숫자만 빠집니다. 명령이 실패하면 `ok: false`나 오류가 나옵니다.

`--seed`를 바꾸면 다른 맵이, `--input`의 설명을 바꾸면 다른 소리가 나옵니다. 조작: WASD 이동, 마우스 시점, 왼쪽 버튼 공격, 오른쪽 버튼 기술, Shift 회피, Space 점프.

프로젝트는 옆의 `게임 개발 파이프라인\Projects\my_game`에 있고 Unity Hub로 열어 고칠 수 있습니다. 다른 뼈대는 `.\studio.ps1 development starterkit list`로 봅니다.

| 뼈대 (`--kit`) | 게임 | 맵 | 화면 | 소리 |
|---|---|:-:|:-:|:-:|
| `action3d` | 3D 전투 아레나 | O | O | O |
| `action2d` | 2D 액션과 보스 | | O | O |
| `roguelite` | 방을 고르며 능력을 쌓는 로그라이트 | | O | O |
| `incremental` | 자동 공격과 성장 | | O | O |
| `physics` | 구슬이 튕기는 물리 증분 | | O | O |

**스타일라이즈드·카툰 맵 (Unity, 무료).** 문장에 "카툰"이나 "스타일라이즈드"를 넣으면 둥글고 두툼한 돌, 단계가 있는 빛, 외곽선이 있는 맵이 나옵니다. 막힌 곳 검사를 통과한 맵의 겉모습만 바뀌므로 길과 적은 그대로입니다. Unity를 켜지 않아도 미리보기 그림이 같이 나옵니다. 완성된 맵이 아니라 만드는 규칙과 품질 기준이 들어 있습니다(`레벨 디자인 생성용 파이프 라인\Docs\Guides\STYLIZED.md`).

```powershell
.\studio.ps1 world generate --text "카툰 느낌의 던전, 방 10개, 보스룸"
```

## 3. Unreal로 만들기 (무료)

사실적인 3D 게임이나 배경은 Unreal로 만듭니다. 먼저 직접 준비할 것:

- Epic Games Launcher에서 **Unreal Engine 5.8**
- Visual Studio 2022(또는 Build Tools)의 **C++를 사용한 게임 개발**
- 여유 공간: 엔진과 별도로 프로젝트에 약 10GB, 스캔 재질에 약 1~2GB

```powershell
# 3인칭 전투가 되는 Unreal 프로젝트
.\studio.ps1 development starterkit create --kit unreal_action3d --project my_ue --title "My Unreal Game"

.\studio.ps1 development test run --project my_ue
.\studio.ps1 development build --project my_ue --platform windows
.\studio.ps1 development engine run --project my_ue --stay-open
```

**원하는 장소를 새로 만드는 것이 기본입니다.** 완성된 배경을 나눠 주는 것이 아니라, 어떤 장소를 주문해도 같은 품질이 나오도록 만드는 과정이 들어 있습니다.

| 단계 | 품질을 지키는 방법 |
|---|---|
| 계획 | 부품을 놓기 전에 주인공, 빛, 앞·중간·뒤, 이곳의 사연을 먼저 정합니다 |
| 배치 | 확인된 빛과 카메라 값에서 출발합니다. 버팀벽, 돌 띠, 빗물 자국, 쌓인 눈과 모래, 젖은 바닥을 한 줄로 넣습니다 |
| 전용 생성 코드 | 있는 부품으로 안 되는 모양(둥근 천장, 돔, 다리 등)은 그 모양을 만드는 코드를 새로 써서 씁니다. 한 번 만든 코드는 다음 배경에서도 씁니다 |
| 제작 전 검사 | 상자처럼 빈 벽, 시선 둘 곳 없는 화면, 짙은 안개, 뚫린 지평선을 미리 알려 줍니다 |
| 화면 채점 | Unreal에서 찍은 화면의 밝기와 색을 숫자로 재고, 다른 AI가 출시된 게임과 비교해 8가지를 채점합니다 |
| 반복 | 가장 크게 해치는 것부터 고치고, 나빠진 판은 버립니다 |

![이 과정의 기준을 잡으며 만든 배경: 비 오는 밤의 요새](Docs/images/unreal-rain-keep.jpg)

![이 과정의 기준을 잡으며 만든 배경: 눈 덮인 산 요새](Docs/images/unreal-snow-keep.jpg)

그림은 품질 기준을 잡으려고 만든 배경을 Unreal에서 실행해 찍은 것입니다. **완성된 배경은 하나도 들어 있지 않습니다.** 직접 새로 만듭니다. RTX 4060 노트북에서 배경 하나를 만드는 데 내려받기를 빼고 10~15분이 걸렸고, 빌드한 게임은 1280x720에서 초당 48~65장이었습니다. 플레이어와 적은 아직 원기둥 모양의 임시 도형입니다.

만드는 방법은 두 가지입니다.

**직접 만들기.** 장소를 적은 배치 파일과 분위기를 적은 테마 파일을 씁니다. `레벨 디자인 생성용 파이프 라인` 폴더에서 Claude에게 "이런 배경을 만들어 줘"라고 해도 같은 기준을 따릅니다. 쓰는 방법은 그 폴더의 `Docs\Guides\SCENES.md`에, 부품마다 쓰는 법은 `Templates\SceneFormat`의 견본에 있습니다. 배치를 게임 프로젝트의 `Specs\Scenes`에, 테마를 `Specs\Themes`에 두고 넣습니다. 처음에는 재질을 내려받느라 더 걸립니다.

```powershell
.\studio.ps1 development level integrate --project my_ue --level my_place --quality scan
```

**말로 시키기.** AI가 두 파일을 쓰고, 찍은 화면을 채점해 고치기를 되풀이합니다. **Claude 사용량이 들고** 몇 시간까지 걸릴 수 있습니다. 반복과 채점 순서는 시험했지만, 진짜 AI로 끝까지 만들어 본 기록은 아직 없습니다.

```powershell
.\studio.ps1 development scene make --project my_abbey --brief "비 온 뒤의 무너진 수도원, 해 질 녘" --max-usd 5 --background
```

| | Unity | Unreal |
|---|:-:|:-:|
| 뼈대로 시작, 자동 시험, Windows 빌드 | O | O |
| World 스튜디오의 맵 | O | O |
| 스캔 재질의 사실적인 배경 | | O |
| 스타일라이즈드·카툰 맵 | O | |
| UI·Audio·Art 스튜디오의 결과 넣기 | O | |
| 기획의 시스템을 에이전트가 코드로 구현 | O | |
| 웹, Android | O | |

어느 쪽이 맞을지는 기획서로 물어볼 수 있습니다: `.\studio.ps1 development engine recommend --spec <game_spec.json>`

## 4. 내 아이디어로 만들기 (Claude 사용)

여기부터는 Claude 에이전트가 일하므로 사용량이나 비용이 듭니다. `--max-usd`가 상한입니다.

```powershell
# 아이디어 한 줄 → 후보 여러 개
.\studio.ps1 design run start --request "부품을 갈아 끼우는 로그라이트. 1인 개발, 8주, Unity, PC" --max-usd 4 --wait
.\studio.ps1 design run compare <실행 번호>

# 마음에 드는 후보를 고르면 기획서와 요구사항이 나온다
.\studio.ps1 design run approve <실행 번호> --candidate c1 --reason "이 방향이 좋다" --wait

# 기획서 → 게임
.\studio.ps1 development prototype build --spec "..\게임 디자인 파이프라인\Projects\<이름>\Data\game_spec.json" --project my_idea --max-usd 3
```

엔진은 기획서를 보고 고르며, `--engine unity`나 `--engine unreal`로 정할 수도 있습니다.

**말로 시키기**: 스튜디오 폴더에서 `claude`를 실행하면 그 스튜디오의 도구와 규칙을 아는 상태로 시작합니다. 예를 들어 `AI 애셋 생성 파이프라인`에서 "픽셀 아트 기사를 만들고 걷기와 공격 동작을 넣어줘"라고 하면 됩니다.

## 5. 무엇을 할 수 있나

`.\studio.ps1 <이름> --help`로 모든 명령을 봅니다. **AI** 칸이 비어 있으면 AI 비용이 없습니다.

| 이름 | 하는 일 | 먼저 해 볼 것 | AI |
|---|---|---|:-:|
| `research` | Steam, 모바일, 중국 시장 자료를 모아 유행과 빈틈을 분석 | `research serve` | |
| `design` | 후보 비교, 토론, 성장과 경제 시뮬레이션, 기획서 | `design simulate growth --spec Templates/simulations/growth.json` | 기획할 때 |
| `art` | 2D 그림, 3D 모델, 리깅과 애니메이션, 픽셀 아트, 복셀. Blender로 만든 기사 예제 | `art assets` | 제작할 때 |
| `world` | 던전, 아레나, 섬 등의 맵 생성, 길 막힘 검사, 자동 플레이. Unity용 스타일라이즈드·카툰 맵, Unreal용 사실적인 배경 | `world list templates` | |
| `ui` | HUD, 메뉴, 상점, 결과 화면. 웹 미리보기와 Unity 화면 | `ui serve` | |
| `audio` | 효과음, 상황에 따라 바뀌는 음악, 환경음, 음성 | `audio serve --port 8761` | |
| `development` | Unity·Unreal 게임 조립, 코드 작성, 시험, Windows 빌드. Unity는 성능 측정과 웹·Android도 | `development starterkit list` | 코드나 배경을 AI가 쓸 때 |
| `qa` | 자동 플레이, 균형 시뮬레이션, 저장 시험, 버그 보고서 | `qa serve` | |
| `marketing` | 스토어 이미지, 쇼츠와 트레일러, 소개 글 (게시는 하지 않음) | `marketing doctor` | |
| `core` | 작업 순서, 승인, 비용 상한, 결과물 버전 관리 | `core server start --open` | |
| `orchestrator` | 한 문장 요청을 여러 스튜디오의 작업 계획으로 | `orchestrator server start` | |

대시보드: research 8321, design 8740, development 8750, ui 8760, audio 8761(위 명령), qa 8787. 브라우저에서 `http://127.0.0.1:<번호>`를 엽니다.

**시장 자료는 비어 있습니다.** 직접 모아야 하고, `research job run steam.catalog --wait`(약 5분)부터 시작합니다. 전체 순서는 `시장조사용 파이프라인\Docs\Guides\install-and-run.md` 3번에 있습니다.

## 6. 아직 안 되는 것

- 한 문장에서 완성된 게임까지 한 번에 가지 않습니다. 단계마다 사람이 고르고 다음 명령을 실행합니다.
- 만든 맵을 넣을 수 있는 뼈대는 `action3d`(Unity)와 `unreal_action3d`(Unreal)뿐입니다.
- Unreal 게임에는 아직 UI·Audio·Art 스튜디오의 결과를 넣지 못합니다. 플레이어와 적은 임시 도형입니다.
- 사실적인 배경의 부품은 돌 건물과 자연에 맞춰져 있습니다. 현대 도시나 가구가 있는 실내는 아직 어렵습니다.
- 게임을 스토어에 올리지 않습니다. 홍보물도 만들기만 합니다.
- 소리와 재미는 자동 검사를 통과해도 사람이 듣고 해 봐야 합니다.
- Windows에서만 시험했습니다.

확인한 것과 확인하지 못한 것의 전체 목록은 [현재 상태](Docs/STATUS.md)에 있습니다.

## 이 저장소가 하는 일

이 저장소는 설치(`setup.ps1`), 스튜디오 실행(`studio.ps1`), 전체 점검(`ecosystem.ps1`)을 맡습니다. 스튜디오가 실제로 동작하고 서로 이어지는지 시험하고 결과를 기록합니다.

| 하려는 일 | 명령 |
|---|---|
| 새 버전 받기 | `.\setup.ps1 --update` |
| 모든 스튜디오의 상태 | `.\ecosystem.ps1 doctor` |
| 스튜디오마다 작은 작업을 실제로 실행 | `.\ecosystem.ps1 test smoke` |
| 스튜디오 사이의 전달 시험 | `.\ecosystem.ps1 test integration` |
| 결과 보고서 | `.\ecosystem.ps1 report generate` |

문서: [설치](Docs/INSTALL.md) · [현재 상태](Docs/STATUS.md) · [구조와 결정 이유](Docs/ARCHITECTURE.md) · [운영과 문제 해결](Docs/OPERATIONS.md) · [알려진 문제](Improvements/issues.yaml)

## 라이선스

[MIT](LICENSE). 자유롭게 쓰고, 고치고, 팔 수 있습니다. 만든 게임은 만든 사람의 것입니다. 함께 들어 있는 다른 사람의 폰트, 소리, 코드는 각 폴더에 적힌 라이선스를 따르고, Unity·Unreal·Blender·AI 모델과 시장 자료 출처의 약관은 따로 지켜야 합니다.
