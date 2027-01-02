## AI Usage Dash 통합 앱

대시보드·Claude/Codex 계정 관리·자동 라우팅을 함께 제공합니다. 외부 사용량 조회는 프로필별 30분 간격이고,
새로고침을 누르면 마지막 조회 후 3분이 지난 프로필을 바로 조회합니다.
사용 가능한 계정 중 공통 7일 한도가 가장 많이 남은 계정부터 사용하며,
계정마다 우선 소모·보호 역할과 사용 상한을 지정할 수 있습니다. Edu 계정의 Astra는 제외합니다.

| 환경 | 파일 | 설치 |
| --- | --- | --- |
| Windows Intel/AMD | `AIUsageDash-*-windows-x64-Setup.exe` | 설치 파일 실행 |
| Windows ARM64 | `AIUsageDash-*-windows-arm64-Setup.exe` | 설치 파일 실행 |
| macOS Apple Silicon | `AIUsageDash-*-macos-arm64.dmg` | 앱을 Applications로 복사 |
| macOS Intel | `AIUsageDash-*-macos-intel.dmg` | 앱을 Applications로 복사 |

Windows는 관리자 권한이나 별도 Python·Node 설치가 필요 없으며 Microsoft Edge를 앱 창으로 사용합니다.
계정 로그인·조회에는 해당 Claude Code/Codex CLI가 필요합니다. 앱에서 계정을 가져온 뒤 사용할 확장을 연결하고 IDE를 새로고침하세요.
창을 닫아도 엔진은 유지되고 로그인 시 자동 시작합니다. 기존 계정·설정·이력은 보존합니다.

새 라우터 설정은 256MiB 요청 본문을 허용합니다. 기존 설정은 보존하므로 이미 설치된 라우터에 수동으로 지정한 한도는 유지됩니다.
각 파일의 `.sha256`을 함께 제공합니다. 태그 릴리스는 서명·공증 검증을 통과해야 게시되며, `preview` 프리릴리스에는 신뢰된 서명이 없습니다.
검증 환경과 제한은 저장소의 `docs/verification-2.0.3.md`를 참고하세요.
