"""Plot saved diagnosis and existing telemetry; no policy or simulator mutations."""
import json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

root = Path('/home/ubuntu/orion-runtime')
out = root / 'diagnosis/route2273-guardrail'
d = json.loads((out / 'diagnosis.json').read_text())
controls = [r for r in map(json.loads, (root / 'runs/route2273-seed1-v3/audit/policy.jsonl').open())
            if r['event'] == 'control' and r['timestamp'] <= 25]
route = np.asarray(d['route_geometry']['xy'])
yaw = np.asarray(d['route_geometry']['yaw'])
width = np.asarray(d['route_geometry']['widths'])
right = np.stack([-np.sin(yaw), np.cos(yaw)], axis=1)
ref = min(d['selected_frames'], key=lambda r: abs(r['time'] - 17))
angle = np.radians(ref['yaw_deg'])
axes = np.asarray([[-np.sin(angle), np.cos(angle)], [np.cos(angle), np.sin(angle)]])
origin = np.asarray(ref['location'][:2])
def local(points):
    return (np.asarray(points) - origin) @ axes.T

fig, aa = plt.subplots(1, 3, figsize=(15, 5.4), constrained_layout=True)
ax = aa[0]
xy = local(route)
ax.plot(xy[:, 0], xy[:, 1], color='gray', linestyle='--', label='Route centre')
for sign in [-1, 1]:
    edge = local(route + sign * width[:, None] / 2 * right)
    ax.plot(edge[:, 0], edge[:, 1], color='gray', alpha=.5)
ego = local([r['metrics']['location'][:2] for r in controls])
ax.plot(ego[:, 0], ego[:, 1], color='black', linewidth=2, label='Actual ego path')
for t, color in [(17, '#0072B2'), (20, '#E69F00'), (22, '#CC79A7')]:
    r = min(d['selected_frames'], key=lambda r: abs(r['time'] - t))
    path = local(r['plan_world'])
    ax.plot(path[:, 0], path[:, 1], '.-', color=color, label='Prediction at %ss' % t)
ax.set(xlim=(-2, 8), ylim=(-6, 38), xlabel='Rightward distance (m)', ylabel='Forward distance (m)',
       title='Plans stay left of the curving lane')
ax.legend(fontsize=8, loc='upper left')
ax.grid(alpha=.2)

t = np.asarray([r['timestamp'] for r in controls])
aa[1].plot(t, [r['native_pid']['angle'] * 90 for r in controls], label='Near-point bearing used by PID')
aa[1].plot(t, [r['native_pid']['angle_target'] * 90 for r in controls], label='Navigation-target bearing', alpha=.85)
aa[1].plot(t, [r['native_pid']['angle_last'] * 90 for r in controls], label='Far-plan tangent bearing', alpha=.85)
aa[1].set(xlim=(12, 24), ylim=(-3, 38), xlabel='Simulation time (s)', ylabel='Rightward bearing (degrees)',
          title='PID uses the nearly straight near target')
aa[1].axvline(22.75, color='black', linestyle=':', label='Speed collapses near contact')
aa[1].grid(alpha=.2)
aa[1].legend(fontsize=8)

lat = []
for r in controls:
    p = np.asarray(r['metrics']['location'][:2])
    i = np.argmin(np.linalg.norm(route - p, axis=1))
    lat.append(-float((p - route[i]) @ right[i]))
aa[2].plot(t, lat, label='Ego centre left of route centre', color='black')
aa[2].axhline(1.75, linestyle='--', color='gray', label='Left lane edge (3.5m lane)')
aa[2].set(xlim=(12, 24), ylim=(0, 3.3), xlabel='Simulation time (s)', ylabel='Leftward displacement (m)',
          title='Lateral drift grows before impact')
aa[2].axvline(22.75, color='black', linestyle=':')
aa[2].grid(alpha=.2)
aa[2].legend(fontsize=8)
fig.suptitle('ORION route 2273: calibration-consistent inputs, insufficient rightward correction', fontsize=13)
fig.savefig(out / 'guardrail-diagnosis.png', dpi=160)
print(out / 'guardrail-diagnosis.png')
