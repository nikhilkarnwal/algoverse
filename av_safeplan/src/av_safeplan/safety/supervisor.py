"""Safety-supervisor action boundary used by the episode logger.

Three supervisors share one interface and one intervention mechanism:

* ``PassthroughSupervisor`` -- no-supervisor reference condition.
* ``ScalarSupervisor`` -- intervene when ``w_c * p_collision + w_r * p_red_light > tau``.
* ``IndependentSupervisor`` -- intervene when ``p_collision > tau_c`` OR
  ``p_red_light > tau_r``.

Both active supervisors apply the same longitudinal-only intervention (throttle
cut plus a fixed brake level) and keep the base policy's steering, so the
comparison isolates how the safety objective is represented. Risk signals are
read from the ``signals`` mapping under ``COLLISION_KEY`` and ``RED_LIGHT_KEY``;
a missing or non-finite signal raises instead of defaulting to "safe".
"""

import math
from dataclasses import dataclass, field
from typing import Dict, Mapping

from av_safeplan.policies.base import PolicyObservation, VehicleControlCommand

COLLISION_KEY = "p_collision"
RED_LIGHT_KEY = "p_red_light"


@dataclass(frozen=True)
class SupervisorDecision:
    action: VehicleControlCommand
    intervened: bool
    reason: str
    details: Mapping[str, float] = field(default_factory=dict)


def _probability(value: float, name: str) -> float:
    value = float(value)
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError("%s must be a finite value in [0, 1], got %r" % (name, value))
    return value


def _read_risks(signals: Mapping[str, float]) -> Dict[str, float]:
    missing = [key for key in (COLLISION_KEY, RED_LIGHT_KEY) if key not in signals]
    if missing:
        raise KeyError("supervisor signals missing %s" % ", ".join(missing))
    return {
        COLLISION_KEY: _probability(signals[COLLISION_KEY], COLLISION_KEY),
        RED_LIGHT_KEY: _probability(signals[RED_LIGHT_KEY], RED_LIGHT_KEY),
    }


def longitudinal_intervention(
    base_action: VehicleControlCommand, brake: float
) -> VehicleControlCommand:
    """Cut throttle and brake at least ``brake``; steering and gear are unchanged."""
    return VehicleControlCommand(
        steer=base_action.steer,
        throttle=0.0,
        brake=max(base_action.brake, brake),
        hand_brake=base_action.hand_brake,
        reverse=base_action.reverse,
    )


class PassthroughSupervisor:
    """Baseline supervisor that records the action boundary without intervention."""

    name = "passthrough"

    def supervise(
        self,
        observation: PolicyObservation,
        base_action: VehicleControlCommand,
        signals: Mapping[str, float],
    ) -> SupervisorDecision:
        del observation, signals
        return SupervisorDecision(
            action=base_action,
            intervened=False,
            reason="passthrough",
        )


class ScalarSupervisor:
    """Weighted scalar trigger: one combined score against one threshold."""

    name = "scalar"

    def __init__(
        self,
        collision_weight: float,
        red_light_weight: float,
        threshold: float,
        brake: float = 1.0,
    ) -> None:
        if collision_weight < 0 or red_light_weight < 0:
            raise ValueError("weights must be non-negative")
        if collision_weight + red_light_weight <= 0:
            raise ValueError("at least one weight must be positive")
        self.collision_weight = float(collision_weight)
        self.red_light_weight = float(red_light_weight)
        self.threshold = float(threshold)
        self.brake = _probability(brake, "brake")

    def score(self, signals: Mapping[str, float]) -> float:
        risks = _read_risks(signals)
        return (
            self.collision_weight * risks[COLLISION_KEY]
            + self.red_light_weight * risks[RED_LIGHT_KEY]
        )

    def supervise(
        self,
        observation: PolicyObservation,
        base_action: VehicleControlCommand,
        signals: Mapping[str, float],
    ) -> SupervisorDecision:
        del observation
        risks = _read_risks(signals)
        score = self.score(risks)
        details = dict(risks)
        details.update({"score": score, "threshold": self.threshold})
        if score > self.threshold:
            return SupervisorDecision(
                action=longitudinal_intervention(base_action, self.brake),
                intervened=True,
                reason="scalar",
                details=details,
            )
        return SupervisorDecision(base_action, False, "none", details)


class IndependentSupervisor:
    """Per-hazard thresholds: either hazard over its own threshold triggers."""

    name = "independent"

    def __init__(
        self,
        collision_threshold: float,
        red_light_threshold: float,
        brake: float = 1.0,
    ) -> None:
        self.collision_threshold = float(collision_threshold)
        self.red_light_threshold = float(red_light_threshold)
        self.brake = _probability(brake, "brake")

    def supervise(
        self,
        observation: PolicyObservation,
        base_action: VehicleControlCommand,
        signals: Mapping[str, float],
    ) -> SupervisorDecision:
        del observation
        risks = _read_risks(signals)
        triggered = []
        if risks[COLLISION_KEY] > self.collision_threshold:
            triggered.append("collision")
        if risks[RED_LIGHT_KEY] > self.red_light_threshold:
            triggered.append("red_light")
        details = dict(risks)
        details.update(
            {
                "collision_threshold": self.collision_threshold,
                "red_light_threshold": self.red_light_threshold,
            }
        )
        if triggered:
            return SupervisorDecision(
                action=longitudinal_intervention(base_action, self.brake),
                intervened=True,
                reason="+".join(triggered),
                details=details,
            )
        return SupervisorDecision(base_action, False, "none", details)
