@echo off
REM ============================================================
REM  SAO Conductor - Windows 실행 스크립트
REM  사용법: 더블클릭 또는 "run.bat" 을 명령 프롬프트에서 실행
REM ============================================================
setlocal
cd /d "%~dp0"

if "%SAO_DB%"==""        set SAO_DB=./sao_board.db
if "%SAO_MANIFEST%"=="" set SAO_MANIFEST=./agents.yaml
if "%SAO_WEB_DIR%"==""  set SAO_WEB_DIR=./web
if "%SAO_HOST%"==""     set SAO_HOST=127.0.0.1
if "%SAO_PORT%"==""     set SAO_PORT=8848

REM --- python 실행 파일 자동 선택 (python / py -3) ---
set "PY="
python --version >nul 2>&1 && set "PY=python"
if not defined PY (
  py -3 --version >nul 2>&1 && set "PY=py -3"
)
if not defined PY (
  echo [오류] Python 이 설치되어 있지 않습니다.
  echo        https://www.python.org/downloads/ 에서 3.11+ 를 설치하세요.
  echo        설치 시 "Add Python to PATH" 를 반드시 체크하세요.
  pause
  exit /b 1
)

REM --- 의존성 자동 설치 (첫 실행 시) ---
%PY% -c "import fastapi, uvicorn, httpx, yaml, pydantic" >nul 2>&1
if errorlevel 1 (
  echo [설치] 필요한 패키지를 설치합니다... (1~2분 소요)
  %PY% -m pip install -r requirements.txt
)

echo.
echo  SAO Conductor  ->  http://%SAO_HOST%:%SAO_PORT%
echo  브라우저에서 위 주소를 여세요. 종료: Ctrl+C
echo.

%PY% -m uvicorn sao.server:app --host %SAO_HOST% --port %SAO_PORT%
endlocal
