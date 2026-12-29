# 다른 컴퓨터에 설치하기

Windows 10 이상, 여유 공간 40GB 이상(Unity 포함), 여유 메모리 5GB 이상(Unity 작업 중)이 필요하다.

## 순서

```powershell
mkdir C:\PlayFoundry; cd C:\PlayFoundry          # 짧은 경로를 권한다. Unity의 파일 경로가 길다
git clone https://github.com/choi06151/playfoundry.git master
cd master
Set-ExecutionPolicy -Scope Process Bypass       # 이 창에서만 스크립트를 허용한다
.\setup.ps1
```

`setup.ps1`이 하는 일:

1. 필요한 프로그램(git, uv, Python, Node.js, .NET 10, Unity 6000.3.22f1, Blender, ffmpeg, Claude Code)을 확인하고, 빠진 것은 물어본 뒤 설치한다.
2. 스튜디오 11곳을 `master` 옆에 정해진 폴더 이름으로 받는다.
3. 스튜디오마다 Python 환경을 만들고, 대시보드, 맵 생성기, 시장 자료 DB를 준비한다.
4. Core의 `config/studios.yaml`을 만들고 스튜디오를 등록한다.
5. 사람이 해야 할 일(로그인, 라이선스)을 끝에 적는다.

끝나면 `.\ecosystem.ps1 doctor`로 확인하고, [README의 첫 게임 만들기](../README.md#2-첫-게임-만들기-무료-약-15분)를 따라 한다. 스튜디오의 명령은 `.\studio.ps1 <이름> ...`으로 실행한다. Master Orchestrator가 `Development`로 나오는 것은 정상이다(Core 형식의 manifest가 아직 없다).

## 옵션

| 명령 | 뜻 |
|---|---|
| `.\setup.ps1 --check` | 아무것도 바꾸지 않고 빠진 것만 본다 |
| `.\setup.ps1 --install-tools` | 프로그램을 묻지 않고 설치한다 |
| `.\setup.ps1 --voice` | 음성과 소리 검색 모델도 받는다 (약 560MB) |
| `.\setup.ps1 --only art audio` | 일부만 설치한다. Core는 항상 포함된다 |
| `.\setup.ps1 --update` | 이 저장소와 스튜디오의 새 버전을 받는다. 만든 게임과 직접 고친 파일은 그대로 두고, 새 버전이 같은 파일을 바꾸면 그 스튜디오만 건너뛰고 알려 준다 |

여러 번 실행해도 된다. 끝난 일은 건너뛰고, 이미 있는 폴더, 설정, 데이터베이스는 고치지 않는다.

## USB나 다른 폴더에서

GitHub 대신 스튜디오 폴더들이 있는 곳을 준다. 커밋된 내용만 옮겨진다.

```powershell
.\setup.ps1 --source E:\projects
```

## 사람이 해야 하는 일

- **Unity 라이선스**: Unity Hub에 로그인하고 활성화
- **Claude 로그인**: `claude`를 한 번 실행. 기획과 코드 작성에 쓰고, 사용량이 줄거나 비용이 든다
- **Unreal을 쓸 때만**: Unreal Engine 5.8과 Visual Studio의 C++ 도구를 직접 설치한다. `setup.ps1`은 설치하지 않는다
- **유료 서비스 키**: 쓰는 스튜디오만 환경 변수로 준다. 없어도 기본 기능은 동작한다

## 옮겨지지 않는 것

공개 저장소에는 도구와 예제만 있고, 만든 사람의 시장 조사 자료와 미공개 게임 기획은 들어 있지 않다. 자기 컴퓨터 사이에서 옮길 때도 git에 없는 자료는 따로 옮긴다.

| 자료 | 새 컴퓨터에서 |
|---|---|
| 시장 자료 DB | 비어 있다. 시장조사용 파이프라인의 `Docs/Guides/install-and-run.md` 3번으로 다시 모은다 |
| 작업 기록, 기획 DB, 만든 게임과 소리 | 각 스튜디오의 `Workspace/`, `Output/`을 직접 복사한다 |
| Core의 설정과 토큰 | 새로 만들어진다 |

## 문제가 생기면

| 증상 | 할 일 |
|---|---|
| `TOOLS_MISSING` | 나온 명령으로 설치하거나 `--install-tools` |
| 프로그램을 설치했는데 없다고 나온다 | PowerShell을 새로 연다 |
| `받기` 실패 | 인터넷 연결을 확인한다. 자기 계정으로 복사(fork)했다면 `--source https://github.com/<계정>`, 비공개라면 먼저 `gh auth login` |
| 어떤 단계가 `실패` | 이유가 옆에 나온다. 고친 뒤 `.\setup.ps1`을 다시 실행하면 그 단계부터 이어진다 |
| 사용자 폴더 이름이 한글 | 시장 자료 DB를 `C:\argl-home`에 자동으로 만든다 (이 경우는 아직 실제로 시험하지 않았다) |
