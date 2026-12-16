"""Storage cleanup tests: scan inventories, run deletes only the
selected categories, manual/pinned stills and fresh/other-project
ComfyUI files are never touched.
Run: cd anime_app && python -m unittest test_cleanup
"""
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import cleanup as cleanup_mod
import server as server_mod
from test_anime_app import AnimeAppCase

DAY = 86400


class FakeNovel:
    def __init__(self, root):
        self.root = Path(root)

    def images_dir(self):
        return self.root / "images"

    def videos_dir(self):
        return self.root / "videos"

    def voice_dir(self):
        return self.root / "voice"


def _write(p, data=b"x" * 10, age_days=0):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    if age_days:
        t = time.time() - age_days * DAY
        os.utime(p, (t, t))
    return p


class CleanupUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cleanup_test_"))
        self.root = self.tmp / "proj"
        self.novel = FakeNovel(self.root / "novels" / "n1")
        n = self.novel.root
        # temp
        _write(n / "_temp" / "junk.bin", b"j" * 100)
        _write(n / "_temp" / "sub" / "deep.tmp", b"d" * 50)
        _write(self.root / "_temp" / "comfy_launch.log", b"L" * 10)
        # stills: scene 1 old/new/manual; scene 2 pin/mid/newer
        img = n / "images"
        _write(img / "ch001_s01_old.png", b"o" * 10, age_days=3)
        _write(img / "ch001_s01_old.cache.json", b"c" * 5, age_days=3)
        _write(img / "ch001_s01_new.png", b"n" * 20, age_days=1)
        _write(img / "ch001_s01_manual_ab12cd34.png", b"m" * 30)
        _write(img / "ch001_s02_pin.png", b"p" * 10, age_days=5)
        _write(img / "ch001_s02_mid.png", b"m" * 10, age_days=3)
        _write(img / "ch001_s02_newer.png", b"w" * 10, age_days=1)
        (n / "pinned.json").write_text(json.dumps(
            {"ch001": {"2": {"still": str(img / "ch001_s02_pin.png"),
                             "note": "keep"}}}), encoding="utf-8")
        # takes / clip cache / voice / videos / release duplicates
        _write(img / "ch001_h301_t1.mp4", b"t" * 40)
        _write(img / "ch001_h301.mp4", b"c" * 40)
        _write(img / "ch001_h301.h3cache.json", b"{}")
        _write(n / "voice" / "ch001_s01.wav", b"v" * 15)
        _write(n / "voice" / "ch001_s01.cache.json", b"{}")
        _write(n / "videos" / "ch001_youtube.mp4", b"V" * 100)
        _write(n / "videos" / "release_package" / "ch001" / "ep.mp4",
               b"R" * 60)
        # comfy leftovers: old ours, fresh ours, old other-project
        self.comfy_out = self.tmp / "ComfyShared" / "output"
        self.comfy_in = self.tmp / "ComfyShared" / "input"
        _write(self.comfy_out / f"ch001_s01_{'a' * 32}.png", b"o" * 10,
               age_days=8)
        _write(self.comfy_out / f"ch001_h301_9101_{'a' * 32}_00001_.mp4",
               b"o" * 20, age_days=8)
        _write(self.comfy_out / f"ch001_s01_{'b' * 32}.png", b"f" * 10)
        _write(self.comfy_out / "other_project.png", b"x" * 10, age_days=30)
        _write(self.comfy_in / f"ch001_s01_x_{'c' * 64}.png", b"i" * 10,
               age_days=8)
        # logs + updater downloads
        self.logs = self.tmp / "logs"
        _write(self.logs / "oldjob.log", b"l" * 10, age_days=40)
        _write(self.logs / "newjob.log", b"l" * 10)
        self.upd = self.tmp / "anime-app-update"
        _write(self.upd / "AnimeApp-Setup.exe", b"u" * 50, age_days=2)
        _write(self.upd / "fresh.part", b"u" * 50)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _kw(self):
        return dict(comfy_output_dirs=[self.comfy_out],
                    logs_dir=self.logs, updater_dir=self.upd)

    def _cat(self, scan, cid):
        return next(c for c in scan["categories"] if c["id"] == cid)

    def test_scan_categories_and_sizes(self):
        s = cleanup_mod.scan(self.root, [self.novel], **self._kw())
        self.assertEqual(self._cat(s, "temp")["bytes"], 160)
        self.assertEqual(self._cat(s, "temp")["count"], 3)
        self.assertEqual(self._cat(s, "comfy_leftovers")["count"], 3)
        # s01: old png + its cache sidecar; s02: mid only (pin protected,
        # manual kept, newest kept).
        self.assertEqual(self._cat(s, "superseded_stills")["count"], 3)
        self.assertEqual(self._cat(s, "takes")["count"], 1)
        self.assertEqual(self._cat(s, "clip_cache")["count"], 2)
        self.assertEqual(self._cat(s, "voice_cache")["count"], 2)
        self.assertEqual(self._cat(s, "videos")["count"], 1)
        self.assertEqual(self._cat(s, "release_packages")["count"], 1)
        self.assertEqual(self._cat(s, "logs")["count"], 1)
        self.assertEqual(self._cat(s, "updater_downloads")["count"], 1)
        self.assertGreater(s["total_bytes"], 0)
        # scan never deletes
        self.assertTrue((self.novel.root / "_temp" / "junk.bin").is_file())

    def test_run_deletes_only_selected_and_protects(self):
        r = cleanup_mod.run(self.root, [self.novel],
                            ["temp", "superseded_stills", "comfy_leftovers"],
                            **self._kw())
        self.assertEqual(r["results"]["temp"]["files"], 3)
        self.assertEqual(r["results"]["temp"]["bytes"], 160)
        n = self.novel.root
        self.assertFalse((n / "_temp" / "junk.bin").exists())
        self.assertFalse((self.root / "_temp" / "comfy_launch.log").exists())
        # stills: superseded gone, newest/manual/pinned kept
        self.assertFalse((n / "images" / "ch001_s01_old.png").exists())
        self.assertFalse((n / "images" / "ch001_s01_old.cache.json").exists())
        self.assertFalse((n / "images" / "ch001_s02_mid.png").exists())
        self.assertTrue((n / "images" / "ch001_s01_new.png").is_file())
        self.assertTrue((n / "images" / "ch001_s01_manual_ab12cd34.png").is_file())
        self.assertTrue((n / "images" / "ch001_s02_pin.png").is_file())
        self.assertTrue((n / "images" / "ch001_s02_newer.png").is_file())
        # comfy: old ours gone; fresh + other-project kept
        self.assertFalse((self.comfy_out / f"ch001_s01_{'a' * 32}.png").exists())
        self.assertTrue((self.comfy_out / f"ch001_s01_{'b' * 32}.png").is_file())
        self.assertTrue((self.comfy_out / "other_project.png").is_file())
        # unselected categories untouched
        self.assertTrue((n / "images" / "ch001_h301_t1.mp4").is_file())
        self.assertTrue((n / "videos" / "ch001_youtube.mp4").is_file())

    def test_folders_for_open(self):
        folders = cleanup_mod.folders_for(self.root, [self.novel], "temp",
                                          **self._kw())
        self.assertIn(str(self.novel.root / "_temp"), folders)
        self.assertIn(str(self.novel.root / "_temp" / "sub"), folders)
        s = cleanup_mod.scan(self.root, [self.novel], **self._kw())
        self.assertTrue(self._cat(s, "temp")["folders"])
        with self.assertRaises(ValueError):
            cleanup_mod.folders_for(self.root, [self.novel], "bogus",
                                    **self._kw())

    def test_overview_parts_and_disk(self):
        ov = cleanup_mod.overview(self.root, [self.novel])
        parts = ov["novels"][0]["parts"]
        self.assertGreater(parts["images"], 0)
        self.assertIn("dataset", parts)
        self.assertIn("other", parts)
        self.assertTrue(ov["disk"] and ov["disk"]["total"] > 0)
        self.assertLessEqual(
            parts["images"] + parts["videos"] + parts["voice"]
            + parts["other"], ov["novels"][0]["bytes"] + 1)

    def test_overview_app_vs_data(self):
        _write(self.root / "anime_app" / "server.py", b"s" * 100)
        ov = cleanup_mod.overview(self.root, [self.novel])
        self.assertGreaterEqual(ov["app_bytes"], 100)
        self.assertGreater(ov["data_bytes"], 0)
        self.assertEqual(len(ov["novels"]), 1)
        # Novel bytes must not also count toward app size.
        self.assertLess(ov["app_bytes"], 100 + ov["data_bytes"])

    def test_reset_all_keeps_app_and_settings(self):
        _write(self.root / "anime_app" / "server.py", b"s" * 100)
        _write(self.root / "anime_app" / "config.json", b"{}")
        _write(self.root / "novels" / "index.json", b"{}")
        db = self.tmp / "jobs.db"
        _write(db, b"d" * 10)
        _write(self.tmp / "jobs.db-wal", b"w" * 5)
        logs = self.tmp / "logs"
        _write(logs / "a.log", b"l" * 5)
        kits = self.tmp / "kits"
        _write(kits / "k.zip", b"k" * 5)
        r = cleanup_mod.reset_all(self.root, [self.novel], jobs_db=db,
                                  logs_dir=logs, kits_dir=kits)
        self.assertFalse(self.novel.root.exists())
        self.assertFalse((self.root / "novels" / "index.json").exists())
        self.assertFalse(db.exists())
        self.assertFalse((self.tmp / "jobs.db-wal").exists())
        self.assertEqual(list(logs.iterdir()), [])
        self.assertEqual(list(kits.iterdir()), [])
        self.assertTrue((self.root / "anime_app" / "server.py").is_file())
        self.assertTrue((self.root / "anime_app" / "config.json").is_file())
        self.assertGreater(r["freed_bytes"], 0)
        self.assertEqual(r["errors"], [])

    def test_reset_all_legacy_keeps_app_root(self):
        legacy = FakeNovel(self.root)
        _write(self.root / "images" / "x.png", b"i" * 10)
        _write(self.root / "chapters" / "c.txt", b"c" * 10)
        _write(self.root / "anime_app" / "server.py", b"s" * 10)
        _write(self.root / "novel.json", b"{}")
        cleanup_mod.reset_all(self.root, [legacy],
                              jobs_db=self.tmp / "no.db",
                              logs_dir=self.tmp / "no_logs",
                              kits_dir=self.tmp / "no_kits")
        self.assertFalse((self.root / "images").exists())
        self.assertFalse((self.root / "chapters").exists())
        self.assertFalse((self.root / "novel.json").exists())
        self.assertTrue((self.root / "anime_app" / "server.py").is_file())

    def test_scan_tolerates_none_root(self):
        # The dev server runs with root=None; scan must resolve the
        # app root itself instead of Path(None) crashing (live 500 bug).
        s = cleanup_mod.scan(None, [self.novel], **self._kw())
        self.assertTrue(s["categories"])

    def test_run_requires_known_nonempty_targets(self):
        with self.assertRaises(ValueError):
            cleanup_mod.run(self.root, [self.novel], [], **self._kw())
        with self.assertRaises(ValueError):
            cleanup_mod.run(self.root, [self.novel], ["bogus"], **self._kw())


class CleanupEndpointTests(AnimeAppCase):
    def test_scan_and_run_endpoints(self):
        _write(self.novel / "_temp" / "junk.bin", b"j" * 100)
        _write(self.novel / "videos" / "ch001_youtube.mp4", b"V" * 50)
        with self.make_client() as client:
            r = client.get("/api/cleanup/scan")
            self.assertEqual(r.status_code, 200, r.text)
            self.assertIn("overview", r.json())
            cats = {c["id"]: c for c in r.json()["categories"]}
            self.assertEqual(cats["temp"]["bytes"], 100)
            self.assertEqual(cats["videos"]["count"], 1)
            self.assertFalse(cats["videos"]["default"])
            # Empty selection rejected; mid-render refused.
            r = client.post("/api/cleanup/run", json={"targets": []})
            self.assertEqual(r.status_code, 422)
            with mock.patch.object(server_mod.jobs.JobStore, "has_active",
                                   lambda self: True):
                r = client.post("/api/cleanup/run",
                                json={"targets": ["temp"]})
                self.assertEqual(r.status_code, 409)
            r = client.post("/api/cleanup/run", json={"targets": ["temp"]})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["freed_bytes"], 100)
            self.assertFalse((self.novel / "_temp" / "junk.bin").exists())
            # The finished video survives a temp-only cleanup.
            self.assertTrue((self.novel / "videos" / "ch001_youtube.mp4")
                            .is_file())

    def test_open_folder_endpoint(self):
        _write(self.novel / "_temp" / "junk.bin", b"j" * 10)
        with mock.patch.object(server_mod.subprocess, "Popen") as popen, \
                self.make_client() as client:
            r = client.post("/api/cleanup/open", json={"category": "bogus"})
            self.assertEqual(r.status_code, 422)
            r = client.post("/api/cleanup/open", json={"category": "temp"})
            self.assertEqual(r.status_code, 200, r.text)
            opened = r.json()["opened"]
            want = str((self.novel / "_temp").resolve()).lower()
            self.assertTrue(any(o.lower() == want for o in opened))
            self.assertTrue(popen.called)
            self.assertEqual(popen.call_args[0][0][0], "explorer.exe")

    def test_overview_endpoint(self):
        _write(self.novel / "images" / "x.png", b"i" * 10)
        with self.make_client() as client:
            r = client.get("/api/cleanup/overview")
            self.assertEqual(r.status_code, 200, r.text)
            ov = r.json()
            self.assertGreaterEqual(ov["app_bytes"], 0)
            self.assertGreater(ov["data_bytes"], 0)
            self.assertEqual(len(ov["novels"]), 1)
            self.assertGreater(ov["novels"][0]["parts"]["images"], 0)

    def test_reset_requires_typed_confirm_and_idle(self):
        with self.make_client() as client:
            r = client.post("/api/cleanup/reset", json={"confirm": "yes"})
            self.assertEqual(r.status_code, 422)
            with mock.patch.object(server_mod.jobs.JobStore, "has_active",
                                   lambda self: True):
                r = client.post("/api/cleanup/reset",
                                json={"confirm": "RESET"})
                self.assertEqual(r.status_code, 409)


if __name__ == "__main__":
    unittest.main()
