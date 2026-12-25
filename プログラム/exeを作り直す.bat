@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "OUT=%~dp0_new.exe"
"%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /optimize+ /codepage:65001 /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll /win32icon:icon.ico /win32manifest:app.manifest "/out:%OUT%" "画面.cs"
if errorlevel 1 goto end
for %%d in ("%~dp0.") do move /y "%OUT%" "%%~dpdブルアカ素材抽出.exe" >nul
:end
if "%~1"=="" pause
