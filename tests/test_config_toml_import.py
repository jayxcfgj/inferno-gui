"""config.py must not require the third-party tomli on Python 3.11+.

The project only declares tomli for Python < 3.11; on newer interpreters it
must use the standard library tomllib so launchers without extra packages
(e.g. a pipx venv) can import the package.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(sys.version_info < (3, 11), reason="stdlib tomllib needs 3.11+")
def test_config_imports_without_tomli():
    code = (
        "import sys\n"
        "class BlockTomli:\n"
        "    def find_spec(self, fullname, path=None, target=None):\n"
        "        if fullname == 'tomli' or fullname.startswith('tomli.'):\n"
        "            raise ModuleNotFoundError(\"No module named 'tomli'\")\n"
        "        return None\n"
        "sys.meta_path.insert(0, BlockTomli())\n"
        "import inferno_gui.core.config\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    result = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
