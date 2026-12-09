# AI Usage Dash 2.0.3 검증 기록

2.0.3 프리뷰의 네 환경 CI가 모두 통과했습니다. **개인 Windows PC의 원격 실사용 검사는 완료하지 않았습니다.**

| 아키텍처 | 실제 CI 실행 환경 | 확인 범위 |
| --- | --- | --- |
| Windows x64 | Windows Server 2025 (`windows-latest`) | Setup.exe 설치·재설치·제거, 데이터 보존, 자동 시작 등록, 게이트웨이·트레이 |
| Windows ARM64 | Windows 11 ARM (`windows-11-arm`) | 위와 동일 |
| macOS ARM64 | macOS 15 (`macos-15`) | 패키지 에이전트·게이트웨이·앱 창·계정 관리 대화상자·메뉴바 |
| macOS Intel | macOS 15 (`macos-15-intel`) | 위와 동일 |

[전체 CI 실행 및 배포 파일](https://github.com/SNU-Formula/ai-usage-dash/actions/runs/41764268560) · 빌드 소스 `2a53848cc5e6b992a5823f590e2b6b5f8e24a754`

## 변경과 검사

- 대시보드·계정 관리·30분 조회·Claude/Codex 라우터를 통합했습니다. Windows 설치 실패 복구, 동일 버전 재설치, 설정 원복, 자식 프로세스 정리와 계정 재로그인 시 캐시 분리를 검사했습니다.
- 새 라우터 설정의 요청 본문 한도는 **256MiB**입니다. 실제 **40MiB** 요청을 네 환경의 패키지 게이트웨이에 보내 413이 발생하지 않고 모델 처리 단계에 도달하는지 검사했습니다. 계정 없는 임시 환경이므로 공급자 요청은 발생하지 않습니다.
- Windows 각 아키텍처에서 내장 Python 테스트 61개 중 57개가 통과했고 macOS 전용 4개는 제외했습니다. 설치 실패 주입 시나리오 10개도 각각 통과했습니다.
- 최종 다운로드한 네 파일의 SHA-256을 CI sidecar와 대조했습니다. Windows 설치 파일을 풀어 전체 manifest, 소스 47개와 네이티브 아키텍처를 확인했습니다. DMG는 읽기 전용 마운트, 버전, 아키텍처, 서명 무결성과 외부 개발 경로 의존성을 검사했습니다.
- 인증정보·개인 설정·사용량 이력은 배포 파일에서 제외했습니다. 검수 중 실제 공급자 사용량 API는 호출하지 않았습니다.

기존 사용자 설정은 보존합니다. 기존 라우터의 32MiB 한도는 이번 기본값 변경만으로 자동 수정되지 않습니다.

## 원격 검사와 남은 범위

Parsec으로 Windows 데스크톱에 접속하고 PowerShell을 여는 것까지 확인했습니다. 앱 기능 검사 결과는 받지 못했습니다.
사용자 요청에 따라 화면 조작을 중단하고 SSH로 전환했으나 현재 키 인증이 거절됩니다. 원격 화면·사용자 경로·계정 정보는 이 기록에 포함하지 않았습니다.

Windows 10, 개인 Windows 11 x64에서의 앱 조작, 실제 재부팅 후 로그인, Windows Edge 앱 창, 실제 OAuth 갱신·한도 소진은 미검증입니다. CI의 자동 시작 등록 검사를 실제 재부팅 검사로 간주하지 않습니다.

현재 파일은 **프리뷰**입니다. 신뢰된 Windows 게시자 서명과 Apple Developer ID 서명·공증은 수행하지 못했습니다. 정식 배포는 인증서·서명·공증 검증을 통과해야 합니다.

## 배포 파일 SHA-256

- `AIUsageDash-2.0.3-macos-arm64.dmg`
  `a234d207d7ee3cec27ced4e10f8581e8dcabe1191caf1f305caf8098ee2c569a`
- `AIUsageDash-2.0.3-macos-intel.dmg`
  `1050805a019b6c89de50f7383475948d3522667110f2b5cd1738a82b42c5fde1`
- `AIUsageDash-2.0.3-windows-arm64-Setup.exe`
  `77b00c0d9fd2f14b48fc0c4ad851c51018a9a0678328bc1d24e1289d31884b8b`
- `AIUsageDash-2.0.3-windows-x64-Setup.exe`
  `a1033d26fbe89fc5ce7217d67ed2651994cd4ddb93cdec9c33dbc94901e4e793`
