Unicode true
ManifestDPIAware true
RequestExecutionLevel user
SetCompressor zlib
!include "MUI2.nsh"
!include "x64.nsh"
!include "WinVer.nsh"
!include "FileFunc.nsh"
!include "Sections.nsh"
!ifndef SHELL_IDENTITY
  !define SHELL_IDENTITY "TideSeeker"
!endif
!ifndef QA_UNINSTALL_ID
  !define QA_UNINSTALL_ID "TideSeeker"
!endif
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${QA_UNINSTALL_ID}"
Var InstallerMutex
Var PrevInstallDir

Name "TideSeeker"
Caption "$(SetupCaption)"
OutFile "${SETUP_OUTPUT}"
Icon "${BRAND_ICON}"
UninstallIcon "${BRAND_ICON}"
VIProductVersion "${WINDOWS_VERSION}"
VIFileVersion "${WINDOWS_VERSION}"
VIAddVersionKey /LANG=1033 "ProductName" "TideSeeker"
VIAddVersionKey /LANG=1033 "FileDescription" "TideSeeker Setup"
VIAddVersionKey /LANG=1033 "FileVersion" "${DISPLAY_VERSION}"
VIAddVersionKey /LANG=1033 "ProductVersion" "${DISPLAY_VERSION}"
VIAddVersionKey /LANG=1033 "CompanyName" "TideSeeker"
VIAddVersionKey /LANG=1033 "LegalCopyright" "TideSeeker"
InstallDir "$LOCALAPPDATA\Programs\${SHELL_IDENTITY}"
ShowInstDetails show
ShowUninstDetails show

!define MUI_ICON "${BRAND_ICON}"
!define MUI_UNICON "${BRAND_ICON}"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${WIZARD_ART}"
!define MUI_WELCOMEFINISHPAGE_BITMAP_STRETCH AspectFitHeight
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_RIGHT
!define MUI_HEADERIMAGE_BITMAP "${HEADER_ART}"
!define MUI_HEADERIMAGE_UNBITMAP "${HEADER_ART}"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "$(WelcomeIntro)"
!insertmacro MUI_PAGE_WELCOME
!define MUI_DIRECTORYPAGE_TEXT_TOP "$(DirectoryIntro)"
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE ValidateInstallDirectory
!insertmacro MUI_PAGE_DIRECTORY
!define MUI_COMPONENTSPAGE_NODESC
!define MUI_COMPONENTSPAGE_TEXT_TOP "$(ShortcutIntro)"
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "SimpChinese"

LangString SetupCaption ${LANG_ENGLISH} "TideSeeker Setup"
LangString SetupCaption ${LANG_SIMPCHINESE} "TideSeeker 寻潮者 安装程序"
LangString WelcomeIntro ${LANG_ENGLISH} "Set up or upgrade TideSeeker for your Windows account.$\r$\n$\r$\nIf an earlier TideSeeker version is installed, Setup cleanly removes the old program files before installing this version. Your data and settings in the separate Beta workspace are not changed."
LangString WelcomeIntro ${LANG_SIMPCHINESE} "为当前 Windows 账户安装或覆盖升级 TideSeeker 寻潮者。$\r$\n$\r$\n如已安装旧版 TideSeeker，安装程序会先自动清理旧版程序文件再安装新版。独立 Beta 工作区中的数据与设置不会被改动。"
LangString DirectoryIntro ${LANG_ENGLISH} "Use the suggested folder, upgrade the existing TideSeeker folder, or choose a new or empty folder on a local drive."
LangString DirectoryIntro ${LANG_SIMPCHINESE} "使用建议目录、沿用现有 TideSeeker 目录覆盖升级，或点击「浏览」选择本地磁盘上的新文件夹或空文件夹。"
LangString Unsupported ${LANG_ENGLISH} "TideSeeker requires 64-bit x86 Windows 10 or later."
LangString Unsupported ${LANG_SIMPCHINESE} "TideSeeker 要求 Windows 10 或更新版本（x64）。"
LangString Exists ${LANG_ENGLISH} "TideSeeker is already installed. Uninstall it first in Windows Settings. Your workspace will be kept."
LangString Exists ${LANG_SIMPCHINESE} "TideSeeker 已安装。请先在 Windows 设置中卸载，卸载不会删除工作区。"
LangString NonEmpty ${LANG_ENGLISH} "Choose a new or empty folder. Setup won't overwrite existing contents."
LangString NonEmpty ${LANG_SIMPCHINESE} "请选择新文件夹或空文件夹。安装程序不会覆盖已有的内容。"
LangString InstallFailed ${LANG_ENGLISH} "Installation did not complete. Your workspace was not changed."
LangString InstallFailed ${LANG_SIMPCHINESE} "安装未完成，工作区未修改。"
LangString UninstallFailed ${LANG_ENGLISH} "Close TideSeeker and retry removal. Your workspace was not changed."
LangString UninstallFailed ${LANG_SIMPCHINESE} "请关闭 TideSeeker 后重试卸载。工作区未修改。"
LangString UnsafePath ${LANG_ENGLISH} "Choose an accessible folder on a local fixed drive. Drive roots and redirected paths aren't supported."
LangString UnsafePath ${LANG_SIMPCHINESE} "请选择本地固定磁盘上可访问的文件夹，不能选择磁盘根目录或重定向路径。"
LangString ShortcutIntro ${LANG_ENGLISH} "Choose whether to create a desktop shortcut. A Start menu shortcut is always installed."
LangString ShortcutIntro ${LANG_SIMPCHINESE} "选择是否创建桌面快捷方式。开始菜单快捷方式始终会创建。"
LangString ProgramFiles ${LANG_ENGLISH} "Application (required)"
LangString ProgramFiles ${LANG_SIMPCHINESE} "程序文件（必选）"
LangString DesktopOption ${LANG_ENGLISH} "Create desktop shortcut"
LangString DesktopOption ${LANG_SIMPCHINESE} "创建桌面快捷方式"
LangString Busy ${LANG_ENGLISH} "TideSeeker Setup is already running. Close the other setup window and retry."
LangString Busy ${LANG_SIMPCHINESE} "另一项 TideSeeker 安装或卸载正在进行，请完成后再试。"
LangString CloseRunning ${LANG_ENGLISH} "TideSeeker appears to be running. Close TideSeeker and retry installation. Your workspace was not changed."
LangString CloseRunning ${LANG_SIMPCHINESE} "检测到 TideSeeker 正在运行。请先关闭 TideSeeker 后重试安装，工作区未修改。"
LangString UpgradeFailed ${LANG_ENGLISH} "Could not automatically remove the previous TideSeeker installation. Close TideSeeker or uninstall it in Windows Settings, then retry. Your workspace was not changed."
LangString UpgradeFailed ${LANG_SIMPCHINESE} "无法自动卸载旧版 TideSeeker。请先关闭 TideSeeker 或在 Windows 设置中手动卸载后重试，工作区未修改。"

!macro AcquireMutex
  System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Local\${SHELL_IDENTITY}Setup") p.s ?e'
  Pop $0
  Pop $InstallerMutex
  ${If} $InstallerMutex == 0
  ${OrIf} $0 == 183
    SetErrorLevel 1
    MessageBox MB_ICONSTOP|MB_OK "$(Busy)" /SD IDOK
    Abort
  ${EndIf}
!macroend

!macro ReleaseMutex
  ${If} $InstallerMutex != 0
    System::Call 'kernel32::CloseHandle(p $InstallerMutex)'
    StrCpy $InstallerMutex 0
  ${EndIf}
!macroend

!macro CheckBinaryNotLocked path
  ${If} ${FileExists} "${path}"
    System::Call 'kernel32::CreateFileW(w "${path}", i 0x40000000, i 0, p 0, i 3, i 0x80, p 0) p.r0 ?e'
    Pop $1
    ${If} $0 == -1
    ${OrIf} $0 == 0
      ${If} $1 == 32
      ${OrIf} $1 == 5
        SetErrorLevel 1
        MessageBox MB_ICONSTOP|MB_OK "$(CloseRunning)" /SD IDOK
        Abort
      ${EndIf}
    ${Else}
      System::Call 'kernel32::CloseHandle(p r0)'
    ${EndIf}
  ${EndIf}
!macroend

; Missing segments are allowed; inaccessible or redirected ones are not.
!macro RejectReparse path
  System::Call 'kernel32::GetFileAttributesW(w "${path}") i.r0 ?e'
  Pop $1
  ${If} $0 == -1
    ${If} $1 != 2
    ${AndIf} $1 != 3
      SetErrorLevel 1
      MessageBox MB_ICONSTOP|MB_OK "$(UnsafePath)" /SD IDOK
      Abort
    ${EndIf}
  ${Else}
    IntOp $0 $0 & 0x400
    ${If} $0 != 0
      SetErrorLevel 1
      MessageBox MB_ICONSTOP|MB_OK "$(UnsafePath)" /SD IDOK
      Abort
    ${EndIf}
  ${EndIf}
!macroend

!macro ValidateLocalPath functionName
Function ${functionName}
  StrCpy $2 "$INSTDIR" 2 1
  StrCmp $2 ':\' 0 bad
  ; Resolve lexically: NSIS GetFullPathName can reject a folder not yet created.
  System::Call 'kernel32::GetFullPathNameW(w "$INSTDIR", i ${NSIS_MAX_STRLEN}, w .r2, p 0) i.r0'
  IntCmp $0 0 bad bad 0
  IntCmp $0 ${NSIS_MAX_STRLEN} bad 0 bad
  StrLen $3 $2
  IntCmp $3 3 bad bad 0
  StrCpy $3 "$INSTDIR" 1 -1
  ${If} $3 == '\'
    StrCpy $3 "$INSTDIR" -1
  ${Else}
    StrCpy $3 "$INSTDIR"
  ${EndIf}
  StrCmp $2 $3 0 bad
  StrCpy $3 $2 3
  System::Call 'kernel32::GetDriveTypeW(w r3) i.r0'
  IntCmp $0 3 0 bad bad
  StrCpy $INSTDIR $2
walk:
  !insertmacro RejectReparse "$2"
  ${GetParent} "$2" $3
  StrCmp $3 "" done
  StrCmp $3 $2 bad
  StrCpy $2 $3
  Goto walk
bad:
  SetErrorLevel 1
  MessageBox MB_ICONSTOP|MB_OK "$(UnsafePath)" /SD IDOK
  Abort
done:
FunctionEnd
!macroend
!insertmacro ValidateLocalPath ValidateLocalInstallPath
!insertmacro ValidateLocalPath un.ValidateLocalInstallPath

Function ValidateInstallDirectory
  Call ValidateLocalInstallPath
  ReadRegStr $0 HKCU "${UNINSTALL_KEY}" "InstallLocation"
  ${If} $0 != ""
  ${AndIf} $0 == $INSTDIR
    Return
  ${EndIf}
  System::Call 'kernel32::GetFileAttributesW(w "$INSTDIR") i.r0'
  ${If} $0 == -1
    Return
  ${EndIf}
  IntOp $0 $0 & 0x10
  IntCmp $0 0 blocked
  ClearErrors
  FindFirst $4 $5 "$INSTDIR\*"
  IfErrors blocked
next:
  StrCmp $5 "." advance
  StrCmp $5 ".." advance
  FindClose $4
  Goto blocked
advance:
  ClearErrors
  FindNext $4 $5
  IfErrors empty
  Goto next
empty:
  FindClose $4
  Return
blocked:
  SetErrorLevel 1
  MessageBox MB_ICONSTOP|MB_OK "$(NonEmpty)" /SD IDOK
  Abort
FunctionEnd

; NSIS ignores syntactically invalid /D= targets instead of reporting them.
; Read the documented last argument verbatim so silent installs never fall
; back to the default path if an explicit destination was rejected.
Function ReadExplicitDestination
  System::Call 'kernel32::GetCommandLineW() w.r5'
  StrCpy $4 0
scan:
  StrCpy $6 $5 4 $4
  StrCmp $6 "" done
  StrCmp $6 " /D=" found
  IntOp $4 $4 + 1
  Goto scan
found:
  IntOp $4 $4 + 4
  StrCpy $INSTDIR $5 "" $4
  Call ValidateLocalInstallPath
done:
FunctionEnd

Function un.onInit
  SetShellVarContext current
  !insertmacro AcquireMutex
  Call un.ValidateLocalInstallPath
  ReadRegStr $4 HKCU "${UNINSTALL_KEY}" "InstallLocation"
  ReadRegStr $5 HKCU "${UNINSTALL_KEY}" "InstallerBuild"
  ${If} $4 != $INSTDIR
  ${OrIf} $5 != "${BUILD_ID}"
    SetErrorLevel 1
    MessageBox MB_ICONSTOP|MB_OK "$(UnsafePath)" /SD IDOK
    Abort
  ${EndIf}
FunctionEnd

!include "${PAYLOAD_INCLUDE}"

!include "link-fingerprint.nsh"
!insertmacro DefineLinkHash HashLink
!insertmacro DefineLinkHash un.HashLink

; Remove only runtime-generated Python bytecode caches under resources\services
; and empty parent directories. Never follows reparse points or removes recursively.
!macro DefineCleanServicesPycache prefix
Function ${prefix}CleanPycacheTree
  Exch $0 ; current directory
  Push $1 ; find handle
  Push $2 ; entry name
  Push $3 ; attributes
  Push $4 ; child path

  System::Call 'kernel32::GetFileAttributesW(w "$0") i.r3'
  ${If} $3 == -1
    Goto ${prefix}clean_done
  ${EndIf}
  IntOp $4 $3 & 0x10
  ${If} $4 == 0
    Goto ${prefix}clean_done
  ${EndIf}
  IntOp $4 $3 & 0x400
  ${If} $4 != 0
    Goto ${prefix}clean_done
  ${EndIf}

  ClearErrors
  FindFirst $1 $2 "$0\*"
  ${If} ${Errors}
    Goto ${prefix}clean_rmdir
  ${EndIf}
${prefix}clean_loop:
  StrCmp $2 "." ${prefix}clean_next
  StrCmp $2 ".." ${prefix}clean_next
  StrCpy $4 "$0\$2"
  System::Call 'kernel32::GetFileAttributesW(w "$4") i.r3'
  ${If} $3 == -1
    Goto ${prefix}clean_next
  ${EndIf}
  Push $3
  IntOp $3 $3 & 0x10
  ${If} $3 == 0
    Pop $3
    Goto ${prefix}clean_next
  ${EndIf}
  Pop $3
  IntOp $3 $3 & 0x400
  ${If} $3 != 0
    Goto ${prefix}clean_next
  ${EndIf}
  StrCmp $2 "__pycache__" 0 ${prefix}clean_recurse
    Delete "$4\*.pyc"
    Delete "$4\*.pyo"
    RMDir "$4"
    Goto ${prefix}clean_next
${prefix}clean_recurse:
  Push $4
  Call ${prefix}CleanPycacheTree
${prefix}clean_next:
  ClearErrors
  FindNext $1 $2
  ${IfNot} ${Errors}
    Goto ${prefix}clean_loop
  ${EndIf}
  FindClose $1

${prefix}clean_rmdir:
  RMDir "$0"

${prefix}clean_done:
  Pop $4
  Pop $3
  Pop $2
  Pop $1
  Pop $0
FunctionEnd

Function ${prefix}CleanServicesPycache
  Exch $0 ; install root
  Push "$0\resources\services"
  Call ${prefix}CleanPycacheTree
  RMDir "$0\resources"
  RMDir "$0"
  Pop $0
FunctionEnd
!macroend
!insertmacro DefineCleanServicesPycache ""
!insertmacro DefineCleanServicesPycache "un."

Function RemovePreviousVersion
  ReadRegStr $PrevInstallDir HKCU "${UNINSTALL_KEY}" "InstallLocation"
  ${If} $PrevInstallDir == ""
    Return
  ${EndIf}
  Push $INSTDIR
  StrCpy $INSTDIR $PrevInstallDir
  Call ValidateLocalInstallPath
  StrCpy $PrevInstallDir $INSTDIR
  Pop $INSTDIR
  ${IfNot} ${FileExists} "$PrevInstallDir\Uninstall.exe"
    SetErrorLevel 1
    MessageBox MB_ICONSTOP|MB_OK "$(UpgradeFailed)" /SD IDOK
    Abort
  ${EndIf}
  !insertmacro RejectReparse "$PrevInstallDir\Uninstall.exe"
  !insertmacro CheckBinaryNotLocked "$PrevInstallDir\TideSeeker.exe"
  !insertmacro CheckBinaryNotLocked "$PrevInstallDir\resources\services\quant-engine\runtime\python.exe"
  !insertmacro CheckBinaryNotLocked "$PrevInstallDir\resources\services\data-adapters\runtime\python.exe"
  InitPluginsDir
  ClearErrors
  CopyFiles /SILENT "$PrevInstallDir\Uninstall.exe" "$PLUGINSDIR\OldUninstall.exe"
  ${If} ${Errors}
    SetErrorLevel 1
    MessageBox MB_ICONSTOP|MB_OK "$(UpgradeFailed)" /SD IDOK
    Abort
  ${EndIf}
  !insertmacro ReleaseMutex
  ExecWait '"$PLUGINSDIR\OldUninstall.exe" /S _?=$PrevInstallDir' $0
  Delete "$PLUGINSDIR\OldUninstall.exe"
  !insertmacro AcquireMutex
  ReadRegStr $1 HKCU "${UNINSTALL_KEY}" "InstallLocation"
  ${If} $0 != 0
  ${OrIf} $1 != ""
    SetErrorLevel 1
    MessageBox MB_ICONSTOP|MB_OK "$(UpgradeFailed)" /SD IDOK
    Abort
  ${EndIf}
  Push $PrevInstallDir
  Call CleanServicesPycache
FunctionEnd

Section "$(ProgramFiles)" ProgramSection
  SectionIn RO
  Call RemovePreviousVersion
  ; Silent /D= bypasses the GUI page, so enforce the same rules here.
  ; After RemovePreviousVersion succeeds, $INSTDIR must be empty or missing.
  Call ValidateInstallDirectory
  ClearErrors
  SetOverwrite off
  IfFileExists "$SMPROGRAMS\${SHELL_IDENTITY}.lnk" failed
  SetOutPath "$INSTDIR"
  IfErrors failed
  !insertmacro InstallPayload
  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  IfErrors failed
  CreateShortcut "$SMPROGRAMS\${SHELL_IDENTITY}.lnk" "$INSTDIR\TideSeeker.exe" "" "$INSTDIR\resources\app\build\icon.ico"
  IfErrors failed
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "TideSeeker"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${DISPLAY_VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallerBuild" "${BUILD_ID}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\resources\app\build\icon.ico"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "TideSeeker"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
  IfErrors failed
  SetErrorLevel 0
  Goto end
failed:
  SetErrorLevel 1
  Abort "$(InstallFailed)"
end:
SectionEnd

Section "$(DesktopOption)" DesktopShortcutSection
  ; $DESKTOP follows the current account's Windows Known Folder location.
  ; CopyFileW with fail-if-exists never replaces an existing icon.
  StrCmp $DESKTOP "" done
  InitPluginsDir
  CreateShortcut "$PLUGINSDIR\TideSeekerDesktop.lnk" "$INSTDIR\TideSeeker.exe" "" "$INSTDIR\resources\app\build\icon.ico"
  IfErrors done
  Push "$PLUGINSDIR\TideSeekerDesktop.lnk"
  Call HashLink
  Pop $0
  StrCmp $0 "" done
  StrCpy $8 $0
  System::Call 'kernel32::CopyFileW(w "$PLUGINSDIR\TideSeekerDesktop.lnk", w "$DESKTOP\${SHELL_IDENTITY}.lnk", i 1) i.r0'
  StrCmp $0 0 done
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DesktopShortcutPath" "$DESKTOP\${SHELL_IDENTITY}.lnk"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DesktopShortcutHash" "$8"
done:
  ClearErrors
SectionEnd

Function .onInit
  SetShellVarContext current
  ${IfNot} ${IsNativeAMD64}
  ${OrIfNot} ${AtLeastWin10}
    SetErrorLevel 1
    MessageBox MB_ICONSTOP|MB_OK "$(Unsupported)" /SD IDOK
    Abort
  ${EndIf}
  !insertmacro AcquireMutex
  ReadRegStr $0 HKCU "${UNINSTALL_KEY}" "InstallLocation"
  ${If} $0 != ""
    StrCpy $INSTDIR $0
  ${EndIf}
  Call ReadExplicitDestination
  ${GetParameters} $8
  ClearErrors
  ${GetOptions} "$8" "/NODESKTOPSHORTCUT" $9
  IfErrors desktopConfigured
  !insertmacro UnselectSection ${DesktopShortcutSection}
desktopConfigured:
FunctionEnd

Section "Uninstall"
  ; No wildcards, recursion, or reboot-time deletions; leave unknown files.
  !insertmacro ValidateDirectories
  ClearErrors
  !insertmacro DeletePayload
  IfErrors failed
  Delete "$INSTDIR\Uninstall.exe"
  IfErrors failed
  Delete "$SMPROGRAMS\${SHELL_IDENTITY}.lnk"
  ReadRegStr $R0 HKCU "${UNINSTALL_KEY}" "DesktopShortcutPath"
  ReadRegStr $R1 HKCU "${UNINSTALL_KEY}" "DesktopShortcutHash"
  StrCmp $DESKTOP "" keepDesktop
  StrCmp $R0 "$DESKTOP\${SHELL_IDENTITY}.lnk" 0 keepDesktop
  StrCmp $R1 "" keepDesktop
  Push "$R0"
  Call un.HashLink
  Pop $0
  StrCmp $0 $R1 0 keepDesktop
  Delete "$R0"
keepDesktop:
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
  !insertmacro RemoveDirectories
  Push $INSTDIR
  Call un.CleanServicesPycache
  RMDir "$INSTDIR"
  Goto end
failed:
  SetErrorLevel 1
  Abort "$(UninstallFailed)"
end:
SectionEnd
