@echo off
rem Blob Studio for Windows. Needs uv: https://docs.astral.sh/uv/ (one-time install:
rem   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex")
cd /d "%~dp0"
where uv >nul 2>nul || (echo Please install uv first - see the comment in this file. & pause & exit /b 1)
uv run --python 3.13 blob-studio
if errorlevel 1 pause
