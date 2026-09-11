<#
.SYNOPSIS
  Claude / Codex 계정 프로필 관리.

  각 CLI는 설정 디렉터리 하나에 로그인 하나만 담는다. 계정을 여러 개 쓰려면
  디렉터리를 나누고 CLAUDE_CONFIG_DIR / CODEX_HOME 으로 골라 쓰는 수밖에 없다.
  이 스크립트는 그 디렉터리를 만들고, 로그인시키고, 나중에 골라 실행해준다.

.EXAMPLE
  .\account.ps1 add claude work      # ~/.claude-work 만들고 로그인
  .\account.ps1 add codex  alt       # ~/.codex-alt 만들고 로그인
  .\account.ps1 list                 # 프로필 + 로그인한 계정 확인
  .\account.ps1 run claude work      # 그 계정으로 claude 실행
  .\account.ps1 run codex alt exec "hi"
  .\account.ps1 install-profile      # PowerShell 프로필에 단축 함수 등록
#>

[CmdletBinding()]
param(
  [Parameter(Position = 0)]
  [ValidateSet('add', 'remove', 'list', 'run', 'install-profile', 'help')]
  [string]$Command = 'help',

  [Parameter(Position = 1)]
  [string]$Tool,

  [Parameter(Position = 2)]
  [string]$Name,

  [Parameter(Position = 3, ValueFromRemainingArguments = $true)]
  [string[]]$Rest
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

function Test-IsMain {
  param([string]$Name)
  return ($Name -eq 'main' -or [string]::IsNullOrWhiteSpace($Name))
}

function Get-ProfileDir {
  param([string]$Tool, [string]$Name)
  if (Test-IsMain $Name) { return Join-Path $HOME ".$Tool" }
  return Join-Path $HOME ".$Tool-$Name"
}

function Get-CodexBin {
  # collect.py owns the search order (PATH, then the VS Code / Cursor extension),
  # so ask it rather than duplicating the logic here.
  $found = python (Join-Path $Root 'collect.py') --which-codex 2>$null
  if ($LASTEXITCODE -eq 0 -and $found) { return $found.Trim() }
  throw "codex 실행 파일을 찾지 못했습니다. PATH 에 codex 를 넣거나 VS Code/Cursor 의 ChatGPT 확장을 설치하세요."
}

function Get-ProfileAccount {
  # "email|plan" from collect.py, or $null when nothing is logged in there.
  param([string]$Dir)
  if (-not (Test-Path $Dir)) { return $null }
  $out = python (Join-Path $Root 'collect.py') --whoami $Dir 2>$null
  if ($LASTEXITCODE -ne 0 -or -not $out) { return $null }
  $parts = $out.Trim().Split('|')
  if ($parts.Count -ge 2 -and $parts[1]) { return "$($parts[0])  ($($parts[1]))" }
  return $parts[0]
}

function Find-DuplicateAccount {
  # Two profiles holding the same login share one quota pool, which defeats the
  # entire point of adding a profile -- worth saying out loud right after login.
  param([string]$Tool, [string]$Dir, [string]$Account)
  $email = $Account.Split(' ')[0]
  foreach ($other in Get-ChildItem -Path $HOME -Directory -Filter ".$Tool*" -Force -ErrorAction SilentlyContinue) {
    if ($other.FullName -eq (Resolve-Path $Dir).Path) { continue }
    $who = Get-ProfileAccount $other.FullName
    if ($who -and $who.Split(' ')[0] -eq $email) { return $other.Name }
  }
  return $null
}

function Invoke-WithProfile {
  # $Dir empty means the default profile: leave the env vars alone entirely.
  # Pointing CLAUDE_CONFIG_DIR at ~/.claude is NOT the same as leaving it unset --
  # unset, Claude Code keeps its state in ~/.claude.json (home root); set, it looks
  # for ~/.claude/.claude.json and would start from scratch beside your real state.
  param([string]$Tool, [string]$Dir, [string[]]$Arguments)

  $saved = @{
    CLAUDE_CONFIG_DIR = $env:CLAUDE_CONFIG_DIR
    CODEX_HOME        = $env:CODEX_HOME
  }
  try {
    if ($Tool -eq 'claude') {
      if ($Dir) { $env:CLAUDE_CONFIG_DIR = $Dir }
      $exe = 'claude'
    }
    else {
      if ($Dir) { $env:CODEX_HOME = $Dir }
      $exe = Get-CodexBin
    }
    if ($Arguments -and $Arguments.Count -gt 0) {
      & $exe @Arguments
    }
    else {
      & $exe
    }
  }
  finally {
    # Leave the caller's shell exactly as we found it.
    $env:CLAUDE_CONFIG_DIR = $saved.CLAUDE_CONFIG_DIR
    $env:CODEX_HOME = $saved.CODEX_HOME
  }
}

switch ($Command) {

  'add' {
    if (-not $Tool -or $Tool -notin @('claude', 'codex')) {
      throw "사용법: .\account.ps1 add <claude|codex> <이름>"
    }
    if (-not $Name) { throw "프로필 이름이 필요합니다. 예: .\account.ps1 add $Tool work" }
    if ($Name -notmatch '^[A-Za-z0-9_-]+$') {
      throw "이름은 영문/숫자/-/_ 만 쓸 수 있습니다 (디렉터리 이름이 됩니다)."
    }
    if (Test-IsMain $Name) {
      throw "'main' 은 이미 로그인된 기본 계정입니다. 다른 이름을 쓰세요 (예: work, alt)."
    }

    $dir = Get-ProfileDir -Tool $Tool -Name $Name
    if (Test-Path $dir) {
      # One profile holds exactly one login. Logging in again REPLACES the account
      # that is there -- the silent overwrite that loses accounts.
      $existing = Get-ProfileAccount $dir
      if ($existing) {
        Write-Host "'$Name' 프로필에는 이미 이 계정이 로그인돼 있습니다:" -ForegroundColor Yellow
        Write-Host "    $existing" -ForegroundColor Yellow
        Write-Host "여기에 또 로그인하면 위 계정은 " -NoNewline
        Write-Host "지워지고 대시보드에서 사라집니다." -ForegroundColor Red
        Write-Host "계정을 하나 더 추가하려면 다른 이름을 쓰세요:  .\account.ps1 add $Tool <새이름>`n"
        # No console to ask on (script/CI): refuse rather than silently overwrite.
        $answer = ''
        try { $answer = Read-Host "그래도 '$Name' 을 덮어쓸까요? (y/N)" } catch { $answer = '' }
        if ($answer -notmatch '^[Yy]') {
          Write-Host "취소했습니다." -ForegroundColor Green
          break
        }
      }
      else {
        Write-Host "빈 프로필이 이미 있습니다: $dir" -ForegroundColor Yellow
      }
    }
    else {
      New-Item -ItemType Directory -Path $dir -Force | Out-Null
      Write-Host "만들었습니다: $dir" -ForegroundColor Green
    }

    Write-Host "`n브라우저가 열리면 '$Name' 에 쓸 계정으로 로그인하세요." -ForegroundColor Cyan
    Write-Host "브라우저에 다른 계정이 이미 로그인돼 있으면 그 계정으로 넘어가버립니다." -ForegroundColor Cyan
    Write-Host "계정 선택 화면이 안 뜨면 시크릿 창을 쓰거나 먼저 로그아웃하세요.`n" -ForegroundColor Cyan
    if ($Tool -eq 'claude') {
      Invoke-WithProfile -Tool claude -Dir $dir -Arguments @('auth', 'login')
    }
    else {
      Invoke-WithProfile -Tool codex -Dir $dir -Arguments @('login')
    }

    $landed = Get-ProfileAccount $dir
    Write-Host ""
    if ($landed) {
      Write-Host "'$Name' 에 로그인된 계정: $landed" -ForegroundColor Green
      $clash = Find-DuplicateAccount -Tool $Tool -Dir $dir -Account $landed
      if ($clash) {
        Write-Host "주의: 같은 계정이 '$clash' 프로필에도 있습니다. 한도를 공유하므로" -ForegroundColor Red
        Write-Host "      계정을 늘린 효과가 없습니다. 다른 계정으로 다시 로그인하세요." -ForegroundColor Red
      }
    }
    else {
      Write-Host "로그인이 완료되지 않은 것 같습니다. 다시 시도하세요." -ForegroundColor Red
    }

    Write-Host "`n대시보드에 등록 중..." -ForegroundColor Cyan
    python (Join-Path $Root 'collect.py') --init --force
    Write-Host "`n이제 이렇게 씁니다:  .\account.ps1 run $Tool $Name" -ForegroundColor Green
  }

  'remove' {
    if (-not $Tool -or $Tool -notin @('claude', 'codex')) {
      throw "사용법: .\account.ps1 remove <claude|codex> <이름> [-y]"
    }
    if (Test-IsMain $Name) {
      throw "기본 계정('main')은 지울 수 없습니다. 로그아웃하려면 'claude auth logout' / 'codex logout' 을 쓰세요."
    }
    $dir = Get-ProfileDir -Tool $Tool -Name $Name
    if (-not (Test-Path $dir)) { throw "프로필이 없습니다: $dir" }

    $who = Get-ProfileAccount $dir
    $historyDir = if ($Tool -eq 'claude') { 'projects' } else { 'sessions' }
    $hasHistory = Test-Path (Join-Path $dir $historyDir)
    $size = "{0:N0} KB" -f ((Get-ChildItem $dir -Recurse -Force -File -ErrorAction SilentlyContinue |
        Measure-Object -Property Length -Sum).Sum / 1KB)

    Write-Host "지울 프로필: $dir"
    Write-Host "  계정      : $(if ($who) { $who } else { '(로그인 없음)' })"
    Write-Host "  대화 기록 : $(if ($hasHistory) { '있음 -- 같이 삭제됩니다' } else { '없음' })"
    Write-Host "  크기      : $size"
    if ($hasHistory) {
      Write-Host "  이 프로필의 대화 기록과 토큰 집계가 사라집니다." -ForegroundColor Yellow
    }
    Write-Host "  (로그아웃일 뿐, 계정 자체는 그대로입니다. 언제든 다시 add 할 수 있습니다.)`n"

    $ok = ($Rest -contains '-y') -or ($Rest -contains '--yes')
    if (-not $ok) {
      $answer = ''
      try { $answer = Read-Host "정말 지울까요? (y/N)" } catch { $answer = '' }
      $ok = $answer -match '^[Yy]'
    }
    if (-not $ok) { Write-Host "취소했습니다." -ForegroundColor Green; break }

    # macOS Claude Code keeps this profile's credential outside the directory in
    # Keychain. Ask the CLI to remove it before deleting the local history.
    if ($who) {
      try {
        if ($Tool -eq 'claude') {
          Invoke-WithProfile -Tool claude -Dir $dir -Arguments @('auth', 'logout')
        }
        else {
          Invoke-WithProfile -Tool codex -Dir $dir -Arguments @('logout')
        }
      }
      catch {
        Write-Host "경고: CLI 로그아웃에 실패했습니다: $_" -ForegroundColor Yellow
      }
    }
    Remove-Item -Recurse -Force $dir
    Write-Host "지웠습니다: $dir" -ForegroundColor Green
    Write-Host "`n대시보드에서 제거 중..." -ForegroundColor Cyan
    python (Join-Path $Root 'collect.py') --init --force
  }

  'list' {
    python (Join-Path $Root 'collect.py') --list-profiles
  }

  'run' {
    if (-not $Tool -or $Tool -notin @('claude', 'codex')) {
      throw "사용법: .\account.ps1 run <claude|codex> <이름> [인자...]"
    }
    if (Test-IsMain $Name) {
      Invoke-WithProfile -Tool $Tool -Dir $null -Arguments $Rest
    }
    else {
      $dir = Get-ProfileDir -Tool $Tool -Name $Name
      if (-not (Test-Path $dir)) {
        throw "프로필이 없습니다: $dir  (먼저 .\account.ps1 add $Tool $Name)"
      }
      Invoke-WithProfile -Tool $Tool -Dir $dir -Arguments $Rest
    }
  }

  'install-profile' {
    $snippet = @"

# --- ai-usage-dashboard 계정 단축키 (자동 생성) ---
`$AiDash = "$Root"
# 'main' 은 환경변수를 건드리지 않는다. CLAUDE_CONFIG_DIR 을 ~/.claude 로 세팅하면
# Claude Code 가 상태 파일을 ~/.claude/.claude.json 에서 찾아 새로 만들어버린다
# (기본값일 때는 홈 루트의 ~/.claude.json 을 쓴다).
function cc  { param([string]`$Name = 'main')
  if (`$Name -ne 'main') { `$env:CLAUDE_CONFIG_DIR = "`$HOME\.claude-`$Name" }
  claude @args }
function cx  { param([string]`$Name = 'main')
  if (`$Name -ne 'main') { `$env:CODEX_HOME = "`$HOME\.codex-`$Name" }
  & (python "`$AiDash\collect.py" --which-codex).Trim() @args }
function usage { python "`$AiDash\collect.py" --print }
function usage-web { python "`$AiDash\serve.py" }
# --- end ---
"@

    $profilePath = $PROFILE.CurrentUserAllHosts
    $profileDir = Split-Path -Parent $profilePath
    if (-not (Test-Path $profileDir)) { New-Item -ItemType Directory -Path $profileDir -Force | Out-Null }
    if (-not (Test-Path $profilePath)) { New-Item -ItemType File -Path $profilePath | Out-Null }

    $current = Get-Content $profilePath -Raw -ErrorAction SilentlyContinue
    if ($current -and $current.Contains('ai-usage-dashboard 계정 단축키')) {
      Write-Host "이미 등록되어 있습니다: $profilePath" -ForegroundColor Yellow
    }
    else {
      Add-Content -Path $profilePath -Value $snippet -Encoding utf8
      Write-Host "등록했습니다: $profilePath" -ForegroundColor Green
    }
    Write-Host @"

새 PowerShell 창부터 이렇게 쓸 수 있습니다:
  cc work          두 번째 Claude 계정으로 claude 실행
  cx alt           두 번째 Codex 계정으로 codex 실행
  usage            터미널에 한도 요약
  usage-web        브라우저 대시보드
"@
  }

  default {
    Get-Help $MyInvocation.MyCommand.Path -Detailed
  }
}
