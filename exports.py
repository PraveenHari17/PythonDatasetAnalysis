"""Publish finished CSV and SQLite exports without replacing existing files."""

from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


@contextmanager
def staged_export(destination: Path, *, label: str = "Output"):
    """Write and close the file at the yielded path before leaving this block."""
    # Stage beside the destination so both names are on the same filesystem.
    with TemporaryDirectory(dir=destination.parent, prefix=".reconcile-") as folder:
        staged = Path(folder) / "data"
        yield staged
        # A single link operation also protects against another writer finishing first.
        try:
            destination.hardlink_to(staged)
        except FileExistsError as exc:
            raise ValueError(f"{label} already exists: {destination}") from exc
