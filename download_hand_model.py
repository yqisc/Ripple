"""Download the versioned official MediaPipe gesture model (no camera access)."""
import hashlib
from pathlib import Path
import tempfile
from urllib.request import urlopen

URL = 'https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/1/gesture_recognizer.task'
# Filled from the versioned upstream asset; see README for provenance.
SHA256 = '97952348cf6a6a4915c2ea1496b4b37ebabc50cbbf80571435643c455f2b0482'


def main():
    destination = Path(__file__).with_name('gesture_recognizer.task')
    if destination.exists():
        if hashlib.sha256(destination.read_bytes()).hexdigest() == SHA256:
            print('Hand model is already installed.')
            return
        raise SystemExit('A different model already exists. Keep it and use Choose hand model in the UI, or move it before downloading.')
    with urlopen(URL, timeout=60) as response:
        data = response.read(20 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise SystemExit('Downloaded model checksum did not match. No model was installed.')
    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix='.task', delete=False) as temporary:
        temporary.write(data)
        temp_path = Path(temporary.name)
    temp_path.replace(destination)
    print(f'Installed {destination.name}')


if __name__ == '__main__':
    main()
