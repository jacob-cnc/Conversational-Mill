@echo off
rem Build the Windows bundle locally in an isolated venv (Python 3.13).
cd /d %~dp0\..
py -3.13 -m venv .venv || exit /b 1
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r packaging\requirements-windows.txt || exit /b 1
python -m PyInstaller --noconfirm --clean --distpath dist --workpath build\pyinstaller packaging\conversational_mill.spec
