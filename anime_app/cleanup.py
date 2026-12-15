"""Storage cleanup: scan this app's deletable accumulations, delete only
what the user explicitly selected. Modelled on BleachBit's flow (scan ->
preview with sizes -> toggle categories -> confirm -> delete -> report
freed space), narrowed to this app's own leftovers.

Safety contract:
- scan() never deletes. run() re-derives the file list server-side --
  clients send category ids only, never paths.
- Manual stills, pinned stills, jobs.db, novel source dirs (chapters/
  scenes/characters) and cosy backups are NEVER targets.
- ComfyUI leftovers match exact producer filename patterns and require
  >7 days age, so other ComfyUI projects sharing those folders are
  untouched. run() is refused while a render is active (caller enforces).
"""
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_DAY = 86400

_COMFY_OUT_RE = re.compile(
    r"^ch\d{3}_(s\d{2}[a-z]*|h3\d{2}_\d+)_[0-9a-f]{32}(_\d+_)?\.(png|mp4)$",
    re.IGNORECASE)
_COMFY_IN_RE = re.compile(r"^ch\d{3}_.*_[0-9a-f]{64}\.png$", re.IGNORECASE)
_STILL_RE = re.compile(r"^ch(\d{3})_s(\d{2})_(.+)\.png$", re.IGNORECASE)
_STILL_SKIP_RE = re.compile(r"_s\d{2}([bc]_|[mik]\d+_)", re.IGNORECASE)
_TAKE_RE = re.compile(r"^ch\d{3}_h3\d{2}_t\d+\.mp4$", re.IGNORECASE)
_CLIP_RE = re.compile(r"^ch\d{3}_h3\d{2}\.mp4$", re.IGNORECASE)
_VOICE_RE = re.compile(r"^ch\d{3}_s\d{2}\.wav$", re.IGNORECASE)
_VIDEO_RE = re.compile(r"^ch\d{3}.*\.mp4$", re.IGNORECASE)

CATEGORIES = [
    {"id": "temp", "label": "Render temp files", "default": True,
     "detail": "Per-episode working files (chunks, previews, mixes). "
               "Regenerated automatically by renders."},
    {"id": "comfy_leftovers", "label": "Leftover ComfyUI generations",
     "default": True,
     "detail": "This app's generated stills/clips left behind in ComfyUI's "
               "folders, older than 7 days. Nothing else there is touched."},
    {"id": "superseded_stills", "label": "Superseded stills",
     "default": True,
     "detail": "Older still versions per scene (newest kept). Your uploaded "
               "manual stills and pinned stills are never deleted."},
    {"id": "release_packages", "label": "Release package duplicates",
     "default": True,
     "detail": "Duplicate episode copies inside publish packages. The "
               "finished episode videos themselves are kept."},
    {"id": "updater_downloads", "label": "Old update downloads",
     "default": True,
     "detail": "Installer files left in the temp folder after updates, "
               "older than 1 day."},
    {"id": "logs", "label": "Old app logs", "default": True,
     "detail": "Job and voice logs older than 30 days."},
    {"id": "takes", "label": "Saved takes", "default": False,
     "detail": "Alternate scene clips kept for manual comparison "
               "in Storyboard."},
    {"id": "clip_cache", "label": "Cached scene clips", "default": False,
     "warning": True,
     "detail": "Rendered scene clips are reused by renders -- deleting "
               "them means re-rendering (hours of GPU time)."},
    {"id": "voice_cache", "label": "Cached voice lines", "default": False,
     "detail": "TTS lines are reused by renders -- deleting them means "
               "re-recording every line."},
    {"id": "videos", "label": "Finished episode videos", "default": False,
     "warning": True,
     "detail": "The rendered episodes themselves. Deleting them cannot "
               "be undone short of a full re-render."},
]
_KNOWN = {c["id"] for c in CATEGORIES}


def _files_under(d, older_than_days=None, now=None):
    """All files under d (recursive), optionally age-filtered by mtime."""
    out = []
    if not d or not Path(d).is_dir():
        return out
    cutoff = (now - older_than_days * _DAY) if older_than_days else None
    for dirpath, _dirs, names in os.walk(d):
        for nm in names:
            p = Path(dirpath) / nm
            try:
                if cutoff is not None and p.stat().st_mtime >= cutoff:
                    continue
            except OSError:
                continue
            out.append(p)
    return out


def _size(p):
    try:
        return p.stat().st_size
    except OSError:
        return 0


def _comfy_output_dirs(root):
    """ComfyUI output dirs the producer writes to: staged-config values
    plus the standard Comfy Desktop probes (mirrors the producer)."""
    out = []
    cfg_dir = Path(root) / "anime_app" / "hermes-skill" / "scripts"
    for name in ("config.json", "config.template.json", "config.example.json"):
        try:
            cfg = json.loads((cfg_dir / name).read_text(encoding="utf-8"))
        except Exception:
            continue
        for k in ("comfyui_output", "comfyui_output_fallback"):
            if cfg.get(k):
                out.append(Path(str(cfg[k])))
        break
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        base = Path(local) / "Comfy-Desktop"
        out += [base / "ComfyUI-Shared" / "output",
                base / "ComfyUI-Installs" / "Sinner's World" / "ComfyUI" / "output",
                base / "ComfyUI-Installs" / "ComfyUI" / "ComfyUI" / "output"]
    seen, uniq = set(), []
    for d in out:
        key = str(d).lower()
        if key not in seen:
            seen.add(key)
            uniq.append(d)
    return uniq


def _pinned_paths(novel):
    """Resolved pinned-still files for a novel (never delete these)."""
    out = set()
    try:
        pins = json.loads((Path(novel.root) / "pinned.json")
                          .read_text(encoding="utf-8"))
    except Exception:
        return out
    idir = Path(novel.images_dir())
    for scenes in (pins or {}).values():
        if not isinstance(scenes, dict):
            continue
        for pin in scenes.values():
            still = pin.get("still") if isinstance(pin, dict) else None
            if not still or not isinstance(still, str):
                continue
            p = Path(still)
            if not p.is_absolute():
                p = idir / p.name
            try:
                out.add(p.resolve())
            except OSError:
                pass
    return out


def _superseded_stills(novel):
    idir = Path(novel.images_dir())
    if not idir.is_dir():
        return []
    protected = _pinned_paths(novel)
    groups = {}
    for p in idir.iterdir():
        m = _STILL_RE.match(p.name)
        if not m or _STILL_SKIP_RE.search(p.name):
            continue
        groups.setdefault((m.group(1), m.group(2)), []).append(p)
    out = []
    for files in groups.values():
        if len(files) < 2:
            continue
        files.sort(key=lambda p: (p.stat().st_mtime if p.exists() else 0,
                                  p.name), reverse=True)
        keep = {files[0].resolve()}
        non_manual = [p for p in files if "_manual_" not in p.name]
        if non_manual:
            keep.add(non_manual[0].resolve())
        for p in files:
            if "_manual_" in p.name or p.resolve() in keep \
                    or p.resolve() in protected:
                continue
            out.append(p)
            for suf in (".cache.json", ".face.json"):
                side = p.with_name(p.stem + suf)
                if side.is_file():
                    out.append(side)
    return out


def _collect(root, novels, comfy_output_dirs=None, logs_dir=None,
             updater_dir=None, now=None):
    """{category_id: [Path, ...]} -- the single source for scan and run."""
    now = time.time() if now is None else now
    # The server passes root=None in dev (resolved by the novels helpers);
    # the app root is this file's parent directory's parent either way.
    root = Path(root) if root is not None else HERE.parent
    cols = {c["id"]: [] for c in CATEGORIES}

    # temp: novel _temp trees + the app-root comfy launch log.
    temp_roots = []
    for novel in novels:
        t = Path(novel.root) / "_temp"
        temp_roots.append(t)
        cols["temp"] += _files_under(t, now=now)
    launch_log = root / "_temp" / "comfy_launch.log"
    if launch_log.is_file():
        cols["temp"].append(launch_log)

    # comfy_leftovers: our exact patterns, >7 days, output + staged input.
    out_dirs = (list(comfy_output_dirs) if comfy_output_dirs is not None
                else _comfy_output_dirs(root))
    for d in out_dirs:
        cols["comfy_leftovers"] += [
            p for p in _files_under(d, older_than_days=7, now=now)
            if _COMFY_OUT_RE.match(p.name)]
        in_dir = Path(d).parent / "input"
        cols["comfy_leftovers"] += [
            p for p in _files_under(in_dir, older_than_days=7, now=now)
            if _COMFY_IN_RE.match(p.name)]

    for novel in novels:
        idir = Path(novel.images_dir())
        vdir = Path(novel.videos_dir())
        cols["superseded_stills"] += _superseded_stills(novel)
        if idir.is_dir():
            for p in idir.iterdir():
                if _TAKE_RE.match(p.name):
                    cols["takes"].append(p)
                elif _CLIP_RE.match(p.name):
                    cols["clip_cache"].append(p)
                    side = p.with_name(p.stem + ".h3cache.json")
                    if side.is_file():
                        cols["clip_cache"].append(side)
        cols["release_packages"] += _files_under(vdir / "release_package",
                                                 now=now)
        if vdir.is_dir():
            cols["videos"] += [p for p in vdir.iterdir()
                               if p.is_file() and _VIDEO_RE.match(p.name)]
        vce = Path(novel.voice_dir())
        if vce.is_dir():
            for p in vce.iterdir():
                if _VOICE_RE.match(p.name) or re.match(
                        r"^ch\d{3}_s\d{2}(\.cache\.json|\.txt)$",
                        p.name, re.IGNORECASE):
                    cols["voice_cache"].append(p)

    upd = Path(updater_dir) if updater_dir else (
        Path(tempfile.gettempdir()) / "anime-app-update")
    cols["updater_downloads"] = _files_under(upd, older_than_days=1, now=now)

    logs = Path(logs_dir) if logs_dir else HERE / "logs"
    for sub in (logs, logs / "voice"):
        cols["logs"] += [p for p in _files_under(sub, older_than_days=30,
                                                 now=now)
                         if p.suffix == ".log"]

    # Dedupe (legacy root-layout novels can alias the same dirs).
    for k, files in cols.items():
        seen, uniq = set(), []
        for p in files:
            key = str(p).lower()
            if key not in seen:
                seen.add(key)
                uniq.append(p)
        cols[k] = uniq
    cols["_temp_roots"] = temp_roots
    return cols


def _folders(files, cap=16):
    """Unique parent folders holding `files` (for Open-folder actions)."""
    seen = []
    for p in files:
        d = str(p.parent)
        if d not in seen:
            seen.append(d)
        if len(seen) >= cap:
            break
    return sorted(seen)


def folders_for(root, novels, category, **kw):
    """Folders holding a category's files, derived server-side."""
    if category not in _KNOWN:
        raise ValueError(f"unknown cleanup category: {category}")
    cols = _collect(root, novels, **kw)
    return _folders(cols.get(category, []))


_DATA_SUBDIRS = ("chapters", "scenes", "images", "videos", "voice",
                 "music", "sfx", "characters", "dataset", "_temp", "scripts")
_DATA_FILES = ("novel.json", "pinned.json", "rights_manifest.json")


def _dir_bytes(path, skip=()):
    """Total file bytes under path, skipping resolved dirs in `skip`
    (the novels registry dir and legacy-novel data subdirs, which are
    counted as project data instead of app size)."""
    skip = {str(Path(s).resolve()).lower() for s in skip}
    total, stack = 0, [Path(path)]
    while stack:
        d = stack.pop()
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            try:
                if e.is_dir():
                    if e.name == ".git":
                        continue
                    if str(Path(e.path).resolve()).lower() in skip:
                        continue
                    stack.append(Path(e.path))
                else:
                    total += e.stat().st_size
            except OSError:
                continue
    return total


def _is_legacy(novel, root):
    try:
        return Path(novel.root).resolve() == Path(root).resolve()
    except OSError:
        return False


def _novel_data_bytes(novel, root):
    nroot = Path(novel.root)
    if _is_legacy(novel, root):
        total = sum(_dir_bytes(nroot / sub) for sub in _DATA_SUBDIRS)
        total += sum(_size(nroot / f) for f in _DATA_FILES)
        return total
    return _dir_bytes(nroot)


def _novel_parts(novel, root):
    """Per-folder breakdown of one novel's data (images/videos/voice
    itemised, everything else as "other")."""
    nroot = Path(novel.root)
    parts = {"images": _dir_bytes(novel.images_dir()),
             "videos": _dir_bytes(novel.videos_dir()),
             "voice": _dir_bytes(novel.voice_dir()),
             "dataset": _dir_bytes(nroot / "dataset")}
    total = _novel_data_bytes(novel, root)
    parts["other"] = max(0, total - sum(parts.values()))
    return total, parts


def overview(root, novels):
    """Where the space goes: app files vs project data, per novel."""
    root = Path(root) if root is not None else HERE.parent
    skip = [root / "novels"]
    entries, data_total = [], 0
    for novel in novels:
        b, parts = _novel_parts(novel, root)
        data_total += b
        entries.append({
            "id": getattr(novel, "id", None) or Path(novel.root).name,
            "title": getattr(novel, "title", "") or Path(novel.root).name,
            "bytes": b, "parts": parts})
        if _is_legacy(novel, root):
            skip += [Path(novel.root) / sub for sub in _DATA_SUBDIRS]
    try:
        du = shutil.disk_usage(root)
        disk = {"total": du.total, "free": du.free}
    except Exception:
        disk = None
    return {"app_bytes": _dir_bytes(root, skip=skip),
            "data_bytes": data_total, "novels": entries, "disk": disk}


def reset_all(root, novels, jobs_db=None, logs_dir=None, kits_dir=None):
    """Delete ALL user data, keep the app: every novel folder (legacy
    novels lose only their data subdirs/files), the novels registry,
    job-history DB files, logs, kits and root _temp contents. Settings
    and app binaries are untouched. Returns deleted paths + errors."""
    root = Path(root) if root is not None else HERE.parent
    deleted, errors, freed = [], [], 0

    def _rm(p):
        nonlocal freed
        try:
            freed += _dir_bytes(p) if p.is_dir() else _size(p)
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
            deleted.append(str(p))
        except Exception as e:
            errors.append(f"{p}: {e}")

    novels_dir = (root / "novels").resolve()
    for novel in novels:
        nroot = Path(novel.root)
        if _is_legacy(novel, root):
            for sub in _DATA_SUBDIRS:
                t = nroot / sub
                if t.exists() and t.resolve().parent == nroot.resolve():
                    _rm(t)
            for f in _DATA_FILES:
                t = nroot / f
                if t.is_file():
                    _rm(t)
            continue
        try:
            inside = nroot.resolve().parent == novels_dir
        except OSError:
            inside = False
        if inside and nroot.exists():
            _rm(nroot)
        else:
            errors.append(f"{nroot}: outside novels/ -- remove manually")

    idx = root / "novels" / "index.json"
    if idx.is_file():
        _rm(idx)

    db = Path(jobs_db) if jobs_db else HERE / "jobs.db"
    if db.parent.is_dir():
        for cand in sorted(db.parent.glob(db.name + "*")):
            if cand.is_file():
                _rm(cand)

    for d in (Path(logs_dir) if logs_dir else HERE / "logs",
              Path(kits_dir) if kits_dir else HERE / "kits",
              root / "_temp"):
        if d.is_dir():
            for entry in sorted(d.iterdir()):
                _rm(entry)
    return {"deleted": deleted, "errors": errors, "freed_bytes": freed}


def scan(root, novels, **kw):
    """Read-only inventory: per-category file counts and sizes."""
    cols = _collect(root, novels, **kw)
    cats = []
    total = 0
    for c in CATEGORIES:
        files = cols.get(c["id"], [])
        nbytes = sum(_size(p) for p in files)
        total += nbytes
        cats.append({**{k: c[k] for k in ("id", "label", "detail", "default")
                       if k in c},
                     "warning": bool(c.get("warning")),
                     "folders": _folders(files),
                     "count": len(files), "bytes": nbytes})
    return {"categories": cats, "total_bytes": total,
            "overview": overview(root, novels)}


def run(root, novels, targets, **kw):
    """Delete exactly the selected categories. Raises ValueError on
    unknown/empty targets. The caller must refuse while a render runs."""
    targets = [t for t in (targets or []) if t in _KNOWN]
    if not targets:
        raise ValueError("nothing selected -- pick at least one category "
                         "or cancel")
    cols = _collect(root, novels, **kw)
    results, freed = {}, 0
    for cid in targets:
        files, fbytes, n = cols.get(cid, []), 0, 0
        for p in files:
            try:
                size = p.stat().st_size
                p.unlink()
                fbytes += size
                n += 1
            except OSError:
                continue
        if cid == "temp":
            for t in cols.get("_temp_roots", []):
                for dirpath, _d, _n in os.walk(t, topdown=False):
                    if Path(dirpath) == Path(t):
                        continue
                    try:
                        Path(dirpath).rmdir()
                    except OSError:
                        pass
        results[cid] = {"files": n, "bytes": fbytes}
        freed += fbytes
    return {"freed_bytes": freed, "results": results}
