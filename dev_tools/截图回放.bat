@echo off
setlocal
pushd "%~dp0.." || exit /b 1
if "%~1"=="" (
    toolkit\python.exe -B -m unittest dev_tools.test_screenshot_replay
) else (
    toolkit\python.exe -B -m dev_tools.replay_screenshots %*
)
set "result=%errorlevel%"
popd
pause
exit /b %result%
