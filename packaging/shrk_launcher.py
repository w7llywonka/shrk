"""Entry point for the PyInstaller build.

`python -m shrk` uses relative imports in __main__.py, which don't work as a
frozen top-level script, so the binary starts here instead.
"""

import multiprocessing
import sys

from shrk.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
