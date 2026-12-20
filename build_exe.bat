@echo off
:: Optional: build a standalone ZapretGUI.exe with PyInstaller (if installed).
::   python -m pip install pyinstaller
cd /d "%~dp0"
python -m PyInstaller --noconfirm --windowed --onefile --name ZapretGUI ^
    --add-data "zapretgui;zapretgui" ^
    ZapretGUI.pyw
echo Done. See dist\ZapretGUI.exe
pause
