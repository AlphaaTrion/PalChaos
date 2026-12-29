"""Single-flight mailbox for the PalChaos bridge."""
import json, os, time, uuid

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
