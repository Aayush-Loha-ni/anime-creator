"""The script phase must survive a malformed answer, must not start a
second llama-server, and must not flatten the episode's camera language.

ch019 (2026-10-22): three consecutive 40-scene answers were rejected by
json.loads, each cost ~10 minutes on the CPU-only llama-server, and the
render died at "Script generation failed 3x". Separately, the dashboard and
the watchdog each launched a llama-server 25s apart; the loser never served
and stranded 7.2GB of RAM on a 31GB box.

Every assertion here fails without the fix it pins.
"""
import collections
import inspect
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import episode_producer as ep
from pipeline import httpio


def _scene(i):
    return {"scene_number": i, "type": "action", "characters": ["edvyn_crael"],
            "narration": f"Line number {i} says something new.",
            "dialogue": "", "image_prompt": "close-up, dim light, anime",
            "stages": []}


class ScriptSalvageTests(unittest.TestCase):
    def test_valid_array_parses(self):
        good = json.dumps([_scene(i) for i in range(1, 41)])
        self.assertEqual(len(ep._parse_scenes(good)), 40)

    def test_one_broken_object_still_yields_the_rest(self):
        good = json.dumps([_scene(i) for i in range(1, 41)], indent=2)
        broken = good.replace('"Line number 7 says something new."',
                              '"Line number 7 says "something" new."', 1)
        with self.assertRaises(ValueError):
            json.loads(broken)          # the whole blob is unusable
        scenes = ep._parse_scenes(broken)
        self.assertIsNotNone(scenes)
        self.assertEqual(len(scenes), 39)
        self.assertNotIn(7, [s["scene_number"] for s in scenes])

    def test_truncated_array_salvages_the_complete_objects(self):
        full = json.dumps([_scene(i) for i in range(1, 41)], indent=2)
        scenes = ep._parse_scenes(full[:int(len(full) * 0.6)])
        self.assertIsNotNone(scenes)
        self.assertGreaterEqual(len(scenes), 20)

    def test_characters_array_alone_is_not_a_scene_list(self):
        # The old fallback handed back ["edvyn_crael"] - the characters array
        # of scene 1 - and the caller called it "not a JSON array of scenes".
        broken = ('[{"scene_number": 1, "characters": ["edvyn_crael"], '
                  '"narration": "He said it."}, {"scene_number": 2, '
                  '"narration": "She said it."')
        scenes = ep._parse_scenes(broken)
        self.assertEqual([s["scene_number"] for s in scenes], [1])

    def test_salvaged_script_passes_the_probe(self):
        good = json.dumps([_scene(i) for i in range(1, 41)], indent=2)
        broken = good.replace('"Line number 7 says something new."',
                              '"Line number 7 says "something" new."', 1)
        self.assertIsNone(ep._probe_reason(broken, 40))


class LlmLaunchGuardTests(unittest.TestCase):
    def test_no_second_llama_server_while_one_is_loading(self):
        with patch.object(ep, "llm_health", return_value=False), \
                patch.object(httpio, "http_get", return_value={"status": "ok",
                                                            "loaded": True}), \
                patch.object(ep, "_llm_server_pids", return_value=[4242]), \
                patch.object(ep, "_launch_detached") as launch:
            ep.ensure_services(auto_start=True, wait_s=0)
        self.assertFalse(launch.called,
                         "a second llama-server was launched while one was "
                         "still loading - it loses the bind race and strands "
                         "its model in RAM")

    def test_healthy_comfy_launch_is_recorded_once(self):
        # Regression (ch015 app render): ComfyUI died mid-clips and crash
        # recovery found no recorded launch to recall, because nothing
        # recorded a cold-started backend while it was alive. Capture
        # must record from the live owner cmdline, once per process.
        with patch.object(ep, "_COMFY_LAUNCH_RECORDED", False), \
                patch.object(ep, "_comfy_owner_cmd",
                             return_value=(4242, '"py" main.py --port 8188')) as owner, \
                patch.object(ep, "_comfy_argv",
                             return_value=(["py", "main.py"], "C:/comfy")) as argv_m, \
                patch.object(ep, "_remember_comfy_launch") as remember:
            ep._capture_comfy_launch()
            ep._capture_comfy_launch()
        owner.assert_called_once()
        argv_m.assert_called_once()
        remember.assert_called_once_with(["py", "main.py"], "C:/comfy")

    def test_llm_is_launched_when_no_server_exists(self):
        with patch.object(ep, "llm_health", return_value=False), \
                patch.object(httpio, "http_get", return_value={"status": "ok",
                                                            "loaded": True}), \
                patch.object(ep, "_llm_server_pids", return_value=[]), \
                patch.object(ep, "_launch_detached") as launch:
            ep.ensure_services(auto_start=True, wait_s=0)
        self.assertTrue(launch.called)


class _FakeProc:
    def __init__(self, polls):
        self._polls = list(polls)
        self.returncode = None

    def poll(self):
        self.returncode = self._polls.pop(0) if self._polls else None
        return self.returncode


class ComfyRelaunchTests(unittest.TestCase):
    def test_relaunch_retries_after_early_exit(self):
        # Regression (ch015): a relaunch fired at the teardown instant
        # exits rc=1 while the identical argv starts fine seconds later.
        # The helper must drain and retry instead of giving up.
        dead = _FakeProc([1])
        alive = _FakeProc([None])
        with patch.object(ep.time, "sleep", lambda *_a: None), \
                patch.object(ep, "ensure_comfyui",
                             side_effect=[False, False, True]), \
                patch.object(ep, "_launch_detached",
                             side_effect=[dead, alive]) as launch, \
                patch.object(ep, "_wait_vram_drained") as drain, \
                patch.object(ep, "_comfy_owner_cmd",
                             return_value=(None, None)):
            self.assertTrue(
                ep._launch_and_wait_comfy(["py", "main.py"], "C:/comfy"))
        self.assertEqual(launch.call_count, 2)
        drain.assert_called_once()

    def test_relaunch_gives_up_after_three_exits(self):
        procs = [_FakeProc([1]) for _ in range(3)]
        with patch.object(ep.time, "sleep", lambda *_a: None), \
                patch.object(ep, "ensure_comfyui", return_value=False), \
                patch.object(ep, "_launch_detached",
                             side_effect=procs) as launch, \
                patch.object(ep, "_wait_vram_drained"), \
                patch.object(ep, "_comfy_owner_cmd",
                             return_value=(None, None)):
            self.assertFalse(
                ep._launch_and_wait_comfy(["py", "main.py"], "C:/comfy"))
        self.assertEqual(launch.call_count, 3)


class LaunchDetachedTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows launch branch")
    def test_windows_launch_redirects_to_log_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td, \
                patch.object(ep, "ROOT", Path(td)), \
                patch.dict(os.environ,
                           {"PYTHONHOME": "C:/embedded-python",
                            "PYTHONPATH": str(Path(td) / "anime_app")
                            + os.pathsep + "C:/keepme"}), \
                patch.object(ep.subprocess, "Popen",
                             return_value=_FakeProc([None])) as popen:
            proc = ep._launch_detached(["py", "main.py"])
            self.assertIsNotNone(proc)
            _, kwargs = popen.call_args
            self.assertIsNotNone(kwargs.get("stdout"))
            self.assertEqual(kwargs.get("stderr"), ep.subprocess.STDOUT)
            self.assertTrue((Path(td) / "_temp" / "comfy_launch.log").is_file())
            # The desktop sidecar's PYTHONHOME/PYTHONPATH (build_sidecar.py)
            # must not leak into venv children: ComfyUI died at import with
            # "SRE module mismatch" from the embedded python's stdlib.
            self.assertNotIn("PYTHONHOME", kwargs.get("env") or {})
            self.assertEqual((kwargs.get("env") or {}).get("PYTHONPATH"),
                             "C:/keepme")


class ComfyWaitTests(unittest.TestCase):
    def test_timeout_with_dead_backend_raises_unreachable(self):
        # ch20 s5: aimdo aborted ComfyUI mid-prompt; polling timed out and
        # the callers' dead-backend recovery never fired. A timeout with the
        # backend down must surface as the unreachable error they catch.
        with patch.object(httpio, "http_get", return_value={}), \
                patch.object(ep, "ensure_comfyui", return_value=False), \
                patch.object(ep.time, "sleep", lambda *_: None):
            with self.assertRaises(httpio.ComfyUIError) as cm:
                ep._comfy_wait("pid", 2, 0, "h3")
        self.assertIn("unreachable", str(cm.exception).lower())

    def test_timeout_with_healthy_backend_returns_none(self):
        with patch.object(httpio, "http_get", return_value={}), \
                patch.object(ep, "ensure_comfyui", return_value=True), \
                patch.object(ep.time, "sleep", lambda *_: None):
            self.assertIsNone(ep._comfy_wait("pid", 2, 0, "h3"))


class ManualVideoPromptTests(unittest.TestCase):
    def _scene(self, **kw):
        s = {"scene_number": 1, "image_prompt": "a man before a burning mill",
             "characters": [], "narration": "He watched it burn.",
             "shot_size": "wide", "camera_move": "push-in", "mood": "tense"}
        s.update(kw)
        return s

    def test_custom_video_prompt_used_verbatim(self):
        s = self._scene(video_prompt="slow orbit around the mill, embers rising")
        self.assertEqual(ep._h3_prompt_base(s),
                         "slow orbit around the mill, embers rising")

    def test_blank_video_prompt_uses_composed_prompt(self):
        auto = ep._h3_prompt_base(self._scene())
        blank = ep._h3_prompt_base(self._scene(video_prompt="  "))
        self.assertEqual(auto, blank)
        self.assertIn("a man before a burning mill", auto)

    def test_video_prompt_invalidates_clip_cache_but_not_still(self):
        a = self._scene()
        b = self._scene(video_prompt="completely different prompt")
        self.assertNotEqual(ep._h3_cache_fingerprint(a)["prompt"],
                            ep._h3_cache_fingerprint(b)["prompt"])
        self.assertEqual(ep._visual_fingerprint(a)["hash"],
                         ep._visual_fingerprint(b)["hash"])


class ScriptFileTests(unittest.TestCase):
    """A user-supplied script replaces the LLM script phase."""

    def _write(self, text, suffix=".txt"):
        f = tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False,
                                       encoding="utf-8")
        f.write(text)
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_plain_text_paragraphs_and_separators_become_scenes(self):
        p = self._write("First line one.\nStill first.\n\nSecond scene.\n---\nThird scene.\n")
        scenes = ep.load_script_file(p, 1)
        self.assertEqual([s["scene_number"] for s in scenes], [1, 2, 3])
        self.assertEqual(scenes[0]["narration"], "First line one. Still first.")
        self.assertEqual(scenes[1]["narration"], "Second scene.")
        self.assertEqual(scenes[2]["narration"], "Third scene.")
        self.assertEqual(scenes[0]["characters"], [])

    def test_json_scene_list_keeps_provided_fields(self):
        data = [{"narration": "a", "image_prompt": "wide mill at night",
                 "characters": ["klein"], "camera_move": "push-in"},
                {"narration": "b"}]
        scenes = ep.load_script_file(self._write(json.dumps(data), ".json"), 1)
        self.assertEqual(len(scenes), 2)
        self.assertEqual(scenes[0]["image_prompt"], "wide mill at night")
        self.assertEqual(scenes[0]["characters"], ["klein"])
        self.assertEqual(scenes[0]["camera_move"], "push-in")
        self.assertEqual(scenes[1]["scene_number"], 2)

    def test_dict_with_scenes_key_and_invalid_entries(self):
        text = json.dumps({"scenes": ["one", {"narration": "two"},
                                      {"image_prompt": "no speech"}, 7]})
        scenes = ep.load_script_file(self._write(text, ".json"), 1)
        self.assertEqual([s["narration"] for s in scenes], ["one", "two"])

    def test_empty_script_raises(self):
        with self.assertRaises(ValueError):
            ep.load_script_file(self._write("   \n\n  \n"), 1)

    def test_custom_script_never_reads_or_writes_the_scenes_cache(self):
        src = inspect.getsource(ep._produce_inner)
        self.assertLess(src.index("if script_file:"),
                        src.index("elif scenes_file.exists():"),
                        "a cached chapter script must not win over the "
                        "user's custom script")
        # and the CLI exposes it
        self.assertIn('"--script-file"', inspect.getsource(ep.main))


class H3VramGateTests(unittest.TestCase):
    def test_gate_unloads_llm_before_measuring(self):
        # Regression (ch015 continue): resident llama inflated the
        # board-total fallback measurement past the headroom threshold,
        # provoking a ComfyUI restart that cannot free llama VRAM and
        # whose relaunch raced the teardown. The clip phase needs no
        # LLM, so the gate must unload it before measuring.
        with patch.object(ep, "unload_llm") as unload, \
                patch.object(ep, "_measured_resident_mib",
                             return_value=500) as measure:
            ep._h3_vram_gate()
        unload.assert_called_once()
        measure.assert_called_once()


class ShotDiversityTests(unittest.TestCase):
    """The diversity enforcer must SPREAD the pool, not fill it front to back.

    ch019 shipped 16 push-in + 16 pull-out and zero static / handheld /
    dutch angles: "the first pool value with room left" filled one value to
    the cap, then the next, so a 40-scene episode used two camera moves.
    """

    @staticmethod
    def _flat_scenes(n=40):
        return [{"scene_number": i, "camera_move": "static", "angle": "eye-level",
                 "mood": "tense", "shot_size": "medium", "animation_hint": "static",
                 "image_prompt": "a room", "characters": [], "narration": "n"}
                for i in range(1, n + 1)]

    def test_camera_moves_use_the_whole_pool(self):
        out = ep._enforce_shot_diversity(self._flat_scenes())
        moves = collections.Counter(s["camera_move"] for s in out)
        self.assertGreaterEqual(len(moves), 5,
                                f"only {len(moves)} camera moves used: {moves}")
        cap = int(len(out) * 0.4)
        self.assertTrue(all(v <= cap for v in moves.values()), moves)

    def test_angles_use_the_whole_pool(self):
        out = ep._enforce_shot_diversity(self._flat_scenes())
        angles = collections.Counter(s["angle"] for s in out)
        self.assertGreaterEqual(len(angles), 5,
                                f"only {len(angles)} angles used: {angles}")


class NewCharacterDetectionTests(unittest.TestCase):
    """A chapter names people it never SHOWS; they must still be learned.

    ch020 put Aldric Grent in 5 scenes and Corvin Hest in 1 - both
    off-screen (a newspaper headline, a spoken name, a death report) - so the
    on-screen cast was all-known and the learning call was skipped entirely.
    Grent recurs through ch044, so the chapter that finally shows him would
    inherit whatever face the model invents that day.
    """

    def setUp(self):
        # Hermetic bible: edvyn_crael known, aldric_grent not. (The
        # machine-local bible differs per box and is absent in CI.)
        _p = patch.object(ep, "CHAR_BIBLE", {
            "characters": {"edvyn_crael": {"full_name": "Edvyn Crael"}},
            "settings": {}})
        _p.start()
        self.addCleanup(_p.stop)

    def test_off_screen_character_is_learned_with_an_all_known_cast(self):
        payload = json.dumps({"aldric_grent": {
            "full_name": "Aldric Grent", "role": "Assemblyman",
            "danbooru_tags": "1boy, middle aged, grey hair, dark suit",
            "prompt_tags": "a middle aged man with grey hair in a dark suit"}})
        with patch.object(ep, "llm_chat", return_value=payload) as chat, \
             patch.object(ep, "dump_json_atomic"):
            added = ep._learn_new_characters(["edvyn_crael"], None, 20)
        self.addCleanup(ep.CHAR_BIBLE.get("characters", {}).pop,
                        "aldric_grent", None)
        self.assertTrue(chat.called,
                        "the learning call was skipped - a chapter whose "
                        "on-screen cast is all-known never asks about anyone "
                        "else")
        self.assertIn("aldric_grent", added)

    def test_a_known_character_is_never_re_added_under_another_key(self):
        payload = json.dumps({"edvyn": {
            "full_name": "Edvyn Crael", "danbooru_tags": "1boy, dark hair",
            "prompt_tags": "a man with dark hair"}})
        with patch.object(ep, "llm_chat", return_value=payload), \
             patch.object(ep, "dump_json_atomic"):
            added = ep._learn_new_characters(["edvyn_crael"], None, 20)
        self.addCleanup(ep.CHAR_BIBLE.get("characters", {}).pop, "edvyn", None)
        self.assertNotIn("edvyn", added,
                         "a known character re-described under another key "
                         "would fork the bible")


if __name__ == "__main__":
    unittest.main()
