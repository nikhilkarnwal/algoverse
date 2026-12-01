"""Run the two explicitly requested rear-left comparisons sequentially."""
import json
import os
from pathlib import Path
import subprocess
import time

stage = Path('/home/ubuntu/orion-runtime/runs/rear-left-pair-seed1-v1')
(stage / 'batch.pid').write_text(str(os.getpid()))
cases = json.loads((stage / 'manifest.json').read_text())
for case in cases:
    print('Starting', case['case'], case['path'], flush=True)
    code = subprocess.call(['/usr/bin/python3', '-u', case['script']])
    run = Path(case['path'])
    outcome = json.loads((run / 'finished.json').read_text()) if (run / 'finished.json').exists() else {
        'exit_code': code, 'error': 'missing finished receipt'}
    print('Finished', case['case'], json.dumps(outcome), flush=True)
    if outcome.get('exit_code') != 0 or outcome.get('error'):
        (stage / 'blocked.json').write_text(json.dumps({'case': case['case'], 'outcome': outcome}))
        break
else:
    (stage / 'finished.json').write_text(json.dumps({'wall': time.time(), 'cases': 2}))
