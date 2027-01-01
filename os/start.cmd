@echo off
rem Starts the system in a window; the first time its disk is made, which takes about a minute.
python "%~dp0make\build.py" --run %*
if errorlevel 1 pause
