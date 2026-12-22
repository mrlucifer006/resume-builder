# Resume Builder

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![LaTeX](https://img.shields.io/badge/LaTeX-Tectonic-008080?logo=latex&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Linux-lightgrey)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A private, local-first LaTeX resume builder, job-description tailor, and ATS scorer that runs in your browser at `http://localhost:2006`.

## What it does

- **First-run setup wizard** checks your tools, imports your existing PDF resume into an editable profile, and links your certificates and projects folders.
- **Master resume** builds a clean LaTeX PDF (`Master/RESUME.pdf`), aiming for one page, and rebuilds it when you add a certificate or project folder while the app is running.
- **Tailor for each job**: paste a company name, role, and job description to generate a tailored PDF + `.tex` file + ATS score report (with missing keywords highlighted).
- **Company web research** (optional, on by default): looks up the company on DuckDuckGo and Wikipedia so tailoring emphasizes the parts of *your* background that match what the company builds and values.
- **Fact guard**: rejects AI-written bullets that contain numbers or known skills missing from your profile. It can't catch everything, so read each resume before you send it.

## Tech stack

Python standard-library web server, Jinja2 templates, pypdf for PDF import, Tectonic for LaTeX, and a single-page HTML front end. AI calls go through small adapters for Ollama, OpenAI-compatible APIs, Anthropic and Gemini.

## Project structure

```text
resume_builder/
├── server.py            # localhost web server and API
├── static/index.html    # browser UI and setup wizard
├── resume_import.py     # reads an existing PDF resume
├── tailor.py, ats.py    # job tailoring, fact guard, ATS estimate
├── research.py          # optional company lookup
├── latex.py             # template rendering and Tectonic
├── watcher.py           # picks up new certificates and projects
└── llm/                 # AI provider adapters
tests/                   # unittest suite
```

---

## Requirements

- **OS:** Windows 10/11 or Linux
- **Python:** 3.10 or newer (the installer helps install it if missing)
- **LaTeX compiler:** **Tectonic** (no need to install TeX Live—Step 1 of the browser wizard downloads Tectonic for you automatically)
- **AI engine (pick one):**
  - **Ollama** (free, runs locally on your laptop—suggested model: `qwen3.5:4b`), **or**
  - A cloud API key (**OpenAI**, **Groq**, **OpenRouter**, **Anthropic**, **Google Gemini**, or any **OpenAI-compatible** endpoint), **or**
  - **None (Keyword-only mode)** — needs no AI. After Tectonic is installed it can work offline if you turn off company research.

---

## Install on Windows

1. Download or clone this `resume-builder` folder onto your laptop (for example, `C:\Users\YourName\resume-builder`).
2. Open that folder in File Explorer and double-click **`install.bat`** (or run `install.bat` in Command Prompt).
3. If Python 3.10+ is missing:
   - If `winget` is available, `install.bat` installs Python 3.12 for your user account and asks you to close the window, open a new terminal, and run `install.bat` again so Windows updates your `PATH`.
   - If `winget` is not available, install Python 3.12 from [python.org/downloads](https://www.python.org/downloads/) (check **"Add python.exe to PATH"**) and run `install.bat` again.
4. `install.bat` creates a local `.venv` inside the app folder, installs `jinja2` and `pypdf`, adds a hidden startup entry (`ResumeBuilder.vbs` in your Windows Startup folder), starts the server, and opens `http://localhost:2006` in your browser.

To launch it manually anytime later, double-click **`run.bat`**.

---

## Install on Linux

1. Open a terminal inside the `resume-builder` folder:
   ```bash
   cd "/path/to/resume-builder"
   ```
2. Run the installer:
   ```bash
   ./install.sh
   ```
   Useful flags:
   - `--no-autostart` — skip registering systemd/XDG autostart
   - `--no-open` — do not open a browser automatically
   - `--port N` — run on a custom port instead of `2006`
3. If Python 3.10+ is missing, `install.sh` detects `apt`, `dnf`, or `pacman`, prints the install command, and asks `[y/N]` before running `sudo`.
4. `install.sh` creates `.venv`, installs `jinja2` and `pypdf`, registers autostart (via `systemctl --user` if available, otherwise `~/.config/autostart/resume-builder.desktop`), starts the app, and opens `http://localhost:2006`.

To launch it manually anytime later:
```bash
./run.sh
```

---

## First-Run Wizard Walkthrough

The first time you open `http://localhost:2006`, a 6-step setup wizard walks you through everything:

1. **Requirements**
   Checks Python, installed packages, and **Tectonic** (the LaTeX PDF compiler). Click **Install Tectonic** if it shows missing. (If you choose Ollama in Step 2, you can jump back here to check/install Ollama.)
2. **AI engine**
   Pick **Ollama (local)**, a cloud provider (**OpenAI**, **Groq**, **OpenRouter**, **Anthropic**, **Google Gemini**, **Custom**), or **None (Keyword-only mode)**.
   - For **Ollama**: choose an installed model or click **Pull suggested model** (`qwen3.5:4b`).
   - For cloud providers: paste your API key and click **Test** to verify it works.
3. **Your resume**
   Drop or upload your existing PDF resume (up to 10 MB) to auto-fill your profile, then review and edit every section (contact info, summary, education, skills, experience, projects, leadership, achievements). If you have no PDF or use Keyword-only mode, you can fill the form manually.
4. **Certificates folder**
   Put all your certificates (`.png`, `.jpg`, `.jpeg`, `.webp`, or `.pdf`) in one folder and paste its path, then click **Check**. Any new certificates you add to this folder later are picked up automatically.
5. **Projects folder** *(optional — you can click Skip)*
   Create one parent folder containing one sub-folder per project you want on your resume (having a `README` in each project helps). Paste the parent folder path, click **Check**, and toggle which projects to include. New project folders added later are picked up automatically.
6. **Finish**
   Review your summary, optionally change the output folder where resumes are saved, and click **Build my resume** to generate your initial `Master/RESUME.pdf`.

---

## Company Web Research

On the **Tailor** tab, **Research the company on the web** is checked by default:
- Click **Research now** (or simply tailor) to look up the company via DuckDuckGo search, Wikipedia summary, and the top public pages (job-board pages that block bots like LinkedIn, Glassdoor, and Indeed are skipped).
- Results are summarized and cached locally for 7 days, and placed in the editable **About the company** box.
- **Strict fact guard:** research only gives the AI context for phrasing. Bullets that name known skills you don't have are rejected.
- You can uncheck **Research the company on the web** on any run if you want to skip web lookup or write your own notes.

---

## Where Files Live

- **App folder** (where you placed `resume-builder/`): scripts, source code, and `.venv/`.
- **Settings, profile, and local tools** (override location with the `RB_HOME` environment variable):
  - **Windows:** `%APPDATA%\ResumeBuilder\`
  - **Linux:** `~/.local/share/resume-builder/`
  - Contains: `settings.json` (permissions `600` on Linux), `profile.json`, `projects.json`, `watch_state.json`, `research/` cache, `bin/tectonic` (or `tectonic.exe`), and `logs/server.log`.
- **Generated resumes** (changeable in **Settings**):
  - **Windows:** `%USERPROFILE%\Documents\Resume Builder\`
  - **Linux:** `~/Documents/Resume Builder/`
  - `Master/RESUME.pdf` — your always-up-to-date master resume
  - `Tailored/<Company>_<Role>_<YYYY-MM-DD>/` — `resume.pdf`, `resume.tex`, `jd.txt`, `ats_report.json`, and `research.json` (when web research was used)
- **Autostart entry:**
  - **Windows:** `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ResumeBuilder.vbs`
  - **Linux:** `~/.config/systemd/user/resume-builder.service` (or `~/.config/autostart/resume-builder.desktop`)

---

## Changing AI Engine or API Key

1. Open `http://localhost:2006` and click the **Settings** tab.
2. Under **AI Engine**, pick a different provider, update the model or base URL if needed, and paste your new API key.
3. Click **Test** to confirm it responds, then save your settings.

API keys are stored only in `settings.json` on your computer and are shown masked in the browser.

---

## Privacy

- The server binds strictly to `127.0.0.1` (localhost only) and is never exposed to the network.
- **Resume text & job descriptions:** sent *only* to the AI provider you chose. If you pick **Ollama (local)** or **None (Keyword-only mode)**, your resume never leaves your laptop.
- **Company web research:** only the **company name** is sent to DuckDuckGo and Wikipedia, and the app then downloads a few of the top public pages. Your name, resume, profile, and API keys are never sent.

---

## Uninstall

- **Windows:** double-click **`uninstall.bat`**
- **Linux:** run `./uninstall.sh`

The uninstaller:
1. Removes the autostart entry.
2. Stops the background Resume Builder server.
3. Asks `Delete your saved settings and profile? [y/N]` before removing the data directory.
4. **Never deletes** your generated resumes in `Documents/Resume Builder`.

After uninstalling, you can delete the `resume-builder` app folder itself if you no longer need it.

---

## Troubleshooting

- **Port 2006 is in use by another program**
  - If you already ran Setup, change the port in **Settings** and restart the app.
  - On Linux, you can reinstall with `./install.sh --port 2010`, or start with `RB_PORT=2010 ./run.sh`.
  - On Windows, run `set RB_PORT=2010` in Command Prompt and then run `run.bat` (or set `RB_PORT` in User Environment Variables).
- **No LaTeX installed**
  You do not need TeX Live or MiKTeX. Open the **Requirements** step (Wizard Step 1 or **Settings**) and click **Install Tectonic** to download Tectonic into your local data folder.
- **Ollama is not running**
  Start the Ollama app (or run `ollama serve` in a terminal), then click **Re-check** in the browser. If no models appear in the dropdown, click **Pull suggested model** (`qwen3.5:4b`) or run `ollama pull qwen3.5:4b`.
- **`python3-venv` missing on Debian / Ubuntu**
  `install.sh` automatically falls back to creating the virtual environment with `--without-pip` and bootstrapping `pip.pyz`. If both methods fail (for example, without internet access), install the system package and re-run:
  ```bash
  sudo apt update && sudo apt install -y python3-venv
  ./install.sh
  ```

---

## Windows Test Checklist

Use this checklist when testing on a fresh Windows 10/11 laptop:

- [ ] **Path with spaces:** place the `resume-builder` folder in a path containing spaces (e.g. `C:\Users\Tester\My Apps\resume-builder`) before running `install.bat`.
- [ ] **Fresh Python install (if Python is absent):** run `install.bat`, confirm `winget` installs Python 3.12, close the terminal, open a new one, and run `install.bat` again.
- [ ] **Install completes cleanly:** `.venv` is created, `jinja2` and `pypdf` install with no errors, `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ResumeBuilder.vbs` is created, and the browser opens `http://localhost:2006`.
- [ ] **Wizard Step 1 (Requirements):** click **Install Tectonic** and confirm it downloads `tectonic.exe` into `%APPDATA%\ResumeBuilder\bin\` and turns green.
- [ ] **Wizard Step 2 (AI engine):** test either Ollama (install via winget button if missing, pull `qwen3.5:4b`) or a cloud API key with **Test**, or **None**.
- [ ] **Wizard Steps 3–6:** upload a sample PDF resume, point Step 4 to a folder of test certificates (`.png`/`.pdf`), point Step 5 to a test projects folder (or skip), and click **Build my resume** in Step 6. Confirm `%USERPROFILE%\Documents\Resume Builder\Master\RESUME.pdf` opens and looks right.
- [ ] **Tailor + Research:** in the **Tailor** tab, enter a company, role, and job description with **Research the company on the web** checked; confirm tailored PDF, `.tex`, and ATS score appear under `%USERPROFILE%\Documents\Resume Builder\Tailored\`.
- [ ] **`run.bat` reuse & restart:** close the browser tab and run `run.bat`—confirm it opens `http://localhost:2006` without starting a duplicate server. Stop `pythonw.exe`, run `run.bat` again, and confirm the server restarts hidden (no console window) and opens the browser.
- [ ] **Autostart on sign-in:** sign out and sign back in (or reboot), wait a few seconds, and confirm `http://localhost:2006` answers without manually running `run.bat`.
- [ ] **`uninstall.bat`:** run `uninstall.bat`, confirm `ResumeBuilder.vbs` is deleted, `pythonw.exe` stops, the prompt asks before removing `%APPDATA%\ResumeBuilder`, and `%USERPROFILE%\Documents\Resume Builder` is untouched.

---

## Tests

```bash
python -m unittest discover -s tests
```

Run it with the Python from `.venv`. The server tests are slow, so the full suite takes several minutes.

## License

[MIT](LICENSE)
