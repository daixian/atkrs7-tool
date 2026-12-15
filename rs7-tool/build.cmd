@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  python -m venv .venv || exit /b 1
)
set "PY=.venv\Scripts\python.exe"
"%PY%" -m pip install -r requirements.txt pyinstaller==6.22.3 || exit /b 1
"%PY%" -m unittest -v || exit /b 1
"%PY%" -m PyInstaller --clean --noconfirm --onefile --windowed --copy-metadata hidapi --name RS7-Helper app.py || exit /b 1
echo Built dist\RS7-Helper.exe
