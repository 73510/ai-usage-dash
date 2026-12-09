Unicode true
!include "MUI2.nsh"
Name "AI Usage Dash"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "AI Usage Dash"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "FileDescription" "AI Usage Dash ${ARCH} installer"
VIAddVersionKey "LegalCopyright" "AI Usage Dash contributors"
OutFile "${OUTPUT}"
RequestExecutionLevel user
SetCompressor /SOLID lzma
!define MUI_ICON "${ICON}"
!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_LANGUAGE "English"
Section "AI Usage Dash"
  InitPluginsDir
  SetOutPath "$PLUGINSDIR\package"
  File /r "${PAYLOAD_GLOB}"
  StrCpy $1 "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe"
  IfFileExists "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe" 0 +2
    StrCpy $1 "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
  StrCpy $2 ""
  ${If} ${Silent}
    StrCpy $2 " -NoLaunch"
  ${EndIf}
  ExecWait '"$1" -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "$PLUGINSDIR\package\install.ps1"$2' $0
  ${If} $0 != 0
    SetErrorLevel 1
    ${IfNot} ${Silent}
      MessageBox MB_ICONSTOP "Installation did not finish. Account data was preserved. See %LOCALAPPDATA%\AIUsageDash\install.log."
    ${EndIf}
    Abort
  ${EndIf}
SectionEnd
