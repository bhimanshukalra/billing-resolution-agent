"""What a run has done so far: everything needed to carry on with it."""

from dataclasses import dataclass, field


@dataclass
class State:
    messages: list[dict] = field(default_factory=list)
    steps: int = 0  # model calls made
    tokens: int = 0
    trace: list[dict] = field(default_factory=list)  # one entry per model call
