"""Write the daemon's OpenAPI schema to the path given as the one argument."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from ea.daemon import create_app
from ea.launcher import FakeLauncher
from ea.store import Store, migrate


def main(target: Path) -> None:
    """Build the app on a throwaway store and write its schema, sorted and indented."""
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / "ea.db"
        migrate(db)
        store = Store(db, clock=lambda: None)  # type: ignore[arg-type,return-value]  # never stamps
        schema = create_app(store, FakeLauncher(), Path(tmp)).openapi()
        store.close()
    target.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
