# Lightning Studios: Python lifecycle helpers

Production-safe Studio lifecycle helpers referenced from [`../SKILL.md`](../SKILL.md) and
`lightning-jobs`. Every SDK call is wrapped in `bounded()` so a stalled poll never bills a GPU
indefinitely, and file uploads use `lightning cp lit://...` (never `studio.upload_file()`, which
returns HTTP 403 under production lockdown).

```python
import hashlib
import os
import re
import shlex
import subprocess
import threading
import time
from lightning_sdk import Machine, Studio, Teamspace


def bounded(fn, seconds):
    """Run fn() with a hard deadline; the SDK's own polling loops have no timeout."""
    done, box = threading.Event(), {}

    def _go():
        try:
            box["ok"] = fn()
        except BaseException as e:
            box["err"] = e
        finally:
            done.set()

    threading.Thread(target=_go, daemon=True).start()
    if not done.wait(seconds):
        raise TimeoutError(f"{getattr(fn, '__name__', 'call')} still blocking after {seconds}s")
    if "err" in box:
        raise box["err"]
    return box.get("ok")


def run_if_up(studio, cmd, seconds=120):
    """Return (output, exit_code), or ('', -1) while the Studio is starting or unresponsive."""
    try:
        return bounded(lambda: studio.run_with_exit_code(cmd), seconds)
    except (RuntimeError, TimeoutError):
        return "", -1


def stop_quietly(studio):
    """Stop billing; fall back to `lightning studio stop` if this raises."""
    if str(studio.status).endswith(("Running", "Pending")):
        bounded(studio.stop, 300)


def wait_ready(studio, minutes=10, failed=()):
    """Poll with `python -c pass` until Studio setup finishes (`true` succeeds too early)."""
    deadline = time.time() + minutes * 60
    while time.time() < deadline and not failed:
        out, code = run_if_up(studio, "python -c pass")
        if code == 0 and "setting things up" not in out:
            return
        time.sleep(10)
    raise failed[0] if failed else TimeoutError(f"{studio.name} never finished setup: use a new Studio")


def start_ready(studio, machine, minutes=10):
    """Start on `machine` in a background thread and return once Python commands work."""
    if str(studio.status).endswith("Running") and studio.machine != machine:
        raise RuntimeError(f"{studio.name} is already running on {studio.machine}: stop it or use a new name")
    failed = []

    def _start():
        try:
            studio.start(machine=machine)
        except Exception as e:
            failed.append(e)

    threading.Thread(target=_start, daemon=True).start()
    wait_ready(studio, minutes, failed)


def upload_landed(studio, teamspace, local, remote, minutes=3, skip=(".git", "__pycache__", ".venv", "node_modules")):
    """Upload via `lightning cp lit://...` and wait until md5sums match on the Studio disk."""
    files = [local]
    if os.path.isdir(local):
        files = []
        for root, dirs, names in os.walk(local):
            dirs[:] = [d for d in dirs if d not in skip]
            files += [os.path.join(root, n) for n in names]
    dest = {
        f: remote if f == local else f"{remote}/{os.path.relpath(f, local).replace(os.sep, '/')}"
        for f in files
    }
    for f in files:
        uri = f"lit://{teamspace}/studios/{studio.name}/{dest[f].lstrip('/')}"
        subprocess.run(["lightning", "cp", f, uri], check=True, timeout=600)
    want = [hashlib.md5(open(f, "rb").read()).hexdigest() for f in files]
    check = "cd ~ && md5sum " + " ".join(shlex.quote(dest[f]) for f in files)
    deadline = time.time() + minutes * 60
    while time.time() < deadline:
        out, code = run_if_up(studio, check)
        if code == 0 and re.findall(r"^[0-9a-f]{32}", out, re.M) == want:
            return
        time.sleep(5)
    raise TimeoutError(f"{local} hasn't fully reached {studio.name} after {minutes} min")
```

## Full CPU-setup → GPU-switch → detached run example

```python
TEAMSPACE = "my-org/my-teamspace"
ts = Teamspace(TEAMSPACE)
rows = [
    (m.wait_time, m.cost, a.cluster_id, m)
    for a in ts.cloud_account_objs
    for m in ts.list_machines(cloud_account=a.cluster_id)
    if m.family == "H200" and m.accelerator_count == 1
]
if not rows:
    raise SystemExit("no account here sells a 1x H200: ask the user for another GPU or teamspace")
wait, cost, acct, gpu = min(rows, key=lambda r: (r[0] is None, r[0] or 0, r[1] or 0))
print(acct, gpu.name, f"${cost}/h", f"wait ~{wait}s")  # confirm with the user before starting

studio = Studio("exp-1", teamspace=ts, cloud=acct, create_ok=True)
assert studio.cloud_account == acct, f"{studio.name} is on {studio.cloud_account}: pick a new name"

try:
    start_ready(studio, Machine.CPU)
    upload_landed(studio, TEAMSPACE, "./src", "src")
    out, code = run_if_up(studio, "cd ~/src && pip install -r requirements.txt", 30 * 60)
    assert code == 0, out or "pip install failed or ran over 30 min"
    try:
        bounded(lambda: studio.switch_machine(gpu), 15 * 60)
    except Exception as e:
        if "cannot switch to a Studio" not in str(e):
            raise
    for _ in range(30):
        out, code = run_if_up(studio, "nvidia-smi --query-gpu=name --format=csv,noheader")
        gpus = out.splitlines() if code == 0 else []
        if gpus:
            break
        time.sleep(10)
    assert len(gpus) == 1 and "H200" in gpus[0], f"wrong hardware: {gpus}"
    wait_ready(studio)
    cmd = (
        "cd ~/src && rm -f train.exit && "
        "nohup sh -c 'python -u train.py > train.log 2>&1; c=$?; "
        "echo PROGRESS_EXIT $c >> train.log; echo $c > train.exit' </dev/null >/dev/null 2>&1"
    )
    bounded(lambda: studio.run_and_detach(cmd, timeout=30), 120)
    print(run_if_up(studio, "tail -n 40 ~/src/train.log")[0])
    deadline = time.time() + 2 * 3600
    while run_if_up(studio, "test -f ~/src/train.exit")[1] != 0:
        if time.time() > deadline:
            raise TimeoutError(run_if_up(studio, "tail -n 40 ~/src/train.log")[0])
        time.sleep(60)
    assert run_if_up(studio, "cat ~/src/train.exit")[0].strip() == "0", run_if_up(studio, "tail -n 40 ~/src/train.log")[0]
except BaseException:
    stop_quietly(studio)
    raise
```
