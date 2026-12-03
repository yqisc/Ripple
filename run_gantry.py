"""Launch Ripple using its verified project environment when available."""
from pathlib import Path
import os
import sys


def project_python(project, current_prefix):
    runtime = Path(project) / '.venv-ripple'
    if runtime.resolve() == Path(current_prefix).resolve():
        return None
    candidate = runtime / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
    return candidate if candidate.is_file() else None


def main():
    candidate = project_python(Path(__file__).parent, sys.prefix)
    if candidate is not None:
        os.execv(str(candidate), [str(candidate), str(Path(__file__).resolve()), *sys.argv[1:]])
    # Keep GUI/dependency imports out of multiprocessing's bootstrap module.
    from gantry_ui import main as launch
    return launch()


if __name__ == '__main__':
    raise SystemExit(main())
