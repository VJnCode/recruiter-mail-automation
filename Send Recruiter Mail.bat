@echo off
cd /d "%~dp0"
python -c "import textual" 2>nul || python -m pip install -r requirements.txt
python app.py
