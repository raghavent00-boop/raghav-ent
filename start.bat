@echo off
rem Starts the app on this computer. Double-click this file, then use the browser tab it opens
rem (http://localhost:8000). Keep this black window open while you work; close it to stop the app.
cd /d "%~dp0frontend"
echo Building the website...
call npm run build >nul || goto :failed
cd /d "%~dp0backend"
set DISABLE_SQLALCHEMY_CEXT=1
start "" cmd /c "timeout /t 4 >nul & start http://localhost:8000"
echo The app is running at http://localhost:8000 - keep this window open.
.venv\Scripts\python -m uvicorn app.main:app --port 8000
pause
goto :eof
:failed
echo The website did not build: run "npm run build" in the frontend folder to see why.
pause
