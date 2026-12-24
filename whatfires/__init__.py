import os
import sys

if sys.argv[:1] == ["-m"]:
    # `python3 -m whatfires` puts the current folder first on the import path. That is often the folder to look at, and a
    # json.py in there would run instead of Python's own. A few names (types.py) are read before we get here: see the README.
    try:
        sys.path[:] = [p for p in sys.path if os.path.realpath(p) != os.path.realpath(os.curdir)]
    except OSError:
        pass  # the current folder is deleted, so nothing can be in it

__version__ = "0.1.0"
