Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"
!include "WinVer.nsh"
!include "x64.nsh"
!include "WordFunc.nsh"
!include "version.nsh"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Amval"
!ifndef PROJECT_DIR
  !define PROJECT_DIR ".."
!endif
Name "اموال — مدیریت دارایی و استهلاک"
!ifndef OUTPUT_FILE
  !define OUTPUT_FILE "${PROJECT_DIR}\release\Amval-Setup-${PRODUCT_VERSION}-x64.exe"
!endif
OutFile "${OUTPUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\Amval"
InstallDirRegKey HKCU "${UNINSTALL_KEY}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64
BrandingText "Amval ${PRODUCT_VERSION}"
VIProductVersion "${VERSION_QUAD}"
VIAddVersionKey "ProductName" "Amval Setup"
VIAddVersionKey "FileDescription" "Amval offline installer (x64)"
VIAddVersionKey "FileVersion" "${PRODUCT_VERSION}"
VIAddVersionKey "LegalCopyright" "سمین افزار — تمامی حقوق برنامه محفوظ است"
VIAddVersionKey "CompanyName" "${PUBLISHER}"
!define MUI_ICON "${PROJECT_DIR}\assets\amval.ico"
!define MUI_UNICON "${PROJECT_DIR}\assets\amval.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "نصب برنامه مدیریت اموال"
!define MUI_WELCOMEPAGE_TEXT "این بسته شامل برنامه، Python، کتابخانه‌های گزارش و فونت نازنین است. پیش‌نیازها به‌صورت خودکار همراه برنامه نصب می‌شوند و اتصال به اینترنت لازم نیست.$\r$\n$\r$\nویندوز ۱۰ نسخه ۱۸۰۹ یا جدیدتر و سیستم ۶۴ بیتی لازم است.$\r$\n$\r$\nپیش از نصب یا به‌روزرسانی، برنامه اموال را ببندید. اطلاعات و بک‌آپ‌ها در پوشه مستقل کاربر نگهداری می‌شوند."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\Amval.exe"
!define MUI_FINISHPAGE_RUN_TEXT "اجرای برنامه اموال"
!define MUI_FINISHPAGE_TEXT "نصب کامل شد.$\r$\n$\r$\nدر اجرای نخست، کد دستگاه را برای سمین افزار ارسال و فایل مجوز را وارد کنید.$\r$\n$\r$\nورود اولیه در بانک تازه: admin با رمز 123456.$\r$\nتغییر رمز اولیه الزامی است.$\r$\n$\r$\nبانک، بک‌آپ‌ها و مجوز دستگاه با حذف یا ارتقا پاک نمی‌شوند."
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Farsi"
Var NoIntegration

Function .onInit
  SetShellVarContext current
  Call EnsureApplicationClosed
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "این بسته برای ویندوز ۶۴ بیتی است."
    Abort
  ${EndIf}
  ${IfNot} ${AtLeastBuild} 17763
    MessageBox MB_OK|MB_ICONSTOP "ویندوز ۱۰ نسخه ۱۸۰۹ یا جدیدتر لازم است."
    Abort
  ${EndIf}
  StrCpy $NoIntegration 0
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/NOINTEGRATION" $R1
  ${IfNot} ${Errors}
    StrCpy $NoIntegration 1
  ${EndIf}
FunctionEnd

Function EnsureApplicationClosed
  check_running:
  System::Call 'kernel32::OpenMutexW(i 0x00100000, i 0, w "Local\Amval-SaminAfzar-Running") p.r0'
  ${If} $0 != 0
    System::Call 'kernel32::CloseHandle(p r0)'
    IfSilent running_abort running_prompt
    running_prompt:
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "برنامه اموال باز است. ابتدا آن را ببندید و سپس تلاش مجدد را انتخاب کنید." IDRETRY check_running
    running_abort:
    Abort
  ${EndIf}
FunctionEnd

Function .onVerifyInstDir
  IfFileExists "$INSTDIR\Amval.exe" 0 done_version_check
  ClearErrors
  GetDLLVersion "$INSTDIR\Amval.exe" $R2 $R3
  ${IfNot} ${Errors}
    IntOp $R4 $R2 >> 16
    IntOp $R5 $R2 & 0xffff
    IntOp $R6 $R3 >> 16
    StrCpy $R7 "$R4.$R5.$R6"
    ${VersionCompare} $R7 "${PRODUCT_VERSION}" $R8
    ${If} $R8 == 1
      MessageBox MB_OK|MB_ICONSTOP "نسخه جدیدتری در این مسیر نصب است. نصب نسخه قدیمی مجاز نیست."
      Abort
    ${EndIf}
  ${EndIf}
  done_version_check:
FunctionEnd

Section "برنامه اموال"
  Call EnsureApplicationClosed
  Call .onVerifyInstDir
  SetOutPath "$INSTDIR"
  SetOverwrite on
  File /r "${PROJECT_DIR}\dist\Amval\*.*"
  File "${PROJECT_DIR}\INSTALL_GUIDE.md"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  ${If} $NoIntegration == 0
    CreateDirectory "$SMPROGRAMS\اموال"
    CreateShortcut "$SMPROGRAMS\اموال\اموال.lnk" "$INSTDIR\Amval.exe" "" "$INSTDIR\Amval.exe" 0
    CreateShortcut "$SMPROGRAMS\اموال\حذف برنامه.lnk" "$INSTDIR\Uninstall.exe"
    CreateShortcut "$DESKTOP\اموال.lnk" "$INSTDIR\Amval.exe" "" "$INSTDIR\Amval.exe" 0
    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "اموال — مدیریت دارایی و استهلاک"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${PRODUCT_VERSION}"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "${PUBLISHER}"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\Amval.exe,0"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
    WriteRegStr HKCU "${UNINSTALL_KEY}" "QuietUninstallString" '$\"$INSTDIR\Uninstall.exe$\" /S'
    WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
    WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
  ${EndIf}
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  ReadRegStr $R0 HKCU "${UNINSTALL_KEY}" "InstallLocation"
  ${If} $R0 == $INSTDIR
    Delete "$DESKTOP\اموال.lnk"
    Delete "$SMPROGRAMS\اموال\اموال.lnk"
    Delete "$SMPROGRAMS\اموال\حذف برنامه.lnk"
    RMDir "$SMPROGRAMS\اموال"
    DeleteRegKey HKCU "${UNINSTALL_KEY}"
  ${EndIf}
  Delete "$INSTDIR\Amval.exe"
  Delete "$INSTDIR\INSTALL_GUIDE.md"
  RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
