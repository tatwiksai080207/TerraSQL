"""Pytest session configuration enforcing headless Matplotlib Agg backend."""

import os

os.environ.setdefault("MPLBACKEND", "Agg")
import matplotlib

matplotlib.use("Agg")
