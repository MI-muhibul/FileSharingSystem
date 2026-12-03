"""File system helpers for safe filenames and collision-free download paths."""

from pathlib import Path
import re
import threading


_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_DEFAULT_PATH_LOCK = threading.Lock()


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
    part_candidate = candidate.with_name(f"{candidate.name}.part")
    if not candidate.exists() and not part_candidate.exists():
        return candidate

    stem = candidate.stem
    suffix = candidate.suffix
    counter = 1
    while True:
        numbered = directory / f"{stem} ({counter}){suffix}"
        numbered_part = numbered.with_name(f"{numbered.name}.part")
        if not numbered.exists() and not numbered_part.exists():
            return numbered
        counter += 1


def reserve_unique_part_filepath(
    directory: Path,
    filename: str,
    lock: threading.Lock = _DEFAULT_PATH_LOCK,
) -> tuple[Path, Path]:
    """Atomically reserve a collision-free final path and create its .part file."""
    with lock:
        final_path = resolve_unique_filepath(directory, filename)
        temp_path = final_path.with_name(f"{final_path.name}.part")
        with temp_path.open("xb"):
            pass
        return final_path, temp_path
