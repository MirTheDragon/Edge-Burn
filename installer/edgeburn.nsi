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
; ---- dark mode: page backgrounds and text (MUI), the rest is recoloured per page in DarkPage below
!define MUI_BGCOLOR 141418
!define MUI_TEXTCOLOR E8E8EC
!define MUI_FINISHPAGE_LINK_COLOR E3122B
!define MUI_COMPONENTSPAGE_SMALLDESC

; ---- pages
!define MUI_WELCOMEPAGE_TITLE "Edge Burn by Edge Kinetica"
!define MUI_WELCOMEPAGE_TEXT "This installs Edge Burn ${VERSION}, laser control for GRBL machines over USB and WiFi.$\r$\n$\r$\nEverything it needs is included: no Python or other software has to be installed first.$\r$\n$\r$\nClick Next to choose where to install it."
!define MUI_PAGE_CUSTOMFUNCTION_SHOW WelcomeShow
!insertmacro MUI_PAGE_WELCOME
!define MUI_PAGE_CUSTOMFUNCTION_SHOW DarkPage
!define MUI_DIRECTORYPAGE_TEXT_TOP "Edge Burn will be installed in this folder. The default is Program Files; click Browse to pick any other folder."
!insertmacro MUI_PAGE_DIRECTORY
!define MUI_PAGE_CUSTOMFUNCTION_SHOW DarkPage
!define MUI_COMPONENTSPAGE_TEXT_TOP "Choose shortcuts and options."
!insertmacro MUI_PAGE_COMPONENTS
!define MUI_PAGE_CUSTOMFUNCTION_SHOW DarkPage
!insertmacro MUI_PAGE_INSTFILES
!define MUI_PAGE_CUSTOMFUNCTION_SHOW DarkPage
!define MUI_FINISHPAGE_TITLE "Edge Burn is installed"
!define MUI_FINISHPAGE_RUN "$INSTDIR\Edge Burn.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Start Edge Burn now"
!define MUI_FINISHPAGE_LINK "edgekinetica.com"
!define MUI_FINISHPAGE_LINK_LOCATION "${URL}"
!insertmacro MUI_PAGE_FINISH

!define MUI_PAGE_CUSTOMFUNCTION_SHOW un.DarkPage
!define MUI_UNCONFIRMPAGE_TEXT_TOP "Edge Burn will be removed from this folder. Your settings, machine profiles, presets and layout files are kept."
!insertmacro MUI_UNPAGE_CONFIRM
!define MUI_PAGE_CUSTOMFUNCTION_SHOW un.DarkPage
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"


; ---- dark mode ------------------------------------------------------------------------------------------
; Windows' own installer controls have no dark mode switch, so each page is recoloured when it is shown:
; dark title bar (DWM), dark push buttons (the DarkMode_Explorer theme of Windows 10 1809+ / 11), dark
; edit boxes, list and tree, a red progress bar, and light text on checkboxes and frames.
!define DK_TEXT  0xE8E8EC
!define DK_DIM   0x9A9AA3
!define DK_PAGE  0x141418
!define DK_FIELD 0x26262C
!macro DARK_PAGE UN
Function ${UN}DarkPage
  Push $R0
  Push $R1
  Push $R2
  Push $R3
  ; title bar: immersive dark mode (attribute 20 on Windows 10 20H1+ and 11, 19 on 1809–1909)
  System::Call 'dwmapi::DwmSetWindowAttribute(p $HWNDPARENT, i 20, *i 1, i 4)'
  System::Call 'dwmapi::DwmSetWindowAttribute(p $HWNDPARENT, i 19, *i 1, i 4)'
  ; the frame around the pages and its buttons
  SetCtlColors $HWNDPARENT ${DK_TEXT} ${DK_PAGE}
  ${ForEach} $R1 1 3 + 1
    GetDlgItem $R0 $HWNDPARENT $R1
    System::Call 'uxtheme::SetWindowTheme(p R0, w "DarkMode_Explorer", p 0)'
  ${Next}
  GetDlgItem $R0 $HWNDPARENT 1028
  SetCtlColors $R0 /BRANDING ${DK_DIM} ${DK_PAGE}
  GetDlgItem $R0 $HWNDPARENT 1256
  SetCtlColors $R0 /BRANDING ${DK_DIM} ${DK_PAGE}
  ; header: the strip at the top of the inner pages
  ${ForEach} $R1 1034 1039 + 1
    GetDlgItem $R0 $HWNDPARENT $R1
    SetCtlColors $R0 ${DK_TEXT} 0x141418
  ${Next}
  ; the page itself and everything on it
  FindWindow $R0 "#32770" "" $HWNDPARENT
  SetCtlColors $R0 ${DK_TEXT} ${DK_PAGE}
  StrCpy $R1 0
  loop:
    FindWindow $R1 "" "" $R0 $R1
    StrCmp $R1 0 done
    System::Call 'user32::GetClassNameW(p R1, w .R2, i 64)'
    StrCmp $R2 "Static" static
    StrCmp $R2 "Button" button
    StrCmp $R2 "Edit" edit
    StrCmp $R2 "SysListView32" list
    StrCmp $R2 "SysTreeView32" tree
    StrCmp $R2 "msctls_progress32" progress
    StrCmp $R2 "ComboBox" combo
    StrCmp $R2 "SysLink" loop
    Goto loop
  static:
    ; keep the red link and the welcome / finish bitmaps as they are
    System::Call 'user32::GetWindowLongW(p R1, i -16) i .R3'
    IntOp $R3 $R3 & 0x1F
    IntCmp $R3 0x0E loop                       ; SS_BITMAP
    SetCtlColors $R1 ${DK_TEXT} transparent
    Goto loop
  button:
    System::Call 'user32::GetWindowLongW(p R1, i -16) i .R3'
    IntOp $R3 $R3 & 0xF
    IntCmp $R3 1 push push 0                   ; BS_PUSHBUTTON 0 / BS_DEFPUSHBUTTON 1
    ; checkbox, radio, frame: the classic look is the only one whose text colour can be set
    System::Call 'uxtheme::SetWindowTheme(p R1, w " ", w " ")'
    SetCtlColors $R1 ${DK_TEXT} ${DK_PAGE}
    Goto loop
  push:
    System::Call 'uxtheme::SetWindowTheme(p R1, w "DarkMode_Explorer", p 0)'
    Goto loop
  edit:
    SetCtlColors $R1 ${DK_TEXT} ${DK_FIELD}
    Goto loop
  list:
    System::Call 'uxtheme::SetWindowTheme(p R1, w "DarkMode_Explorer", p 0)'
    SendMessage $R1 0x1001 0 0x00181414        ; LVM_SETBKCOLOR
    SendMessage $R1 0x1026 0 0x00181414        ; LVM_SETTEXTBKCOLOR
    SendMessage $R1 0x1024 0 0x00ECE8E8        ; LVM_SETTEXTCOLOR
    Goto loop
  tree:
    System::Call 'uxtheme::SetWindowTheme(p R1, w "DarkMode_Explorer", p 0)'
    SendMessage $R1 0x111D 0 0x00181414        ; TVM_SETBKCOLOR
    SendMessage $R1 0x111E 0 0x00ECE8E8        ; TVM_SETTEXTCOLOR
    Goto loop
  progress:
    System::Call 'uxtheme::SetWindowTheme(p R1, w " ", w " ")'
    SendMessage $R1 0x0409 0 0x002B12E3        ; PBM_SETBARCOLOR: Edge Burn red
    SendMessage $R1 0x2001 0 0x002C2626        ; PBM_SETBKCOLOR
    Goto loop
  combo:
    System::Call 'uxtheme::SetWindowTheme(p R1, w "DarkMode_CFD", p 0)'
    Goto loop
  done:
  ; links stay red (the finish page's edgekinetica.com)
  StrCmp $mui.FinishPage.Link "" +2
  SetCtlColors $mui.FinishPage.Link 0xE3122B 0x141418
  System::Call 'user32::InvalidateRect(p $HWNDPARENT, p 0, i 1)'
  Pop $R3
  Pop $R2
  Pop $R1
  Pop $R0
FunctionEnd
!macroend
!insertmacro DARK_PAGE ""
!insertmacro DARK_PAGE "un."

; ---- welcome page: clickable edgekinetica.com
Function WelcomeShow
  Call DarkPage
  ${NSD_CreateLink} 120u 172u 180u 12u "Edge Kinetica  ·  edgekinetica.com"
  Pop $0
  SetCtlColors $0 0xE3122B 0x141418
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
