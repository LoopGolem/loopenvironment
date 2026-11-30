# SPDX-License-Identifier: Apache-2.0
"""Trusted, opt-in runtime limits for a disposable desktop mission."""
from dataclasses import dataclass, field

from .authority import MUTATIONS

MAX_MISSION_SECONDS = 86_400
LEASE_SECONDS = 180


@dataclass(frozen=True)
class MissionRuntime:
    mission_seconds: int = 3600
    operation_seconds: int = 60
    capability_seconds: dict = field(default_factory=dict)

    def __post_init__(self):
        if (type(self.mission_seconds) is not int or not 10 <= self.mission_seconds <= MAX_MISSION_SECONDS
                or type(self.capability_seconds) is not dict or not self.capability_seconds.keys() <= MUTATIONS
                or any(type(value) is not int or not 1 <= value <= 120
                       for value in (self.operation_seconds, *self.capability_seconds.values()))):
            raise ValueError('invalid_mission_runtime')

    def operation(self, capability):
        return self.capability_seconds.get(capability, self.operation_seconds)
