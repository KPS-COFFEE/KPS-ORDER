"""Bound native image working memory across this service's Linux workers."""
import fcntl
import io
import os
import tempfile

from .raster import transcode


def evidence_jpeg(raw: bytes, expected_format: str) -> bytes:
    # A compressed phone photo can allocate several full-resolution pixel
    # buffers. One lock shared by all workers prevents concurrent decoders
    # multiplying that peak. Never unlink it: waiters must share one inode.
    path = os.path.join(tempfile.gettempdir(), 'kps-order-evidence-images.lock')
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return transcode(raw, (2000, 2000), 88, expected=expected_format, limit=16_000_000)
