"""Point every test run at a throwaway database before any app module is imported."""

import os
import tempfile
from pathlib import Path

os.environ["DATABASE_URL"] = f"sqlite:///{(Path(tempfile.mkdtemp()) / 'pytest.db').as_posix()}"
os.environ["GEMINI_API_KEY"] = ""
