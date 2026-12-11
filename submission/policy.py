"""Retry, circuit breaking and admission policy for the frozen gateway."""
from __future__ import annotations

import math
import random
import threading
import time

# --------------------------------------------------------------------------
# Tunables. The lab reads these; justify each value in REPORT.md.
# --------------------------------------------------------------------------
CONFIG = {
    "primary_model": "main-large",
    "fallback_model": "fallback-small",
    "max_attempts": 2,               # total tries per model
    "request_timeout_s": 1.5,       # per provider call
    "max_inflight": 14,              # hard admission threshold
    "tenant_rate_per_s": 9.0,        # refill per tenant, requests/s
    "tenant_burst": 14,              # token capacity per tenant
    "breaker_failure_threshold": 5,  # consecutive failures that open the breaker (B)
    "breaker_reset_s": 1.5,          # how long the breaker stays open (B)
}


# --------------------------------------------------------------------------
# B1 · Retry with backoff
# --------------------------------------------------------------------------
def backoff_delay(attempt: int, retry_after_s: float | None, rng: random.Random) -> float:
    """Full jitter on the capped exponential delay, with a Retry-After floor."""
    exponent = min(3, max(0, attempt - 1))
    delay = rng.uniform(0.0, min(0.25, 0.04 * 2**exponent))
    if retry_after_s is not None and math.isfinite(retry_after_s):
        return max(delay, retry_after_s)
    return delay


def is_retryable(status: int) -> bool:
    """Retry transient server failures. The quota wait would miss the TTFT target."""
    return status in (500, 502, 503, 504)


# --------------------------------------------------------------------------
# B2 · Circuit breaker (one instance per model)
# --------------------------------------------------------------------------
class CircuitBreaker:
    """Count failures per model and allow one request to probe after cooldown."""

    def __init__(self, failure_threshold: int, reset_s: float):
        self.failure_threshold = failure_threshold
        self.reset_s = reset_s
        self.state = "closed"
        self._lock = threading.Lock()
        self._admission = threading.local()
        self._generation = 0
        self._failures = 0
        self._retry_at = 0.0

    def allow(self) -> bool:
        with self._lock:
            self._admission.generation = None
            if self.state == "half_open":
                return False
            if self.state == "open":
                if now() < self._retry_at:
                    return False
                self.state = "half_open"
            self._admission.generation = self._generation
            return True

    def record(self, success: bool) -> None:
        # The gateway admits and records on the same thread, including retries.
        with self._lock:
            if getattr(self._admission, "generation", None) != self._generation:
                return
            if success:
                self._failures = 0
                if self.state == "half_open":
                    self.state = "closed"
                    self._generation += 1
                return
            self._failures += 1
            if self.state == "half_open" or self._failures >= self.failure_threshold:
                self.state = "open"
                self._retry_at = now() + self.reset_s
                self._generation += 1


# --------------------------------------------------------------------------
# C1 · Per-tenant token bucket
# --------------------------------------------------------------------------
class TokenBucket:
    """Refill and consume one request token atomically for this tenant."""

    def __init__(self, rate_per_s: float, burst: int):
        self.rate_per_s = rate_per_s
        self.burst = burst
        self._tokens = float(burst)
        self._refilled_at = now()
        self.lock = threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            current = now()
            elapsed = current - self._refilled_at
            self._tokens = min(self.burst, self._tokens + elapsed * self.rate_per_s)
            self._refilled_at = current
            if self._tokens < 1:
                return False
            self._tokens -= 1
            return True


# --------------------------------------------------------------------------
# C2 · Admission control / load shedding
# --------------------------------------------------------------------------
def should_shed(inflight: int, recent_p95_ttft_ms: float | None) -> bool:
    """Shrink the queue headroom when TTFT approaches the SLO."""
    limit = CONFIG["max_inflight"]
    if inflight >= limit:
        return True
    if recent_p95_ttft_ms is None or recent_p95_ttft_ms < 600:
        return False
    # Keep at least one wave of main-large's six decode slots available for recovery.
    return inflight >= max(6, limit - 2)


def now() -> float:
    return time.monotonic()
