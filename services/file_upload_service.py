from __future__ import annotations

import hashlib
import logging
import sys
from dataclasses import dataclass
from typing import Callable


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(handler)


@dataclass(frozen=True)
class UploadedFileLoadResult:
    filename: str
    file_bytes: bytes
    signature: tuple[str, int, str]
    suggested_range: tuple[float, float, str] | None


def load_uploaded_file(
    filename: str,
    read_bytes: Callable[[], bytes],
    time_column: int,
    time_unit: str,
    suggestion_builder: Callable[[bytes, int, str], tuple[float, float, str] | None],
    progress_callback: Callable[[int], None] | None = None,
) -> UploadedFileLoadResult:
    try:
        if progress_callback:
            progress_callback(10)
        file_bytes = read_bytes()
        if progress_callback:
            progress_callback(45)
        signature = (filename, len(file_bytes), hashlib.sha256(file_bytes).hexdigest())
        if progress_callback:
            progress_callback(70)
        suggested_range = suggestion_builder(file_bytes, time_column, time_unit)
        if progress_callback:
            progress_callback(100)
        return UploadedFileLoadResult(
            filename=filename,
            file_bytes=file_bytes,
            signature=signature,
            suggested_range=suggested_range,
        )
    except (OSError, ValueError, TypeError) as exc:
        logger.exception("Could not load uploaded file '%s'", filename)
        raise RuntimeError(f"Could not load uploaded file '{filename}'.") from exc
