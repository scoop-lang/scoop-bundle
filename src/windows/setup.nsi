Unicode true
ManifestSupportedOS all
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "WordFunc.nsh"
Name @name@
OutFile @out@
RequestExecutionLevel @level@
InstallDir "@base@\@id@"
InstallDirRegKey @hive@ @key@ "InstallDir"
SetCompressor /SOLID lzma
VIProductVersion "@version@"
VIAddVersionKey "ProductName" @version_name@
VIAddVersionKey "ProductVersion" @display_version@
VIAddVersionKey "FileVersion" "@version@"
VIAddVersionKey "FileDescription" @version_name@
VIAddVersionKey "LegalCopyright" @publisher@
Var PreviousDirectory
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
Function .onInit
  SetRegView 64
  SetShellVarContext @shell@
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "This application requires 64-bit Windows." /SD IDOK
    SetErrorLevel 1633
    Abort
  ${EndIf}
  ReadRegStr $R0 @other@ @key@ "Installer"
  ${If} $R0 != ""
    MessageBox MB_OK|MB_ICONSTOP "Uninstall the existing installation before changing its installation scope." /SD IDOK
    SetErrorLevel 1638
    Abort
  ${EndIf}
  ReadRegStr $R0 @hive@ @key@ "Installer"
  ${If} $R0 != ""
  ${AndIf} $R0 != "nsis"
    MessageBox MB_OK|MB_ICONSTOP "Uninstall the existing installation before changing its installer format." /SD IDOK
    SetErrorLevel 1638
    Abort
  ${EndIf}
  ReadRegStr $PreviousDirectory @hive@ @key@ "InstallDir"
  ReadRegStr $R0 @hive@ @key@ "FileVersion"
  ${If} $R0 != ""
    ${VersionCompare} $R0 "@version@" $R1
    ${If} $R1 == 1
      MessageBox MB_OK|MB_ICONSTOP "A newer version of this application is already installed." /SD IDOK
      SetErrorLevel 1638
      Abort
    ${EndIf}
  ${EndIf}
FunctionEnd
Section "Install"
  SetRegView 64
  SetShellVarContext @shell@
  ${If} $PreviousDirectory != ""
    ClearErrors
    ExecWait '"$PreviousDirectory\uninstall.exe" /S _?=$PreviousDirectory' $R0
    ${If} ${Errors}
    ${OrIf} $R0 != 0
      MessageBox MB_OK|MB_ICONSTOP "The previous installation could not be removed." /SD IDOK
      SetErrorLevel 1
      Abort
    ${EndIf}
    Delete "$PreviousDirectory\uninstall.exe"
    RMDir "$PreviousDirectory"
  ${EndIf}
  SetOverwrite on
@install@
  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr @hive@ @key@ "Installer" "nsis"
  WriteRegStr @hive@ @key@ "InstallDir" "$INSTDIR"
  WriteRegStr @hive@ @key@ "FileVersion" "@version@"
  WriteRegStr @hive@ @uninstall_key@ "DisplayName" @name@
  WriteRegStr @hive@ @uninstall_key@ "DisplayVersion" @display_version@
  WriteRegStr @hive@ @uninstall_key@ "Publisher" @company@
  WriteRegStr @hive@ @uninstall_key@ "InstallLocation" "$INSTDIR"
  WriteRegStr @hive@ @uninstall_key@ "UninstallString" '$\"$INSTDIR\uninstall.exe$\"'
  WriteRegStr @hive@ @uninstall_key@ "QuietUninstallString" '$\"$INSTDIR\uninstall.exe$\" /S'
  WriteRegStr @hive@ @uninstall_key@ "DisplayIcon" "$INSTDIR\@icon@"
  WriteRegDWORD @hive@ @uninstall_key@ "NoModify" 1
  WriteRegDWORD @hive@ @uninstall_key@ "NoRepair" 1
@shortcuts@
SectionEnd
Section "Uninstall"
  SetRegView 64
  SetShellVarContext @shell@
@remove@
  DeleteRegKey @hive@ @key@
  DeleteRegKey @hive@ @uninstall_key@
SectionEnd
@extra@
