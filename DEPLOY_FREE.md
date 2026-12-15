# SHECC Mobile & Online 1v1 — Free ($0) Setup & Deployment Guide

## 1. Free Cloud Database (Neon or Supabase Postgres)
1. Create a free project on **Neon** (https://neon.tech) or **Supabase**.
2. Copy the PostgreSQL connection string and set `SHECC_DATABASE_URL` in your server environment:
   ```text
   postgresql+psycopg://USER:PASSWORD@HOST/DBNAME?sslmode=require
   ```

## 2. Free Email OTP Setup (Gmail SMTP — $0)
1. Enable 2-Step Verification on your Google account.
2. Create an **App Password** under Google Account → Security → App Passwords.
3. Set these server environment variables:
   - `SHECC_ENV=prod`
   - `SHECC_SECRET_KEY=<long random 32+ char hex string>`
   - `SHECC_SMTP_HOST=smtp.gmail.com`
   - `SHECC_SMTP_PORT=587`
   - `SHECC_SMTP_USER=your_gmail@gmail.com`
   - `SHECC_SMTP_PASSWORD=<16-char app password>`
   - `SHECC_SMTP_FROM=your_gmail@gmail.com`

## 3. Bootstrap Your Admin Account (`ptm`)
Set these before first server boot so `"ptm"` is created with `role="admin"`:
- `SHECC_ADMIN_EMAIL=your_admin_email@gmail.com`
- `SHECC_ADMIN_PHONE=+91YOURNUMBER`
- `SHECC_ADMIN_PASSWORD=<strong password>`

All other users must pick a unique username of **5+ characters**; `"ptm"` is permanently reserved.

## 4. Deploy Backend ($0 Free Tiers — Runs 24/7 Without Your PC)
Deploy from your GitHub repo (`https://github.com/hegdepratham/SHECC`) using the root **`Dockerfile`** (`port 7860`):
- **Option A — Hugging Face Spaces (Docker, $0, no credit card):**
  1. Create a new Space → SDK = **Docker** (blank).
  2. Add all environment variables (`SHECC_ENV`, `SHECC_SECRET_KEY`, `SHECC_DATABASE_URL`, `SHECC_SMTP_*`, `SHECC_ADMIN_*`) under **Space Settings → Variables and Secrets**.
  3. Sync/push `hegdepratham/SHECC` to the Space — it builds `chess_clone`, installs Stockfish, and exposes a public `https://<user>-shecc.hf.space` URL!
- **Option B — Render Free Web Service (Docker, $0):**
  1. Connect `https://github.com/hegdepratham/SHECC` → Runtime: **Docker** → Free Plan.
  2. Paste the exact same environment variables. Render automatically binds `$PORT`.
- **Local Wi-Fi Test (Optional):**
  ```powershell
  C:\Users\hegde\AppData\Local\Python\bin\python.exe -m uvicorn server.main:app --host 0.0.0.0 --port 8000
  ```
  Then tap the server icon on the APK login screen and enter `http://<YOUR_PC_LAN_IP>:8000` (or `http://10.0.2.2:8000` on Android Emulator).

## 5. Share `SHECC_Mobile.apk` & `SHECC.exe` Free on GitHub
1. Do **not** commit `.env` or local `.db` files (already excluded in `.gitignore`).
2. Create a GitHub Release on your repository and upload:
   - `SHECC_Mobile.apk` (Android app)
   - `SHECC.exe` (Windows Desktop Studio)
