import os
import sys

if __package__ in (None, ""):  # allow `python3 whatruns/ .` from a checkout
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from whatruns.cli import main

raise SystemExit(main())
