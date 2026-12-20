@echo off
title JobNexa AI
cd /d "%~dp0"
echo.
echo  JobNexa AI
echo  ----------
echo  1) Open the XAMPP Control Panel and click Start next to MySQL (it must be green).
echo  2) Then this window starts the website.
echo.
if not exist venv\Scripts\python.exe (
  echo Creating virtual environment...
  python -m venv venv
)
call venv\Scripts\activate
echo Installing / checking packages...
pip install -q -r requirements.txt
if not exist .env copy .env.example .env >nul
echo.
echo JobNexa AI is starting: open http://127.0.0.1:5000 in your browser
echo Your data: http://localhost/phpmyadmin  (database jobnexa_ai)
echo Press Ctrl+C to stop.
echo.
python app.py
pause
