#!/usr/bin/env bash
# Check that a new thermos image will work on this Pi, without touching the running
# system. Run from the repo checkout on the Pi before ./deploy/thermos-deploy.sh:
#   ./deploy/smoke-test.sh            # tests ghcr.io/truncj/thermos:latest
#   ./deploy/smoke-test.sh <git-sha>  # tests a specific build
#
# Read-only: never drives a relay or the sensor power pin (GPIO22), never starts
# HomeKit, mounts config/ read-only and only reads from Redis.
# Exits 0 if every check passes.
set -euo pipefail

DEPLOY_DIR=${THERMOS_DEPLOY_DIR:-$(cd "$(dirname "$0")/.." && pwd)}
IMAGE=${THERMOS_IMAGE:-ghcr.io/truncj/thermos}:${1:-latest}

echo "== pulling $IMAGE"
docker pull "$IMAGE" >/dev/null

# Same access as the real container (privileged for the 1-Wire sysfs, host network
# for Redis on localhost), but a throwaway container with its own entrypoint.
docker run --rm -i --privileged --network host \
  -v "$DEPLOY_DIR/config:/app/config:ro" \
  --entrypoint python "$IMAGE" - <<'PY'
import json, sys

failures = 0
def check(ok, what, detail=''):
    global failures
    failures += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {what}{'  ' + detail if detail else ''}")

# 1. The image runs on this CPU and every dependency imports.
try:
    import main, sensors, control, devices, metrics  # importing touches no GPIO pins
    check(True, 'image runs and code imports')
except Exception as e:
    check(False, 'image runs and code imports', repr(e))
    sys.exit(1)

# 2. config.json has every zone the code expects.
with open('config/config.json') as f:
    config = json.load(f)
for name in main.ZONES:
    zone = config.get(name, {})
    missing = [k for k in ('relay_pin', 'temp_pin', 'temp_id') if k not in zone]
    check(not missing, f'config  {name}', f'missing {missing}' if missing else '')

# 3. Every sensor reads through the new code, in range.
for name in main.ZONES:
    zone = config.get(name, {})
    if 'temp_id' in zone:
        try:
            t = main.read_local(zone['temp_id'])
            ok = sensors.VALID_MIN_C <= t <= sensors.VALID_MAX_C
            check(ok, f'sensor  {name}', f'{t:.2f}C ({zone["temp_id"]})')
        except Exception as e:
            check(False, f'sensor  {name}', f'{zone["temp_id"]}: {e!r}')
    if zone.get('extra_sensor'):
        url = zone['extra_sensor']
        try:
            t = float(main.fetch_remote(url))
            check(sensors.VALID_MIN_C <= t <= sensors.VALID_MAX_C, f'extra   {name}', f'{t:.2f}C ({url})')
        except Exception as e:
            # Not fatal in production (falls back to the local sensor), but worth knowing.
            check(False, f'extra   {name}', f'{url}: {e!r} - would fall back to local sensor')

# 4. Saved settings in Redis are readable and in the form the new code accepts.
try:
    import redis
    r = redis.Redis(host='localhost', port=6379, decode_responses=True, socket_timeout=3)
    for name in main.ZONES:
        raw = r.get(name)
        state = json.loads(raw) if raw else {}
        tt, ts = state.get('target_temp'), state.get('target_state')
        ok = (tt is None or isinstance(tt, (int, float))) and ts in (None, 0, 1)
        note = 'no saved settings, will default to 21C/Off' if not raw else f'target {tt}C, mode {ts}'
        if isinstance(tt, (int, float)) and not 10 <= tt <= 38:
            ok, note = False, note + ' (outside HomeKit 10-38C range)'
        check(ok, f'redis   {name}', note)
except Exception as e:
    check(False, 'redis   reachable', repr(e))

# 5. The HomeKit pairing file loads with the new HomeKit library and is still paired.
try:
    from pyhap.encoder import AccessoryEncoder
    from pyhap.state import State
    state = State(address='127.0.0.1', port=51826)
    with open('config/accessory.state') as f:
        AccessoryEncoder.load_into(f, state)
    check(state.paired, 'homekit pairing file', f'{len(state.paired_clients)} paired device(s)')
except Exception as e:
    check(False, 'homekit pairing file', repr(e))

print(f"\n{'ALL CHECKS PASSED' if not failures else f'{failures} CHECK(S) FAILED'}")
sys.exit(1 if failures else 0)
PY
