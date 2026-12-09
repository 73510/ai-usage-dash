# 대시보드 포트 충돌 정리 — 2026-09-25

## 결과와 근거

- 유지 경로: `/Users/yongwoocho/Desktop/SNU-Formula/tools/ai-usage-dash`.
- `lsof -nP -iTCP:8787 -sTCP:LISTEN`으로 점유 PID 99034 확인.
- `ps`에서 이전 `/Users/yongwoocho/Desktop/ai-usage-dash/serve.py --no-open` 실행 확인. 부모 PID는 1, 시작일은 9월 22일이었다. 작업 디렉터리는 현 저장소였으나 실행 인자는 이전 경로였다.
- 이전 PID 99034 및 임시 포트 서버 PID 95346 종료.
- 이전 폴더에는 코드 없이 `data/usage.json`, `data/history/quota.jsonl`만 남아 있었다. `archive/legacy-desktop-20260925/`에 보관 후 이전 폴더 삭제. 현 사용량 데이터는 덮어쓰지 않았다.
- 사용자 LaunchAgents, `.zshrc`, `.zprofile`, `.bash_profile`, `.bashrc`, crontab 검사에서 이전 대시보드 실행 항목 없음.
- `serve.py`: 포트 점유 오류일 때 OS가 빈 포트를 배정하도록 재시도. 다른 바인딩 오류는 그대로 보고. 실행 경로·PID·실제 URL 출력, 브라우저에도 실제 URL 전달.
- 누락 파일의 HTTP 404 로그에서 발생하던 `HTTPStatus` 타입 오류 수정.

## 검사

`tests/test_serve.py`의 5개 검사 모두 통과:

1. 8787이 비어 있으면 해당 포트에서 현 HTML과 일치하는 응답 제공.
2. 실제 소켓으로 8787 점유 시 다른 포트에서 HTTP 200 및 현 HTML 제공.
3. `--port 0` 실행, 누락 파일 HTTP 404, 이후 정상 요청 성공.
4. 충돌 후 브라우저 열기 함수에 실제 대체 포트 URL 전달 확인(mock 사용).
5. 포트 점유 외 오류가 숨겨지지 않는지 확인.

## 재실행

```bash
cd /Users/yongwoocho/Desktop/SNU-Formula/tools/ai-usage-dash
/usr/bin/python3 serve.py
```

터미널에 출력되는 URL을 사용한다. 기본 포트가 바쁘면 자동으로 변경된다.
`--no-open`은 브라우저 생략, `--port 0`은 항상 빈 포트 선택.
현재 작업에서 띄운 서버 로그는 `data/server.log`에 기록한다.
실행 중인 서버 확인:

```bash
lsof -nP -iTCP:8787 -sTCP:LISTEN
ps -axo pid,ppid,command | rg 'ai-usage-dash/serve.py'
```

검사 재실행 전 이 폴더의 서버를 출력된 PID로 종료한다(`kill <PID>`).
검사는 8787이 비어 있는 환경에서 시작해야 한다.

```bash
/usr/bin/python3 -m unittest discover -s tests -p test_serve.py -v
```

## 불확실성과 남은 문제

- 가정: 별도 지시가 없는 기존 사용량 이력은 삭제하지 않고 보관하는 것이 적절하다고 판단했다. 보관 폴더는 실행 가능한 구버전이 아니라 데이터 사본이다.
- 미정: 이전 프로세스를 최초 실행한 앱/터미널은 확인되지 않았다. 부모 PID 1만으로 원래 실행 주체를 특정할 수 없다.
- 자동 실행 검사는 위에 명시한 사용자 설정 범위이며, 시스템 전체의 모든 자동화 설정을 확인한 것은 아니다.
- 이번 검사는 로컬 시작·포트 충돌·HTTP 제공 범위다. 외부 계정 사용량 갱신은 검사하지 않았다.
- 여러 번 실행하면 각각 다른 포트의 서버가 생길 수 있다. 사용 후 해당 PID 또는 터미널의 Ctrl+C로 종료한다.

## 최종 실행 확인

현 버전을 PID 96348로 실행했고 `127.0.0.1:8787`의 LISTEN 및 `/web/index.html` HTTP 200을 확인했다. 실행 명령은 현 폴더의 절대 경로를 사용한다. 접속: http://127.0.0.1:8787/web/index.html . PID는 재실행 시 달라진다.
