import os
import sys
import tempfile
from pathlib import Path

# Isolate config/data before shrk is imported.
_tmp = tempfile.mkdtemp(prefix="shrk-test-")
os.environ["XDG_CONFIG_HOME"] = str(Path(_tmp) / "config")
os.environ["XDG_DATA_HOME"] = str(Path(_tmp) / "data")
# Windows uses %APPDATA% / %LOCALAPPDATA% instead of XDG.
os.environ["APPDATA"] = str(Path(_tmp) / "config")
os.environ["LOCALAPPDATA"] = str(Path(_tmp) / "data")
for var in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY"):
    os.environ.pop(var, None)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

FIXTURES = Path(__file__).parent / "fixtures"
