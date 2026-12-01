"""Passive native-evaluator hooks; no scenario, sensor or control changes."""
import json
import os
from pathlib import Path
import threading

lock = threading.RLock()
route_scenarios = []
actor_owners = {}


def emit(filename, row):
    root = Path(os.environ['ORION_AUDIT_DIR'])
    root.mkdir(parents=True, exist_ok=True)
    with lock, (root / filename).open('a') as f:
        f.write(json.dumps(row) + '\n')


def actor_state(actor):
    tf, vel = actor.get_transform(), actor.get_velocity()
    return dict(id=actor.id, type=actor.type_id, role=actor.attributes.get('role_name'),
                world_matrix=tf.get_matrix(), velocity=[vel.x, vel.y, vel.z],
                bbox_extent=[actor.bounding_box.extent.x, actor.bounding_box.extent.y,
                             actor.bounding_box.extent.z],
                bbox_location=[actor.bounding_box.location.x, actor.bounding_box.location.y,
                               actor.bounding_box.location.z],
                observed_owner=actor_owners.get(actor.id, 'unverified'))


def install():
    from srunner.scenariomanager.scenarioatomics.atomic_criteria import CollisionTest
    from srunner.scenariomanager.timer import GameTime
    from leaderboard.scenarios.route_scenario import RouteScenario
    original_collision = CollisionTest._count_collisions

    def collision(self, event):
        before = len(self.events)
        result = original_collision(self, event)
        row = dict(event='native_collision_callback', frame=int(event.frame),
                   event_timestamp=float(event.timestamp), game_time=GameTime.get_time(),
                   ego_id=self.actor.id, other_id=event.other_actor.id,
                   other_type=event.other_actor.type_id,
                   impulse=[event.normal_impulse.x, event.normal_impulse.y, event.normal_impulse.z],
                   evaluator_accepted=len(self.events) > before,
                   evaluator_messages=[e.get_message() for e in self.events[before:]],
                   other_owner=actor_owners.get(event.other_actor.id, 'unverified'))
        try:
            row['ego'] = actor_state(self.actor)
            row['other'] = actor_state(event.other_actor)
        except RuntimeError as exc:
            row['actor_state_unavailable'] = str(exc)
        emit('collisions.jsonl', row)
        return result

    CollisionTest._count_collisions = collision
    original_build = RouteScenario.build_scenarios

    def build(self, *args, **kwargs):
        if self not in route_scenarios:
            route_scenarios.append(self)
        before = {id(s) for s in self.list_scenarios}
        result = original_build(self, *args, **kwargs)
        for scenario in self.list_scenarios:
            if id(scenario) not in before:
                actors = []
                for actor in scenario.other_actors:
                    actor_owners[actor.id] = type(scenario).__name__
                    actors.append(dict(id=actor.id, type=actor.type_id))
                emit('scenarios.jsonl', dict(event='constructed', scenario=type(scenario).__name__,
                                             game_time=GameTime.get_time(), actors=actors))
        return result

    RouteScenario.build_scenarios = build


if __name__ == '__main__':
    import random
    import numpy as np
    random.seed(1)
    np.random.seed(1)
    install()
    from leaderboard.leaderboard_evaluator import main
    main()
