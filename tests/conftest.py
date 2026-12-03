import os

import pytest
from typer.testing import CliRunner

from ea.cli import app

# Output reads the same on a laptop and in CI. Typer forces colour when any of these is
# set (GITHUB_ACTIONS is, on CI) and reads them once, at import, so they go before any
# test module imports ea.
for name in ("GITHUB_ACTIONS", "FORCE_COLOR", "PY_COLORS"):
    os.environ.pop(name, None)
os.environ["NO_COLOR"] = "1"
os.environ["COLUMNS"] = "100"


@pytest.fixture
def cli():
    """Run `ea <args>` as a user would, and return typer's result."""
    runner = CliRunner()

    def run(*args: str):
        return runner.invoke(app, list(args), prog_name="ea")

    return run
