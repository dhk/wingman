"""Scripts people run by path must stay executable.

A conflict resolution committed 'wingman-ctl' and 'wingman-provision-shared.sh'
as mode 100644, so 'wg' (an alias to the path) failed with "Permission denied"
on a fresh checkout.
"""

import os
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.mark.parametrize(
    "name", ["wingman-ctl", *sorted(path.name for path in SCRIPTS.glob("*.sh"))]
)
def test_script_is_executable(name: str) -> None:
    assert os.access(SCRIPTS / name, os.X_OK), f"scripts/{name} lost its executable bit"
