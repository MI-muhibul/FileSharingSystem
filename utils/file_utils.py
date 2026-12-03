"""File system helpers for safe filenames, traversal prevention, and collision-free paths."""

from pathlib import Path
import re
import threading


_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_MAX_FILENAME_LEN = 200
_DEFAULT_PATH_LOCK = threading.Lock()


def ensure_within_directory(base_dir: Path, target_path: Path) -> Path:
    """Verify target_path resolves strictly inside base_dir, preventing directory traversal."""
    base_resolved = base_dir.resolve()
    target_resolved = target_path.resolve()
    if not target_resolved.is_relative_to(base_resolved):
        raise ValueError(f"Path traversal blocked: {target_path} escapes {base_dir}")
    return target_resolved


def sanitize_filename(filename: str) -> str:
    """Strip directory components, traversal patterns, and unsafe characters from a filename."""
    if not isinstance(filename, str) or "\x00" in filename:
        raise ValueError("Invalid filename: null bytes or non-string input.")

    # Normalize both Unix and Windows separators before taking the final segment
    base_name = filename.replace("\\", "/").split("/")[-1].strip().rstrip(". ")
    cleaned = _INVALID_FILENAME_CHARS.sub("_", base_name)

    if not cleaned or cleaned in {".", ".."}:
        return "received_file"

    stem = Path(cleaned).stem
    suffix = Path(cleaned).suffix
    if stem.upper() in _WINDOWS_RESERVED_NAMES:
        cleaned = f"_{stem}{suffix}"

    if len(cleaned) > _MAX_FILENAME_LEN:
        keep = max(1, _MAX_FILENAME_LEN - len(suffix))
        cleaned = f"{Path(cleaned).stem[:keep]}{suffix}"

    return cleaned


def resolve_unique_filepath(directory: Path, filename: str) -> Path:
    """Return a non-colliding Path strictly inside directory without overwriting existing files."""
    directory.mkdir(parents=True, exist_ok=True)
    safe_name = sanitize_filename(filename)
    candidate = ensure_within_directory(directory, directory / safe_name)
    part_candidate = ensure_within_directory(directory, candidate.with_name(f"{candidate.name}.part"))

    if not candidate.exists() and not part_candidate.exists():
        return candidate

    stem = candidate.stem
    suffix = candidate.suffix
    counter = 1
    while True:
        numbered = ensure_within_directory(directory, directory / f"{stem} ({counter}){suffix}")
        numbered_part = ensure_within_directory(directory, numbered.with_name(f"{numbered.name}.part"))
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
        temp_path = ensure_within_directory(directory, final_path.with_name(f"{final_path.name}.part"))
        with temp_path.open("xb"):
            pass
        return final_path, temp_path
