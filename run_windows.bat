@echo off
title PEAD Result Monitor - Android Wi-Fi & PC Server
echo Installing/checking packages...
pip install -q -r requirements.txt
echo.
echo Open the "Android Wi-Fi" URL printed below on your Android Chrome browser!
python server.py
pause
