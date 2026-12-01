"""User-authorized removal of SimLingo media only, with a preservation audit."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import time

ROOT = Path('/home/ubuntu/av-safeplan-runtime')
ORION = Path('/home/ubuntu/orion-runtime')
AUDIT = ORION / 'maintenance/simlingo-media-cleanup-20261122-v1'
SKIP = {'micromamba', 'external', 'cache', 'bin', '.git', 'project', 'project_snapshot',
        'project-snapshot', 'source', 'src', 'node_modules', 'site-packages', 'env',
        'venv', '.venv', 'models', 'checkpoints', 'team_code', 'docs', 'tests', 'av_safeplan'}
MEDIA = {'.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp', '.mp4', '.avi',
         '.mov', '.mkv', '.webm', '.mpeg', '.mpg', '.m4v'}
HASH_TYPES = {'.json', '.jsonl', '.log', '.csv', '.tsv', '.xml', '.yaml', '.yml',
              '.py', '.sh', '.toml', '.txt', '.ini', '.npy', '.npz', '.pkl'}


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024**2), b''):
            h.update(block)
    return h.hexdigest()


def fingerprint(path):
    s = path.lstat()
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, stat.S_IFMT(s.st_mode)]


assert ROOT.resolve() == ROOT and ORION.resolve() == ORION
assert ROOT != ORION and ROOT not in ORION.parents and ORION not in ROOT.parents
AUDIT.mkdir(parents=True, exist_ok=False)
before_free = shutil.disk_usage(ROOT).free
candidates = []
preserved = []
for base, dirs, files in os.walk(ROOT, followlinks=False):
    dirs[:] = [d for d in dirs if d not in SKIP and not (Path(base)/d).is_symlink()
               and 'orion' not in d.lower()]
    for name in files:
        p = Path(base) / name
        s = p.lstat()
        if not stat.S_ISREG(s.st_mode):
            continue
        rel = str(p.relative_to(ROOT))
        if p.suffix.lower() in MEDIA and 'orion' not in name.lower():
            assert p.resolve() == p and ROOT in p.parents
            candidates.append(dict(path=rel, fingerprint=fingerprint(p), bytes=s.st_size))
        else:
            entry = dict(path=rel, fingerprint=fingerprint(p))
            if p.suffix.lower() in HASH_TYPES:
                entry['sha256'] = digest(p)
            preserved.append(entry)
manifest = dict(root=str(ROOT), authorization='Delete SimLingo images/videos only; keep collision telemetry, models, environments, code and all ORION data.',
                wall=time.time(), free_bytes_before=before_free,
                media_extensions=sorted(MEDIA), excluded_directories=sorted(SKIP),
                candidate_count=len(candidates), candidate_bytes=sum(x['bytes'] for x in candidates),
                candidates=candidates, preserved_nonmedia=preserved)
(AUDIT / 'before.json').write_text(json.dumps(manifest, indent=2) + '\n')
print(json.dumps(dict(stage='deleting', files=len(candidates), logical_gib=manifest['candidate_bytes']/1024**3,
                      protected_files=len(preserved))), flush=True)
deleted = 0
with (AUDIT / 'deleted.jsonl').open('x', buffering=1) as log:
    for item in candidates:
        p = ROOT / item['path']
        assert p.resolve() == p and ROOT in p.parents and p.suffix.lower() in MEDIA
        assert fingerprint(p) == item['fingerprint'], 'Candidate changed since inventory'
        p.unlink()
        deleted += 1
        log.write(json.dumps(dict(path=item['path'], bytes=item['bytes'])) + '\n')
errors = []
hashed = 0
for entry in preserved:
    p = ROOT / entry['path']
    if not p.exists() or fingerprint(p) != entry['fingerprint']:
        errors.append(dict(path=entry['path'], reason='metadata changed or missing'))
    elif 'sha256' in entry:
        hashed += 1
        if digest(p) != entry['sha256']:
            errors.append(dict(path=entry['path'], reason='content changed'))
remaining = [item['path'] for item in candidates if (ROOT/item['path']).exists()]
after_free = shutil.disk_usage(ROOT).free
report = dict(stage='finished' if not errors and not remaining else 'verification_failed',
              deleted_files=deleted, deleted_logical_bytes=manifest['candidate_bytes'],
              free_bytes_before=before_free, free_bytes_after=after_free,
              net_disk_bytes_recovered=after_free-before_free,
              retained_nonmedia_verified=len(preserved)-len(errors),
              retained_content_hashes_verified=hashed, preservation_errors=errors,
              remaining_targeted_media=remaining, scope=str(ROOT),
              orion_files_deleted=0, archives_deleted=0, no_runs_started_or_stopped=True,
              audit_directory=str(AUDIT), wall=time.time())
(AUDIT / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report), flush=True)
assert not errors and not remaining, 'Preservation verification failed'
