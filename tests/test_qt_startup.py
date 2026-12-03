"""Regression checks use synthetic plugin files in temporary directories."""
from pathlib import Path
import stat
import sys
import tempfile
import unittest

from gantry_qt import repair_hidden_plugins


@unittest.skipUnless(sys.platform == 'darwin', 'macOS file flags only')
class QtStartupTests(unittest.TestCase):
    def test_hidden_plugin_files_are_repaired_before_qt_scans(self):
        import os
        with tempfile.TemporaryDirectory() as directory:
            environment = Path(directory)
            plugins = environment / 'Qt/plugins'
            platforms = plugins / 'platforms'
            platforms.mkdir(parents=True)
            plugin = platforms / 'libqcocoa.dylib'
            plugin.write_bytes(b'synthetic plugin fixture')
            original = plugin.stat().st_flags
            os.chflags(plugin, original | stat.UF_HIDDEN)
            os.chflags(platforms, platforms.stat().st_flags | stat.UF_HIDDEN)
            self.assertEqual(repair_hidden_plugins(plugins, environment), 2)
            self.assertEqual(plugin.stat().st_flags, original)
            self.assertEqual(plugin.read_bytes(), b'synthetic plugin fixture')
            self.assertEqual(repair_hidden_plugins(plugins, environment), 0)

    def test_plugins_outside_selected_environment_are_not_modified(self):
        import os
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plugins = root / 'other/plugins'
            plugins.mkdir(parents=True)
            plugin = plugins / 'libqcocoa.dylib'
            plugin.write_bytes(b'synthetic fixture')
            os.chflags(plugin, plugin.stat().st_flags | stat.UF_HIDDEN)
            with self.assertRaises(RuntimeError):
                repair_hidden_plugins(plugins, root / 'selected-environment')
            self.assertTrue(plugin.stat().st_flags & stat.UF_HIDDEN)


if __name__ == '__main__':
    unittest.main()
