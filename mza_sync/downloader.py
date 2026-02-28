"""DZI tile download via dezoomify-rs for MZA IIP image server."""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger("mza_sync")

IIP_BASE = "https://www.mza.cz/iipsrv/iipsrv.fcgi"
REFERER = "https://www.mza.cz/actapublica/"

# dezoomify-rs binary — resolved once at import time
DEZOOMIFY_BIN = shutil.which("dezoomify-rs") or "dezoomify-rs"


class BlockDetectedError(Exception):
    """Raised when MZA appears to have blocked our IP."""
    pass


@dataclass
class DownloadResult:
    success: bool
    file_path: Optional[str] = None
    sha256: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    error: Optional[str] = None


def _is_connection_error(msg: str) -> bool:
    """Check if error output indicates a network-level block."""
    low = msg.lower()
    return any(s in low for s in (
        "connection refused",
        "connection timed out",
        "connect timeout",
        "no route to host",
        "network is unreachable",
        "connection reset",
    ))


class Downloader:
    def __init__(
        self,
        delay: float = 0.5,
        max_retries: int = 3,
        timeout: int = 30,
        parallelism: int = 16,
        min_interval_ms: int = 50,
    ):
        self.max_retries = max_retries
        self.timeout = timeout
        self.parallelism = parallelism
        self.min_interval_ms = min_interval_ms

    def close(self):
        pass  # No persistent connection to close with subprocess approach

    def download_page(self, jp2_path: str, output_path: Path) -> DownloadResult:
        """Download a page image via dezoomify-rs.

        Raises BlockDetectedError if MZA appears to have blocked our IP.
        """
        output_path.parent.mkdir(parents=True, exist_ok=True)

        dzi_url = f"{IIP_BASE}?Deepzoom={jp2_path}.dzi"
        tmp_path = output_path.with_suffix(".tmp.jpg")

        cmd = [
            DEZOOMIFY_BIN,
            "--largest",
            "--header", f"Referer: {REFERER}",
            "--compression", "0",
            "--retries", str(self.max_retries),
            "--retry-delay", "2s",
            "-n", str(self.parallelism),
            "--min-interval", f"{self.min_interval_ms}ms",
            "--timeout", f"{self.timeout}s",
            dzi_url,
            str(tmp_path),
        ]

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout * 10,  # generous overall timeout
            )
        except subprocess.TimeoutExpired:
            tmp_path.unlink(missing_ok=True)
            raise BlockDetectedError(f"dezoomify-rs timed out after {self.timeout * 10}s")
        except FileNotFoundError:
            tmp_path.unlink(missing_ok=True)
            return DownloadResult(
                success=False,
                error=f"dezoomify-rs not found at '{DEZOOMIFY_BIN}'. Install: brew install dezoomify-rs",
            )

        output = (proc.stdout + "\n" + proc.stderr).strip()

        if proc.returncode != 0:
            tmp_path.unlink(missing_ok=True)
            if _is_connection_error(output):
                raise BlockDetectedError(f"dezoomify-rs connection error: {output}")
            return DownloadResult(success=False, error=f"dezoomify-rs failed (rc={proc.returncode}): {output}")

        if not tmp_path.exists():
            return DownloadResult(success=False, error=f"dezoomify-rs produced no output file")

        # Extract dimensions from dezoomify-rs output
        # Typical line: "Dezooming ... ( 1920 x  2560 pixels, ..."
        width, height = None, None
        m = re.search(r'\(\s*(\d+)\s*x\s*(\d+)\s*pixels', output)
        if m:
            width = int(m.group(1))
            height = int(m.group(2))

        # Compute SHA256
        sha = hashlib.sha256()
        with open(tmp_path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                sha.update(chunk)

        # Atomic rename
        tmp_path.rename(output_path)

        return DownloadResult(
            success=True,
            file_path=str(output_path),
            sha256=sha.hexdigest(),
            width=width,
            height=height,
        )
