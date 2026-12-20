"""Safe, content-free execution notifications shared with inbound adapters."""
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class ExecutionEvent:
    phase: str
    agent_id: str
    limit_exceeded: bool = False
