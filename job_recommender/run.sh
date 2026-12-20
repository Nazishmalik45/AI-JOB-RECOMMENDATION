#!/usr/bin/env sh
# JobNexa AI on macOS / Linux
cd "$(dirname "$0")"
[ -x venv/bin/python ] || python3 -m venv venv
. venv/bin/activate
pip install -q -r requirements.txt
[ -f .env ] || cp .env.example .env
echo "Start MySQL first (XAMPP: sudo /opt/lampp/lampp startmysql). JobNexa AI: http://127.0.0.1:5000"
python app.py
