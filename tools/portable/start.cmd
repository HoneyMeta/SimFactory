@echo off
rem SimFactory portable for Windows. Double-click to start; close the window to stop.
rem Data (plants, users, logs) is kept in the data folder next to this file. See README.txt.
rem Extra arguments go to "vfactory serve", for example: start.cmd --opcua 4841 --modbus 1502 --mqtt 1884
rem Overrides: VF_DEMO=0 (no demo accounts), VF_BIND=0.0.0.0 (web UI reachable from other PCs), VF_LANG=en or zh-CN, VF_HTTP=8800
title SimFactory
"%~dp0runtime\python.exe" "%~dp0app\launch.py" %*
if errorlevel 1 pause
