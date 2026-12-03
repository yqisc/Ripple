from pathlib import Path
import tempfile
import unittest

from run_gantry import project_python


class LauncherTests(unittest.TestCase):
    def test_verified_runtime_is_selected_and_does_not_redirect_itself(self):
        with tempfile.TemporaryDirectory() as directory:
            project=Path(directory)
            runtime=project/'.venv-ripple'
            python=runtime/'bin/python';python.parent.mkdir(parents=True);python.write_text('synthetic executable')
            self.assertEqual(project_python(project, project/'.venv'), python)
            self.assertIsNone(project_python(project, runtime))

    def test_missing_optional_runtime_keeps_current_python(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(project_python(directory, Path(directory)/'.venv'))


if __name__ == '__main__':
    unittest.main()
