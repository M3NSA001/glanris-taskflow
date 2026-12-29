# Putting TaskFlow online, step by step

About an hour the first time. Everything here is free. Do each step yourself, so the deployment experience is genuinely yours.

## 1. Run it on your laptop (15 min)

1. Install Python 3.13 from python.org (tick "Add Python to PATH") and Git from git-scm.com.
2. Unzip this folder somewhere outside OneDrive, for example `C:\code\taskflow`.
3. Open PowerShell in the `atf-warmup` folder inside it (the one that holds `requirements.txt`). Check with `dir`: you should see `app`, `tests` and `requirements-dev.txt`. Then run:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
pytest
python seed_demo.py
uvicorn app.main:app --reload
```

   If PowerShell refuses to run `activate`, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then try again.
4. `pytest` should print `21 passed`. Then open http://localhost:8000 and log in as `judge@glanris.app` / `Judge-2027`, or sign up yourself.
5. Stop the server with Ctrl+C. Delete `taskflow.db` so you don't upload test data.

## 2. Put the code on GitHub (10 min)

1. On github.com, create a **public** repository called `glanris-taskflow` (no README, since you have one).
2. In PowerShell, in the project folder:

```powershell
git init
git add .
git commit -m "TaskFlow warmup app"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/glanris-taskflow.git
git push -u origin main
```

3. Open the repository's **Actions** tab. The "tests" run should go green within a few minutes.

## 3. Create the database on Neon (5 min)

1. Sign up at neon.tech (free plan) and create a project, region closest to Europe or Africa.
2. Copy the connection string. It looks like `postgresql://user:password@ep-....neon.tech/neondb?sslmode=require`.
3. Keep it private. Never paste it into the code or the README.

## 4. Deploy on Render (15 min)

1. Sign up at render.com with your GitHub account.
2. Choose **New → Blueprint**, pick `glanris-taskflow`, and Render reads `render.yaml`.
3. When asked for `DATABASE_URL`, paste the Neon string. Leave `AI_API_KEY` empty for now.
4. Click **Apply**. After the build, Render gives you a link like `https://glanris-taskflow.onrender.com`.
5. Open it, sign up, add a list and an item, then open the link on your phone and check the same list shows.

## 5. Create the judges' account (5 min)

In PowerShell on your laptop, point the seed script at the live database:

```powershell
$env:DATABASE_URL = "PASTE-THE-NEON-STRING"
python seed_demo.py
Remove-Item Env:DATABASE_URL
```

Log in on the live site as `judge@glanris.app` to check. If you change the password, use `$env:DEMO_PASSWORD` before running the script and update the README.

## 6. Turn on the AI helper (optional, 5 min)

1. Go to aistudio.google.com/apikey, sign in with your Google account and create an API key.
2. In Render, open the service, go to **Environment**, add `AI_API_KEY` with the key, and save. Render redeploys.
3. Open any item's **⋯** details and press **✨ Break into steps**.

## 7. Finish the README and submit

1. Put the live link and the repository link at the top of `README.md`, then commit and push.
2. When the warmup opens on the ATF platform, submit the public repository link and the live link.
3. The free Render plan sleeps after 15 minutes idle. Open the link once before judging starts, and keep the judge account as it is.

## If something goes wrong

- **Build fails on Render:** open the build log; the last red lines name the problem.
- **"Internal Server Error" on sign-up:** usually a wrong `DATABASE_URL`. Copy it again from Neon.
- **Tests fail on GitHub:** open the failed run in the Actions tab and read the first error.
