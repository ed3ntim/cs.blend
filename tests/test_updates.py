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
