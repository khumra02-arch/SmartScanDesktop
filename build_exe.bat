@echo off
rem Builds dist\SmartScanPrint\SmartScanPrint.exe and, if Inno Setup is installed, the installer.
python -m pip install -r requirements.txt || goto :err
python tests\test_engine.py || goto :err
python tests\test_pdftools.py || goto :err
python tests\ui_smoke.py || goto :err
python -m PyInstaller --noconfirm --windowed --name SmartScanPrint --icon app.ico --add-data "app.ico;." ^
  --hidden-import win32timezone --hidden-import win32com.client --hidden-import windnd --hidden-import pypdf --collect-submodules cryptography run_app.py || goto :err
where iscc >nul 2>nul && iscc installer\SmartScanPrint.iss
echo Done. Installer: installer\Output\SmartScanPrint-Setup.exe
exit /b 0
:err
echo BUILD FAILED
exit /b 1
