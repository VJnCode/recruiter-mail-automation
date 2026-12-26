@echo off
where recruiter-mailer >nul 2>nul || python -m pip install "%~dp0."
recruiter-mailer
