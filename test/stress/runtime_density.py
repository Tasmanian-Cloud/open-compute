#!/usr/bin/env python3
"""Measure one disposable instance on Linux. Run from repo root after building."""
import contextlib
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import random
import secrets
import subprocess
import tempfile
import time

BIN = Path("target/release/ocd").resolve()
CLOCK = time.perf_counter_ns
MODES = ("eager", "lazy", "lazy-idle")
IDLE_MS = 2000


def emit(row):
    line = json.dumps(row, separators=(",", ":"))
    with Path(".temp/density.jsonl").open("a") as stream:
        print(line, file=stream)
    print("DENSITY", line, flush=True)


def children(pid):
    # Some Linux builds lack CONFIG_CHECKPOINT_RESTORE (task/*/children).
    paths = list(Path(f"/proc/{pid}/task").glob("*/children"))
    if paths:
        return sorted({int(i) for path in paths for i in path.read_text().split()})
    result = []
    for path in Path("/proc").glob("[0-9]*/status"):
        try:
            if f"PPid:\t{pid}" in path.read_text().splitlines():
                result.append(int(path.parent.name))
        except (ProcessLookupError, FileNotFoundError, PermissionError):
            continue
    return sorted(result)


def snapshot(pid):
    totals = {}
    roles = []
    todo = [pid]
    while todo:
        current = todo.pop()
        todo.extend(children(current))
        base = Path(f"/proc/{current}")
        fields = {}
        for line in (base / "smaps_rollup").read_text().splitlines():
            key, _, val = line.partition(":")
            if key in {"Pss", "Rss", "Pss_Anon", "Pss_File", "Private_Dirty"}:
                fields[key] = int(val.split()[0])
                totals[key] = totals.get(key, 0) + fields[key]
        if not {"Pss", "Rss", "Pss_Anon", "Pss_File"} <= fields.keys():
            raise RuntimeError("incomplete rollup")
        roles.append([current, (base / "comm").read_text().strip(), fields["Pss"]])
    return dict(totals, processes=roles)


def request(port, path, headers=None, payload=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.request("PUT" if payload else "GET", path, payload, headers or {})
        res = conn.getresponse()
        body = res.read()
        if not 200 <= res.status < 300:
            raise RuntimeError(f"HTTP {res.status} at {path.split('/')[-1]}")
        return body
    finally:
        conn.close()


def deploy(port, account, token, name):
    boundary = secrets.token_hex(16)
    parts = [
        ("metadata", "application/json", '{"main_module":"index.js","compatibility_date":"2026-09-08"}'),
        ("index.js", "application/javascript+module",
         'export default {fetch(){return new Response("' + name + '")}};'),
    ]
    data = "".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; filename="{key}"\r\n'
        f"Content-Type: {mime}\r\n\r\n{value}\r\n" for key, mime, value in parts
    ) + f"--{boundary}--\r\n"
    path = f"/client/v4/accounts/{account}/workers/scripts/{name}"
    result = request(port, path, {"Authorization": "Bearer " + token,
                     "Content-Type": "multipart/form-data; boundary=" + boundary}, data.encode())
    if json.loads(result).get("success") is not True:
        raise RuntimeError("upload failed")


def configure(root, mode):
    settings = 'startup_mode = "' + ("eager" if mode == "eager" else "lazy") + '"'
    if mode == "lazy-idle":
        settings += f"\nidle_shutdown_ms = {IDLE_MS}"
    (root / "compute.toml").write_text(f"""
[auth]
deployer_auth = {{ file = "{root}/deployer.token" }}
read_only_auth = {{ file = "{root}/readonly.token" }}
[data]
path = "{root}/data"
master_key_file = "{root}/data/keys/master.key"
[storage]
backend = "local"
[runtime]
{settings}
drain_timeout_ms = 500
shutdown_grace_ms = 1000
kill_timeout_ms = 1000
""")


def prepare(root):
    for name in ["home", "user", "data"]:
        (root / name).mkdir()
    for name in ["admin", "readonly", "deployer"]:
        (root / (name + ".token")).write_text(secrets.token_hex(32) + "\n")
    (root / "user/ocd.toml").write_text(
        f'[server]\npublic_bind = "127.0.0.1:0"\nadmin_auth = {{ file = "{root}/admin.token" }}\n')
    configure(root, "eager")
    subprocess.run(["cargo", "test", "--locked", "--release", "-p", "open-compute-service",
                    "--features", "test-support", "--test", "runtime_density", "--",
                    "--ignored", "--exact", "register_density_instance"],
                   env=dict(os.environ, DENSITY_ROOT=str(root)), check=True, timeout=180)
    return (root / "id").read_text().strip()


@contextlib.contextmanager
def server(root, account, mode):
    configure(root, mode)
    descriptor = root / "user/run" / account / "descriptor.json"
    env = dict(HOME=str(root / "home"), XDG_STATE_HOME=str(root / "state"),
               OPEN_COMPUTE_TEST_OCD_ROOT=str(root), PATH="/usr/bin:/bin")
    with (root / "stderr").open("wb") as log:
        start = CLOCK()
        proc = subprocess.Popen([BIN, "run"], env=env, stdout=subprocess.DEVNULL, stderr=log)
        try:
            while CLOCK() - start < 60_000_000_000:
                if proc.poll() is not None:
                    raise RuntimeError(f"ocd exited {proc.returncode}")
                try:
                    desc = json.loads(descriptor.read_text())
                    if desc["readiness"] == "ready":
                        port = int(desc["public_listener"].rsplit(":", 1)[1])
                        request(port, "/health/ready")
                        break
                except (OSError, KeyError, ValueError, RuntimeError, http.client.HTTPException):
                    pass
                time.sleep(.005)
            else:
                raise TimeoutError("ready")
            yield proc.pid, port, round((CLOCK() - start) / 1e6, 3)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    raise
                if proc.returncode:
                    raise RuntimeError(f"shutdown {proc.returncode}")


def measure(root, account, names, mode, trial):
    with server(root, account, mode) as (pid, port, boot):
        def hit(name):
            headers = {"Host": f"{name}.{account}.localhost"}
            t = CLOCK()
            result = request(port, "/", headers)
            elapsed = round((CLOCK() - t) / 1e6, 3)
            if result != name.encode():
                raise RuntimeError("wrong Worker response")
            return elapsed

        time.sleep(.15)
        before = snapshot(pid)
        if bool(children(pid)) != (mode == "eager"):
            raise RuntimeError("unexpected startup topology")
        cold = [hit(name) for name in names]
        warm = [hit(name) for name in names]
        active = snapshot(pid)
        if not children(pid):
            raise RuntimeError("missing active runtime")
        time.sleep(IDLE_MS / 1000 + 1)
        deadline = time.monotonic() + 10
        while mode == "lazy-idle" and children(pid) and time.monotonic() < deadline:
            time.sleep(.05)
        idle = snapshot(pid)
        if bool(children(pid)) != (mode != "lazy-idle"):
            raise RuntimeError("unexpected idle topology")
        resume = hit(names[0])
        row = dict(mode=mode, workers=len(names), trial=trial, boot_ms=boot,
                   first_ms=cold[0], cold_ms=cold, warm_ms=warm, resume_ms=resume,
                   before=before, active=active, idle=idle)
    emit(row)


def main():
    os.umask(0o077)
    if os.geteuid() == 0:
        raise RuntimeError("use an unprivileged user on a disposable host")
    Path(".temp").mkdir(exist_ok=True)
    if Path(".temp/density.jsonl").exists():
        raise FileExistsError("archive .temp/density.jsonl before repeating")
    emit(dict(commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
              binary=hashlib.file_digest(BIN.open("rb"), "sha256").hexdigest(),
              kernel=platform.release(), cpus=len(os.sched_getaffinity(0)),
              cpu=next(x.split(":")[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines()
                       if x.startswith("model name")), units="KiB", idle_ms=IDLE_MS))
    for count in [1, 10, 50, 100]:
        with tempfile.TemporaryDirectory(prefix="ocd-", dir="/tmp") as tmp:
            root = Path(tmp)
            account = prepare(root)
            token = (root / "deployer.token").read_text().strip()
            names = [f"density-{i:03}" for i in range(count)]
            with server(root, account, "eager") as (_, port, _):
                for name in names:
                    deploy(port, account, token, name)
            for trial in range(3):
                random.Random(trial).shuffle(names)
                for mode in MODES[trial:] + MODES[:trial]:
                    measure(root, account, names, mode, trial)


if __name__ == "__main__":
    main()
