"""Prepare this virtual environment's bundled Qt plugins before QApplication."""
import os
from pathlib import Path
import stat
import sys


def repair_hidden_plugins(plugin_root, environment_root):
    """Qt excludes hidden plugin files on macOS. Preserve all other file flags."""
    plugin_root = Path(plugin_root).resolve()
    environment_root = Path(environment_root).resolve()
    hidden = getattr(stat, 'UF_HIDDEN', 0x8000)
    paths = [p for p in (plugin_root, *plugin_root.rglob('*')) if not p.is_symlink()]
    flagged = [(p, p.stat().st_flags) for p in paths if p.stat().st_flags & hidden]
    if not flagged:
        return 0
    if not plugin_root.is_relative_to(environment_root):
        raise RuntimeError('Qt plugins are hidden outside the current Python environment. Use the project .venv to launch the UI.')
    for path, flags in flagged:
        if not path.resolve().is_relative_to(plugin_root):
            continue
        try:
            os.chflags(path, flags & ~hidden)
        except OSError as exc:
            raise RuntimeError(f'Qt plugin files are hidden and could not be repaired in {plugin_root}. Check write permission for the project .venv.') from exc
    return len(flagged)


def prepare_qt_plugins():
    if sys.platform != 'darwin':
        return 0
    import PySide6
    package_root = Path(PySide6.__file__).resolve().parent
    for root in (package_root / 'Qt' / 'plugins', package_root / 'plugins'):
        if (root / 'platforms' / 'libqcocoa.dylib').is_file():
            return repair_hidden_plugins(root, Path(sys.prefix))
    raise RuntimeError('PySide6’s macOS Cocoa plugin is missing. Install requirements.txt using the project .venv Python.')
