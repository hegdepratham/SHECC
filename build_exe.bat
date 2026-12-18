@echo off
cd /d "%~dp0"
echo [1/4] Verifying Python modules and unit tests...
"C:\Users\hegde\AppData\Local\Python\bin\python.exe" -m py_compile tools\chess_db.py tools\fetch_pgns.py tools\build_profile.py tools\chess_ui.py tools\evaluate_clone.py tools\move_selector.py tools\context_model.py tools\feedback_calibrator.py tools\mistake_trainer.py tools\memory_explain.py tools\profile_history.py tools\profile_lifecycle.py
if errorlevel 1 exit /b 1

echo [2/4] Rebuilding C++ engine...
g++ -std=c++20 -O3 -march=native -Wall -Wextra -Iengine\src engine\src\*.cpp -o chess_clone.exe
if errorlevel 1 exit /b 1

echo [3/4] Generating piece PNG assets...
"C:\Users\hegde\AppData\Local\Python\bin\python.exe" tools\generate_pieces.py
if errorlevel 1 exit /b 1

echo [4/4] Bundling Shecc (UI + engine + assets + DB) into single executable...
"C:\Users\hegde\AppData\Local\Python\bin\python.exe" -m PyInstaller --noconfirm --onefile --windowed --name Shecc --icon "assets\shecc_icon.ico" ^
  --paths tools ^
  --add-binary "chess_clone.exe;." ^
  --add-data "data\style_profile.json;data" ^
  --add-data "data\opening_book.tsv;data" ^
  --add-data "data\db_state.json.gz;data" ^
  --add-data "data\mistake_puzzles.json;data" ^
  --add-data "reports\phase4_context.json;reports" ^
  --add-data "assets\pieces;assets\pieces" ^
  --add-data "assets\shecc_icon.png;assets" ^
  tools\chess_ui.py

if errorlevel 1 exit /b 1
copy /Y "dist\Shecc.exe" "Shecc.exe" >nul
echo Done! Single executable created at: %~dp0Shecc.exe
