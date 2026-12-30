# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Copyright (c) 2026 ed3n
"""Suite core: loading, settings, switches, conflict guard, version gate,
sidebar tab."""

import os
import tempfile
import unittest

import addon_utils
import bpy

from cs_blend import catalog, loader, preferences


def prefs():
    return preferences.get()


def suite_panels(module_id):
    return loader._module_panels(loader._package(module_id))


class LoadTest(unittest.TestCase):
    def test_all_modules_loaded(self):
        expected = [m.id for m in catalog.MODULES
                    if loader.blender_version() >= m.blender_min()]
        self.assertEqual(loader.loaded_ids(), expected)
        for mid in expected:
            self.assertTrue(hasattr(bpy.ops, mid), mid)
            self.assertEqual(loader.state(mid).status, loader.LOADED)

    def test_each_module_gets_its_settings(self):
        for mid in loader.loaded_ids():
            settings = getattr(prefs(), preferences.settings_key(mid))
            self.assertIsInstance(settings, loader.state(mid).module.SETTINGS, mid)
            utils = __import__(loader._package(mid) + ".utils", fromlist=["prefs"])
            self.assertEqual(utils.prefs(), settings, mid)

    def test_user_path_per_module(self):
        path = loader.HOST.user_path("cs_sticker", "thumbs")
        self.assertTrue(path, "no user folder")
        self.assertIn("cs_sticker", path)
        self.assertTrue(os.path.isdir(path))

    def test_icons_exist(self):
        icons = bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items.keys()
        for info in catalog.MODULES:
            self.assertIn(info.icon, icons, info.id)

    def test_prefs_draw(self):
        # every module expanded: draws all draw_prefs without errors
        p = prefs()
        for mid in loader.loaded_ids():
            setattr(p, preferences.show_key(mid), True)

        class Layout:
            def __getattr__(self, name):
                return lambda *a, **k: self

        class Fake:
            layout = Layout()

        for mid in loader.loaded_ids():
            setattr(Fake, preferences.settings_key(mid), getattr(p, preferences.settings_key(mid)))
            setattr(Fake, preferences.show_key(mid), True)
            setattr(Fake, preferences.use_key(mid), True)
        preferences._draw(Fake(), bpy.context)


class SidebarTest(unittest.TestCase):
    def test_panels_in_one_tab(self):
        for mid in loader.loaded_ids():
            panels = suite_panels(mid)
            self.assertTrue(panels, mid)
            for panel in panels:
                if not getattr(panel, "bl_parent_id", ""):
                    self.assertEqual(panel.bl_category, loader.CATEGORY, panel.__name__)

    def test_only_active_module_polls(self):
        p = prefs()
        loaded = loader.loaded_ids()
        old = p.active_module
        try:
            for active in loaded[:3]:
                p.active_module = active
                self.assertEqual(loader.active_module(), active)
                for mid in loaded:
                    for panel in suite_panels(mid):
                        if getattr(panel, "bl_parent_id", ""):
                            continue
                        if mid != active:
                            self.assertFalse(panel.poll(bpy.context), panel.__name__)
            p.active_module = "cs_nothing"
            self.assertEqual(loader.active_module(), loaded[0])
        finally:
            p.active_module = old

    def test_switch_operator(self):
        p = prefs()
        old = p.active_module
        try:
            target = loader.loaded_ids()[-1]
            self.assertEqual(bpy.ops.cs_blend.set_module(module=target), {"FINISHED"})
            self.assertEqual(p.active_module, target)
            self.assertEqual(bpy.ops.cs_blend.set_module(module="cs_nothing"), {"CANCELLED"})
        finally:
            p.active_module = old


class SwitchTest(unittest.TestCase):
    def test_switch_off_and_on_keeps_settings(self):
        p = prefs()
        with tempfile.TemporaryDirectory() as folder:
            getattr(p, "m_cs_charm")["user_path"] = folder
            setattr(p, preferences.use_key("cs_charm"), False)
            loader.apply()
            p = prefs()
            self.assertNotIn("cs_charm", loader.loaded_ids())
            with self.assertRaises(KeyError):
                bpy.ops.cs_charm.refresh_library.get_rna_type()
            self.assertFalse(hasattr(p, "m_cs_charm"))
            self.assertIn("cs_sticker", loader.loaded_ids(), "the others stay")

            setattr(p, preferences.use_key("cs_charm"), True)
            loader.apply()
            p = prefs()
            self.assertIn("cs_charm", loader.loaded_ids())
            self.assertEqual(p.m_cs_charm.user_path, folder)
            getattr(p, "m_cs_charm")["user_path"] = ""

    def test_reload_twice(self):
        for _ in range(2):
            addon_utils.disable("cs_blend", default_set=True)
            self.assertEqual(loader.loaded_ids(), [])
            with self.assertRaises(KeyError):
                bpy.ops.cs_sticker.spawn.get_rna_type()
            addon_utils.enable("cs_blend", default_set=True)
            import cs_blend.loader as fresh
            self.assertIn("cs_sticker", fresh.loaded_ids())
            bpy.ops.cs_sticker.spawn.get_rna_type()


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(loader.apply)

    def test_listed_but_missing_addon_does_not_block(self):
        # enabled in the preferences, files gone (or never installed)
        addons = bpy.context.preferences.addons
        fake = addons.new()
        fake.module = "bl_ext.no_such_repo.cs_chicken"
        try:
            self.assertIsNone(loader.standalone_key("cs_chicken"))
        finally:
            addons.remove(fake)

    def test_standalone_enabled_skips_module(self):
        import sys
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        os.makedirs(os.path.join(folder.name, "cs_chicken"))
        with open(os.path.join(folder.name, "cs_chicken", "__init__.py"), "w") as fh:
            fh.write("")
        sys.path.insert(0, folder.name)
        self.addCleanup(sys.path.remove, folder.name)
        addons = bpy.context.preferences.addons
        fake = addons.new()
        fake.module = "cs_chicken"
        try:
            self.assertEqual(loader.standalone_key("cs_chicken"), "cs_chicken")
            p = prefs()
            setattr(p, preferences.use_key("cs_chicken"), False)
            loader.apply()
            setattr(p, preferences.use_key("cs_chicken"), True)
            loader.apply()
            st = loader.state("cs_chicken")
            self.assertEqual(st.status, loader.STANDALONE)
            self.assertIn("enabled on its own", st.message)
        finally:
            addons.remove(fake)
        self.assertIsNone(loader.standalone_key("cs_chicken"))

    def test_old_blender_skips_newer_modules(self):
        real = loader.blender_version
        loader.unload_all()
        preferences.rebuild([])
        loader.blender_version = lambda: (4, 5, 0)
        try:
            loader.apply()
            for info in catalog.MODULES:
                st = loader.state(info.id)
                if info.blender_min() > (4, 5, 0):
                    self.assertEqual(st.status, loader.BLENDER, info.id)
                    self.assertIn("5.2", st.message)
                else:
                    self.assertEqual(st.status, loader.LOADED, info.id)
        finally:
            loader.blender_version = real

    def test_broken_module_does_not_stop_the_others(self):
        import importlib
        module = importlib.import_module(loader._package("cs_chicken"))
        loader.unload("cs_chicken")
        original = module.register

        def broken(host=None):
            raise RuntimeError("boom")

        module.register = broken
        try:
            preferences.rebuild([m for m in loader.loaded_ids()])
            loader.apply()
            st = loader.state("cs_chicken")
            self.assertEqual(st.status, loader.ERROR)
            self.assertIn("boom", st.message)
            self.assertIn("cs_sticker", loader.loaded_ids())
        finally:
            module.register = original


if __name__ == "__main__":
    unittest.main()
