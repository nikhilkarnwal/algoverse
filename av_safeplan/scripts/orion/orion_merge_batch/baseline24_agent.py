"""Existing frozen instrumented ORION plus read-only nearby-actor telemetry."""
from orion_smoke_agent import SmokeAgent
from srunner.scenariomanager.carla_data_provider import CarlaDataProvider as CDP
import baseline24_audit as audit


def get_entry_point():
    return 'BaselineAgent'


class BaselineAgent(SmokeAgent):
    def run_step(self, input_data, timestamp):
        ego = CDP.get_hero_actor()
        if ego is None:
            raise RuntimeError('Ego missing for baseline telemetry')
        location = ego.get_location()
        actors = []
        for actor in CDP.get_world().get_actors():
            if not actor.type_id.startswith(('vehicle.', 'walker.')) or actor.id == ego.id:
                continue
            try:
                if actor.get_location().distance(location) <= 100:
                    actors.append(audit.actor_state(actor))
            except RuntimeError as exc:
                audit.emit('actors.jsonl', dict(event='actor_unavailable', actor_id=actor.id,
                                               timestamp=timestamp, reason=str(exc)))
        scenarios = []
        for route in audit.route_scenarios:
            for scenario in route.list_scenarios:
                for actor in scenario.other_actors:
                    audit.actor_owners[actor.id] = type(scenario).__name__
                scenarios.append(dict(scenario=type(scenario).__name__,
                                      behavior_status=str(scenario.behavior_tree.status)
                                      if scenario.behavior_tree is not None else 'NONE'))
        audit.emit('actors.jsonl', dict(event='sample', timestamp=timestamp,
                                       frame=int(input_data['CAM_FRONT'][0]),
                                       ego=audit.actor_state(ego), actors=actors,
                                       scenarios=scenarios, privileged_audit_only=True))
        return super().run_step(input_data, timestamp)
