# Resume Builder Implementation Plan

> **For agentic workers:** Implemented phase by phase by the `agy` CLI (user's choice), reviewed by Claude after each phase. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Build an installable, generic, localhost resume builder (port 2006) for friends and classmates. A setup wizard collects the user's resume, certificates folder, projects folder and LLM choice, and installs any missing requirements. After setup it tailors LaTeX resumes to job descriptions and scores them for ATS.

**Architecture:** A Python package `resume_builder/`, ported from `reference_biosite/` (read-only copies of Sanjai's working biosite modules). Every hard-coded personal detail and path is replaced by per-user `settings.json` and `profile.json` files in a per-OS data dir. A stdlib `http.server` serves one HTML page (wizard + app). A background thread watches the two folders. Shell and batch scripts install the app, register autostart and start it.

**Tech Stack:** Python ≥3.10, jinja2, pypdf, stdlib (`urllib`, `http.server`, `unittest`), Tectonic (LaTeX), optional Ollama / cloud LLM APIs.

**Spec:** `docs/superpowers/specs/2026-11-26-resume-builder-design.md`

## Global Constraints
- Repo root: `/run/media/lucifer006/The Fool/Personal Project/resume-builder/`. The path contains spaces, so always quote it.
- Never modify anything outside this repo. `biosite/` is off limits. `reference_biosite/` is read-only source material and is deleted in Task 8.
- Runtime dependencies are `jinja2` and `pypdf` only (`requirements.txt`). Everything else comes from the stdlib. No `fcntl`, no `pdftotext`/`pdfinfo`. It must run on Windows and Linux.
- Default port `2006`. Bind host `127.0.0.1` only. `RB_PORT` env var overrides the port, and `settings.json` `port` overrides the default.
- The data dir is `RB_HOME` if set. Otherwise `~/.local/share/resume-builder` on Linux/macOS, or `%APPDATA%\ResumeBuilder` on Windows.
- The default output dir is `~/Documents/Resume Builder`. The master resume goes in `Master/RESUME.pdf` and tailored ones in `Tailored/<Company>_<Role>_<YYYY-MM-DD>/`.
- Tests: `python3 -m unittest discover -s tests -v`. Every test sets `RB_HOME` to a `tempfile.TemporaryDirectory()`. No test touches the network (use a local fake HTTP server), the real home dir, autostart or system packages.
- No personal data in code: no "Sanjai", no KPRIET, no biosite paths, no Firebase.
- Never invent skills, metrics or experience. Keep the fact guard from `reference_biosite/tailor.py`.
- The API key is written only to `settings.json` (chmod 600 on POSIX). The server returns it only masked (`sk-…abcd`).

## Review Focus
1. **Scanned or image-only resume PDF:** pypdf returns little or no text. Import must not crash. It returns an empty profile with `warning: "no_text"` and the wizard shows the manual form. Test: `test_import_no_text_pdf` (Task 3).
2. **LLM returns junk, wrong types or times out during import:** the profile is normalized to the schema (missing lists become `[]`, strings are stripped, non-dicts are dropped). Test: `test_normalize_profile_junk` (Task 3).
3. **Folder path is missing or the drive is unplugged:** the watcher and profile load treat it as empty and log once. They don't crash or wipe state. Test: `test_watcher_missing_folder_keeps_state` (Task 5).
4. **Port 2006 is already in use:** if `/api/health` on that port answers `{"app":"resume-builder"}`, `serve` exits 0 and prints the URL. Otherwise it exits non-zero with the message `Port 2006 is in use by another program. Set RB_PORT to use a different port.` Test: `test_port_busy_other_program` (Task 6).
5. **Paths and filenames with spaces or non-ASCII characters** (certificate `Python – Café.pdf`, company `"R&D / AI"`): output folder names are sanitized to `[A-Za-z0-9_-]` and LaTeX is escaped. Test: `test_output_dir_sanitized` (Task 4).

---

### Task 1: Package skeleton, paths, settings, ported pure modules

**Files:**
- Create:
  - `resume_builder/__init__.py` (`__version__ = "0.1.0"`)
  - `resume_builder/__main__.py`
  - `resume_builder/paths.py`
  - `resume_builder/settings.py`
  - `resume_builder/keywords.py` (copy of reference, unchanged)
  - `resume_builder/certs.py`
  - `resume_builder/latex.py`
  - `resume_builder/templates/resume.tex.j2`
  - `requirements.txt`
  - `.gitignore` (`.venv/`, `__pycache__/`, `*.pyc`, `build/`)
- Test:
  - `tests/__init__.py`
  - `tests/helpers.py` (a `TempHome` context manager that sets and restores `RB_HOME`)
  - `tests/test_paths_settings.py`
  - `tests/test_keywords.py` (ported)
  - `tests/test_certs.py`
  - `tests/test_latex.py`

**Interfaces (produces):**
- `paths.data_dir() -> Path` (created if missing)
- `paths.settings_file()`, `paths.profile_file()`, `paths.projects_file()`, `paths.watch_state_file()`, `paths.bin_dir()`, `paths.log_dir()`, `paths.default_output_dir() -> Path`
- `settings.DEFAULTS: dict`, which is:
  `{"setup_complete": False, "port": 2006, "cert_dir": "", "projects_dir": "", "output_dir": "", "llm": {"provider": "none", "model": "", "api_key": "", "base_url": ""}}`
- `settings.load() -> dict`: deep-merged with DEFAULTS.
- `settings.save(d: dict) -> None`: atomic tmp + `os.replace`, chmod 600 on POSIX.
- `settings.masked(d) -> dict`: a copy with the api_key masked.
- `settings.port() -> int`: precedence is RB_PORT, then settings, then 2006.
- `settings.output_dir() -> Path`
- `certs.CERT_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".pdf"}`
- `certs.list_certs(cert_dir: Path) -> list[dict{"file": str (relative path), "title": str, "year": str}]`: recursive, sorted by year desc then title.
- `certs.cert_title(filename, overrides=None) -> str` and `certs.cert_priority(title) -> int`, as in the reference.
- `latex.latex_escape(s)`, `latex.render_tex(context) -> str`, `latex.compile_pdf(tex: str, out_dir: Path, name="resume") -> Path`, `latex.page_count(pdf) -> int | None` (via pypdf), `latex.tectonic_bin() -> str | None` (search PATH, then `paths.bin_dir()`, for `tectonic`/`tectonic.exe`)
- `latex.build_context(profile: dict, tailored: dict | None = None, compact=False, max_projects=6, bullets_per_project=2, max_certs=10) -> dict`: reads the profile schema below. Must not hard-code any name default.

**Profile schema** (owned by Task 3, used by Tasks 1, 3, 4):
```
{"contact": {"name","headline","email","phone","location","linkedin","github","website"},
 "summary": str,
 "education": [{"institution","location","degree","period","score"}],
 "skills": [{"name","group"}],
 "experience": [{"company","role","period","bullets":[str],"tech":[str]}],
 "projects": [{"title","description","bullets":[str],"tech_stack":[str],"url","featured":bool,"include":bool,"source":"resume"|"folder","folder":str}],
 "leadership": [{"title","role","period","bullets":[str]}],
 "achievements": [str],
 "certificates": [{"file","title","year"}],            # filled at load time, not stored
 "certificate_titles": {file: title}, "hidden_certificates": [file]}
```

The template keeps the reference's sections. Rename the Patent section to "Achievements" (render `achievements` as bullets), and add `contact.website` to the header line.

- [ ] **Step 1: Write failing tests**
  - `test_data_dir_respects_rb_home`: `data_dir()` equals `Path(RB_HOME)`.
  - `test_settings_roundtrip_and_defaults`: load on an empty dir returns `DEFAULTS`; after save + load, `llm.provider` survives and `port == 2006`.
  - `test_settings_file_mode_600` (skip on Windows).
  - `test_masked_hides_key`: `api_key="sk-abcdefgh1234"` → `"sk-…1234"`. An empty key stays `""`.
  - `test_port_env_override`: `RB_PORT=3010` → `3010`.
  - `test_list_certs_recursive_with_pdf`: a temp dir with `2024/AWS Cloud_page-0001.png`, `Python – Café.pdf`, `notes.txt` → two certs, and the titles contain no `_page-0001` or extension.
  - `test_build_context_no_default_name`: an empty profile → `contact.name == ""`.
  - `test_latex_escape_specials`: `&%$#_{}~^\` all escaped.
  - Port the reference `test_keywords.py` assertions.
- [ ] **Step 2:** Run `python3 -m unittest discover -s tests -v`. Expected: the new tests fail with ImportError.
- [ ] **Step 3: Implement the files listed above**, porting from `reference_biosite/`. `__main__.py` has an argparse with subcommands `serve`, `master`, `tailor`, `ats`. Stub them until later tasks.
- [ ] **Step 4:** Run the tests. Expected: all pass.
- [ ] **Step 5:** Commit `feat: package skeleton, settings, certs, latex`.

### Task 2: LLM providers

**Files:**
- Create: `resume_builder/llm/__init__.py`, `llm/base.py`, `llm/ollama.py`, `llm/openai_compat.py`, `llm/anthropic.py`, `llm/gemini.py`
- Test: `tests/test_llm.py` (uses `tests/fake_server.py`, a threaded `http.server` that records requests and returns canned JSON)

**Interfaces (produces):**
- `class LLMClient` with:
  - `generate_json(prompt: str, system: str, timeout: int = 180) -> dict | None`, which never raises and returns None on any failure
  - `check() -> tuple[bool, str]`
  - `name: str`
- `llm.get_client(llm_settings: dict) -> LLMClient | None`: returns None for provider `"none"`.
- `llm.PROVIDERS`: a mapping from provider id to label, default base_url and suggested model:
  - `ollama`: `http://localhost:11434`, `qwen3.5:4b`
  - `openai`: `https://api.openai.com/v1`, `gpt-4.1-mini`
  - `groq`: `https://api.groq.com/openai/v1`, `llama-3.3-70b-versatile`
  - `openrouter`: `https://openrouter.ai/api/v1`, `openai/gpt-4.1-mini`
  - `custom`: OpenAI-compatible, user-provided base URL
  - `anthropic`: `https://api.anthropic.com`, `claude-haiku-4-5`
  - `gemini`: `https://generativelanguage.googleapis.com`, `gemini-2.5-flash`
- `ollama.list_models(base_url) -> list[str]`
- `ollama.pull(base_url, model, on_progress: Callable[[dict], None]) -> bool`: streams `/api/pull` NDJSON.

Wire formats:
- **Ollama:** `/api/generate`, `format:"json"`, `stream:false`, `think:false`, as in the reference.
- **OpenAI-compatible:** `POST {base}/chat/completions` with `Authorization: Bearer`, `response_format:{"type":"json_object"}`. Read `choices[0].message.content`.
- **Anthropic:** `POST {base}/v1/messages` with headers `x-api-key` and `anthropic-version: 2023-06-01`, `max_tokens: 4096`, and `system`. Read `content[0].text`.
- **Gemini:** `POST {base}/v1beta/models/{model}:generateContent?key=…` with `generationConfig.responseMimeType: "application/json"`. Read `candidates[0].content.parts[0].text`.

All providers clean `<think>` blocks and code fences before `json.loads`, using the reference `_clean_json_response`. `check()` makes one tiny `generate_json` call: `{"ok": true}`.

- [ ] **Step 1: Write failing tests.** Run each provider against the fake server and assert:
  - the request path and auth header
  - that the returned dict is parsed
  - HTTP 500 → None
  - a fenced ```` ```json {...}``` ```` → parsed
  - `get_client({"provider":"none"}) is None`
  - `check()` returns `(False, msg)` with "401" in msg on a 401
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3: Implement**, using `urllib.request` only.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: pluggable LLM providers`.

### Task 3: Profile store, resume import, project folders

**Files:**
- Create: `resume_builder/profile.py`, `resume_builder/resume_import.py`, `resume_builder/projects.py` (ported from `project_ingest.py`)
- Test: `tests/test_profile_import.py`, plus a fixture PDF built at test time with tectonic if available, otherwise a checked-in `tests/fixtures/sample_resume.pdf`, generated once by Claude during review

**Interfaces (produces):**
- `profile.empty_profile() -> dict` (the schema with blank values)
- `profile.normalize(raw: Any) -> dict`
- `profile.load_stored() -> dict`
- `profile.save(p: dict) -> None`, which is atomic
- `profile.load_full(settings: dict) -> dict`, which does three things:
  - merges included folder projects from `projects.json`, deduplicated by lowercase title
  - attaches `certificates` from `certs.list_certs(cert_dir)`, minus hidden ones, with title overrides applied
  - returns an empty `certificates` list if `cert_dir` is unset or missing
- `resume_import.extract_text(pdf_path: Path) -> str`, using pypdf
- `resume_import.import_resume(pdf_path: Path, client: LLMClient | None) -> dict`, which returns `{"profile": dict, "raw_text": str, "warning": str | None}`
  - `warning` is `"no_text"` if fewer than 50 chars were extracted, or `"no_llm"` if the client is None or failed. The profile is then `empty_profile()`, with `contact.email`, `phone`, `linkedin` and `github` filled by regex from the raw text.
  - The system prompt says: extract only what is written, never invent, return JSON matching the schema keys.
- `projects.scan(projects_dir: Path) -> list[str]`: the names of immediate subfolders, skipping dot-folders and `node_modules`, `venv` and `.venv`.
- `projects.describe(folder: Path, client: LLMClient | None) -> dict`: a project dict with `source:"folder"`, `include:True` and `folder:<name>`.
- `projects.load() -> list[dict]` and `projects.save(list) -> None`, via `paths.projects_file()`.

- [ ] **Step 1: Write failing tests**
  - `test_normalize_profile_junk`: `normalize({"skills": "Python", "projects": [1, {"title": " X "}], "contact": None})` → `skills == []`, `projects[0]["title"] == "X"`, `contact` has every key.
  - `test_import_no_text_pdf`: a blank-page PDF → `warning == "no_text"`, no exception.
  - `test_import_no_llm_regex_contact`: the fixture PDF with client None → `warning == "no_llm"` and email extracted.
  - `test_import_with_fake_llm`: a fake client returning a canned dict → the profile equals the normalized canned dict.
  - `test_load_full_merges_folder_projects_and_certs`
  - `test_scan_skips_hidden_and_venv`
  - `test_describe_without_llm_uses_readme_first_paragraph`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: profile store, resume import, project folders`.

### Task 4: Tailoring, ATS, master + tailored outputs, cross-platform lock

**Files:**
- Create: `resume_builder/tailor.py`, `resume_builder/ats.py`, `resume_builder/generate.py`, `resume_builder/lock.py`
- Test: `tests/test_tailor_ats.py` (port `reference_biosite/tests/test_ats.py` and the tailor parts of `test_phase3.py`; copy `sample_jd.txt` to `tests/fixtures/`), `tests/test_generate.py`, `tests/test_lock.py`

**Interfaces:**
- Consumes: `profile.load_full`, `llm.get_client`, `latex.*`, `settings.*`.
- Produces:
  - `tailor.tailor(profile: dict, jd: str, company: str, role: str, client: LLMClient | None, about: str = "") -> dict`: the same output keys as the reference, with the LLM calls going through `client.generate_json`.
  - `ats.extract_text(pdf) -> str` (pypdf)
  - `ats.score(pdf_path, jd_text, profile) -> dict`, with the same keys and weights as the reference: keywords 40, hard skills 25, sections+contact 15, parseability 10, format 10.
  - `generate.build_master(settings) -> Path`: writes `output_dir/Master/RESUME.pdf` atomically.
  - `generate.build_tailored(settings, company, role, jd, about="") -> dict{"dir","pdf","tex","ats"}`: writes `resume.pdf`, `resume.tex`, `jd.txt`, `ats_report.json`, with one re-tailor pass as in the reference.
  - `generate.safe_name(s) -> str`
  - `generate.list_runs(settings, limit=20) -> list[dict]`
  - `lock.file_lock(path: Path, timeout=600)`: a context manager using `O_CREAT|O_EXCL`, which breaks a stale lock if the PID is dead or the lock is more than 30 min old.

- [ ] **Step 1: Write failing tests**
  - Ported ATS and tailor tests.
  - `test_output_dir_sanitized`: company `"R&D / AI"`, role `"Café Dev"` → the dir name matches `^[A-Za-z0-9_-]+_\d{4}-\d{2}-\d{2}$`.
  - `test_tailor_without_llm_never_adds_unknown_skills`: the JD mentions Kubernetes and the profile doesn't, so the output has no Kubernetes.
  - `test_lock_blocks_second_holder` and `test_lock_breaks_stale`.
  - `test_build_master_end_to_end`, skipped if `latex.tectonic_bin()` is None: the PDF exists and `page_count == 1`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: tailoring, ATS scoring, resume outputs`.

### Task 5: Requirements check/installer and folder watcher

**Files:**
- Create: `resume_builder/requirements_check.py`, `resume_builder/watcher.py`
- Test: `tests/test_requirements.py`, `tests/test_watcher.py`

**Interfaces (produces):**
- `requirements_check.status(settings) -> dict`, which returns:
  ```
  {"python": {"ok", "version"},
   "packages": {"jinja2": bool, "pypdf": bool},
   "tectonic": {"ok", "path"},
   "ollama": {"needed": bool, "installed": bool, "running": bool, "models": [str]},
   "os": "windows" | "linux" | "mac"}
  ```
- `requirements_check.tectonic_asset_url(system: str, machine: str) -> str`: pinned to Tectonic `0.15.0` GitHub release assets, with these targets:
  - `x86_64-unknown-linux-musl`
  - `aarch64-unknown-linux-musl`
  - `x86_64-pc-windows-msvc`
  - `x86_64-apple-darwin`
  - `aarch64-apple-darwin`
- `requirements_check.install_tectonic(on_progress) -> Path`: downloads into `paths.bin_dir()` via urllib, extracts `.tar.gz` or `.zip`, and does chmod +x.
- `requirements_check.install_ollama() -> dict{"started": bool, "manual_command": str | None, "url": str}`
  - **Windows:** with `winget` on PATH, runs `winget install -e --id Ollama.Ollama --accept-source-agreements --accept-package-agreements` in a subprocess.
  - **Linux:** never runs sudo. Returns `manual_command = "curl -fsSL https://ollama.com/install.sh | sh"`.
- `watcher.Watcher(settings_getter: Callable[[], dict], on_change: Callable[[dict], None], interval=60, settle=60)`, with `.start()`, `.stop()` and `.poll_once() -> dict | None`, which returns `{"new_certs": [...], "new_projects": [...]}`.
  - The first poll only seeds state.
  - The state lives in `paths.watch_state_file()`, keyed by folder path.
  - `on_change` ingests new projects via `projects.describe`, then calls `generate.build_master`, holding `lock.file_lock`. Errors are logged, never raised.

- [ ] **Step 1: Write failing tests**
  - `test_tectonic_asset_url_linux_x86` and `_windows`: assert the exact URLs.
  - `test_status_reports_missing_tectonic`, with PATH and bin_dir empty.
  - `test_install_ollama_linux_returns_manual_command`, with `sys.platform` patched and subprocess mocked so it's asserted not called.
  - `test_watcher_seeds_then_detects`: the first poll returns None; add a cert and a project folder, set settle to 0, and the second poll lists both.
  - `test_watcher_missing_folder_keeps_state`: delete the cert dir after seeding → `poll_once()` returns None and the state file is unchanged.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: requirements installer and folder watcher`.

### Task 6: HTTP server + API

**Files:**
- Create: `resume_builder/server.py`, ported from the reference.
- Modify: `resume_builder/__main__.py`, wiring up `serve` / `master` / `tailor` / `ats`.
- Test: `tests/test_server.py`, which starts the server on port 0 in a thread.

**Interfaces (produces), all JSON:**
- `GET /api/health` → `{"app":"resume-builder","version"}`
- `GET /api/settings` → masked settings. `POST /api/settings` merges the partial settings. An empty or masked `api_key` keeps the stored key.
- `GET /api/requirements` → `requirements_check.status`. `POST /api/requirements/install` takes `{"what":"tectonic"|"ollama"}` and returns `{"job"}`. `POST /api/ollama/pull` takes `{"model"}` and returns `{"job"}`.
- `POST /api/llm/test` takes `{"llm":{...}}` and returns `{"ok","message"}`.
- `GET /api/ollama/models` → `{"models":[...]}`.
- `POST /api/resume/import`: the body is raw PDF bytes (`Content-Type: application/pdf`, max 10 MB). Returns the `import_resume` result.
- `GET /api/profile` returns the stored profile. `PUT /api/profile` normalizes and saves it.
- `GET /api/folder/check?path=` → `{"exists","count"}` (for certs, the number of cert files; for projects, the number of subfolders) plus `kind=certs|projects`.
- `GET /api/projects` / `PUT /api/projects` (to toggle `include` / edit). `GET /api/certificates`.
- `POST /api/setup/complete` validates that the profile has a name, a cert_dir or projects_dir is set, and an llm provider is set. It sets `setup_complete` and builds the master in a job.
- `POST /api/tailor` takes `{company, role, jd, about}` and returns `{"job"}`. `POST /api/master` returns `{"job"}`.
- `GET /api/jobs/<id>` → `{"status": "running"|"done"|"error", "progress", "result", "error"}`.
- `GET /api/runs`, `GET /files/master`, `GET /files/run/<dir>/<resume.pdf|resume.tex|ats_report.json>`. Reject any path that resolves outside `output_dir`.
- `GET /api/events` → `{"new_certs","new_projects"}` since the last read (from the watcher).
- `GET /` → `static/index.html`.
- Host header must be `127.0.0.1:<port>` or `localhost:<port>`, otherwise 403.
- `server.run(port=None) -> int`: the Review Focus #4 behaviour. Starts the watcher and opens no browser.

- [ ] **Step 1: Write failing tests**
  - `test_health`
  - `test_settings_masks_key_and_keeps_on_masked_post`
  - `test_bad_host_403`
  - `test_file_path_traversal_rejected` (`/files/run/../../etc/passwd` → 404)
  - `test_profile_put_normalizes`
  - `test_setup_complete_requires_name`
  - `test_port_busy_other_program`: bind a plain socket on a free port, then `run(port)` returns non-zero with the exact message.
  - `test_port_busy_self_exit0`
  - `test_import_rejects_over_10mb`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3: Implement.** Use a `ThreadingHTTPServer` and an in-memory job registry guarded by a lock.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: local HTTP API on port 2006`.

### Task 7: Web UI (wizard + app)

**Files:**
- Create: `resume_builder/static/index.html`: a single file of vanilla JS + CSS, with no CDN, so it works offline.

**Behaviour:**
- If `setup_complete` is false, show the wizard. It has a stepper with six steps:
  1. **Requirements:** a list from `/api/requirements`, with "Install" buttons and live job progress. Ollama is shown only after step 5 picks it; step 5 loops back here.
  2. **Your resume:** a PDF drop zone with an upload button. It shows the import warning. Then an editable form with every profile section (add/remove rows), saved with `PUT /api/profile`.
  3. **Certificates:** the instruction text *"Put all your certificates (images or PDFs) in one folder. New files you add later are picked up automatically."* A path input, a "Check" button that shows the count, and an "OS hint" with example paths for Windows and Linux.
  4. **Projects:** the instruction text *"Make one folder that holds a sub-folder for each project you want on your resume (a README helps). New sub-folders are added automatically."* Path input and check, then the detected list with include toggles.
  5. **AI engine:** radio buttons for Ollama, OpenAI, Groq, OpenRouter, Anthropic, Gemini, Custom and None.
     - **Ollama:** model dropdown, refresh button and a "Pull suggested model" button with progress.
     - **Others:** API key (password field), model and base URL (prefilled from PROVIDERS), plus a "Test" button.
  6. **Finish:** a summary, then "Build my resume".
- After setup there are four tabs:
  - **Tailor:** company, role, JD and an "about company" field. The result shows the ATS score ring, the breakdown, missing keywords, and PDF/.tex links.
  - **Master resume:** an embedded PDF and a rebuild button.
  - **Profile:** the same editor as step 2, plus project and certificate toggles and title edits.
  - **Settings:** wizard steps 3–5 again, the port (needs a restart), and the output dir.
- A banner polls `/api/events` every 30 s: "2 new certificates added to your resume".
- Plain neutral look with light and dark themes via `prefers-color-scheme`. Works at 360 px width. No personal branding.

- [ ] **Step 1:** Implement the page against the Task 6 API.
- [ ] **Step 2: Verification (Claude, with Playwright).**
  1. Run `RB_HOME=<scratch> RB_PORT=2006 python3 -m resume_builder serve`.
  2. Walk through the wizard with a copy of the fixture resume, a temp cert folder and a temp projects folder, using provider ollama `qwen3.5:4b`.
  3. Expected: the master PDF is built and the Tailor tab returns an ATS score.
- [ ] **Step 3:** Commit `feat: setup wizard and app UI`.

### Task 8: Installers, launchers, README, cleanup

**Files:**
- Create:
  - `install.sh`, `run.sh`, `uninstall.sh`
  - `install.bat`, `run.bat`, `uninstall.bat`
  - `scripts/resume-builder.service.in`
  - `scripts/start_hidden.vbs.in`
  - `README.md`
- Delete: `reference_biosite/`

**Behaviour:**
- **`install.sh`:**
  1. Find `python3` ≥3.10. If it's missing, detect apt, dnf or pacman, print the command, ask `[y/N]`, then run it with sudo.
  2. Run `python3 -m venv .venv`, then `.venv/bin/pip install -r requirements.txt`. If venv is missing on Debian, the error message tells the user to install `python3-venv`.
  3. If `systemctl --user` works, write `~/.config/systemd/user/resume-builder.service` (ExecStart is the venv python `-m resume_builder serve`, `Restart=on-failure`, `WantedBy=default.target`), then `daemon-reload` and `enable --now`. Otherwise write `~/.config/autostart/resume-builder.desktop`.
  4. Wait for `/api/health`, then run `xdg-open http://localhost:2006`.
  5. Support `--no-autostart`.
- **`install.bat`:**
  1. Find `py -3` or `python` ≥3.10. If it's missing and winget exists, run `winget install -e --id Python.Python.3.12 --scope user`, then re-detect. Otherwise print the python.org link and pause.
  2. Create the venv and run pip install.
  3. Write `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ResumeBuilder.vbs`, which runs `.venv\Scripts\pythonw.exe -m resume_builder serve` hidden, with the working dir set to the app folder.
  4. Start it, wait for health, then `start http://localhost:2006`.
- **`run.sh` / `run.bat`:** if health answers, just open the browser. Otherwise start the server in the background, wait for health and open the browser. Both respect `RB_PORT`.
- **`uninstall.*`:** remove the autostart entry, stop the server and ask before deleting the data dir. Never delete generated resumes.
- **`README.md`:** for friends: install, first run, where files live, switching AI engine, uninstall, troubleshooting (port in use, no LaTeX, Ollama not running), and a Windows test checklist.

- [ ] **Step 1: Implement the scripts.** Use `"%~dp0"` and quoted paths throughout the `.bat` files, and `set -euo pipefail` in the `.sh` files.
- [ ] **Step 2: Verification (Claude):**
  - `bash -n` on all `.sh` files.
  - `shellcheck` if available.
  - `HOME=<scratch> ./install.sh --no-autostart` in the scratchpad, which must not touch the real `~/.config`.
  - Then `./run.sh` in the same way. Expected: health OK on 2006.
  - Read through the `.bat` files.
- [ ] **Step 3:** Delete `reference_biosite/`, then run the full test suite. Expected: all pass.
- [ ] **Step 4:** Commit `feat: installers, launchers, README`.

### Task 4b: Company web research (added 2026-11-26 at the user's request)

The app searches the web for the company, summarizes what it does, its products, values and tech, and uses that to tailor the resume. It needs no API key. Network calls go only to DuckDuckGo's HTML endpoint, Wikipedia's REST API and the top result pages. Only the company name and role are sent.

**Files:**
- Create: `resume_builder/research.py`
- Modify: `resume_builder/generate.py` (`build_tailored` gains `research: bool = True`), `resume_builder/__main__.py` (`research` subcommand)
- Test: `tests/test_research.py`, which serves canned search HTML, a Wikipedia JSON and a company page from `tests/fake_server.py`. Base URLs are injected, so there is no real network.

**Interfaces (produces):**
- `research.SEARCH_URL = "https://html.duckduckgo.com/html/"`, `research.WIKI_URL = "https://en.wikipedia.org/api/rest_v1/page/summary/"`. Both are module constants so tests can override them.
- `research.search(query: str, max_results: int = 5, timeout: int = 10) -> list[dict{"title","url","snippet"}]`: POSTs `q=<query>`, parses `a.result__a` and `.result__snippet` with `html.parser`, and unwraps DuckDuckGo redirect links (the `uddg=` param). Returns `[]` on any error.
- `research.wikipedia_summary(name: str, timeout: int = 10) -> str`: the `extract` field, or `""`.
- `research.fetch_text(url: str, limit: int = 8000, timeout: int = 10) -> str`: http/https only, reads at most 1 MB, strips script/style/nav/footer, collapses whitespace, and returns `""` on error.
- `research.research_company(company: str, role: str, client: LLMClient | None, use_cache: bool = True) -> dict`, which returns:
  ```
  {"company", "summary": str, "products": [str], "values": [str], "tech": [str],
   "sources": [url], "fetched_at": iso8601, "used_llm": bool}
  ```
  - It runs three queries: `"<company>"`, `"<company> engineering tech stack"` and `"<company> careers culture values"`. It takes the Wikipedia summary and the text of the top 3 distinct result pages (skipping linkedin.com, glassdoor.* and indeed.*, which block bots).
  - **With an LLM:** a JSON prompt asks it to summarize only what the sources say, and caps summary at 120 words.
  - **Without one:** the summary is the Wikipedia extract or the first snippets, and `tech` comes from `keywords.find_skills` over the collected text.
  - Results are cached in `paths.data_dir()/research/<safe_name(company)>.json` for 7 days.
  - It never raises. With no network it returns an empty summary and `sources: []`.
- `research.about_text(r: dict) -> str`: a single text block (summary + products + values + "Tech mentioned: …") that is passed as `about` to `tailor.tailor`. **The company's tech only boosts ranking and wording of skills the user already has. It is never added as a skill** (the fact guard stays as it is).
- `generate.build_tailored(...)`: when `research=True` and the user's `about` is empty, it calls `research_company` and stores `research.json` in the run folder. A user-typed `about` always wins.
- CLI: `python -m resume_builder research --company "X" --role "Y"` prints the JSON.
- **For Task 6:**
  - `POST /api/research` takes `{company, role}` and returns `{"job"}`. The job result is the research dict.
  - `POST /api/tailor` accepts `research: bool` (default true).
- **For Task 7:**
  - The Tailor tab gets a "Research the company on the web" checkbox, on by default, and a "Research now" button. The button fills an editable "About the company" box and shows source links.
  - The result view shows the research summary used.

- [ ] **Step 1: Write failing tests**
  - `test_search_parses_results_and_unwraps_redirect`
  - `test_search_network_error_returns_empty`
  - `test_fetch_text_strips_scripts_and_caps_length`
  - `test_fetch_text_rejects_file_scheme`
  - `test_research_without_llm_uses_wiki_and_skills`
  - `test_research_with_fake_llm_parses_json`
  - `test_research_cache_hit_skips_network`
  - `test_research_skips_linkedin_glassdoor`
  - `test_tailor_does_not_add_company_tech_as_skill`: research says "Kubernetes" and the profile doesn't have it, so the output skills have no Kubernetes.
  - `test_user_about_overrides_research`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3: Implement** with stdlib only (`urllib`, `html.parser`). Send a generic User-Agent: `Mozilla/5.0 (compatible; ResumeBuilder/0.1)`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: company web research for tailoring`.
