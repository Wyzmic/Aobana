@echo off
REM Started by a shortcut or a double-click, cmd /c runs this file in a window opened for Aobana:
REM the window starts minimized, and an error keeps it open. Typed in a terminal, it is left as it is
REM (the launcher checks the window holds no other shell, as PowerShell runs a .bat with cmd /c too).
setlocal EnableDelayedExpansion
set "AOBANA_APP_WINDOW="
REM A copy: a substitution on CMDCMDLINE itself changes it.
set "AOBANA_CMDLINE=!CMDCMDLINE!"
if /i not "!AOBANA_CMDLINE:/c =!"=="!AOBANA_CMDLINE!" set "AOBANA_APP_WINDOW=1"
setlocal DisableDelayedExpansion
set "AOBANA_ROOT=%~dp0"
if not exist "%AOBANA_ROOT%aobana\__main__.py" set "AOBANA_ROOT=%~dp0..\app\"
cd /d "%AOBANA_ROOT%"
if exist "%AOBANA_ROOT%python\python.exe" (
    "%AOBANA_ROOT%python\python.exe" -m aobana
) else (
    python -m aobana
)
set "AOBANA_EXIT=%errorlevel%"
REM 0 is the page's quit, 75 an update; anything else leaves its message on screen.
if "%AOBANA_APP_WINDOW%"=="1" if not "%AOBANA_EXIT%"=="0" if not "%AOBANA_EXIT%"=="75" pause
exit /b %AOBANA_EXIT%
