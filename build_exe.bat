@echo off
cd /d "%~dp0"
echo [1/3] Rebuilding C++ engine...
g++ -std=c++20 -O3 -march=native -Wall -Wextra -Iengine\src engine\src\*.cpp -o chess_clone.exe
if errorlevel 1 exit /b 1

echo [2/3] Generating piece PNG assets...
"C:\Users\hegde\AppData\Local\Python\bin\python.exe" tools\generate_pieces.py
if errorlevel 1 exit /b 1

echo [3/3] Bundling SHECC (UI + engine + assets + DB) into single executable...
"C:\Users\hegde\AppData\Local\Python\bin\python.exe" -m PyInstaller --noconfirm --onefile --windowed --name SHECC ^
  --paths tools ^
  --add-binary "chess_clone.exe;." ^
  --add-data "data\style_profile.json;data" ^
  --add-data "data\opening_book.tsv;data" ^
  --add-data "data\db_state.json.gz;data" ^
  --add-data "assets\pieces;assets\pieces" ^
  tools\chess_ui.py

if errorlevel 1 exit /b 1
copy /Y "dist\SHECC.exe" "SHECC.exe" >nul
echo Done! Single executable created at: %~dp0SHECC.exe
