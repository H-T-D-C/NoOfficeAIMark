@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

title NoOfficeAIMark - Local Web UI

set "PORT=8765"
if not "%NOOFFICEAIMARK_PORT%"=="" set "PORT=%NOOFFICEAIMARK_PORT%"
if not "%~1"=="" set "PORT=%~1"

set "VENV_DIR=.venv"
set "VENV_PYTHON=%VENV_DIR%\Scripts\python.exe"
set "APP_EXE=%VENV_DIR%\Scripts\noofficeaimark.exe"

if exist "%APP_EXE%" goto :run

echo ============================================================
echo  NoOfficeAIMark 初回セットアップを開始します
echo ============================================================
echo.

where uv >nul 2>&1
if not errorlevel 1 (
    echo [1/2] uv を使用して仮想環境 (.venv) を作成しています...
    uv venv "%VENV_DIR%" --python ">=3.12"
    if errorlevel 1 goto :setup_error

    echo [2/2] 依存パッケージをインストールしています...
    uv pip install --python "%VENV_PYTHON%" -e .
    if errorlevel 1 goto :setup_error
    goto :setup_done
)

set "PY_CMD="
py -3.12 -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3.12"

if not defined PY_CMD (
    py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1
    if not errorlevel 1 set "PY_CMD=py -3"
)

if not defined PY_CMD (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1
    if not errorlevel 1 set "PY_CMD=python"
)

if not defined PY_CMD (
    echo [エラー] Python 3.12 以上が見つかりませんでした。
    echo.
    echo 以下のいずれかをインストールしてから、もう一度 start.bat を実行してください:
    echo   - Python 3.12+: https://www.python.org/downloads/
    echo   - uv          : https://docs.astral.sh/uv/
    echo.
    pause
    exit /b 1
)

echo [1/2] %PY_CMD% を使用して仮想環境 (.venv) を作成しています...
%PY_CMD% -m venv "%VENV_DIR%"
if errorlevel 1 goto :setup_error

echo [2/2] 依存パッケージをインストールしています...
"%VENV_PYTHON%" -m pip install --upgrade pip
if errorlevel 1 goto :setup_error
"%VENV_PYTHON%" -m pip install -e .
if errorlevel 1 goto :setup_error

:setup_done
echo.
echo セットアップが完了しました。
echo.

:run
echo ============================================================
echo  NoOfficeAIMark Local Web UI を起動しています
echo  URL : http://127.0.0.1:%PORT%
echo  終了: このウィンドウを閉じるか Ctrl+C を押してください
echo ============================================================
echo.

"%APP_EXE%" web --host 127.0.0.1 --port %PORT% --open
set "EXIT_CODE=%errorlevel%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo [エラー] サーバーが異常終了しました (終了コード: %EXIT_CODE%)。
    echo ポート %PORT% が使用中の場合は、別ポートを指定して起動してください:
    echo   start.bat 9000
    echo.
    pause
)
exit /b %EXIT_CODE%

:setup_error
echo.
echo [エラー] セットアップ中に問題が発生しました。
echo ネットワーク接続や Python 3.12+ のインストール状況を確認してください。
echo.
pause
exit /b 1
