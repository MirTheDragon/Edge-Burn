; Edge Burn installer — by Edge Kinetica (https://edgekinetica.com)
; build:  makensis -DSTAGE=<payload dir> -DOUTFILE=<EdgeBurnSetup.exe> edgeburn.nsi
Unicode true
ManifestDPIAware true

!define APP      "Edge Burn"
!define COMPANY  "Edge Kinetica"
!define VERSION  "1.0.0"
!define URL      "https://edgekinetica.com"
!define REGUNINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\EdgeKinetica.EdgeBurn"
!define REGAPP   "Software\Edge Kinetica\Edge Burn"
!ifndef STAGE
  !define STAGE "..\build\stage"
!endif
!ifndef OUTFILE
  !define OUTFILE "EdgeBurnSetup-${VERSION}.exe"
!endif

Name "${APP}"
Caption "${APP} ${VERSION} Setup — by ${COMPANY}"
OutFile "${OUTFILE}"
InstallDir "$PROGRAMFILES64\${APP}"
InstallDirRegKey HKLM "${REGAPP}" "InstallDir"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
SetCompressorDictSize 64
BrandingText "${APP} by ${COMPANY}  ·  edgekinetica.com"
ShowInstDetails show

VIProductVersion "1.0.0.0"
VIAddVersionKey "ProductName" "${APP}"
VIAddVersionKey "CompanyName" "${COMPANY}"
VIAddVersionKey "FileDescription" "${APP} installer"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "${COMPANY}"

!include "MUI2.nsh"
!include "nsDialogs.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"

!define MUI_ICON "..\edgeburn\assets\icon.ico"
!define MUI_UNICON "..\edgeburn\assets\icon.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "art\welcome.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "art\welcome.bmp"
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_RIGHT
!define MUI_HEADERIMAGE_BITMAP "art\header.bmp"
!define MUI_HEADERIMAGE_UNBITMAP "art\header.bmp"
!define MUI_ABORTWARNING
!define MUI_COMPONENTSPAGE_SMALLDESC

; ---- pages
!define MUI_WELCOMEPAGE_TITLE "Edge Burn by Edge Kinetica"
!define MUI_WELCOMEPAGE_TEXT "This installs Edge Burn ${VERSION}, laser control for GRBL machines over USB and WiFi.$\r$\n$\r$\nEverything it needs is included: no Python or other software has to be installed first.$\r$\n$\r$\nClick Next to choose where to install it."
!define MUI_PAGE_CUSTOMFUNCTION_SHOW WelcomeShow
!insertmacro MUI_PAGE_WELCOME
!define MUI_DIRECTORYPAGE_TEXT_TOP "Edge Burn will be installed in this folder. The default is Program Files; click Browse to pick any other folder."
!insertmacro MUI_PAGE_DIRECTORY
!define MUI_COMPONENTSPAGE_TEXT_TOP "Choose shortcuts and options."
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "Edge Burn is installed"
!define MUI_FINISHPAGE_RUN "$INSTDIR\Edge Burn.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Start Edge Burn now"
!define MUI_FINISHPAGE_LINK "edgekinetica.com"
!define MUI_FINISHPAGE_LINK_LOCATION "${URL}"
!define MUI_FINISHPAGE_LINK_COLOR "E3122B"
!insertmacro MUI_PAGE_FINISH

!define MUI_UNCONFIRMPAGE_TEXT_TOP "Edge Burn will be removed from this folder. Your settings, machine profiles, presets and layout files are kept."
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

; ---- welcome page: clickable edgekinetica.com
Function WelcomeShow
  ${NSD_CreateLink} 120u 172u 180u 12u "Edge Kinetica  ·  edgekinetica.com"
  Pop $0
  SetCtlColors $0 0xE3122B 0xFFFFFF
  ${NSD_OnClick} $0 OpenSite
FunctionEnd

Function OpenSite
  ExecShell "open" "${URL}"
FunctionEnd

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Edge Burn needs 64-bit Windows 10 or 11."
    Abort
  ${EndIf}
  SetRegView 64
  SetShellVarContext all
FunctionEnd

Function un.onInit
  SetRegView 64
  SetShellVarContext all
FunctionEnd

; ---- sections
Section "Edge Burn (required)" SecMain
  SectionIn RO
  ; replace the program parts only (never anything else in the chosen folder)
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\app"
  SetOutPath "$INSTDIR"
  File "${STAGE}\Edge Burn.exe"
  SetOutPath "$INSTDIR\app"
  File /r "${STAGE}\app\*.*"
  SetOutPath "$INSTDIR\runtime"
  File /r "${STAGE}\runtime\*.*"
  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Uninstall Edge Burn.exe"

  DetailPrint "Preparing Edge Burn (first-run compile)…"
  nsExec::ExecToLog '"$INSTDIR\runtime\python.exe" -E -s -m compileall -q -j 0 "$INSTDIR\app" "$INSTDIR\runtime\Lib"'
  Pop $0
  DetailPrint "Checking the installation…"
  nsExec::ExecToLog '"$INSTDIR\runtime\python.exe" -E -s "$INSTDIR\app\main.py" --selftest'
  Pop $0
  ${If} $0 != 0
    MessageBox MB_ICONEXCLAMATION "Edge Burn was installed, but its self-test did not pass (code $0).$\r$\nDetails are in %USERPROFILE%\.edge_burn\selftest.log"
  ${EndIf}

  WriteRegStr HKLM "${REGAPP}" "InstallDir" "$INSTDIR"
  WriteRegStr HKLM "${REGUNINST}" "DisplayName" "${APP}"
  WriteRegStr HKLM "${REGUNINST}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "${REGUNINST}" "Publisher" "${COMPANY}"
  WriteRegStr HKLM "${REGUNINST}" "URLInfoAbout" "${URL}"
  WriteRegStr HKLM "${REGUNINST}" "DisplayIcon" "$INSTDIR\Edge Burn.exe,0"
  WriteRegStr HKLM "${REGUNINST}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${REGUNINST}" "UninstallString" '"$INSTDIR\Uninstall Edge Burn.exe"'
  WriteRegStr HKLM "${REGUNINST}" "QuietUninstallString" '"$INSTDIR\Uninstall Edge Burn.exe" /S'
  WriteRegDWORD HKLM "${REGUNINST}" "NoModify" 1
  WriteRegDWORD HKLM "${REGUNINST}" "NoRepair" 1
  WriteRegDWORD HKLM "${REGUNINST}" "EstimatedSize" 108000
SectionEnd

Section "Desktop shortcut" SecDesktop
  CreateShortcut "$DESKTOP\Edge Burn.lnk" "$INSTDIR\Edge Burn.exe" "" "$INSTDIR\Edge Burn.exe" 0 SW_SHOWNORMAL "" "Edge Burn by Edge Kinetica"
SectionEnd

Section "Start menu shortcut" SecStart
  CreateDirectory "$SMPROGRAMS\Edge Burn"
  CreateShortcut "$SMPROGRAMS\Edge Burn\Edge Burn.lnk" "$INSTDIR\Edge Burn.exe" "" "$INSTDIR\Edge Burn.exe" 0 SW_SHOWNORMAL "" "Edge Burn by Edge Kinetica"
  CreateShortcut "$SMPROGRAMS\Edge Burn\Uninstall Edge Burn.lnk" "$INSTDIR\Uninstall Edge Burn.exe"
  WriteINIStr "$SMPROGRAMS\Edge Burn\Edge Kinetica website.url" "InternetShortcut" "URL" "${URL}"
SectionEnd

Section "Open .eburn projects with Edge Burn" SecAssoc
  WriteRegStr HKLM "Software\Classes\.eburn" "" "EdgeKinetica.EdgeBurn.Project"
  WriteRegStr HKLM "Software\Classes\EdgeKinetica.EdgeBurn.Project" "" "Edge Burn project"
  WriteRegStr HKLM "Software\Classes\EdgeKinetica.EdgeBurn.Project\DefaultIcon" "" "$INSTDIR\Edge Burn.exe,0"
  WriteRegStr HKLM "Software\Classes\EdgeKinetica.EdgeBurn.Project\shell\open\command" "" '"$INSTDIR\Edge Burn.exe" "%1"'
  WriteRegStr HKLM "Software\Classes\SystemFileAssociations\.svg\shell\EdgeBurn" "" "Open in Edge Burn"
  WriteRegStr HKLM "Software\Classes\SystemFileAssociations\.svg\shell\EdgeBurn" "Icon" "$INSTDIR\Edge Burn.exe,0"
  WriteRegStr HKLM "Software\Classes\SystemFileAssociations\.svg\shell\EdgeBurn\command" "" '"$INSTDIR\Edge Burn.exe" "%1"'
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
SectionEnd

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecMain} "The Edge Burn program with its own built-in runtime."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} "Put an Edge Burn icon on the desktop."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecStart} "Add Edge Burn to the Start menu."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecAssoc} "Double-click .eburn projects to open them; adds 'Open in Edge Burn' to SVG files."
!insertmacro MUI_FUNCTION_DESCRIPTION_END

; ---- uninstall
Section "Uninstall"
  Delete "$DESKTOP\Edge Burn.lnk"
  RMDir /r "$SMPROGRAMS\Edge Burn"
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\Edge Burn.exe"
  Delete "$INSTDIR\Uninstall Edge Burn.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKLM "${REGUNINST}"
  DeleteRegKey HKLM "${REGAPP}"
  DeleteRegKey /ifempty HKLM "Software\Edge Kinetica"
  ReadRegStr $0 HKLM "Software\Classes\.eburn" ""
  ${If} $0 == "EdgeKinetica.EdgeBurn.Project"
    DeleteRegKey HKLM "Software\Classes\.eburn"
  ${EndIf}
  DeleteRegKey HKLM "Software\Classes\EdgeKinetica.EdgeBurn.Project"
  DeleteRegKey HKLM "Software\Classes\SystemFileAssociations\.svg\shell\EdgeBurn"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
SectionEnd
