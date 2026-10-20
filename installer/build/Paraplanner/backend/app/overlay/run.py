"""
How the tray program starts the overlay:  pythonw.exe <this file> --port N --parent PID

A script, not `python -m`, because the bundled Python is started in a mode that does
not add the current folder to the search path; this puts the backend folder there
itself (the launcher does the same for the app) and then hands over.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.overlay.main import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
