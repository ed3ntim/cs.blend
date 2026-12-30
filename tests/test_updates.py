# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Suite update: what is offered, what gets installed, what stays."""

import os
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

import bpy

from cs_blend import catalog, loader, updates
from cs_blend.kit import updater

KIT = updates.KIT


class FirstStartTest(unittest.TestCase):
    def setUp(self):
        import copy
        self.kit = copy.copy(KIT)
        self.kits = updates._module_kits()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.kit.addon_dir = tmp.name
        self.kit.user_path = lambda: tmp.name
        self.kit._run = mock.Mock()
        self.kit.check = mock.Mock()
        app = mock.patch.object(updates, "bpy")
        self.app = app.start().app
        self.addCleanup(app.stop)
        self.app.online_access = True

    def test_offline_then_first_online_then_normal_checks(self):
        self.app.online_access = False
        self.kit._daily_check()
        self.kit._run.assert_not_called()
        self.assertEqual(self.kit._read_cache(), {})
        self.app.online_access = True
        self.kit._daily_check()
        self.kit._run.assert_called_once()
        with mock.patch.object(updater, "latest_release", return_value={"version": "0.0.1"}) as latest:
            result = self.kit._run.call_args.args[0]()
        self.assertEqual(result, ("initial", ([], {})))
        self.assertEqual({c.args[0] for c in latest.call_args_list}, {k.repo for k in self.kits.values()})
        self.finish(result)
        self.kit._daily_check()
        self.kit._run.assert_called_once()
        self.kit._write_cache(checked=1)
        with mock.patch.object(updates.buttons, "bpy", updates.bpy):
            self.kit._daily_check()
        self.kit.check.assert_called_once_with(popup=True)

    def finish(self, result):
        self.kit._result = (result, None)
        self.kit._thread = mock.Mock()
        self.kit._thread.is_alive.return_value = False
        with mock.patch.object(updates, "_notice"), mock.patch.object(updates.buttons, "_redraw"):
            self.assertIsNone(self.kit._poll_update())

    def test_partial_failure_retries_only_the_failed_module(self):
        kits = {mid: self.kits[mid] for mid in ("cs_sticker", "cs_weapon")}
        release = {"version": "90.0.0", "digest": "sha256:test"}
        with mock.patch.object(updater, "latest_release", return_value=release), \
                mock.patch.object(updater, "install", side_effect=[updater.UpdateError("offline"), None]) as install:
            done, failed = self.kit._initial_update(kits)
        self.assertEqual(done, ["cs.weapon 90.0.0"])
        self.assertIn("offline", failed["cs_sticker"])
        self.assertEqual(install.call_args.args[3], ("weapons/bundled",))
        self.finish(("initial", (done, failed)))
        self.assertIn("Restart", self.kit.update_text)
        self.assertEqual(self.kit._read_cache()["initial_pending"], ["cs_sticker"])
        self.kit.installed = ""
        self.kit._daily_check()
        with mock.patch.object(self.kit, "_initial_update") as initial:
            self.kit._run.call_args.args[0]()
        self.assertEqual(list(initial.call_args.args[0]), ["cs_sticker"])

    def test_repeated_error_does_not_block_regular_checks(self):
        self.kit._write_cache(checked=1, initial_pending=["cs_map"])
        with mock.patch.object(updates.buttons, "bpy", updates.bpy):
            self.finish(("initial", ([], {"cs_map": "unavailable"})))
        self.kit.check.assert_called_once_with(popup=True)

    def test_existing_profile_never_installs_without_confirmation(self):
        self.kit._write_cache(checked=1)
        with mock.patch.object(updates.buttons, "bpy", updates.bpy):
            self.kit._daily_check()
        self.kit.check.assert_called_once_with(popup=True)
        self.kit._run.assert_not_called()

    def test_no_unverified_download_or_checkout_write(self):
        with mock.patch.object(updater, "latest_release", return_value={"version": "90.0.0"}), \
                mock.patch.object(updater, "install") as install:
            done, failed = self.kit._initial_update(self.kits)
            self.assertFalse(done)
            self.assertEqual(set(failed), set(self.kits))
            with mock.patch.object(updater, "is_checkout", return_value=True):
                self.assertRaises(updater.UpdateError, self.kit._initial_update, self.kits)
            install.assert_not_called()

    def test_broken_module_is_installed_again(self):
        sticker = loader.state("cs_sticker")
        have = updates._installed("cs_sticker")
        updates._replaced.clear()
        self.addCleanup(updates._replaced.clear)
        with mock.patch.object(sticker, "status", loader.ERROR), \
                mock.patch.object(updater, "latest_release") as latest, \
                mock.patch.object(updater, "install") as install:
            kits = {"cs_sticker": updates._module_kits()["cs_sticker"]}
            self.assertEqual(kits["cs_sticker"].protected, ("stickers/bundled",))
            self.kit.kits = kits
            latest.return_value = {"version": "0.0.1", "digest": "sha256:test"}
            self.assertEqual(self.kit._newer(suite=False), ([], []), "never an older version")
            latest.return_value = {"version": have, "digest": "sha256:test"}
            self.assertEqual(self.kit._newer(suite=False)[0][0]["installed"], "not working")
            self.assertEqual(self.kit._initial_update(kits), ([f"cs.sticker {have}"], {}))
            install.assert_called_once()
            self.assertEqual(self.kit._newer(suite=False), ([], []), "not again before the restart")

    def test_manifest_texts_fit_blenders_limit(self):
        import tomllib
        with open(os.path.join(updates.HERE, "blender_manifest.toml"), "rb") as fh:
            manifest = tomllib.load(fh)
        for text in (manifest["tagline"], *manifest["permissions"].values()):
            self.assertLessEqual(len(text), 64, text)

    def test_missing_public_module_recovery(self):
        for mid, kit in self.kits.items():
            self.assertEqual(updates._PUBLIC[mid], kit.protected)
            self.assertEqual(kit.repo, "ed3ntim/" + catalog.BY_ID[mid].name)
            self.assertEqual(kit.asset, mid + ".zip")
        missing = mock.Mock(loaded=False, status=loader.MISSING)
        with mock.patch.object(loader, "state", return_value=missing), \
                mock.patch.object(loader, "standalone_key", return_value=None), \
                mock.patch.object(catalog, "MODULES_DIR", self.kit.addon_dir):
            recovered = updates._module_kits()
            self.assertEqual(recovered["cs_weapon"].protected, ("weapons/bundled",))
            self.assertEqual(updates._installed("cs_weapon"), "0.0.0")
            missing.status = loader.DISABLED
            self.assertFalse(updates._module_kits())


class UpdateTest(unittest.TestCase):
    def setUp(self):
        self.newest = {}    # repo -> version, everything else has no release
        self.kits = updates._module_kits()

        def latest(repo, asset):
            if repo not in self.newest:
                raise updater.NoRelease("No public release yet")
            if isinstance(self.newest[repo], Exception):
                raise self.newest[repo]
            return {"version": self.newest[repo], "url": repo, "digest": ""}
        for patch in (mock.patch.object(updater, "latest_release", latest),
                      mock.patch.object(KIT, "kits", self.kits, create=True)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(setattr, KIT, "release", None)

    def test_only_public_modules(self):
        self.assertEqual(set(self.kits), {"cs_sticker", "cs_charm", "cs_weapon", "cs_agent", "cs_map", "cs_chicken"}
                         & set(loader.loaded_ids()))

    def test_offers_every_newer_module_at_once(self):
        self.assertIsNone(KIT.find())
        self.newest = {"ed3ntim/cs.sticker": "99.0.0", "ed3ntim/cs.charm": "0.0.1", "ed3ntim/cs.chicken": "99.1.0"}
        KIT.release = KIT.find()
        self.assertEqual(KIT.release["version"], "cs.sticker 99.0.0, cs.chicken 99.1.0")
        self.assertEqual(len(KIT.news()), 4)
        self.newest["ed3ntim/cs.blend"] = "99.0.0"    # the suite brings its modules
        self.assertEqual(KIT.find()["version"], "cs.blend 99.0.0")

    def test_one_failing_repo_does_not_hide_the_others(self):
        self.newest = {"ed3ntim/cs.sticker": updater.UpdateError("GitHub limit reached")}
        self.assertRaisesRegex(updater.UpdateError, "limit", KIT.find)
        self.newest["ed3ntim/cs.charm"] = "99.0.0"
        self.assertEqual(KIT.find()["version"], "cs.charm 99.0.0")

    def test_checkout_is_never_overwritten(self):
        with mock.patch.object(updater, "install") as install:
            self.assertRaisesRegex(updater.UpdateError, "git", KIT.apply, {"parts": []})
        install.assert_not_called()

    def test_install_into_the_suite(self):
        with tempfile.TemporaryDirectory() as tmp:
            info = catalog.BY_ID["cs_chicken"]
            folder = os.path.join(tmp, "modules", info.id)
            shutil.copytree(info.path, folder, ignore=shutil.ignore_patterns("blender_manifest.toml", "__pycache__"))
            own = os.path.join(folder, *self.kits[info.id].protected[0].split("/"), "a.glb")
            os.makedirs(os.path.dirname(own), exist_ok=True)
            open(own, "w").close()
            new = os.path.join(tmp, "new.zip")
            with zipfile.ZipFile(new, "w") as zf:
                zf.writestr("cs_chicken/blender_manifest.toml",
                            'id = "cs_chicken"\nversion = "99.0.0"\nblender_version_min = "4.5.0"\n')
                zf.writestr("cs_chicken/__init__.py", "")
            part = {"key": info.id, "version": "99.0.0", "url": "", "digest": "", "installed": "0.1.0"}
            with mock.patch.object(catalog, "MODULES_DIR", os.path.join(tmp, "modules")), \
                    mock.patch.object(KIT, "addon_dir", tmp), \
                    mock.patch.object(updater, "download", lambda release, path: shutil.copy(new, path)):
                self.assertEqual(info.version(), catalog.lock()[info.id]["version"])
                KIT.apply({"parts": [part]})
                self.assertEqual(info.version(), "99.0.0")
            self.assertTrue(os.path.isfile(own), "library deleted")
            self.assertFalse(os.path.exists(os.path.join(folder, "utils.py")))

    def test_settings_link_to_the_suite(self):
        layout = mock.MagicMock()
        KIT.draw_links(layout)
        self.assertEqual([c.kwargs["text"] for c in layout.row().operator.call_args_list], ["GitHub", "ed3n.gallery"])
        self.assertEqual((KIT.repo, KIT.website), ("ed3ntim/cs.blend", "https://ed3n.gallery/apps/cs-blend/"))

    def test_suite_update_keeps_newer_modules(self):
        self.newest = {"ed3ntim/cs.blend": "99.0.0", "ed3ntim/cs.sticker": "99.0.0", "ed3ntim/cs.charm": "0.0.1"}
        self.addCleanup(catalog.forget_lock)
        with mock.patch.object(updater, "is_checkout", return_value=False), \
                mock.patch.object(updater, "install") as install:
            KIT.apply(KIT.find())
        self.assertEqual([(c.args[0]["key"], c.args[0]["version"]) for c in install.call_args_list],
                         [("cs.blend", "99.0.0"), ("cs_sticker", "99.0.0")])

    def test_buttons_registered(self):
        for name in ("update_check", "update_install", "update_popup"):
            getattr(bpy.ops.cs_blend, name).get_rna_type()


if __name__ == "__main__":
    unittest.main()
