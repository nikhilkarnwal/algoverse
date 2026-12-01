"""Certify only the upstream corridor required by the actual placement."""
from earlier_merge_support import arc_stations, extend_flow

def extend_for_shift(flow, base_positions, speed, lead=3.):
    distances=arc_stations(flow)
    base_stations=[distances[min(range(len(flow)),key=lambda j: flow[j].transform.location.distance(p.transform.location))]
                   for p in base_positions]
    required=max(0., speed*lead+3.-min(base_stations))
    return extend_flow(flow,required) if required>0 else list(flow)
