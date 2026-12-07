@echo off
REM Creates "Edge Burn" on the desktop with the Edge Burn icon. Safe to run again.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'Edge Burn.lnk'));" ^
  "$s.TargetPath='%~dp0.venv\Scripts\pythonw.exe'; $s.Arguments='\"%~dp0main.py\"'; $s.WorkingDirectory='%~dp0';" ^
  "$s.IconLocation='%~dp0edgeburn\assets\icon.ico'; $s.Description='Edge Burn - Edge Kinetica laser control'; $s.Save()"
echo [Edge Burn] Desktop shortcut created.
