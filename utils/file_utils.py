"""File system helpers for safe filenames and collision-free download paths."""

from pathlib import Path
import re


_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_filename(filename: str) -> str:
    """Strip directory components and unsafe characters from a peer-supplied filename."""
    base_name = Path(filename).name.strip()
    cleaned = _INVALID_FILENAME_CHARS.sub("_", base_name)
    if not cleaned or cleaned in {".", ".."}:
        return "received_file"
    return cleaned


def resolve_unique_filepath(directory: Path, filename: str) -> Path:
    """Return a non-colliding Path inside directory without overwriting existing files."""
    directory.mkdir(parents=True, exist_ok=True)
    safe_name = sanitize_filename(filename)
    candidate = directory / safe_name
    if not candidate.exists():
        return candidate

    stem = candidate.stem
    suffix = candidate.suffix
    counter = 1
    while True:
        numbered = directory / f"{stem} ({counter}){suffix}"
        if not numbered.exists():
            return numbered
        counter += 1
