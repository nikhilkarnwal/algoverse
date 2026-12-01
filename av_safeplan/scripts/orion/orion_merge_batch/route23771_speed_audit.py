"""Passive ActorFlow audit for one isolated route-23771 speed variant."""
import math
from srunner.scenariomanager.carla_data_provider import CarlaDataProvider as CDP
from srunner.scenariomanager.timer import GameTime
from srunner.scenariomanager.scenarioatomics.atomic_behaviors import ActorFlow
import baseline24_audit as audit


def install(expected_speed, scenario_name='MergerIntoSlowTrafficV2'):
    native_initialise = ActorFlow.initialise
    native_spawn = ActorFlow._spawn_actor
    native_update = ActorFlow.update

    def initialise(flow):
        assert abs(flow._speed - expected_speed) < 1e-8, 'Unexpected flow-speed configuration'
        ego = CDP.get_hero_actor()
        velocity = ego.get_velocity()
        audit.emit('traffic-speed.jsonl', dict(event='flow_activation', scenario=scenario_name, game_time=GameTime.get_time(),
            ego_speed_mps=math.hypot(velocity.x, velocity.y), target_speed_mps=flow._speed,
            baseline_target_speed_mps=10., source=flow._source_transform.get_matrix(),
            sink=[flow._sink_location.x, flow._sink_location.y, flow._sink_location.z],
            source_interval_m=[flow._min_spawn_dist, flow._max_spawn_dist],
            initial_actors=flow._initial_actors, initial_junction=flow._initial_junction))
        return native_initialise(flow)

    def spawn(flow, transform):
        before = {a.id for a in flow._actor_list}
        result = native_spawn(flow, transform)
        for actor in flow._actor_list:
            if actor.id not in before:
                audit.actor_owners[actor.id] = scenario_name + '.ActorFlow'
                audit.emit('traffic-speed.jsonl', dict(event='flow_spawn', game_time=GameTime.get_time(),
                    actor=audit.actor_state(actor), target_speed_mps=flow._speed))
        return result

    def update(flow):
        result = native_update(flow)
        ego = CDP.get_hero_actor()
        tf = ego.get_transform()
        forward, right = tf.get_forward_vector(), tf.get_right_vector()
        actors = []
        for actor in flow._actor_list:
            try:
                delta = actor.get_location() - tf.location
                state = audit.actor_state(actor)
                state.update(center_forward_m=delta.x*forward.x + delta.y*forward.y,
                             center_right_m=delta.x*right.x + delta.y*right.y)
                actors.append(state)
            except RuntimeError:
                continue
        audit.emit('traffic-speed.jsonl', dict(event='flow_sample', game_time=GameTime.get_time(),
            target_speed_mps=flow._speed, constant_velocity_active=flow._is_constant_velocity_active,
            ego=audit.actor_state(ego), actors=actors))
        return result

    ActorFlow.initialise = initialise
    ActorFlow._spawn_actor = spawn
    ActorFlow.update = update
