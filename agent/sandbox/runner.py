from time import perf_counter, sleep

import docker
from docker.types import LogConfig

IMAGE = "python:3.12-slim"
TIMEOUT = 10


def wait_for_exit(container):
    deadline = perf_counter() + TIMEOUT
    while True:
        container.reload()
        state = container.attrs["State"]
        if not state["Running"]:
            return state["ExitCode"], False
        remaining = deadline - perf_counter()
        if remaining <= 0:
            try:
                container.kill()
            except docker.errors.APIError as exc:
                if exc.status_code != 409:
                    raise
            container.reload()
            return 137, True
        sleep(min(0.1, remaining))


def run_python(code):
    client = docker.from_env(timeout=15)
    container = None
    start = perf_counter()
    try:
        runtimes = client.info().get("Runtimes", {})
        runtime = "runsc" if "runsc" in runtimes else "runc"
        container = client.containers.create(
            IMAGE, command=["python", "-I", "-B", "-c", code],
            runtime=runtime, network_mode="none", read_only=True,
            cap_drop=["ALL"], security_opt=["no-new-privileges:true"],
            user="65534:65534", pids_limit=32, mem_limit="128m", memswap_limit="128m",
            nano_cpus=500_000_000, tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m"},
            log_config=LogConfig(type=LogConfig.types.JSON, config={"max-size": "32k", "max-file": "1"}),
        )
        container.start()
        exit_code, timed_out = wait_for_exit(container)
        return {
            "exit_code": exit_code, "timed_out": timed_out,
            "stdout": container.logs(stdout=True, stderr=False)[:4000].decode(errors="replace"),
            "stderr": container.logs(stdout=False, stderr=True)[:2000].decode(errors="replace"),
            "oom_killed": bool(container.attrs["State"]["OOMKilled"]),
            "runtime": container.attrs["HostConfig"]["Runtime"],
            "seconds": round(perf_counter() - start, 3),
        }
    finally:
        try:
            if container is not None:
                container.remove(force=True)
        finally:
            client.close()
