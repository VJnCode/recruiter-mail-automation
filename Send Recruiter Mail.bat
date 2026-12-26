@echo off
where rmail >nul 2>nul || python -m pip install "%~dp0."
rmail
