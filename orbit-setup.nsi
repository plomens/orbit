Unicode True
!include "MUI2.nsh"
!include "version.nsh"

; ---- product identity ------------------------------------------------------
!define COMPANY "${APP_COMPANY}"
!define PRODUCT "${APP_PRODUCT}"
!define APP "${APP_EXE}"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Orbit"
!define SM_KEY "Software\Unbolt\Orbit"

Name "${PRODUCT} ${APP_VERSION}"
Caption "${PRODUCT} ${APP_VERSION} Setup"
BrandingText "${COMPANY}"
OutFile "Orbit-setup.exe"
InstallDir "$LOCALAPPDATA\Programs\Unbolt\Orbit"
InstallDirRegKey HKCU "${SM_KEY}" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma

; ---- version resource (Properties -> Details, UAC prompt) -----------------
VIProductVersion "${APP_VERSION_NUM}"
VIAddVersionKey "ProductName" "${PRODUCT}"
VIAddVersionKey "CompanyName" "${COMPANY}"
VIAddVersionKey "LegalCopyright" "Copyright (C) 2026 ${COMPANY}"
VIAddVersionKey "FileDescription" "${PRODUCT} Setup"
VIAddVersionKey "FileVersion" "${APP_VERSION}"
VIAddVersionKey "ProductVersion" "${APP_VERSION}"

; ---- pages -----------------------------------------------------------------
!define MUI_ICON "orbit.ico"
!define MUI_UNICON "orbit.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "${PRODUCT} ${APP_VERSION}"
!define MUI_WELCOMEPAGE_TEXT "This wizard installs ${PRODUCT}, the Samsung firmware workbench from ${COMPANY}.$\r$\n$\r$\n${PRODUCT} fetches official firmware directly from Samsung, verifies every file and keeps a hash-checked archive.$\r$\n$\r$\nClick Next to continue."
!define MUI_FINISHPAGE_RUN "$INSTDIR\${APP}"
!define MUI_FINISHPAGE_RUN_TEXT "Launch ${PRODUCT}"
!define MUI_FINISHPAGE_LINK "${APP_HOMEPAGE}"
!define MUI_FINISHPAGE_LINK_LOCATION "${APP_HOMEPAGE}"
!define MUI_UNFINISHPAGE_NOAUTOCLOSE

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "LICENSE"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

; ---- install ---------------------------------------------------------------
Section "Orbit" SEC_MAIN
  SectionIn RO
  SetOutPath "$INSTDIR"
  File /r "dist\Orbit\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateShortcut "$DESKTOP\Orbit.lnk" "$INSTDIR\${APP}" "" "$INSTDIR\${APP}" 0
  Delete "$DESKTOP\Unbolt Orbit.lnk"
  CreateDirectory "$SMPROGRAMS\Unbolt"
  CreateShortcut "$SMPROGRAMS\Unbolt\Orbit.lnk" "$INSTDIR\${APP}" "" "$INSTDIR\${APP}" 0

  WriteRegStr HKCU "${SM_KEY}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${SM_KEY}" "Version" "${APP_VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${PRODUCT}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "${COMPANY}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\${APP}"
  WriteRegStr HKCU "${UNINST_KEY}" "URLInfoAbout" "${APP_HOMEPAGE}"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "EstimatedSize" 566000
SectionEnd

; ---- uninstall -------------------------------------------------------------
Section "Uninstall"
  Delete "$DESKTOP\Orbit.lnk"
  Delete "$DESKTOP\Unbolt Orbit.lnk"
  Delete "$SMPROGRAMS\Unbolt\Orbit.lnk"
  RMDir "$SMPROGRAMS\Unbolt"
  DeleteRegKey HKCU "${UNINST_KEY}"
  DeleteRegKey HKCU "${SM_KEY}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir /r "$INSTDIR"
SectionEnd
