# AI 구독 한도 대시보드

여러 Claude / Codex 계정이 **각자 한도에 얼마나 가까워졌는지**를 한 화면에서 본다.
의존성 없음 (Python 3.9+ 표준 라이브러리만).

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

**한도 소진율이 메인이다.** 새로고침할 때마다 각 CLI가 쓰는 것과 **같은 경로로 실시간 조회**한다.

| 계정 종류 | 한도 소진율 | 조회 방식 |
|---|---|---|
| **Claude** (Pro/Max 구독) | ✅ 실시간 | `GET /api/oauth/usage` — Claude Code의 `/usage`가 쓰는 그 엔드포인트 |
| **Codex** (ChatGPT 구독) | ✅ 실시간 | `codex app-server` 의 `account/rateLimits/read` JSON-RPC |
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

같은 창을 두 소스가 보고하면 **실시간 값이 로그 값을 이긴다** (`report.SOURCE_RANK`).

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
