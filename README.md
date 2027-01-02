# AI 구독 한도 대시보드

## 다운로드

누르면 바로 받아집니다. 로그인이나 압축 해제는 필요 없습니다.

| 내 컴퓨터 | 바로 받기 |
|---|---|
| **Mac** — Apple Silicon (M1 이후) | **[DMG 받기](https://github.com/73510/ai-usage-dash/releases/download/preview/AIUsageDash-macos-arm64.dmg)** |
| **Mac** — Intel | **[DMG 받기](https://github.com/73510/ai-usage-dash/releases/download/preview/AIUsageDash-macos-intel.dmg)** |
| **Windows** — 대부분의 PC (Intel/AMD) | **[설치 파일 받기](https://github.com/73510/ai-usage-dash/releases/download/preview/AIUsageDash-windows-x64-Setup.exe)** |
| **Windows** — ARM64 | **[설치 파일 받기](https://github.com/73510/ai-usage-dash/releases/download/preview/AIUsageDash-windows-arm64-Setup.exe)** |

서명이 없는 프리뷰라 처음 열 때 경고가 나옵니다. 여는 방법은 [설치하기](#설치하기)에 있습니다.

## 2.0.13 통합 앱: 대시보드와 자동 계정 전환

새 통합 배포본은 대시보드·로그인 관리·30분 사용량 조회·Claude/Codex 라우터를 함께 포함합니다.
**자동 계정 전환**에서 사용할 확장을 연결하고 IDE를 한 번 새로고침하면 됩니다.
창을 닫아도 엔진은 유지되고 로그인 시 자동 시작합니다. 메뉴바/트레이에서 연결 원복 후 종료할 수 있습니다.
기존 계정·이력·대화·라우터 설정은 보존합니다. 신규 배포에는 개인 데이터를 포함하지 않습니다.

Windows는 아키텍처별 **Setup.exe**, macOS는 **DMG**입니다.
사용법과 통합 빌드는 [통합 앱 안내](packaging/suite/README.md)를 참고하세요.
2.0.13 프리뷰의 검수 기록은 아직 없습니다. 직전 [2.0.3 검수 기록](docs/verification-2.0.3.md)에 실행 환경과 미검증 범위를 기록했습니다. 현재 빌드는 서명·공증이 없는 프리뷰입니다.

## 데스크톱 앱 (Windows · macOS)

앱을 열면 저장된 사용량이 먼저 표시되고 조회 예약에 따라 갱신한다. 통합 앱은 창을 닫아도 백그라운드 엔진을 유지한다.
다시 실행하면 이미 열린 앱 창을 앞으로 가져온다.
계정 카드는 **2열 × 2행**으로 배치해 기본 앱 창에서 4개 계정을 한 번에 확인할 수 있다.
창 높이가 낮으면 간격을 줄이며, 폭이 좁은 창에서는 한 열로 바뀐다.

### 설치하기

Python이나 Git은 필요 없다. 앱에 Python 런타임이 들어 있다.
사용하려는 서비스의 **Claude Code / Codex CLI**만 미리 설치해 둔다 — 로그인과 한도 조회에 쓴다.
Codex는 PATH뿐 아니라 VS Code/Cursor의 ChatGPT 확장에 포함된 실행 파일도 찾는다.

위 [다운로드](#다운로드) 표에서 컴퓨터에 맞는 파일을 받는다.

| OS | 파일 | 설치 |
|---|---|---|
| Windows Intel/AMD | `AIUsageDash-windows-x64-Setup.exe` | 설치 파일 실행 |
| Windows ARM64 | `AIUsageDash-windows-arm64-Setup.exe` | 설치 파일 실행 |
| macOS Apple Silicon (M1 이후) | `AIUsageDash-macos-arm64.dmg` | 열기 → **AI Usage Dash**를 Applications로 드래그 |
| macOS Intel | `AIUsageDash-macos-intel.dmg` | 위와 같음 |

**Windows**: 관리자 권한 없이 `%LOCALAPPDATA%\Programs\AIUsageDash`에 설치되고, 바탕화면·시작 메뉴
바로가기와 설치된 앱 목록에 등록된 뒤 앱이 열린다. 기본 설치된 Microsoft Edge의 독립 앱 창을 사용한다.
프리뷰 설치 파일에는 신뢰된 게시자 서명이 없어 SmartScreen 경고가 나오면 **추가 정보 → 실행**을 누른다.

**macOS**: 코드 서명이 없는 빌드라 처음 열 때 "확인할 수 없음" 경고가 나온다. **완료**를 누르고
**시스템 설정 → 개인정보 보호 및 보안** 아래쪽의 **그래도 열기**를 누르면 이후로는 바로 열린다.
또는 터미널에서 `xattr -dr com.apple.quarantine "/Applications/AI Usage Dash.app"` 실행 후 연다.
Claude 계정을 조회할 때 `security`의 Keychain 접근 확인 창이 뜨면 **허용**한다.
Finder에서 연 앱도 터미널과 같은 PATH로 `claude`/`codex`를 찾는다(로그인 셸의 PATH를 읽는다).

### 계정 추가·제거

상단 **계정 관리**에서 다음 작업을 할 수 있다.

- **새 계정 로그인**: Claude/Codex 선택 → 프로필 이름 입력 → 로그인 링크 복사 → 원하는 계정의 브라우저 창에 붙여넣기 → 자동 등록.
- **기존 계정 가져오기**: 이 PC의 기존 CLI 프로필을 선택해 추가.
- **이름 변경 / 제거**: 표시 이름 변경 또는 대시보드 목록에서 제거. 통합 앱은 자동 라우팅에서도 해당 계정을 제외하며 CLI 로그인과 대화 기록은 보존된다.
- **다시 로그인**: 로그인이 만료된 계정 카드 또는 등록된 계정 목록에서 시작한다. 기존 프로필로 로그인하며 계정을 중복 추가하지 않는다.

로그인 시작 시 브라우저를 자동으로 열지 않는다. **로그인 링크 복사**를 누르거나 주소를 직접 선택·복사해,
원하는 계정으로 로그인된 브라우저 창의 주소창에 붙여넣는다.
Claude 로그인 후 브라우저에 인증 코드가 표시되면 앱의 **인증 코드** 입력란에 붙여넣어 제출한다.
Codex는 브라우저에서 로그인 링크를 연 뒤 앱에 표시된 **일회용 코드**를 브라우저에 입력한다.
로그인 완료 시 갱신을 예약한다. 예약된 갱신은 마지막 조회 시각과 관계없이 바로 실행된다.

앱의 설정·사용량 저장 위치는 Windows `%LOCALAPPDATA%\AIUsageDash`,
macOS `~/Library/Application Support/AIUsageDash`이며, 소스 폴더의 `accounts.json`과는 별도로 관리된다.
처음 실행할 때 CLI 프로필을 자동으로 찾는다. 프로필이 없다면 **계정 관리 → 새 계정 로그인**에서 시작하면 된다.
개인 계정 파일과 사용량 이력은 배포 파일에 포함하지 않는다.

### 업데이트·제거

- **업데이트**: 진행 중인 IDE 요청이 끝난 뒤 Windows는 새 Setup.exe를 실행한다. macOS는 메뉴바에서 **업데이트를 위해 종료 (연결 유지)**를 누른 뒤 새 앱으로 교체한다. 계정 설정과 사용량 이력은 유지된다.
- **제거**: Windows는 설정의 **설치된 앱 → AI Usage Dash → 제거**, macOS는 메뉴바에서 연결 원복 후 종료하고 앱을 삭제한다.
  계정 설정·로그인·대화 기록은 보존된다.

### 실행 문제 확인

- Windows 설치 실패 시 저장 위치의 `install.log`를 확인한다. 기존 설치가 있으면 이전 버전 복구를 시도한다.
- 앱 화면이 열리지 않으면 `desktop.log`를 확인한다(위 저장 위치). Windows는 Microsoft Edge 설치 상태도 확인한다.
- 계정 추가에서 CLI를 찾지 못하면 해당 Claude Code/Codex 설치를 확인한 뒤 앱을 다시 연다.

### 소스에서 빌드·검증

통합 앱은 [빌드 안내](packaging/suite/README.md#빌드와-검증)를 따른다.
macOS는 `python tools/build_suite.py --mac`, Windows는 `python tools/build_suite.py --arch all`을 사용한다.
Python 3.13과 OS별 빌드 의존성이 필요하며 Windows 설치 파일에는 Python·Node 런타임을 포함한다.
이전 `AIUsageDash.spec`와 ZIP 설치 스크립트는 대시보드 단독 배포용이다.

검증: `python -m unittest discover -s tests -v`. 패키지 검사는 `python tools/verify_suite.py <패키지 경로>`이며,
임시 계정 저장소와 공급자 없는 게이트웨이에서 40MiB 요청·프로세스 수명·트레이를 확인한다.
UI 검사는 개발 환경에 Playwright를 설치한 뒤 `python tests/ui_smoke.py`와 `python tests/suite_ui_smoke.py`로 실행한다.

### 릴리스 만들기 (관리자용)

`.github/workflows/release.yml`은 Windows x64·ARM64 Setup.exe와 macOS Apple Silicon·Intel DMG를 빌드한다.
`main`에서 전체(`all`)를 수동 실행하면 네 파일을 모두 확인한 뒤 `preview` 프리릴리스의 파일을 교체한다. 위 다운로드 링크는 항상 이 파일을 가리킨다. `v<버전>` 태그 배포는 인증서·신뢰된 서명·Apple 공증 검증과
네 환경의 패키지 검사를 통과해야 Releases에 게시한다. 현재 프리뷰를 정식 서명 릴리스로 간주하지 않는다.

## 스크립트로 실행

여러 Claude / Codex 계정이 **각자 한도에 얼마나 가까워졌는지**를 한 화면에서 본다.
의존성 없음 (Python 3.9+ 표준 라이브러리만).

서버는 기본 포트 8787을 사용하고, 이미 사용 중이면 자동으로 빈 포트를 선택한다.
시작할 때 실행 파일 경로, PID, 실제 접속 URL을 출력하고 그 URL을 브라우저로 연다.
정리 내역과 충돌 검사 재실행 방법은 [HANDOFF.md](HANDOFF.md)를 참고한다.

macOS / Linux:

```bash
cd /path/to/ai-usage-dashboard
chmod +x run.sh account.sh
python3 collect.py --init   # 이 컴퓨터의 계정 자동 탐지 -> accounts.json
./run.sh                    # 조회 + 브라우저 열기 (http://127.0.0.1:8787)
```

Windows:

```powershell
cd C:\path\to\ai-usage-dashboard
python collect.py --init
.\run.bat
```

터미널만 쓰려면 macOS/Linux는 `python3 collect.py --print`, Windows는
`python collect.py --print`.

---

## 무엇을 보여주나

**한도 소진율이 메인이다.** 각 CLI와 같은 조회 경로를 사용하며 계정 프로필별 자동 조회는 **30분에 한 번**이다. 새로고침은 마지막 조회 시각과 관계없이 모든 계정을 바로 조회하고, 호출 제한(HTTP 429)을 받은 계정은 예약 시각까지 기다린다.

| 계정 종류 | 한도 소진율 | 조회 방식 |
|---|---|---|
| **Claude** (Pro/Max 구독) | ✅ 서버 조회값 | `GET /api/oauth/usage` — Claude Code의 `/usage`가 쓰는 그 엔드포인트 |
| **Codex** (ChatGPT 구독) | ✅ 서버 조회값 | `codex app-server` 의 `account/rateLimits/read` JSON-RPC |
| Anthropic / OpenAI **API** | 해당 없음 | 종량제라 한도 대신 청구액이 나온다 (Admin 키 필요) |

창(window)은 계정마다 다르게 잡힌다. 실제로 잡히는 것들:

- Claude Max: `5h`(5시간 창), `7d`(주간 전체), `7d · Fable`(모델별 주간 창)
- Codex Pro: `7d`(주간 전체), `5h · GPT-5.3-Codex-Spark`, `7d · GPT-5.3-Codex-Spark`

**가장 빡빡한 창**이 그 계정의 실질 한도다. 대시보드 상단 타일과 "여유 순위"는 전부 그 기준으로 계산한다.

토큰 사용량은 부차적인 정보로 접혀 있다 (`토큰 사용량 상세`). 이건 로컬 로그 기반이라
**그 PC에서 돌린 것만** 집계된다 — 다른 기기에서 쓴 건 안 잡힌다. 반면 한도 소진율은
서버가 계산한 값이라 어느 기기에서 썼든 정확하다.

### 데이터 소스 정리

| 수집기 | 무엇을 | 온라인? |
|---|---|---|
| `claude_oauth` | Claude 한도 소진율·리셋시각·크레딧 | ✅ (계정당 GET 1회) |
| `codex_appserver` | Codex 한도 소진율·리셋시각·크레딧 | ✅ (로컬 프로세스 → 백엔드) |
| `claude_local` | `~/.claude/projects/**/*.jsonl` 토큰 집계 | ❌ 오프라인 |
| `codex_local` | `~/.codex/sessions/**/*.jsonl` 토큰 집계 | ❌ 오프라인 |
| `anthropic_admin` / `openai_admin` | API 조직 사용량·실제 청구액 | ✅ (Admin 키 필요) |

같은 창을 두 소스가 보고하면 **서버 조회값이 로그 값보다 우선한다** (`report.SOURCE_RANK`).

### 알아둘 것

`claude_oauth` 가 쓰는 `/api/oauth/usage` 는 Anthropic이 공개 문서화한 API가 아니다.
Claude Code 내부에서 쓰는 경로를 그대로 따라간 것이라 예고 없이 바뀔 수 있다.
읽기 전용이고, 이 PC에 저장된 토큰의 계정만 건드린다. 깨지면 대시보드에 에러로 뜨고
토큰 집계는 그대로 동작한다.

`codex_appserver` 는 `codex app-server` 프로세스를 잠깐 띄웠다 죽인다. `codex` 바이너리는
PATH에서 찾고, 없으면 VS Code / Cursor의 ChatGPT 확장 안에 있는 걸 자동으로 쓴다.

---

## 계정 여러 개 붙이기

운영체제에 맞는 계정 도우미가 전부 해준다.

macOS / Linux:

```bash
./account.sh add claude work     # ~/.claude-work 만들고 → 브라우저 로그인 → 대시보드 자동 등록
./account.sh add codex alt       # ~/.codex-alt 로 같은 것
./account.sh list                # 어느 프로필에 어느 계정이 로그인돼 있는지
./account.sh run claude work     # 그 계정으로 claude 실행
./account.sh run codex alt exec "안녕"
./account.sh install-profile     # ~/.zshrc 또는 bash 설정에 cc / cx / usage 함수 등록
```

Windows PowerShell:

```powershell
.\account.ps1 add claude work     # ~/.claude-work 만들고 → 브라우저 로그인 → 대시보드 자동 등록
.\account.ps1 add codex  alt      # ~/.codex-alt 로 같은 것
.\account.ps1 list                # 어느 프로필에 어느 계정이 로그인돼 있는지
.\account.ps1 run claude work     # 그 계정으로 claude 실행
.\account.ps1 run codex alt exec "안녕"
.\account.ps1 install-profile     # PowerShell 프로필에 cc / cx / usage 단축 함수 등록
```

`install-profile` 후에는 새 셸에서 `cc work`, `cx alt`, `usage`, `usage-web` 로 쓴다.

### macOS Keychain

최신 Claude Code는 macOS에서 OAuth 토큰을 평문 파일이 아니라 로그인 Keychain에
암호화해 저장한다. 이 대시보드는 Claude Code와 같은 서비스 이름 규칙을 사용해
기본 계정과 `CLAUDE_CONFIG_DIR`별 추가 계정의 자격증명을 읽는다. 읽은 값은 메모리에서
한도 조회에만 쓰며 파일, `usage.json`, 로그에 기록하지 않는다. Keychain 접근이 잠겨
있으면 먼저 macOS에 로그인한 상태에서 `claude auth status`를 한 번 실행한다.

### 왜 로그인을 계정마다 해야 하나

**API 키로는 구독 한도를 볼 수 없다.** `sk-ant-...` / `sk-...` 는 종량제 API라는
별개 상품이고, Max/Pro 플랜의 5시간·주간 창에 대해 아무것도 모른다.
구독 한도는 OAuth 로그인에 묶여 있어서, 계정마다 한 번은 브라우저 로그인이 필요하다.
수집 시 OAuth 토큰이 만료됐거나 한도 조회가 401을 반환하면, 파이썬 수집기가
해당 계정의 Claude CLI를 비대화형으로 실행해 갱신하고 자격증명을 다시 읽는다.
`collect.py` 실행과 대시보드 새로고침 모두에 적용되며, 정상 토큰이면 CLI를 실행하지 않는다.
갱신은 수집당 계정별 최대 한 번, CLI 실행은 최대 45초로 제한한다.
갱신용 `Reply only OK.` 요청은 소량의 구독 사용량을 소비한다. CLI가 PATH에 있어야 하며,
로그인이 취소됐거나 재로그인이 필요한 경우에는 자동 복구할 수 없어 오류를 표시한다.

### `CLAUDE_CONFIG_DIR` 함정 (중요)

`CLAUDE_CONFIG_DIR` 을 **기본 계정(`~/.claude`)에 세팅하면 안 된다.**

- 환경변수가 없으면 Claude Code 는 상태 파일을 **`~/.claude.json` (홈 루트)** 에서 읽는다.
- 환경변수를 세팅하면 **`$CLAUDE_CONFIG_DIR/.claude.json`** 을 읽는다.

그래서 `CLAUDE_CONFIG_DIR=~/.claude` 로 두면 `~/.claude/.claude.json` 이 없어서
Claude Code 가 "설정 파일 없음" 경고를 띄우고 빈 상태로 새로 시작한다
(진짜 설정은 홈 루트에 그대로 있으니 날아가지는 않는다).

`account.ps1` 은 `main` 프로필에 대해 환경변수를 아예 건드리지 않는 식으로 이걸 피한다.
직접 셸에서 쓸 때도 같은 규칙을 지킬 것 — **기본 계정은 그냥 `claude`, 추가 계정만 환경변수.**

`CODEX_HOME` 은 이런 문제가 없다. 모든 게 그 디렉터리 안에 있다.

### 그 밖에

- `codex` 가 PATH에 없어도 된다. VS Code / Cursor 의 ChatGPT 확장 안에 있는 걸 자동으로 찾는다
  (`python collect.py --which-codex` 로 확인).
- VS Code / Cursor 확장으로 Codex를 쓴다면, 확장은 `CODEX_HOME` 이 세팅된 상태로
  **에디터를 실행**해야 그 디렉터리를 쓴다.
- 자동 탐지는 `~/.claude`, `~/.claude-*`, `~/.codex`, `~/.codex-*` 를 훑는다.
  다른 경로면 `accounts.json` 에 직접 적는다 (`accounts.example.json` 참고).

> ⚠️ **지난 토큰 로그는 계정 구분이 안 된다.** 로그 어디에도 어느 계정으로 보냈는지가
> 안 적혀 있어서, 한 디렉터리에서 계정을 갈아끼웠다면 그 기록은 한 덩어리로 합산된다.
> **한도 소진율은 영향 없다** — 계정별로 서버에 따로 물어보기 때문이다.

---

## API 계정 붙이기 (실제 청구액)

구독이 아니라 종량제 API를 쓰는 계정이라면 Admin 키로 실제 청구액을 볼 수 있다.
키는 `accounts.json` 에 **적지 말고** 환경변수로 넘긴다.

| 제공처 | 발급 위치 | 키 형식 |
|---|---|---|
| Anthropic | Console → Settings → Admin keys | `sk-ant-admin...` |
| OpenAI | platform.openai.com → Settings → Organization → Admin keys | `sk-admin-...` |

```powershell
setx ANTHROPIC_ADMIN_KEY "sk-ant-admin-..."
setx OPENAI_ADMIN_KEY    "sk-admin-..."
```

macOS / Linux에서는 현재 셸이나 셸 설정 파일에 `export`한다.

```bash
export ANTHROPIC_ADMIN_KEY="sk-ant-admin-..."
export OPENAI_ADMIN_KEY="sk-admin-..."
```

환경 변수를 반영한 셸에서 `collect.py --init --force`를 다시 실행하면 자동으로 추가된다
(macOS/Linux는 `python3`, Windows는 `python`).
`api_key_env` 대신 `api_key_file`(키가 든 파일 경로)도 쓸 수 있다.

---

## 파일 구조

```
collect.py              조회 실행 (--init / --print / --days N / --probe)
serve.py                로컬 대시보드 서버 (127.0.0.1 전용)
desktop.py              데스크톱 앱 진입점 (AIUsageDash.spec 으로 Windows·macOS 빌드)
install-app.ps1         Windows 앱 설치 (release zip / 소스 빌드 공용)
packaging/              release zip·dmg 패키징 스크립트와 설치 안내
.github/workflows/release.yml  Windows·macOS 빌드 → 테스트 → Release 업로드
run.sh / run.bat        macOS·Linux / Windows 실행 도우미
account.sh / account.ps1  macOS·Linux / Windows 다중 계정 도우미
accounts.json           계정 정의 — 직접 편집 가능. 비밀키는 넣지 말 것
pricing.json            모델별 100만 토큰당 단가 (토큰 상세의 환산 금액용)
web/index.html          대시보드 UI
data/usage.json         최신 스냅샷 (대시보드가 읽는 파일)
data/history/quota.jsonl   한도 관측 이력 — 소진 추이를 그릴 재료
aiusage/collectors/     claude_oauth / codex_appserver / claude_local / codex_local
                        / anthropic_admin / openai_admin
```

`pricing.json` 의 `openai` 섹션은 일부러 `null` 로 비워뒀다 (해당 모델 공식 단가 미확인).
채우면 토큰 상세의 환산 금액이 계산된다. 모델명은 접두사 매칭이라 `gpt-6` 한 줄이
`gpt-6-astra`, `gpt-6-mini` 를 전부 커버한다. 구독 계정에서 이 금액은 실제 청구액이 아니라
"종량제였다면 얼마" 환산값이다.

---

## 자동 갱신

Windows 작업 스케줄러에 30분마다 등록:

```powershell
schtasks /create /tn "AI usage collect" /sc minute /mo 30 /f `
  /tr "pythonw C:\path\to\ai-usage-dashboard\collect.py"
```

한도 관측값이 `data/history/quota.jsonl` 에 계속 쌓이므로, 주기적으로 돌릴수록
소진 추이를 그릴 재료가 생긴다.

---

## 다음 단계: 로드밸런싱

`data/usage.json` 의 계정별 `headroom_percent`(= 100 − 가장 빡빡한 창의 소진율)가 토대다.
이제 **Claude와 Codex 양쪽 다 실시간 값**이라 라우팅에 바로 쓸 수 있다.

라우터가 할 일:

1. `report.build()` 를 호출해 최신 headroom을 읽는다 (한도 조회는 계정당 1회, 가볍다)
2. 요청한 모델을 지원하는 계정 중 headroom이 가장 큰 것을 고른다
3. 그 계정의 `CLAUDE_CONFIG_DIR` / `CODEX_HOME` 을 세팅해 CLI를 실행한다

모델별 창(`7d · Fable`, `5h · GPT-5.3-Codex-Spark`)이 따로 잡히므로,
"Opus는 A계정이 여유, Fable은 B계정이 여유" 같은 모델 단위 라우팅도 가능하다.
