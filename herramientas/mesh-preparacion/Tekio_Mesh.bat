@echo off
title TEKIO ELECTRONICS - Mesh de Preparacion v2
color 0E
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Tekio_Mesh.ps1"
echo.
pause
