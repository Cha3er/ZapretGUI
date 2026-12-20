@echo off
cd /d "%~dp0"
set "PYW=%~dp0runtime\pythonw.exe"
if exist "%PYW%" goto launch
set "PYW=C:\Program Files\Python313\pythonw.exe"
if exist "%PYW%" goto launch
set "PYW=pythonw.exe"
:launch
start "" "%PYW%" "%~dp0ZapretGUI.pyw" %*
