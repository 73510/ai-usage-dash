#!/usr/bin/env bash
# Claude / Codex account profile manager for macOS and Linux.
set -euo pipefail

AI_DASH_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if command -v python3 >/dev/null 2>&1; then
  AI_DASH_PYTHON="$(command -v python3)"
elif command -v python >/dev/null 2>&1; then
  AI_DASH_PYTHON="$(command -v python)"
else
  echo "오류: Python 3.9+가 필요합니다." >&2
  exit 1
fi

die() {
  echo "오류: $*" >&2
  exit 1
}

is_main() {
  [[ -z "${1:-}" || "${1:-}" == "main" ]]
}

validate_tool() {
  [[ "${1:-}" == "claude" || "${1:-}" == "codex" ]] ||
    die "도구는 claude 또는 codex여야 합니다."
}

validate_name() {
  [[ -n "${1:-}" ]] || die "프로필 이름이 필요합니다. 예: ./account.sh add claude work"
  [[ "$1" =~ ^[A-Za-z0-9_-]+$ ]] ||
    die "이름은 영문/숫자/-/_ 만 쓸 수 있습니다."
}

profile_dir() {
  local tool="$1"
  local name="${2:-main}"
  if is_main "$name"; then
    printf '%s/.%s\n' "$HOME" "$tool"
  else
    printf '%s/.%s-%s\n' "$HOME" "$tool" "$name"
  fi
}

codex_bin() {
  local found
  if ! found=$("$AI_DASH_PYTHON" "$AI_DASH_ROOT/collect.py" --which-codex 2>/dev/null); then
    die "codex 실행 파일을 찾지 못했습니다. PATH 또는 VS Code/Cursor 확장을 확인하세요."
  fi
  [[ -n "$found" ]] || die "codex 실행 파일을 찾지 못했습니다."
  printf '%s\n' "$found"
}

profile_account() {
  local directory="$1"
  [[ -d "$directory" ]] || return 1
  "$AI_DASH_PYTHON" "$AI_DASH_ROOT/collect.py" --whoami "$directory" 2>/dev/null
}

run_with_profile() {
  local tool="$1"
  local directory="$2"
  shift 2

  if [[ "$tool" == "claude" ]]; then
    command -v claude >/dev/null 2>&1 || die "claude 실행 파일을 찾지 못했습니다."
    if [[ -n "$directory" ]]; then
      (export CLAUDE_CONFIG_DIR="$directory"; exec claude "$@")
    else
      (unset CLAUDE_CONFIG_DIR; exec claude "$@")
    fi
  else
    local binary
    binary=$(codex_bin)
    if [[ -n "$directory" ]]; then
      (export CODEX_HOME="$directory"; exec "$binary" "$@")
    else
      (unset CODEX_HOME; exec "$binary" "$@")
    fi
  fi
}

find_duplicate() {
  local tool="$1"
  local current="$2"
  local account="$3"
  local email="${account%% *}"
  local other who

  for other in "$HOME"/."$tool" "$HOME"/."$tool"-*; do
    [[ -d "$other" && "$other" != "$current" ]] || continue
    who=$(profile_account "$other" || true)
    if [[ -n "$who" && "${who%% *}" == "$email" ]]; then
      basename "$other"
      return 0
    fi
  done
  return 1
}

refresh_accounts() {
  "$AI_DASH_PYTHON" "$AI_DASH_ROOT/collect.py" --init --force
}

confirm() {
  local prompt="$1"
  local answer=""
  [[ -t 0 ]] || return 1
  read -r -p "$prompt (y/N) " answer
  [[ "$answer" =~ ^[Yy]$ ]]
}

command_add() {
  local tool="${1:-}"
  local name="${2:-}"
  validate_tool "$tool"
  validate_name "$name"
  is_main "$name" && die "'main'은 이미 로그인된 기본 계정입니다. 다른 이름을 쓰세요."

  local directory existing="" landed="" clash=""
  directory=$(profile_dir "$tool" "$name")
  if [[ -d "$directory" ]]; then
    existing=$(profile_account "$directory" || true)
    if [[ -n "$existing" ]]; then
      echo "'$name' 프로필에는 이미 이 계정이 로그인돼 있습니다:"
      echo "    $existing"
      echo "여기에 다시 로그인하면 기존 계정이 대시보드에서 사라집니다."
      confirm "그래도 '$name'을 덮어쓸까요?" || { echo "취소했습니다."; return 0; }
    else
      echo "빈 프로필이 이미 있습니다: $directory"
    fi
  else
    mkdir -p "$directory"
    echo "만들었습니다: $directory"
  fi

  echo
  echo "브라우저가 열리면 '$name'에 쓸 계정으로 로그인하세요."
  echo "계정 선택 화면이 안 뜨면 시크릿 창을 쓰거나 먼저 로그아웃하세요."
  echo
  if [[ "$tool" == "claude" ]]; then
    run_with_profile claude "$directory" auth login
  else
    run_with_profile codex "$directory" login
  fi

  landed=$(profile_account "$directory" || true)
  echo
  if [[ -n "$landed" ]]; then
    echo "'$name'에 로그인된 계정: $landed"
    clash=$(find_duplicate "$tool" "$directory" "$landed" || true)
    if [[ -n "$clash" ]]; then
      echo "주의: 같은 계정이 '$clash' 프로필에도 있어 한도를 공유합니다."
    fi
  else
    echo "로그인이 완료되지 않은 것 같습니다. 다시 시도하세요." >&2
  fi

  echo
  echo "대시보드에 등록 중..."
  refresh_accounts
  echo
  echo "이제 이렇게 씁니다: ./account.sh run $tool $name"
}

command_remove() {
  local tool="${1:-}"
  local name="${2:-}"
  shift 2 || true
  validate_tool "$tool"
  validate_name "$name"
  is_main "$name" && die "기본 계정('main')은 지울 수 없습니다. 각 CLI의 logout 명령을 쓰세요."

  local directory who="" history_dir size answer_yes=false
  directory=$(profile_dir "$tool" "$name")
  [[ -d "$directory" ]] || die "프로필이 없습니다: $directory"
  who=$(profile_account "$directory" || true)
  [[ "$tool" == "claude" ]] && history_dir="projects" || history_dir="sessions"
  size=$(du -sh "$directory" 2>/dev/null | awk '{print $1}')

  echo "지울 프로필: $directory"
  echo "  계정      : ${who:-'(로그인 없음)'}"
  if [[ -d "$directory/$history_dir" ]]; then
    echo "  대화 기록 : 있음 -- 같이 삭제됩니다"
  else
    echo "  대화 기록 : 없음"
  fi
  echo "  크기      : ${size:-알 수 없음}"
  echo "  로그아웃일 뿐 계정 자체는 그대로이며, 언제든 다시 추가할 수 있습니다."
  echo

  for flag in "$@"; do
    [[ "$flag" == "-y" || "$flag" == "--yes" ]] && answer_yes=true
  done
  if [[ "$answer_yes" != true ]]; then
    confirm "정말 지울까요?" || { echo "취소했습니다."; return 0; }
  fi

  # On macOS Claude credentials live outside the directory in Keychain.  Let the
  # CLI remove that entry before deleting the profile files.
  if [[ -n "$who" ]]; then
    if [[ "$tool" == "claude" ]]; then
      run_with_profile claude "$directory" auth logout >/dev/null ||
        echo "경고: Claude Keychain 로그아웃에 실패했습니다." >&2
    else
      run_with_profile codex "$directory" logout >/dev/null || true
    fi
  fi
  rm -rf -- "$directory"
  echo "지웠습니다: $directory"
  echo
  echo "대시보드에서 제거 중..."
  refresh_accounts
}

command_run() {
  local tool="${1:-}"
  validate_tool "$tool"
  shift || true
  local name="${1:-main}"
  validate_name "$name"
  if [[ "$#" -gt 0 ]]; then shift; fi

  if is_main "$name"; then
    run_with_profile "$tool" "" "$@"
  else
    local directory
    directory=$(profile_dir "$tool" "$name")
    [[ -d "$directory" ]] ||
      die "프로필이 없습니다: $directory (먼저 ./account.sh add $tool $name)"
    run_with_profile "$tool" "$directory" "$@"
  fi
}

command_install_profile() {
  local shell_name rc escaped_root
  shell_name=$(basename "${SHELL:-zsh}")
  case "$shell_name" in
    zsh) rc="$HOME/.zshrc" ;;
    bash)
      if [[ "$(uname -s)" == "Darwin" ]]; then rc="$HOME/.bash_profile"; else rc="$HOME/.bashrc"; fi
      ;;
    *) die "zsh 또는 bash만 자동 설치할 수 있습니다." ;;
  esac

  if [[ -f "$rc" ]] && grep -Fq "ai-usage-dashboard 계정 단축키" "$rc"; then
    echo "이미 등록되어 있습니다: $rc"
    return 0
  fi
  escaped_root=${AI_DASH_ROOT//\\/\\\\}
  escaped_root=${escaped_root//\"/\\\"}
  escaped_root=${escaped_root//\$/\\\$}
  escaped_root=${escaped_root//\`/\\\`}
  {
    printf '\n# --- ai-usage-dashboard 계정 단축키 (자동 생성) ---\n'
    printf 'AI_USAGE_DASH_ROOT="%s"\n' "$escaped_root"
    printf '%s\n' \
      'cc() {' \
      '  local ai_profile="${1:-main}"' \
      '  if [ "$#" -gt 0 ]; then shift; fi' \
      '  "$AI_USAGE_DASH_ROOT/account.sh" run claude "$ai_profile" "$@"' \
      '}' \
      'cx() {' \
      '  local ai_profile="${1:-main}"' \
      '  if [ "$#" -gt 0 ]; then shift; fi' \
      '  "$AI_USAGE_DASH_ROOT/account.sh" run codex "$ai_profile" "$@"' \
      '}' \
      'usage() { python3 "$AI_USAGE_DASH_ROOT/collect.py" --print; }' \
      'usage-web() { python3 "$AI_USAGE_DASH_ROOT/serve.py"; }' \
      '# --- end ---'
  } >>"$rc"
  echo "등록했습니다: $rc"
  echo "새 셸부터 cc work, cx alt, usage, usage-web를 쓸 수 있습니다."
}

show_help() {
  cat <<'HELP'
Claude / Codex 계정 프로필 관리 (macOS / Linux)

  ./account.sh add claude work
  ./account.sh add codex alt
  ./account.sh remove claude work [--yes]
  ./account.sh list
  ./account.sh run claude work [인자...]
  ./account.sh run codex alt [인자...]
  ./account.sh install-profile
HELP
}

AI_DASH_COMMAND="${1:-help}"
shift || true
case "$AI_DASH_COMMAND" in
  add) command_add "$@" ;;
  remove) command_remove "$@" ;;
  list) "$AI_DASH_PYTHON" "$AI_DASH_ROOT/collect.py" --list-profiles ;;
  run) command_run "$@" ;;
  install-profile) command_install_profile ;;
  help|-h|--help) show_help ;;
  *) die "알 수 없는 명령: $AI_DASH_COMMAND (./account.sh help 참고)" ;;
esac
