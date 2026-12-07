"""Best-effort wall-clock bounding for blocking HTTP and extraction work.

``requests`` timeouts are enforced by the socket layer and are not total-duration
deadlines.  A stalled TLS/proxy read can outlive them, so callers can run one
blocking operation in a daemon thread and stop waiting at a wall-clock deadline.
The abandoned thread cannot be forcibly killed; it exits when the socket layer
finally times out or the process ends.
"""

import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional


@dataclass
class BoundedCallResult:
    value: Any = None
    error: Optional[BaseException] = None
    elapsed_seconds: float = 0.0
    timed_out: bool = False
    category: str = "ok"


def run_bounded(
    func: Callable[[], Any],
    hard_deadline: float,
    name: str = "bounded-operation",
    on_timeout: Optional[Callable[[], None]] = None,
) -> BoundedCallResult:
    """Run ``func`` in a daemon thread and stop waiting at ``hard_deadline``.

    The deadline is best-effort: Python cannot kill a thread blocked in a C
    socket call.  On timeout the caller returns immediately, while the abandoned
    daemon thread may continue until its socket timeout fires or the process
    exits.  ``on_timeout`` is called best-effort to close an owned session or
    response so the worker can unblock sooner.
    """
    if hard_deadline <= 0:
        return BoundedCallResult(
            error=TimeoutError(f"{name} exceeded wall-clock deadline"),
            timed_out=True,
            category="timeout",
        )

    result: dict = {}
    started = time.monotonic()

    def worker() -> None:
        try:
            result["value"] = func()
        except BaseException as exc:  # noqa: BLE001 - propagated as a structured failure
            result["error"] = exc

    thread = threading.Thread(target=worker, name=name, daemon=True)
    thread.start()
    thread.join(max(0.0, hard_deadline))
    elapsed = max(0.0, time.monotonic() - started)

    if thread.is_alive():
        if on_timeout is not None:
            try:
                on_timeout()
            except Exception:
                pass
        return BoundedCallResult(
            error=TimeoutError(f"{name} exceeded {hard_deadline:.3f}s wall-clock deadline"),
            elapsed_seconds=elapsed,
            timed_out=True,
            category="timeout",
        )

    if "error" in result:
        return BoundedCallResult(
            error=result["error"],
            elapsed_seconds=elapsed,
            category="error",
        )

    return BoundedCallResult(
        value=result.get("value"),
        elapsed_seconds=elapsed,
        category="ok",
    )
