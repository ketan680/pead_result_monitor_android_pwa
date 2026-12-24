# PEAD Result Monitor — Android Mobile App (Installable PWA)

Is app ko Android mobile par chalane ke **3 easy tarike** hain:

## Tarika 1: 24/7 Free Cloud Android App (Render.com — Best for 4G/5G Anywhere)
1. Is folder ki saari files ko ek GitHub repo me upload karein.
2. **Render.com** par **New Web Service** create karein (repo select karein; `render.yaml` / `Procfile` already ready hai):
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `python server.py`
3. Deploy hone ke baad Render URL ko apne **Android Chrome** me open karein.
4. Screen par **"Install Android App"** banner aayega (ya Chrome menu `⋮` -> **Add to Home screen / Install app**).
5. Home screen par native Android app jaisa icon ban jayega — full screen, live Screener + 3Y Chart + BSE Forthcoming Results!

## Tarika 2: Abhi Turant Same Wi-Fi Par (PC + Android)
1. Windows PC par `run_windows.bat` double-click karein.
2. Black window me `Android Wi-Fi : http://192.168.x.x:5050` link dikhega.
3. Apne Android phone (same Wi-Fi par) ke Chrome browser me wahi URL type karein.

## Tarika 3: Bina PC ke Directly Android par (Termux)
1. Android me **Termux** app install karein.
2. `pkg install python` -> `pip install -r requirements.txt` -> `python server.py`.
3. Chrome me `http://127.0.0.1:5050` open karein aur **Install App** par tap karein.
