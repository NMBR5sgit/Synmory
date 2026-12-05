"""UUIDv7 identifiers (RFC 9562) with a process-local monotonic guard.

UUIDv7 embeds a 48-bit Unix millisecond timestamp, so IDs sort
approximately by creation time. That is a convenience, not a causal
ordering guarantee. Cross-client causal order comes from the per-client
monotonic sequence in the sync layer (spec 7.1, 12.4).

The guard ensures that IDs generated in the same millisecond are strictly
increasing within this process, even if the wall clock stalls or moves
backwards. It never reuses a value for a given millisecond.
"""

from __future__ import annotations

import os
import threading
import time
import uuid

_RAND_A_BITS = 12
_RAND_B_BITS = 62
_MAX_RAND_A = (1 << _RAND_A_BITS) - 1

_lock = threading.Lock()
_last_ms = -1
_counter = 0


def _now_ms() -> int:
    return int(time.time() * 1000)


def uuid7() -> uuid.UUID:
    """Return a new RFC 9562 UUIDv7."""
    global _last_ms, _counter
    with _lock:
        ms = _now_ms()
        if ms > _last_ms:
            _last_ms = ms
            _counter = 0
        else:
            # Clock stalled or moved backwards: keep ordering monotonic.
            _counter += 1
            if _counter > _MAX_RAND_A:
                _last_ms += 1
                _counter = 0
            ms = _last_ms
        rand_a = _counter
    rand_b = int.from_bytes(os.urandom(8), "big") & ((1 << _RAND_B_BITS) - 1)
    value = (ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76
    value |= rand_a << 64
    value |= 0b10 << 62
    value |= rand_b
    return uuid.UUID(int=value)


def uuid7_str() -> str:
    return str(uuid7())


def uuid7_time_ms(value: uuid.UUID | str) -> int:
    """Extract the 48-bit millisecond timestamp from a UUIDv7."""
    u = value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    if u.version != 7:
        raise ValueError("not a UUIDv7")
    return (u.int >> 80) & ((1 << 48) - 1)


def is_uuid7(value: str) -> bool:
    try:
        return uuid.UUID(value).version == 7
    except (ValueError, AttributeError, TypeError):
        return False
