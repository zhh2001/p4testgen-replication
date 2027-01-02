"""Run or resume the serial Table 6 schedule, one isolated container per trial."""

import argparse
import fcntl
import json
import os
import platform
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from benchmarks.check import digest

from . import hour
from .hour_trial import flush, save
from .hour_verify import (
    classify,
    disposable,
    finalized,
    read,
    verified_record,
    verify_environment,
    verify_plan,
    verify_trial,
)

STUDY = Path(__file__).resolve().parents[1]
RESERVE_BYTES = 2 * 2**30


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def options(corpus, runtime):
    s = hour.settings()
    memory = s["container_memory_mib"]
    file_bytes = s["file_limit_mib"] * 2**20
    args = [
        "--pull=never",
        "--read-only",
        "--network=none",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=128",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,size=256m",
        f"--memory={memory}m",
        f"--memory-swap={memory + s['container_swap_mib']}m",
        "--ulimit",
        "core=0:0",
        "--ulimit",
        f"fsize={file_bytes}:{file_bytes}",
        "--workdir=/study",
        "--entrypoint=/runtime/bin/python3",
    ]
    for path, mount in (
        (STUDY / "experiments", "/study/experiments"),
        (STUDY / "benchmarks", "/study/benchmarks"),
        (corpus, "/corpus"),
        (runtime, "/runtime"),
    ):
        args.extend(["--mount", f"type=bind,src={path},dst={mount},readonly"])
    return args


WORKER = (hour.IMAGE, "-S", "-B", "-m", "experiments.hour_trial")


def preflight(archive, corpus, runtime):
    hour.check_sources(archive, corpus)
    if docker("image", "inspect", "--format", "{{.Id}}", hour.IMAGE) != hour.IMAGE:
        raise ValueError("Unexpected image ID")
    opts = options(corpus, runtime)
    env = json.loads(docker("run", "--rm", *opts, *WORKER))
    verify_environment(env)
    if env["programs"] != {p: digest(corpus / file) for p, file in hour.PROGRAMS.items()}:
        raise ValueError("Unexpected mounted inputs")
    print(
        "Verified the archived image, executable, inputs, headers and effective limits.", flush=True
    )
    return opts, env


def journal(root, action, trial=None, **fields):
    record = {
        "time": datetime.now().astimezone().isoformat(),
        "action": action,
        "trial": trial,
        **fields,
    }
    with (root / "journal.jsonl").open("a") as stream:
        stream.write(json.dumps(record) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def space(root, backing):
    free = [shutil.disk_usage(p).free for p in (root, backing)]
    needed = hour.settings()["file_limit_mib"] * 2**20 + RESERVE_BYTES
    return min(free) >= needed, free


def status(root):
    jobs = verify_plan(root)
    complete = finalized(root, jobs)
    print(f"{complete}/{len(jobs)} finalized")
    if complete:
        last = read(root / f"{complete:03}.done.json")
        print(f"Last trial {complete}: {last['outcome']} {last['reason']}")
    if complete < len(jobs):
        nxt = jobs[complete]
        label = "Attempted" if (root / f"{complete + 1:03}" / "start.json").is_file() else "Next"
        print(
            f"{label} trial {complete + 1}: {nxt['program']} {nxt['strategy']} seed {nxt['seed']}"
        )
    if (root / "journal.jsonl").exists():
        print((root / "journal.jsonl").read_text().splitlines()[-1])


def container_state(cid, folder):
    if not re.fullmatch("[0-9a-f]{64}", cid):
        raise ValueError("Invalid container ID")
    info = json.loads(docker("inspect", "--type", "container", cid))[0]
    mounts = {m["Destination"]: m["Source"] for m in info["Mounts"]}
    if info["Id"] != cid or info["Image"] != hour.IMAGE or mounts.get("/out") != str(folder):
        raise ValueError("Unexpected trial container")
    return info["State"]


def collect(root, job, env, folder, state):
    """Seal an attempted slot before any cleanup. Never replay a failed process."""
    index = job["trial"]
    if not (folder / "start.json").is_file():
        raise ValueError(f"Trial {index} did not reach generator launch. Inspect the container.")
    record = folder / "record.json"
    row = None
    if state["ExitCode"] == 0 and record.exists():
        row = verify_trial(folder, job, env)
        result, reason = classify(row)
        if state["OOMKilled"] and not row["after"]["oom_kill"]:
            raise ValueError("Docker and control group disagree about the kill")
    else:
        result, reason = "indeterminate", "worker_interrupted"
    done = {
        "trial": index,
        "worker_exit": state["ExitCode"],
        "docker_oom": state["OOMKilled"],
        "record_sha256": digest(record) if row else None,
        "outcome": result,
        "reason": reason,
    }
    save(root / f"{index:03}.done.json", done)
    journal(root, "finalized", index, outcome=result, reason=reason)
    if row:
        print(
            index,
            job["program"],
            job["strategy"],
            result,
            reason,
            row["matched"],
            f"{row['covered']}/{row['total']}",
            f"{row['elapsed_ns'] / 1e9:.2f}s",
            flush=True,
        )
    return row


def run_slot(root, job, env, opts):
    index = job["trial"]
    folder = root / f"{index:03}"
    cid_file = root / f"{index:03}.cid.json"
    folder.mkdir(exist_ok=True)
    if not cid_file.exists():
        if any(folder.iterdir()):
            raise ValueError("Existing trial data without a container ID. Refusing to restart.")
        cid = docker(
            "create",
            *opts,
            "--mount",
            f"type=bind,src={folder},dst=/out",
            *WORKER,
            "--trial",
            str(index),
        )
        save(cid_file, {"id": cid})
    cid = read(cid_file)["id"]
    state = container_state(cid, folder)
    if state["Status"] == "created":
        if any(folder.iterdir()):
            raise ValueError("Cannot start with existing output")
        journal(root, "launch", index)
        print("Starting", index, job["program"], job["strategy"], flush=True)
        docker("start", cid)
    elif state["Status"] not in ("running", "exited"):
        raise ValueError(f"Inspect container state: {state['Status']}")
    docker("wait", cid)
    state = container_state(cid, folder)
    if state["Status"] != "exited":
        raise ValueError("Container did not exit")
    if state["ExitCode"]:
        subprocess.run(["docker", "logs", cid], check=False)
    row = collect(root, job, env, folder, state)
    docker("rm", cid)
    if row is None:
        raise ValueError(f"Interrupted worker at trial {index}. Inspect before resuming.")
    return row


def run_series(root, backing, opts, env, jobs):
    totals = {}
    complete = finalized(root, jobs)
    for job in jobs:
        index = job["trial"]
        folder = root / f"{index:03}"
        if index <= complete:
            row = verified_record(root, job, env)
            if row is None:
                continue
        else:
            if not (folder / "start.json").is_file():
                ok, free = space(root, backing)
                if not ok or (root / "PAUSE").exists():
                    reason = "low_space" if not ok else "requested"
                    journal(root, "paused", index, reason=reason, free_bytes=free)
                    print(f"Paused before trial {index}: {reason}")
                    return 2
                journal(root, "ready", index, free_bytes=free)
            row = run_slot(root, job, env, opts)
        total = row["total"]
        if total and totals.setdefault(job["program"], total) != total:
            journal(root, "denominator_mismatch", index)
            continue
        if any(folder.glob("*.py")):
            ptf = disposable(folder, job, row)
            if ptf:
                ptf.unlink()
                flush(folder)
                journal(root, "released", index, ptf_bytes=row["ptf_bytes"])
    journal(root, "completed")
    print(f"Finalized all {len(jobs)} assignments.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "run", "resume", "status"))
    parser.add_argument("--output", type=Path, default=Path("build/hour-raw"))
    parser.add_argument("--archive", type=Path, default=Path("build/p4testgen_aec_sigcomm23.zip"))
    parser.add_argument("--corpus", type=Path, default=Path("build/corpus"))
    parser.add_argument("--runtime", type=Path, help="Linux Python installation with bin/python3")
    parser.add_argument("--backing", type=Path, help="Also check free space on this filesystem")
    args = parser.parse_args()
    root = args.output.resolve()
    try:
        if args.action == "status":
            status(root)
            return 0
        if not args.runtime:
            parser.error("--runtime is required")
        if not args.backing and "microsoft" in platform.release().lower():
            parser.error("On WSL specify --backing on the drive that stores the virtual disk")
        backing = args.backing.resolve() if args.backing else root.parent
        if args.action == "run" and root.exists():
            parser.error("Use a new directory or explicitly resume")
        opts, env = preflight(args.archive, args.corpus.resolve(), args.runtime.resolve())
        if args.action == "check":
            return 0
        if args.action == "run":
            root.mkdir(parents=True)
            hour.export(root / "plan")
            save(root / "environment.json", env)
        if read(root / "environment.json") != env:
            raise ValueError("Execution environment differs from the original series")
        with (root / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            jobs = verify_plan(root)
            journal(root, args.action)
            try:
                return run_series(root, backing, opts, env, jobs)
            except (KeyboardInterrupt, Exception):
                journal(root, "dispatcher_stopped")
                raise
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
