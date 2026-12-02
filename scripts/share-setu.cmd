@echo off
rem Double-click to run Setu on this computer and share it through a temporary public link (test data only).
powershell -NoExit -ExecutionPolicy Bypass -File "%~dp0share-setu.ps1"
