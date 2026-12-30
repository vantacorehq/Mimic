from __future__ import annotations

import time

from mimic.models import WorkflowDefinition
from mimic.runtime import Runtime
from mimic.store import Store

STEPS = 250
ROUNDS = 51


def percentile(values: list[int], percent: int) -> int:
    ordered = sorted(values)
    return ordered[((len(ordered) - 1) * percent + 99) // 100]


def main() -> None:
    definition = WorkflowDefinition(
        name="mimic-benchmark",
        version="1",
        steps=[
            {
                "id": f"step-{index:03}",
                "action": "echo",
                "depends_on": [f"step-{index - 1:03}"] if index else [],
                "input": {"ordinal": index},
            }
            for index in range(STEPS)
        ],
    )
    store = Store(":memory:")
    runtime = Runtime(store)
    runtime.register_action("echo", lambda payload: {"accepted": payload["ordinal"]})
    run_samples = []
    audit_samples = []
    event_count = 0

    for _ in range(ROUNDS):
        started = time.perf_counter_ns()
        result = runtime.create_run(definition, "execute")
        run_samples.append(time.perf_counter_ns() - started)
        if result["status"] != "completed" or len(result["steps"]) != STEPS:
            raise RuntimeError("benchmark workflow did not complete all expected steps")

        started = time.perf_counter_ns()
        audit = store.verify_audit_chain(result["id"])
        audit_samples.append(time.perf_counter_ns() - started)
        if not audit["valid"]:
            raise RuntimeError(f"audit chain verification failed: {audit['error']}")
        event_count = audit["event_count"]

    run_p50 = percentile(run_samples, 50)
    run_p99 = percentile(run_samples, 99)
    audit_p50 = percentile(audit_samples, 50)
    audit_p99 = percentile(audit_samples, 99)
    print(
        f"mimic-runtime: steps={STEPS} rounds={ROUNDS} events_per_run={event_count} "
        f"throughput_p50={STEPS * 1e9 / run_p50:.0f} steps/s "
        f"run_latency_p50={run_p50 / 1e6:.3f} ms "
        f"run_latency_p99={run_p99 / 1e6:.3f} ms "
        f"audit_verify_p50={audit_p50 / 1e3:.3f} us "
        f"audit_verify_p99={audit_p99 / 1e3:.3f} us"
    )


if __name__ == "__main__":
    main()
