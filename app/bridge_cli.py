"""Manual single-flight producer for PalChaos diagnostics and test effects."""
import argparse, json, os, time, uuid
from pathlib import Path

MAX_BYTES = 8192

def publish(path, value):
    raw = json.dumps(value, separators=(',', ':')).encode('utf-8')
    if len(raw) > MAX_BYTES: raise ValueError('payload too large')
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with tmp.open('xb') as f:
            f.write(raw); f.flush(); os.fsync(f.fileno())
        # Windows rename fails when destination exists. Do not use replace().
        if os.name != 'nt':
            os.link(tmp, path); tmp.unlink()
        else: os.rename(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)

def read_status(path, max_age=5):
    try:
        value=json.loads(path.read_text(encoding='utf-8'))
        if value.get('v') != 1 or not isinstance(value.get('heartbeat_at'), int): raise ValueError('invalid status')
        if abs(time.time()-value['heartbeat_at']) > max_age: raise ValueError('stale heartbeat')
        return value
    finally:
        path.unlink(missing_ok=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dir', type=Path, default=Path(os.environ.get('LOCALAPPDATA', '.'))/'PalChaos'/'bridge')
    parser.add_argument('--timeout', type=float)
    parser.add_argument('--action', default='ping', choices=[
        'ping', 'arm', 'inspect_test_wood', 'grant_test_wood', 'spawn_test_lamball',
        'restore_health', 'spawn_hostile_pal',
    ])
    args=parser.parse_args(); args.dir.mkdir(parents=True,exist_ok=True)
    if args.timeout is None:
        args.timeout = 35 if args.action in ('spawn_test_lamball', 'spawn_hostile_pal') else 8
    try:
        deadline = time.monotonic() + args.timeout
        while True:
            try:
                status = read_status(args.dir/'status.json')
                break
            except (FileNotFoundError, ValueError):
                if time.monotonic() >= deadline:
                    raise RuntimeError('No current bridge heartbeat')
                time.sleep(.1)
        if (args.dir/'result.json').exists(): raise RuntimeError('Unconsumed result exists; inspect it before recovery')
        command={'v':1,'id':str(uuid.uuid4()),'session_id':status['session_id'],'action':args.action,'params':{},'expires_at':int(time.time())+15}
        if args.action == 'spawn_hostile_pal':
            command.update(action='spawn_hostile_group', params={'count': 1})
        if command['action'] in ('arm', 'inspect_test_wood', 'grant_test_wood', 'spawn_test_lamball', 'spawn_hostile_group'):
            command['world_session_id'] = status.get('world_session_id')
        publish(args.dir/'command.json',command)
        deadline=time.monotonic()+args.timeout
        while time.monotonic()<deadline:
            p=args.dir/'result.json'
            if p.exists():
                result=json.loads(p.read_text(encoding='utf-8'))
                if result.get('id') != command['id'] or result.get('session_id') != command['session_id']:
                    raise RuntimeError('Unmatched result retained for inspection')
                p.unlink(); print(json.dumps(result,indent=2)); return
            time.sleep(.1)
        raise RuntimeError('Timeout: outcome unknown; inspect mailboxes before recovery; do not blindly retry')
    except (OSError, ValueError, RuntimeError, KeyError) as e:
        parser.exit(1, f'Bridge error: {e}\n')
if __name__=='__main__': main()
