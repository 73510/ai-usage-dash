# AI Usage Dash 2.0 통합 앱

대시보드, Claude/Codex 계정 관리, 사용량 수집, 자동 라우팅을 한 패키지로 제공합니다.
로그인은 이 컴퓨터에서 하며, 배포 파일에는 계정 토큰·설정·사용량 이력을 포함하지 않습니다.

## 설치

- Windows Intel/AMD: `AIUsageDash-2.0.3-windows-x64-Setup.exe`
- Windows ARM64: `AIUsageDash-2.0.3-windows-arm64-Setup.exe`
- macOS Apple Silicon: `AIUsageDash-2.0.3-macos-arm64.dmg` → 앱을 Applications로 드래그
- macOS Intel: `AIUsageDash-2.0.3-macos-intel.dmg`

Windows는 관리자 권한·Python·Node 별도 설치가 필요 없습니다. 기본 설치된 Microsoft Edge를
독립 앱 창으로 사용합니다. macOS는 기존 WebKit 기반 앱 창을 유지합니다.
이번 빌드는 개발자 서명·공증이 없는 배포본입니다. macOS의 최초 실행 허용이 필요할 수 있습니다.
기본 빌드는 `build-info.json`에 `distribution: preview`로 표시합니다.
정식 배포 빌드는 `--release`를 사용하며, 인증서·공증 또는 신뢰 검증이 실패하면 배포 파일 생성을 중단합니다.

## 처음 사용하기

1. AI Usage Dash를 열고 **계정 관리**에서 기존 프로필을 가져오거나 로그인합니다.
2. **자동 계정 전환**에서 사용할 Codex / Claude 확장의 **연결**을 누릅니다.
3. 해당 IDE에서 **Developer: Reload Window**를 실행합니다.

기존 대시보드 계정·이력은 그대로 사용합니다. 기존 Edu Router가 있으면 설정·키·프로필을
재사용하고 이전 자동 실행만 통합 에이전트로 교체합니다. 전환 중 시작에 실패하면
보관한 이전 자동 실행 설정을 복구합니다. IDE 대화 기록과 native 로그인은 이동하지 않습니다.

사용 가능한 계정 중 공통 7일 한도의 잔여율이 가장 높은 계정부터 사용합니다.
Edu 계정의 Astra는 제외합니다. 계정별 사용 중지·재개와 목록 제거가 라우터에도 반영됩니다.

계정마다 역할을 지정할 수 있습니다. 라우터 전체에 적용되므로 모든 채팅·확장에 같이 적용됩니다.

- **우선 소모**: 사용할 수 있는 동안 다른 계정보다 먼저 씁니다. 여러 개면 7일 한도가 많이 남은 계정부터 씁니다.
- **보호**: 다른 계정을 모두 쓸 수 없을 때만 씁니다. 여러 개면 7일 한도가 많이 남은 계정부터 씁니다. 아예 쓰지 않으려면 **사용 중지**를 누릅니다.
- 역할이 있는 계정에는 **사용 상한**(5시간 A% · 7일 B%)을 둘 수 있습니다. 상한에 닿으면 사용량이 내려갈 때까지 라우팅에서 빠집니다. 5시간 한도가 없는 계정은 7일 상한만 표시합니다. 사용량은 30분마다 조회하므로 그 사이 사용분만큼 상한을 넘을 수 있습니다.

한 계정은 한 역할만 가집니다.

## 창 닫기와 종료

창을 닫아도 백그라운드 에이전트와 라우팅은 계속됩니다. 사용자 로그인 시 자동 시작합니다.
macOS 메뉴바의 **AI**, Windows 트레이의 앱 아이콘에서 대시보드를 다시 열 수 있습니다.
**연결 원복 후 모두 종료 / Restore connections and quit**는 편집기 연결을 원복하고
에이전트와 자동 시작 등록을 종료합니다. 앱을 다시 열면 자동 시작도 다시 등록됩니다.

외부 사용량 조회는 계정 프로필별 **30분에 한 번**이며, 앱 재실행·새로고침·재로그인·동시 요청도
디스크에 저장한 조회 예약을 따릅니다. 429에는 마지막 성공값을 유지하고 즉시 재시도하지 않습니다.
로그인 직후에도 이전 조회 예약이 남아 있으면 다음 조회 시각까지 사용량 확인을 기다립니다.
로컬 토큰·라우팅 동기화와 화면 갱신은 외부 사용량 조회를 추가하지 않습니다.

배지는 지원하는 확장 구조에만 적용하고 원본과 체크섬을 보관합니다.
확장 업데이트 때문에 배지 적용이 보류되어도 라우팅은 유지합니다.
사용자가 나중에 바꾼 설정과 충돌하면 덮어쓰지 않습니다.

## 업데이트와 제거

IDE에서 진행 중인 작업이 끝난 뒤 업데이트하세요. Windows는 새 Setup.exe를 실행합니다.
프로그램을 먼저 검증된 버전별 폴더에 배치하고 새 엔진 시작을 확인한 뒤 바로가기를 교체합니다.
새 버전 시작 실패 시 이전 통합 버전을 다시 시작합니다. 이전 버전은 복구용으로 남깁니다.
macOS는 창을 닫고 메뉴바의 **업데이트를 위해 종료 (연결 유지)**를 누른 뒤 새 앱으로 교체합니다.
이 명령은 기존 IDE 연결 설정을 유지하므로 새 앱을 열면 그대로 이어집니다.

Windows 설정의 **설치된 앱 → AI Usage Dash → 제거**에서 연결·자동 시작·프로그램을 제거합니다.
macOS는 메뉴바에서 연결 원복 후 종료하고 앱을 삭제합니다. 계정·이력·백업은 보존됩니다.

데이터는 Windows `%LOCALAPPDATA%\AIUsageDash`, macOS
`~/Library/Application Support/AIUsageDash`에 있습니다. 기존 라우터 데이터가 있으면 그 경로를 유지하고,
신규 설치의 라우터 데이터는 대시보드 데이터 안의 `router/`에 둡니다.
진단은 `desktop.log`, `agent.log`, 라우터의 `logs/suite-gateway.log`를 확인하세요.

## 빌드와 검증

macOS: 기존 대시보드 가상환경의 `requirements-desktop.txt`를 설치한 뒤
`python tools/build_suite.py --mac`.

Windows 설치 파일: NSIS(`makensis`)와 Python 3.13을 준비하고
`python tools/build_suite.py --arch all`.
macOS에서도 Windows 설치 파일을 생성할 수 있습니다.

정식 서명용 Windows 러너에서는 현재 사용자 인증서 저장소의 코드 서명 인증서를
`AIUD_WINDOWS_CERT_SHA1`에 지정하고 `--release`로 빌드합니다. Windows SDK의 `signtool`을 사용하고
설치 파일의 Authenticode 상태가 `Valid`인지 확인한 뒤 결과 파일을 확정합니다.

macOS는 키체인에 Developer ID Application 인증서와 개인 키가 필요합니다.
`AIUD_MACOS_SIGNING_IDENTITY`와 `AIUD_NOTARY_KEYCHAIN_PROFILE`을 지정하고 `--mac --release`로 빌드합니다.
앱에 Hardened Runtime 서명을 적용하고, 앱과 DMG를 각각 Apple 공증에 제출해
`Accepted`를 확인한 뒤 티켓을 첨부하고 Gatekeeper 검사를 수행합니다.
인증서나 개인 키를 배포 파일·소스·로그에 포함하지 않습니다.

공식 런타임·gateway 다운로드는 고정 SHA-256을 검증하고, Windows 설치 전에는
번들의 파일별 체크섬을 다시 검사합니다. 빌드에는 계정 파일을 읽거나 복사하는 단계가 없습니다.

검증은 `python -m unittest discover -s tests -v`, `python tests/ui_smoke.py`입니다.
CLI 설치·재로그인에는 해당 Claude Code/Codex 실행 파일이 필요합니다.
Codex는 설치된 VS Code/Cursor 확장의 실행 파일도 탐색합니다. WSL은 별도 환경입니다.

2.0.2은 설치 실패 복구·동일 버전 재설치·강제 종료 시 자식 프로세스 정리·상주 에이전트 재시작·재로그인 시 이전 계정 캐시 분리·편집기 파일 잠금 복구를 보강한 검수 수정본입니다.

2.0.3은 새 라우터의 요청 본문 한도를 256MiB로 늘립니다. 이미지가 많은 긴 대화가 기존 32MiB 한도에서 HTTP 413으로 거절되던 문제를 해결합니다. 패키지 검사에 실제 40MiB 요청을 포함하며, 계정이 없는 임시 게이트웨이에서 검사하므로 공급자 사용량을 소비하지 않습니다. 기존 사용자 설정은 유지합니다.
