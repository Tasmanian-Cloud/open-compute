# Worker density and cold starts

Source baseline `f8dab90fbfc45107059ae7c9db146ecc9ac545e2`. The OpenCompute matrix is **pending**. The local Linux sandbox denied filesystem and abstract AF_UNIX binds with EPERM. Its installed Rust toolchains also did not match the repository pin. No OpenCompute startup or idle result is inferred from the controls.

## Run the OpenCompute matrix

Use an unprivileged disposable Linux x64 host with normal Unix sockets, procfs rollups and the repository's [pinned build inputs](../../docs/references/single-binary.md). From the repository root, after preparing those inputs:

```sh
bun install --frozen-lockfile --ignore-scripts
bun run build
cargo test --locked --release -p open-compute-service --features test-support --test runtime_density --no-run
python3 test/stress/runtime_density.py
python3 test/stress/density_summary.py .temp/density.jsonl
```

Use the normal target directory. The build enables test-support for isolated registry roots and uses the existing [P28 fixture pattern](../../crates/service/tests/p28_lazy_runtime.rs). The helper registers one temporary instance. The harness generates temporary credentials locally and only records process and performance data. Archive the JSONL before repeating. The summariser rejects missing or duplicate cells.

For each of 1, 10, 50 and 100 uniquely named trivial module Workers, upload once, stop the seed process and restart against the same instance for three rotating trials of each policy. Each trial validates every response body. The policies are eager, lazy without expiry, and lazy with a 2,000 ms idle timeout. This short timeout exercises transitions, not a suggested production value.

- Boot covers process launch to descriptor and HTTP readiness. First request covers a new loopback HTTP connection through receipt of the body after 150 ms settling time. A fresh process may still benefit from cached files.
- Visit each Worker, then repeat the sweep. After three quiet seconds check for an idle child, allowing up to ten additional seconds for shutdown. Measure a second request after this check. The other policies should retain the child.
- Record process tree RSS, PSS, anonymous and file PSS and private dirty KiB before requests, after both sweeps and after idle. These are snapshots, not peak values. PSS apportions shared pages. Keep daemon and child roles separate.
- Report medians across three launches. Use more repeats for tail estimates. Compare idle and resume together. Verify scheduled work and long-lived connections separately before using expiry with real workloads.

## Executed controls

[Raw measurements](results/density-controls-linux-x64.jsonl) cover 60 completed process launches on shared Linux x86-64, Xeon Platinum 8573C, Rust 1.97.0, standalone workerd 2026-12-27. A verified loopback GET returns the expected route name. The workerd build is independent of the repository pin. These controls do not start ocd or reproduce its scheduler, storage, dynamic loader or security boundary.

| Routes | Separate services PSS MiB / ms | Shared Worker PSS MiB / ms | Native table PSS MiB / ms |
|---:|---:|---:|---:|
| 1 | 60.972 / 214.505 | 57.433 / 198.519 | 0.506 / 4.395 |
| 10 | 78.808 / 252.345 | 57.208 / 199.836 | 0.506 / 6.537 |
| 50 | 159.854 / 1155.556 | 57.794 / 154.455 | 0.510 / 6.301 |
| 100 | 261.433 / 2124.305 | 58.073 / 245.286 | 0.503 / 9.908 |

Values are medians of five launches. Memory was sampled after exercising every route. Time starts before process creation and ends with the first complete verified response, including readiness polling. Two initial 100-service attempts reset their first connection. The remaining cells were resumed with bounded connection-reset retries included in the clock. The shared Worker series ran afterwards. Results are exploratory and sensitive to host scheduling. The rerun script interleaves all three controls. Use identical builds and machines for comparisons.

Separate services use a router with one service binding per static Worker. The shared Worker uses one route table in one trust domain. Native uses a single-threaded loopback Rust fixture with no guest code. Neither table substitutes for independent tenant scripts. At 100 routes the shared version used 4.5 times less PSS. The measured separate-service slope was about 2.02 MiB per additional service, including router bindings. An 8 MiB marginal target differs substantially from an 8 MiB total budget.

```sh
mkdir -p .temp
rustc --edition 2024 -O test/stress/density_native.rs -o .temp/density-native
python3 test/stress/density_controls.py /absolute/path/to/workerd
python3 test/stress/density_summary.py .temp/controls.jsonl
```

## Next experiments

For trusted, fixed responses, benchmark native asset serving with routing policy, TLS and tenant checks restored. For programmable modules, compare a pooled Wasm host with identical imports and limits. For full Workers, measure dormant daemon PSS and activation cost first. Adding a microVM around the same process adds a guest and VMM. Account for both as well as the application when testing isolation.
