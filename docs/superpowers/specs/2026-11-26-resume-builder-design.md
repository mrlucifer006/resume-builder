# Resume Builder — design

Date: 2026-11-26
Status: draft, awaiting approval
Final location: `Personal Project/resume-builder/docs/superpowers/specs/2026-11-26-resume-builder-design.md`

## Intent
Sanjai built a resume pipeline for himself inside `biosite/automation/`. It does LaTeX resume generation, JD tailoring
with an LLM, ATS scoring, and watching certificates and projects. He wants to give the resume part to friends and classmates
as an installable app. Each friend installs it on their own laptop (Windows or Linux), and it starts on boot.
They open `http://localhost:2006` in a browser.

## Goals
- A standalone project at `/run/media/lucifer006/The Fool/Personal Project/resume-builder/`, with its own git repo.
- A first-run setup wizard in the browser:
  1. **Requirements:** check for the LaTeX engine (Tectonic) and the Python packages, and install whatever is missing.
     Ollama is checked only if the user picks it.
  2. **Resume:** the user uploads a PDF. The app extracts the text and the LLM turns it into a structured profile
     (contact, summary, education, skills, experience, projects, leadership, achievements). The user reviews and edits it in a form.
  3. **Certificates folder:** the user is told to put all their certificates in one folder, then picks or types its path.
  4. **Projects folder:** the user is told that each sub-folder there is one project that should appear on the resume,
     then picks or types its path.
  5. **AI engine:** either local Ollama (model dropdown from `/api/tags`, with a one-click pull of a suggested model),
     or a cloud provider with an API key. The key is verified with a test call before it is saved.
- After setup, it works like the existing tool:
  - Paste company, role and JD to get a tailored PDF + .tex + ATS report.
  - A master resume is kept up to date.
  - New certificates or project folders are detected, added to the profile and the master resume is rebuilt.
- Settings page to change any wizard answer later, re-import resume, toggle which projects/certs appear.
- `install.sh` / `install.bat` (install + autostart), `run.sh` / `run.bat` (start manually), `uninstall.sh` / `uninstall.bat`.
- Default port 2006, overridable (`RB_PORT` env var or settings).

## Non-goals
- No portfolio website, no Firebase, no deploy.
- No macOS-specific work (run.sh will likely work; autostart not targeted).
- No accounts, multi-user, or cloud sync. One user per install.
- No PyInstaller single-file build for now (possible later add-on).

## Anti-goals
- **Must not alter anything on Sanjai's laptop**: biosite stays untouched. Dev/testing must not register autostart,
  install system packages, or write outside the project folder and the scratchpad. All tests run with `RB_HOME` pointed
  at a temp dir.
- Never invent skills, metrics or experience. Keep the existing fact guard.
- Never send the API key or resume anywhere except the provider the user chose.
- The server is never exposed beyond localhost.

## Constraints
- The friends' machines are unknown. They might have no Python, no LaTeX and no Ollama.
- The app uses Python 3.10+ only, with dependencies in a venv inside the app folder:
  - `jinja2`
  - `pypdf`, which replaces `pdftotext`/`pdfinfo` because those aren't available on Windows
  - Nothing else. HTTP calls use stdlib `urllib`.
- No `fcntl` (Windows). Use a cross-platform lock (lock file + `os.open(O_CREAT|O_EXCL)` with stale-PID check).
- Paths with spaces, both on Windows and on Sanjai's drive (`The Fool`).

## Approaches (picked: A)
- **A. Standalone Python app reusing biosite's resume modules** (picked). Copies `latex`, `tailor`, `ats`, `keywords`,
  `certs`, `project_ingest`, `ollama_client`, template and UI, rewired to a per-user profile JSON. The browser UI runs
  on stdlib `http.server`. Trade-off: friends need Python. The installer fetches Python if it's missing.
- B. PyInstaller one-file build: no Python needed, but it needs a separate build per OS (on a Windows machine) and is harder to debug.
  It can be added on top of A later.
- C. Electron/Tauri desktop app: a full UI rewrite plus a Node/Rust toolchain for the same features. Rejected.

## Design

### Layout
```
resume-builder/
  install.sh  install.bat  run.sh  run.bat  uninstall.sh  uninstall.bat
  requirements.txt            # jinja2, pypdf
  README.md                   # friend-facing install guide
  resume_builder/
    __main__.py               # python -m resume_builder [serve|tailor|master|ats]
    paths.py                  # per-OS data dir, RB_HOME override
    settings.py               # load/save settings.json (atomic)
    profile.py                # profile.json + certs + projects -> one dict
    llm/__init__.py           # provider registry: get_client(settings)
    llm/ollama.py  llm/openai_compat.py  llm/anthropic.py  llm/gemini.py
    resume_import.py          # PDF -> text (pypdf) -> LLM -> profile JSON
    requirements_check.py     # detect/install tectonic, ollama, model pull
    latex.py tailor.py ats.py keywords.py certs.py projects.py   # ported from biosite
    watcher.py                # background thread inside the server
    server.py                 # http.server, binds 127.0.0.1:2006
    templates/resume.tex.j2
    static/index.html         # wizard + main app (single page, vanilla JS)
  tests/
```

### Data location (my call)
- Linux: `~/.local/share/resume-builder/`
- Windows: `%APPDATA%\ResumeBuilder\`
- The `RB_HOME` env var overrides it, for tests and dev.

Contents:
- `settings.json`: folders, port, LLM provider, model and key. File mode 600 on Linux.
- `profile.json`
- `projects.json`: ingested projects with an include/exclude flag.
- `watch_state.json`
- `bin/tectonic[.exe]`
- `logs/`

Generated resumes go to `~/Documents/Resume Builder/`:
- `Master/RESUME.pdf`
- `Tailored/<Company>_<Role>_<date>/`

The output folder can be changed in settings.

### LLM providers (my call)
All providers share one interface, `generate_json(prompt, system) -> dict | None` and `check() -> (ok, message)`.
- **Ollama:** `localhost:11434`, user-chosen model.
- **OpenAI-compatible:** OpenAI, Groq, OpenRouter and any custom base URL. Base URL and model are editable.
- **Anthropic:** Messages API.
- **Google Gemini.**
- **None:** keyword-only mode, which already exists as the fallback. Resume import then falls back to a manual form, with the extracted text shown beside it.

### Requirements installer (wizard step 1)
- **Python packages:** installed by the install script, because the wizard can't run without them. The wizard only shows their status.
- **Tectonic:** if it's missing from PATH and from `bin/`, download the official release archive for the OS and architecture from GitHub
  into `bin/`. The UI shows progress.
- **Ollama (only if chosen):** if it's missing, the wizard can't install it silently with admin rights, so it does this instead:
  - **Windows:** runs `winget install Ollama.Ollama` if winget is present. Otherwise it opens the download page.
  - **Linux:** shows the official one-line install command for the user to run, because it needs sudo.

  After that it re-checks. A "Pull model" button streams `/api/pull` progress. The suggested model is small, e.g. `qwen3.5:4b`.

### install.sh / install.bat
1. **Find Python 3.10+.** If it's missing:
   - **Windows:** use `winget install Python.Python.3.12` (user scope). If there is no winget, print the python.org link and stop.
   - **Linux:** detect apt, dnf or pacman, then ask before running it with sudo.
2. Create `.venv` in the app folder and `pip install -r requirements.txt`.
3. **Register autostart:**
   - **Linux:** a systemd user unit `resume-builder.service`, then `enable --now`. If there is no systemd user session, fall back to an
     XDG autostart `.desktop` file.
   - **Windows:** a `ResumeBuilder.vbs` in the Startup folder, which runs `.venv\Scripts\pythonw.exe -m resume_builder serve` with no console window.
4. Start the app and open `http://localhost:2006`.

`run.*` starts the server in the foreground (or reuses a running one) and opens the browser. `uninstall.*` removes the autostart
entry. It asks before deleting the data dir.

### Watcher
- A thread inside the server polls the certificate and project folders every 60 s, using the same snapshot/settle logic as biosite.
  It doesn't need inotify.
- **New certificate:** added to the profile and the master resume is rebuilt.
- **New project folder:** described (README + file types + LLM) and added with `include: true`, then the master is rebuilt.
- The UI shows a "new items" notice so the user can review them.
- Certificates can be png/jpg/jpeg/webp/**pdf** (my call: friends often get PDF certificates). The title comes from the filename,
  and the user can edit it in the UI.

### Server and security
- Binds only to `127.0.0.1`, with a Host-header check as in biosite.
- If the port is busy and it's our own app (`/api/health`), do nothing. Otherwise show a clear error.
- The API key is never returned to the browser in full, only masked.

### Wizard gating
Until setup is complete, `/` shows the wizard. Steps 2, 3 and 5 are required, and step 4 can be skipped.

## Biosite interaction (my call)
Creating `resume-builder/` in `Personal Project/` will be picked up by biosite's watcher. It will be added to the
portfolio and deployed. To honour "don't alter anything", biosite is left as is, so the new folder will appear on the portfolio.
Adding it to biosite's ignore list instead takes a one-word change in `biosite/automation/config.py`.

## Testing (left to builder, with constraints)
- Port the existing unit tests, plus tests for: settings/paths with `RB_HOME`, every LLM provider against a fake local HTTP server,
  resume import with a fixture PDF, the cross-platform lock, and the wizard API.
- Do a manual end-to-end run on this laptop with `RB_HOME` in the scratchpad and port 2006:
  1. Import Sanjai's RESUME.pdf.
  2. Point the app at a copy of a few certificates.
  3. Tailor against the fixture JD.

  The run must not touch autostart or any system packages.
- install.bat can't be run here. Review it carefully and keep it simple. A test checklist for a friend's Windows laptop goes in README.

## Left to the builder
UI look (plain, clean, light/dark), exact LLM prompts for resume import, Tectonic release version pin, module-level refactor details.

## Addendum (2026-11-26): company web research
The user asked for the app to search the web for the company and tailor the resume to it.
- Keyless search uses DuckDuckGo HTML, the Wikipedia summary and the top pages. An LLM summary is used when one is available.
- The result feeds the existing "about company" input.
- Company tech never becomes a user skill.
- It is on by default and can be switched off per run.
- Only the company name and role leave the machine.

See plan Task 4b.
