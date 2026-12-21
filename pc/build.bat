@echo off
rem Rebuilds PCRemote.exe (needs Python 3.10+)
cd /d "%~dp0"
if not exist venv py -3 -m venv venv
venv\Scripts\python -m pip install -q -r requirements.txt
venv\Scripts\python -m PyInstaller --noconfirm --distpath .. PCRemote.spec
