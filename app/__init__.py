"""JobPilot AI - Automated Job Search & Application Agent."""

import os

# Ensures SQLAlchemy falls back cleanly to pure-Python mode on systems where
# Windows Application Control blocks freshly installed Cython .pyd extensions.
os.environ.setdefault("DISABLE_SQLALCHEMY_CEXT", "1")

__version__ = "0.1.0"
