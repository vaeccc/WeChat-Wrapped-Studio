@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0manage.ps1" start
exit /b %errorlevel%
