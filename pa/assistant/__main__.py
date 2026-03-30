"""Entry point for the python -m assistant module."""

import sys
from pathlib import Path

# Add 'pa' directory to sys.path so 'assistant' package is discoverable
pa_dir = str(Path(__file__).resolve().parent.parent)
if pa_dir not in sys.path:
    sys.path.insert(0, pa_dir)

from assistant.core.main import main

if __name__ == "__main__":
    main()
