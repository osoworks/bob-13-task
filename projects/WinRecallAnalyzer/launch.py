"""Launch the integrated UI, or the preserved previous UI with --legacy."""
import os
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    raise SystemExit(subprocess.call([sys.executable, str(root / "main.py")], cwd=root))
