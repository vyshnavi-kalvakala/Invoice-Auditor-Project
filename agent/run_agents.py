"""Start the orchestrator/API server and one server per A2A specialist; exit if any stops."""

import os
import signal
import subprocess
import sys
import threading
import time

from app.agent_ports import AGENT_PORTS

MAIN_PORT = int(os.getenv("A2A_ADVERTISED_PORT", "8000"))
LABELS = {"main": "orchestrator-agent", **{name: f"{name}-agent" for name in AGENT_PORTS}}
LABEL_WIDTH = max(map(len, LABELS.values()))


def pump(name, stream):
    prefix = f"[{LABELS[name]}]".ljust(LABEL_WIDTH + 2) + " :: "
    for line in iter(stream.readline, ""):
        sys.stdout.write(prefix + line)
        sys.stdout.flush()


def start(name, module, port, extra_env):
    env = {**os.environ, "A2A_ADVERTISED_PORT": str(port), "LITELLM_LOG": "ERROR", **extra_env}
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", module, "--host", "0.0.0.0", "--port", str(port)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    )
    threading.Thread(target=pump, args=(name, process.stdout), daemon=True).start()
    return process


def main():
    processes = {"main": start("main", "main:app", MAIN_PORT, {})}
    for name, port in AGENT_PORTS.items():
        processes[name] = start(name, "agent_server:app", port, {"AGENT_NAME": name})

    def stop(*_):
        for process in processes.values():
            if process.poll() is None:
                process.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    while all(process.poll() is None for process in processes.values()):
        time.sleep(1)
    stopped = [name for name, process in processes.items() if process.poll() is not None]
    print(f"Agent server(s) stopped: {stopped}; shutting down.", flush=True)
    stop()
    for process in processes.values():
        process.wait(timeout=30)
    sys.exit(1)


if __name__ == "__main__":
    main()
