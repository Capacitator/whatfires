import os
import sys

if __package__ in (None, ""):  # allow `python3 whatfires/ .` from a checkout
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from whatfires.cli import main

raise SystemExit(main())
