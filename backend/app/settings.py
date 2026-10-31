"""Local-service limits. Retrieval limits stay in config.FetchLimits."""

import math
from dataclasses import dataclass

LOOPBACK_HOST = "127.0.0.1"


@dataclass(frozen=True)
class ServiceSettings:
    port: int = 8000
    result_ttl_seconds: float = 15 * 60
    max_results: int = 3
    # Two worst-case packets (FetchLimits.max_packet_bytes is 40 MiB each).
    max_retained_bytes: int = 96 * 1024 * 1024
    max_active_inspections: int = 2
    max_url_length: int = 2048
    max_request_bytes: int = 16 * 1024
    cleanup_interval_seconds: float = 30.0

    def __post_init__(self):
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("port must be between 1 and 65535")
        for name in (
            "max_results",
            "max_retained_bytes",
            "max_active_inspections",
            "max_url_length",
            "max_request_bytes",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        for name in ("result_ttl_seconds", "cleanup_interval_seconds"):
            value = getattr(self, name)
            if isinstance(value, bool) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")

    @property
    def allowed_hosts(self) -> frozenset[str]:
        return frozenset({f"{LOOPBACK_HOST}:{self.port}", f"localhost:{self.port}"})

    @property
    def allowed_origins(self) -> frozenset[str]:
        return frozenset(f"http://{host}" for host in self.allowed_hosts)
