"""Linux controls. No ocd, tenant isolation claims or simulated lazy modes."""
import hashlib
import json
import platform
import socket
import sys
import time

from pathlib import Path
import subprocess

from runtime_density import CLOCK, request, snapshot


def config(n, port, shared=False):
    bindings = ",".join(f'(name="w{i}",service="worker{i}")' for i in range(n))
    router = 'export default {fetch(req,env){return env["w"+new URL(req.url).pathname.slice(1)].fetch(req)}};'

    def service(name, source, links=""):
        return (f'(name="{name}",worker=(modules=[(name="index.js",esModule={json.dumps(source)})],'
                f'compatibilityDate="2026-09-08",bindings=[{links}]))')

    services = [service("router", router, bindings)]
    for i in range(n):
        services.append(service(f"worker{i}", "export default {fetch(){return new Response('density-%03d')}};" % i))
    if shared:
        routes = json.dumps([f"density-{i:03}" for i in range(n)])
        services = [service("router", "const routes=" + routes +
                            ";export default {fetch(req){return new Response(routes[+new URL(req.url).pathname.slice(1)])}};")]
    return ('using Workerd = import "/workerd/workerd.capnp";\n'
            'const config :Workerd.Config = (services=[' + ",".join(services) +
            f'],sockets=[(name="http",address="127.0.0.1:{port}",http=(),service="router")]);')


def measure(engine, n, trial):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    path = Path(".temp/density.capnp")
    path.write_text(config(n, port, engine == "shared"))
    command = [sys.argv[1], "serve", str(path)] if engine != "native" else [
        ".temp/density-native", str(port), str(n)]
    start = CLOCK()
    proc = subprocess.Popen(command, stdout=subprocess.DEVNULL)
    try:
        def hit(i):
            t = CLOCK()
            data = request(port, f"/{i}")
            elapsed = CLOCK()-t
            if data != f"density-{i:03}".encode():
                raise RuntimeError("output mismatch")
            return round(elapsed/1e6, 4)

        while True:
            try:
                hit(0)
                break
            except (ConnectionRefusedError, ConnectionResetError):
                if proc.poll() is not None or CLOCK()-start > 10**10:
                    print("failed process",proc.poll(),file=sys.stderr)
                    raise
                time.sleep(.0005)
        cold = round((CLOCK()-start)/1e6, 4)
        rest = [hit(i) for i in range(1, n)]
        warm = [hit(i % n) for i in range(max(20, n))]
        active = snapshot(proc.pid)
        time.sleep(.25)
        idle = snapshot(proc.pid)
        return dict(engine=engine, count=n, trial=trial, launch_to_body_ms=cold,
                    other_first_ms=rest, warm_ms=warm, active=active, quiet250ms=idle)
    finally:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise


if __name__ == "__main__":
    with Path(".temp/controls.jsonl").open("x") as f:
        print(json.dumps(dict(kernel=platform.release(), cpu=platform.machine(),
                              workerd_sha256=hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest(),
                              workerd=subprocess.check_output([sys.argv[1],"--version"],text=True).strip())),file=f)
        for trial in range(5):
            for count in ([1,10,50,100] if trial % 2 == 0 else [100,50,10,1]):
                for engine in (["native","workerd","shared"] if trial % 2 == 0 else ["shared","workerd","native"]):
                    print(json.dumps(measure(engine,count,trial)),file=f,flush=True)
