<div align="center">

<img src="desktop-tauri/src-tauri/icons/128x128.png" alt="Anime Creator" width="76" height="76">

# Anime Creator

### Turn novel chapters into finished anime episodes — locally, with your own AI models.

**The open-source local anime studio** — import a novel, and the app writes the script, designs the cast, voices every line, animates the scenes, matches background music to the mood, and assembles a publish-ready episode with captions. Zero subscriptions, no cloud rendering required.

<br>

<p>
  <a href="https://github.com/Aayush-Loha-ni/anime-creator/releases/latest"><img src="https://img.shields.io/github/v/release/Aayush-Loha-ni/anime-creator?style=flat-square&color=7C3AED" alt="GitHub release" height="20"></a>&nbsp;
  <a href="https://github.com/Aayush-Loha-ni/anime-creator/stargazers"><img src="https://img.shields.io/github/stars/Aayush-Loha-ni/anime-creator?style=flat-square&color=FFD700&logo=github&logoColor=white&label=Stars" alt="GitHub stars" height="20"></a>&nbsp;
  <a href="https://github.com/Aayush-Loha-ni/anime-creator/releases"><img src="https://img.shields.io/github/downloads/Aayush-Loha-ni/anime-creator/total?style=flat-square&color=10B981" alt="Downloads" height="20"></a>&nbsp;
  <img src="https://img.shields.io/badge/Platform-Windows-0EA5E9?style=flat-square" alt="Windows" height="20">&nbsp;
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue?style=flat-square" alt="License: MIT" height="20"></a>
</p>

<br>

<p>
  <a href="https://github.com/Aayush-Loha-ni/anime-creator/releases/latest/download/AnimeApp-Setup.exe"><img src="https://img.shields.io/badge/Download_Anime_Creator-Windows_Setup_exe-7C3AED?style=for-the-badge&logo=windows&logoColor=white" alt="Download Anime Creator (Setup.exe)" height="64"></a>
</p>
<p><sub>Windows 10/11 · <code>AnimeApp-Setup.exe</code> installer or portable ZIP · models are never bundled (bring your own)</sub></p>

[Watch a finished episode](#showcase) · [Quick start](#quick-start) · [Features](#features) · [How it works](#from-chapter-to-episode) · [FAQ](#faq)

</div>

---

## Table of Contents

- [Overview](#overview)
- [Showcase](#showcase)
- [From chapter to episode](#from-chapter-to-episode)
- [Inside the app](#inside-the-app)
- [Features](#features)
- [Quick Start](#quick-start)
- [Manual control](#manual-control)
- [Music](#music)
- [Storage & cleanup](#storage--cleanup)
- [Output layout](#output-layout)
- [Configuration](#configuration)
- [FAQ](#faq)
- [Development](#development)
- [Acknowledgements](#acknowledgements)

---

## Overview

Drop in novel chapters — paste text, or import `.txt`/`.md` files — and Anime Creator turns them into a complete anime episode: an LLM-adapted script with shot sizes and moods, character stills anchored to a per-novel character bible, voice acting for every line, animated clips for every scene, a mood-matched music bed ducked under the narration, burned-in captions, and a publish kit with title, description, tags, and thumbnail.

**Local-first by design:** scripting, stills, voices, and rendering run on your own machine (llama.cpp + ComfyUI + Qwen3-TTS orchestrated for you). Nothing leaves your computer unless you opt into hosted APIs or publish. Prefer no GPU? Swap any service to a hosted provider with one click in Settings → APIs.

![Creator app — dark theme](docs/shots/creator-dark.png)

<p align="center"><em>Create or import a novel in Projects · pick a chapter and press Generate · review scenes in Storyboard (redo, replace stills, pick takes) · fix problems in Studio · publish from History.</em></p>

**Automation by default, manual control when you want it:** one click renders a whole episode and survives the crashes real GPUs cause (ComfyUI restarts, VRAM aborts, retries with cached work intact). Every stage can also be steered by hand — custom per-scene video prompts, your own stills, take selection — without giving up the automation.

---

## Showcase

[![He Defeated Amon, Stole His Power, and Entered the World of Lord of Mysteries!](https://i.ytimg.com/vi/sbzHqepbJE8/hqdefault.jpg)](https://www.youtube.com/watch?v=sbzHqebfJE8)

**[He Defeated Amon, Stole His Power, and Entered the World of Lord of Mysteries!](https://www.youtube.com/watch?v=sbzHqebfJE8)** — [OtakuFictionTales](https://www.youtube.com/@OtakuFictionTales)

A full episode rendered locally with Anime Creator's own models — local LLM script, Qwen-Image stills, MiniMax H3 animated clips, Qwen3-TTS voice, mood-matched music bed. No cloud rendering.

![Creator app — light theme](docs/shots/creator-light.png)

---

## From chapter to episode

```
chapter text → script → cast & character sheets → stills → voices → animated clips → assembly (music + captions) → publish kit
```

| Stage | What happens |
|---|---|
| **Script** | The LLM adapts the chapter into scenes with narration/dialogue, shot sizes, camera moves, moods, and per-scene image prompts. A script review gate scores hooks and pacing before any GPU time is spent. |
| **Cast** | Characters are extracted into a bible (tags, stages, voice settings). Characters without a LoRA get a 6-view character sheet generated and staged as training images; the sheet regenerates automatically when the bible tags change. |
| **Stills** | One keyframe per scene from ComfyUI (Qwen-Image), identity-anchored to the bible and the scene's approved reference. Superseded stills are kept — the newest valid one wins. |
| **Voices** | Qwen3-TTS renders every line (per-character voices and speeds, pronunciation fixes). Voice lines are cached by fingerprint and reused across renders. |
| **Clips** | MiniMax H3 animates each still in ~5-second chunks (front → medium close-up → faceless detail insert → three-quarter angle), each chunk re-anchored to the scene keyframe and chained by continuity relays (previous clip's last frame as reference). Every candidate is grade-checked (faces, drift, sharpness, full decode) before it can ship. |
| **Assembly** | Clips are normalized and concatenated, voices mixed and loudness-normalized (−14 LUFS, true-peak −2 dB), a **mood-matched music bed** is looped underneath with sidechain ducking under speech, captions are burned in, and a release report gates the output. |
| **Publish kit** | Finished episode + thumbnail still + EDL/cost log + generated title, description, and tags. Direct upload to YouTube/Instagram/TikTok behind a rights gate, or take the kit anywhere. |

Every stage is cached by content fingerprint: if a render dies at scene 14 of 18, **Continue** resumes from the cached work instead of starting over.

## Inside the app

```
Desktop window / browser (:8010) ── anime_app server (jobs, queue, supervisor, SQLite)
                                        │        the whole UI is native — Studio and
                                        │        Settings are built into the app
                                        ├─ pipeline (anime_app/hermes-skill/, staged at build)
                                        │    producer + pipeline API (:8000, internal, auto-started)
                                        └─ llama.cpp :8080 · ComfyUI :8188 · Qwen3-TTS :5003
                                           (or the hosted APIs from Settings → APIs)
```

| Component | Role |
|---|---|
| **Tauri shell** | Native desktop window; attaches to a running instance or spawns its own server, stops it on close. |
| **App server (`:8010`)** | UI + job API: queue, batch chaining, supervisor, preflight/readiness, publish, cleanup, updates. Binds `127.0.0.1` only. |
| **Pipeline server (`:8000`)** | Internal render orchestrator (auto-started, loopback only): scene edits, redo, settings, model services. |
| **Producer** | The render brain: script → stills → voices → clips → assembly as supervised subprocesses, with crash recovery (service restarts, spaced retries, verified-owner kills). |
| **Models (yours)** | llama.cpp script LLM, ComfyUI image/video models (Qwen-Image stills, MiniMax H3 clips), Qwen3-TTS voices — detected and wired by the first-run wizard, never bundled. |

Data lives next to the install (see [Output layout](#output-layout)). One episode renders at a time (single GPU); batch jobs queue.

## Features

- **Create** — episode presets (Fast draft / Balanced / Best quality), per-render overrides (quality, platform 16:9/9:16, captions burned or sidecar, voice speed, music track), batch rendering through chapter ranges, custom-script mode (paste your own script JSON or plain text), render-time estimates, and shutdown-after-N chaining (adjustable mid-chain; the machine sleeps when the queue drains).
- **Manual control** — per-scene custom video prompts (verbatim, fingerprint-invalidating), still replacement with your own images, clip-only "New take" regeneration that keeps the approved still and voice, and take selection (every generated clip is kept as a numbered take; promote any of them in Storyboard).
- **Storyboard** — every scene with its still, hook score, and status (still/clip/voice); edit lines, shot size, mood, and per-scene animation style; redo individual scenes; contact sheet.
- **Studio** — Episode, Progress (phase stepper + live log), Scenes table, Readiness (one-click preflight with rights/director approvals), and a Problems panel with one-click native resolution. Left sub-menu jumps between panels.
- **History** — job queue with All/Running/Completed/Failed filters and search, distinct cancel-current / cancel-all, plus finished episodes as thumbnail cards (Watch / Download / Re-run with same settings / make a 9:16↔16:9 variant).
- **Projects** — manage novels here: create, rename (two-step delete confirm), delete, add chapters (multi-file upload or paste; nothing is ever overwritten), and browse/edit every project file in-app or in your file manager.
- **Settings** — all pipeline settings grouped (Video / Voice / Audio / Look / Advanced / APIs / Publish / **Storage** / Expert) with search and a section nav; per-character voice speeds and pronunciations; a visual animation-style picker (horizontal scroll strip — scroll sideways, click to apply).
- **Storage** — see exactly what the app and your project data occupy (stacked usage bar, per-project breakdown, drive free space), then clean up with selectable categories (see [Storage & cleanup](#storage--cleanup)).
- **Connect models** — first-run detection wizard for llama.cpp/ComfyUI/TTS, model downloads, voice preview and narrator-voice change, cost tracking, update checks.
- **Stable characters on long scenes** — long narration renders as ~5-second shots, each re-anchored to the scene's approved keyframe, so faces hold across cuts instead of drifting through one long generation. Characters also get LoRAs trained from generated sheets, and sheets regenerate automatically when their bible tags change.
- **Music, matched to mood** — assembly picks a bed by the episode's dominant mood (filename keywords + synonyms, deterministic fallback) from your novel's `music/` folder or the shipped app pool, ducks it under the voice, and fades it in/out. Pin a specific track per render, or let Automatic choose. (See [Music](#music).)
- **Animation styles (12)** — Cinematic, Retro 90s cel, Painterly, Dark gothic, Ink noir, Soft watercolor, **Chibi cute**, **Pixar-style 3D**, **Stickman**, **Flat vector explainer**, **Claymation**, and **Pixel art 16-bit** — each with a reference thumbnail; hover any thumbnail anywhere to see it big.
- **Hosted APIs (optional)** — Settings → APIs swaps any service to a hosted provider: OpenAI-compatible LLM, fal/OpenAI-compatible stills + clips, hosted TTS. One-click presets in Connect models; keys stay in your local config and render as password fields.
- **Publish** — Settings → Publish (off by default, rights-gated): YouTube, Instagram and TikTok natively; Facebook and X via an Upload-Post account you link. Sign-in tokens live in `~/.anime_pipeline_publish.json`, never in the app.
- **Desktop app** — native window (Tauri) with an embedded Python runtime; renders keep the machine awake (top-bar toggle) so overnight jobs aren't slept through.
- **Self-updating** — checks GitHub releases, downloads the hash-verified installer, closes, installs, and **relaunches** — verified against the app's own health endpoint before it declares success. Refused mid-render, always.
- Light/dark themes (follows your OS on first run), `Ctrl+K` command palette, keyboard shortcuts `1–7`, one scrolling layout on every view, fully local by default — nothing leaves your machine except an optional update check, hosted APIs you opt into, and whatever *you* publish.

## Quick Start

### 1. Download & install

One click, no page-hunting — straight to the latest build:

<p>
  <a href="https://github.com/Aayush-Loha-ni/anime-creator/releases/latest/download/AnimeApp-Setup.exe"><img src="https://img.shields.io/badge/Windows_Setup_exe-Download-7C3AED?style=for-the-badge&logo=windows&logoColor=white" alt="Download Setup.exe" height="52"></a>
  <a href="https://github.com/Aayush-Loha-ni/anime-creator/releases/latest/download/AnimeApp-Portable.zip"><img src="https://img.shields.io/badge/Portable_zip-Download-EC4899?style=for-the-badge&logo=windows&logoColor=white" alt="Download Portable.zip" height="52"></a>
</p>

Prefer browsing? [All releases](https://github.com/Aayush-Loha-ni/anime-creator/releases):

- **`AnimeApp-Setup.exe`** — one-click installer (recommended), or
- **`AnimeApp-Portable.zip`** — extract anywhere and run `AnimeCreator.exe`.

**You need on the machine** (the app connects to these; models are never bundled — they're tens of GB):

- Windows 10/11 — the desktop app bundles its own Python runtime, so no Python install is needed
- [ffmpeg](https://ffmpeg.org/download.html) on PATH (`winget install Gyan.FFmpeg.Shared`)
- llama.cpp (`llama-server.exe`) with a script-model GGUF in `~/llama-server/models/`
- ComfyUI (Desktop recommended) with a Qwen-Image stills model + MiniMax H3 video model
- …or skip local models entirely with **hosted APIs** (Settings → APIs; one-click preset in Connect models — an OpenAI-compatible LLM plus fal-hosted stills/clips)
- Voice stack: installed automatically by `install.bat` (several GB; pass `--no-tts` to skip), then set your reference clip in **Connect models → Voice**

**Minimum hardware**

| | Local models (default) | Hosted APIs instead |
|---|---|---|
| OS | Windows 10/11 64-bit | Windows 10/11 64-bit |
| GPU | 16 GB VRAM NVIDIA (the pipeline's tested budget; 12 GB cards work via offloading but H3 clips get slow and memory-tight) | none |
| RAM | 16 GB minimum, 32 GB recommended (ComfyUI offloads weights to system RAM between phases) | 8 GB |
| Disk | ~100 GB free for models + voice stack; each finished episode adds ~0.5–2 GB | ~10 GB (outputs only) |
| Network | not required after setup | internet + API keys |

### 2. First run

1. Launch **Anime Creator** from its shortcut (or `AnimeCreator.exe` in its folder) — a native desktop window opens on the local app at <http://127.0.0.1:8010/>.
2. In **Connect models**: Detect → Apply settings → Start services. Status dots turn green as each model loads (1–4 min cold).
3. Create your first novel in **Projects** (title → Create), then **Add chapters** (paste text or drop `.txt`/`.md` files).

### 3. Render your first episode

1. In **Create**, pick the novel and chapter, choose a preset (start with **Fast draft**), and press **Generate episode**.
2. Watch progress in the phase stepper (Studio → Progress) or the live log on Create.
3. Review scenes in **Storyboard** — redo anything, replace a still with your own image, or steer a clip with a custom video prompt (see [Manual control](#manual-control)).
4. When it completes, open **History** to watch/download the episode, grab the publish kit, or re-render an aspect variant.

## Manual control

The pipeline is fully automatic by default, but every scene can be steered from **Storyboard**:

- **Edit** — change the line text, shot size, mood, or animation style for one scene (saved to the script; regenerate with Redo).
- **Custom video prompt** — paste your own prompt in the Edit form. It's used verbatim for that scene's clip on the next render (blank = automatic). Changing it invalidates only that scene's clip cache — stills and voices are untouched.
- **Replace still** — upload your own image for a scene. It's kept verbatim by the producer (never regenerated over), the stale clip is dropped, and the row shows a *manual still* badge. Your uploaded stills are never cleanup targets.
- **New take** — regenerates **only the clip**, keeping the approved still and voice. Use it to re-roll a scene after editing its prompt or still.
- **Takes** — every freshly generated scene clip is also saved as a numbered take (up to 5 per scene, previews in Storyboard). **Use take** promotes any take to be the scene's clip in the next assembly.
- **Redo scene** — full regeneration of that scene (still + voice + clip) when you want a clean slate.

Manual edits are refused while a render is running, so the files you touch are never mid-write.

## Music

Assembly mixes a background bed under the narration on every episode that has tracks available:

- **Where tracks live:** the novel's `music/` folder wins; if it's empty, the app-level `music/` pool is used — one library beds every novel. The pool ships with 10 mood-named CC-BY beds (see [Acknowledgements](#acknowledgements)).
- **Matching:** *Automatic* picks by the episode's dominant mood — filename keywords plus a synonym ring (e.g. `tense` → `tense_dark_Gathering Darkness.mp3`), with a deterministic hash fallback when nothing matches. Same script + same library = same bed, every render.
- **Your own tracks:** drop `.mp3`/`.wav` files into either folder. Name them by mood (`calm_piano.mp3`, `dark_tense.mp3`) and Automatic will find them; they appear in the Music track dropdown immediately.
- **Mix:** looped bed at `music_volume` (default 0.15), sidechain-ducked under speech (toggle in Audio settings), 2 s fade-in / 3 s fade-out, then loudness-limited with the voice.
- **Credit your bed:** if an episode ships with a bed, credit it in the video description ("`<Title>` by Kevin MacLeod (incompetech.com), CC BY 4.0" — see `music/ATTRIBUTION.txt`). The picked bed is recorded in the episode's EDL/receipt.
- **No tracks anywhere = no bed**, by design — narration-only is never a silent failure; the log and release report say so.

## Storage & cleanup

**Settings → Storage** shows where the space went: total used by the app, free space on the drive, and a per-project breakdown (images / videos / voice / dataset / other).

**Clean up files** scans ten categories and lets you select/deselect each before anything is deleted — safe categories (temp renders, ComfyUI leftovers older than 7 days, superseded stills, release-package duplicates, old downloads/logs) come pre-checked; takes, cached clips, cached voices, and finished videos are **off by default** and marked *(careful)*. Every row has an **Open folder** button (Explorer at the exact files) if you'd rather delete by hand. Deletion itself is a two-step confirm, is refused mid-render, and reports freed space. Manual stills, pinned stills, the job database, and all novel source files are never targets.

**Remove all project data** ("Clean everything — keep only the app") deletes every novel, the job history, logs, and kits, leaving the app and your settings intact. It requires typing `RESET` and is refused mid-render. This cannot be undone.

## Output layout

Data lives next to the install:

```
novels/<slug>/        one folder per book (a "project")
  chapters/             imported chapter texts (.txt/.md)
  scenes/               generated + edited scene scripts (chNNN.json)
  characters/           character bible, sheets/ (cards, views, identity text)
  dataset/              staged LoRA training images (<char>_lora/)
  images/               stills, cached scene clips, takes, sidecar caches
  voice/                per-line TTS audio + fingerprints
  videos/               finished episodes (+ publish kits under release_package/)
  music/                per-novel BGM (overrides the app pool)
anime_app/jobs.db     job queue + history        anime_app/logs/   render logs
anime_app/hermes-skill/scripts/config.json      pipeline config (written by the wizard)
music/                app-level BGM pool (shipped starter library)
```

## Configuration

Settings are grouped in the UI (Video / Voice / Audio / Look / Advanced / APIs / Publish / Storage / Expert) with search. A few worth knowing:

| Setting | Default | What it does |
|---|---|---|
| Quality preset | Fast draft | Draft vs final clip tiers (steps/resolution); per-render override on Create. |
| `music_volume` | 0.15 | Bed loudness under speech (0–1), before ducking. |
| `audio_ducking` | on | Sidechain-duck the bed under narration (vs straight mix at `music_volume`). |
| `music_track` | Automatic | Pin one bed per render; Automatic mood-matches (see [Music](#music)). |
| `lora_training.enabled` | on | Train a LoRA for cast members without one (sheets maintained either way). |
| Auto-shutdown after N | off | Sleep the PC after N queued renders finish (adjustable mid-chain). |
| Auto-check / auto-install updates | check on, install off | App updates from GitHub releases; install only ever happens idle, never mid-render. |

Per-render overrides (Create tab) apply to one job only and never persist to config.

## FAQ

**A clip failed with "ComfyUI down" / aimdo memory errors.**
H3 peaks close to a 16 GB card's limit, and ComfyUI's allocator occasionally aborts the whole backend mid-clip. The producer detects this, restarts ComfyUI, and retries — usually invisible in the final result. If a scene still fails after retries, **Continue** the job: finished scenes are reused and only the failed one re-renders.

**Services show red / won't start.**
Open **Connect models**, run Detect → Apply settings → Start services, and let cold starts finish (1–4 min). Note the app's Start button only opens the Comfy Desktop shell on some setups — the wizard's direct-backend launch is the reliable path. Make sure llama/ComfyUI/TTS aren't already running from another copy (ports 8080/8188/5003).

**My episode has no music.**
Assembly beds from the novel's `music/` folder, falling back to the app pool. If both are empty (custom install, pool cleared), episodes ship narration-only — drop `.mp3`/`.wav` files into either folder and re-render/continue.

**A character's face drifts between scenes.**
Use Manual control: replace the still with your own image, rewrite the Custom video prompt, or roll New takes until the grade passes. For a permanent fix, make sure LoRA training is enabled — after a character's first episode they get a trained LoRA and a fresh sheet if their bible tags change.

**The update button says none available / dev build.**
Update checks only work in the installed app (dev trees update via `git pull`). Auto-install only fires while idle and never mid-render. If an update leaves the app down, check `%TEMP%\anime-app-update\update-helper.log` — the helper logs every step and relaunches verified.

**The app takes too much disk space.**
Settings → Storage shows the breakdown. Safe wins: ComfyUI leftovers, release-package duplicates, superseded stills, temp files. Finished videos and cached clips are opt-in *(careful)* categories — deleting them means re-rendering.

**Can I run it without a GPU?**
Yes — use the hosted-APIs preset (Connect models → Use hosted APIs): an OpenAI-compatible LLM plus fal-hosted stills/clips and hosted TTS. No local models needed.

## Development

```bash
cd anime_app
python -m uvicorn server:app --host 127.0.0.1 --port 8010
python -m unittest discover -s . -p "test_*.py"     # app tests
# from repo root: python -m unittest discover -s hermes-skill/scripts -t hermes-skill/scripts   # pipeline tests
```

- A fresh clone has no novel data: `chapters/` and `novels/` are gitignored local state (the app tolerates their absence — create a novel in the UI, or drop chapter `.txt` files into `chapters/`).
- The repo-root `hermes-skill/` tree is the single source of truth for the pipeline (it carries the test suites; the live `config.json` is machine-local and untracked — the tracked seed is `config.example.json`, which builds and the loader fall back to); there is no checked-in copy inside `anime_app/` — builds stage one into their staging tree with `python hermes-skill/stage_pipeline.py <dest>` (the installer and sidecar builds do this automatically; depth lines for the staged location are applied by the script).
- Pipeline internals: `hermes-skill/SKILL.md`.
- Releases: tag `vX.Y.Z` → GitHub Actions runs the test suites, builds `AnimeApp-Setup.exe` + `AnimeApp-Portable.zip` + checksums, and publishes them — including the shipped `music/` library staged by `installer/make_installer.ps1`. Bump all five version stamps to match: `APP_VERSION` in `anime_app/server.py`, `desktop-tauri/src-tauri/tauri.conf.json`, `desktop-tauri/src-tauri/Cargo.toml`, the sidebar footer in `anime_app/static/index.html`, and `installer/AnimeApp.iss` (CI verifies all five; keep `desktop-tauri/Cargo.lock` in sync too).

## Acknowledgements

- **Music:** bundled beds are by **Kevin MacLeod (incompetech.com)**, CC BY 4.0 — see `music/ATTRIBUTION.txt` for per-track credits and sources.
- Built on llama.cpp, ComfyUI (Qwen-Image, MiniMax H3), Qwen3-TTS, and ffmpeg — bring your own models and respect their licenses.
- UI inspired by the local-first desktop tools that made one-click rendering feel effortless.

## License

MIT — see [LICENSE](LICENSE). Bring your own models; respect the licenses of the novels, voices, and models you use with it.
