@echo off
cd /d "%~dp0"
echo ========================================
echo   GMaps Client Finder - Setup
echo ========================================
echo.

echo [1/3] Install Python dependencies...
pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo Error installing dependencies!
    pause
    exit /b 1
)

echo.
echo [2/3] Install Playwright browser...
python -m playwright install chromium
if %errorlevel% neq 0 (
    echo Error installing Playwright!
    pause
    exit /b 1
)

echo.
echo [3/3] Starting server...
echo.
if "%ADMIN_TOKEN%"=="" (
    set ADMIN_TOKEN=change-me
    echo ADMIN_TOKEN belum disetel. Menggunakan default lokal: change-me
)
if "%SEARCH_PROVIDER%"=="" set SEARCH_PROVIDER=ddgs
if /i "%SEARCH_PROVIDER%"=="searxng" set SEARCH_PROVIDER=ddgs
echo Search provider: %SEARCH_PROVIDER%
echo ========================================
echo   Buka browser: http://localhost:8080
echo ========================================
echo.
python main.py
