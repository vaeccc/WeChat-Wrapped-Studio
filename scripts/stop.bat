@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0manage.ps1" stop
exit /b %errorlevel%
