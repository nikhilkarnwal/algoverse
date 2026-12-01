"""No simulator: verify retry budgets, continuation and global cleanup guard."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
from unittest.mock import patch

p=Path(__file__).with_name('resume19_retry_batch.py')
spec=importlib.util.spec_from_file_location('retry_supervisor',p)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
with tempfile.TemporaryDirectory() as tmp:
    m.STAGE=Path(tmp);m.ROOT=Path(tmp)
    (m.STAGE/'routes').mkdir()
    for n in m.PAYLOAD:(m.STAGE/n).write_text('# passive test fixture\n')
    rows=[dict(route_id=r,scenario_type='Fixture',group='obstacles15',prior_attempts=prior)
          for r,prior in [('success',0),('recover',0),('exhaust',0),('prior',1),('next',0)]]
    for r in rows:(m.STAGE/'routes'/('route-'+r['route_id']+'.xml')).write_text('<routes/>')
    (m.STAGE/'manifest.json').write_text(json.dumps(dict(routes=rows)))
    calls=[]
    def run(r):
        calls.append((r['route_id'],r['attempt_number']))
        ok=r['route_id'] in ['success','next'] or (r['route_id']=='recover' and r['attempt_number']==3)
        return dict(route_id=r['route_id'],statuses=['Completed' if ok else 'Failed - TickRuntime'],
                    blocker=None if ok else 'Evaluator/runtime/setup outcome requires review',
                    cleanup_confirmed=True,records=[],video='fixture.mp4')
    engine=types.SimpleNamespace(containers=lambda:[],active_gpu=lambda:[],run_case=run)
    with patch.dict(sys.modules,baseline24_batch=engine),patch.object(m.shutil,'disk_usage',return_value=types.SimpleNamespace(free=100*1024**3)):
        m.main()
        assert m.global_blocker({'cleanup_confirmed':False},engine)
    assert calls==[('success',1),('recover',1),('recover',2),('recover',3),
                   ('exhaust',1),('exhaust',2),('exhaust',3),('prior',2),('prior',3),('next',1)],calls
    d=json.loads((m.STAGE/'status.json').read_text())
    assert d['stage']=='finished' and len(d['completed'])==5
    assert d['completed'][2]['outcome']=='failed_after_retry_budget'
    assert d['completed'][3]['outcome']=='failed_after_retry_budget'
print('PASS: first-attempt success, retry recovery, retry exhaustion, prior budget, continuation, cleanup guard')
