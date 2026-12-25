"""Check processed files. Kept apart from the build, which can see labels."""

import hashlib
import json
from pathlib import Path


def verify(directory: Path) -> int:
    """Check every file against the manifest and return the number of cases."""
    manifest = json.loads((directory / "manifest.json").read_text("utf-8"))
    expected = {f"{case['case_id']}.parquet": case["sha256"] for case in manifest["cases"]}
    found = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in directory.glob("*.parquet")
    }
    if found != expected:
        different = sorted(name for name, _ in found.items() ^ expected.items())
        raise ValueError(f"files do not match the manifest: {', '.join(dict.fromkeys(different))}")
    return len(found)
