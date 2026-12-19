"""Runtime hook: expose the bundled resources and set safe defaults."""

import os
import sys

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    base = sys._MEIPASS
    bin_dir = os.path.join(base, "resources", "bin")
    if os.path.isdir(bin_dir):
        os.environ.setdefault("PATH", bin_dir + os.pathsep + os.environ.get("PATH", ""))
