@echo off
rem Double-click installer for the release zip. Installs per user; no admin rights needed.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-app.ps1"
if errorlevel 1 pause
