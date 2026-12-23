#!/usr/bin/env python3
"""Drive the app window with the pad on the device and check where the selection goes.

The app must run with SEVENTHDROID_UI_TRACE=<guest path> pointing into shared storage (for example
/root/Storage/Download/7thdroid-g1/trace.jsonl, which Android sees as /sdcard/Download/...). Each
input then adds one JSON line to that file once its result is settled.

    python navtest.py --serial SERIAL --trace /sdcard/Download/7thdroid-g1/trace.jsonl \
        [--shots /sdcard/Download/7thdroid-g1/shots] SCENARIO.json

SCENARIO.json is a list of steps, each [INPUT, EXPECT] (EXPECT may be omitted or null):

    INPUT   a pad button: up, down, left, right, a, b, x, y, lb, rb, start, select
            or "trigger:left:1" / "trigger:right:1": a trigger held for 200 ms
            or "stick:DY:MS": the right stick held at y=DY (-1..1) for MS milliseconds
            or "wait:MS"
            or "shot:NAME": a screenshot (Android's screencap) to SHOTS/NAME.png on the device
    EXPECT  fields the step's last trace line must have, for example
            {"page": "menu/Settings", "focus": "internal_resolution_scale", "popup": false}
            "scroll": ">0", "<N", ">N" and "=N" compare numbers; "@N" is step N's value (from 0),
            so a scenario can check that a place came back exactly.

All steps run in one `adb shell` (a droiddeckctl call costs about a second; a `content call` in the
device's own shell much less). After each input the shell waits for the trace to grow, then for it
to stay unchanged for QUIET_MS, so a step never starts before the last one is done. The trace is read
once at the end and printed step by step; the exit status is 1 if any expectation failed.
"""

import argparse
import base64
import json
import os
import shlex
import subprocess
import sys

PACKAGE = os.environ.get("DROIDDECK_PACKAGE", "com.droiddeck.launcher")
AUTHORITY = "content://%s.agent" % PACKAGE
BUTTONS = {"up", "down", "left", "right", "a", "b", "x", "y", "lb", "rb", "start", "select"}
QUIET_MS = 150   # the trace unchanged this long: the step is done (a stick hold writes many lines)
STEP_TIMEOUT_MS = 6000


def request(step):
    if step in BUTTONS:
        return {"type": "pad", "button": step, "action": "tap", "holdMs": 60}
    if step.startswith("trigger:"):
        _, side, value = step.split(":")
        return {"type": "trigger", "trigger": side, "value": float(value), "holdMs": 200}
    if step.startswith("stick:"):
        _, dy, ms = step.split(":")
        return {"type": "stick", "stick": "right", "x": 0, "y": float(dy), "holdMs": int(ms)}
    raise SystemExit("unknown step %r" % step)


def guard(number, wanted):
    """Shell lines that end the run when the step's page, selection or popup is not the expected
    one: the next presses would land on other controls, and A on the wrong one starts real tasks."""
    checks = []
    for key in ("page", "focus", "popup"):
        value = (wanted or {}).get(key)
        if key in (wanted or {}) and not (isinstance(value, str) and value[:1] in "@<>="):
            # The app writes its trace with json.dumps' default separators.
            checks.append("grep -qF -- %s" % shlex.quote("%s: %s" % (json.dumps(key), json.dumps(value))))
    if not checks:
        return []
    return ["line=$(tail -n 1 \"$T\")",
            "{ %s; } || { echo \"stop %d\"; exit 0; }"
            % (" && ".join("printf '%%s' \"$line\" | %s" % check for check in checks), number)]


def script(steps, trace, shots):
    """One shell script for the device: each input, then wait for the trace to settle."""
    lines = [
        "T=%s" % shlex.quote(trace),
        "S=%s" % shlex.quote(shots),
        "count() { if [ -f \"$T\" ]; then wc -l < \"$T\"; else echo 0; fi; }",
        "settle() {",  # $1: the count before the input
        "  waited=0; while [ \"$(count)\" -le \"$1\" ] && [ $waited -lt %d ]; do sleep 0.03; waited=$((waited+30)); done"
        % STEP_TIMEOUT_MS,
        "  last=$(count); quiet=0",
        "  while [ $quiet -lt %d ]; do sleep 0.05; now=$(count);" % QUIET_MS,
        "    if [ \"$now\" = \"$last\" ]; then quiet=$((quiet+50)); else quiet=0; last=$now; fi; done",
        "  echo \"step $2 $1 $(count)\"",
        "}",
    ]
    for number, (step, *expect) in enumerate(steps):
        if step.startswith("wait:"):
            lines.append("sleep %s; echo \"step %d $(count) $(count)\"" % (int(step[5:]) / 1000, number))
            continue
        if step.startswith("shot:"):
            lines.append("mkdir -p \"$S\"; screencap -p \"$S\"/%s.png; echo \"step %d $(count) $(count)\""
                         % (shlex.quote(step[5:]), number))
            continue
        encoded = base64.b64encode(json.dumps(request(step), separators=(",", ":")).encode()).decode()
        lines.append("before=$(count); content call --uri %s --method input --extra request:s:%s >/dev/null; "
                     "settle $before %d" % (AUTHORITY, encoded, number))
        lines += guard(number, expect[0] if expect else None)
    return "\n".join(lines) + "\n"


def matches(record, key, wanted, earlier):
    """Whether RECORD's KEY is WANTED; EARLIER holds the previous steps' last records."""
    value = record.get(key)
    if isinstance(wanted, str) and wanted[:1] == "@":
        then = earlier[int(wanted[1:])]
        return then is not None and value == then.get(key)
    if isinstance(wanted, str) and wanted[:1] in "<>=" and isinstance(value, (int, float)):
        number = float(wanted[1:])
        return {"<": value < number, ">": value > number, "=": value == number}[wanted[0]]
    return value == wanted


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--serial")
    parser.add_argument("--trace", required=True, help="the trace file as Android sees it (/sdcard/...)")
    parser.add_argument("--shots", default="/sdcard/Download/7thdroid-g1/shots")
    parser.add_argument("scenario")
    args = parser.parse_args()
    with open(args.scenario, encoding="utf-8") as f:
        steps = [step if isinstance(step, list) else [step] for step in json.load(f)]
    adb = ["adb"] + (["-s", args.serial] if args.serial else [])
    env = dict(os.environ, ADB_STDIN="1")
    run = subprocess.run(adb + ["shell", "sh"], input=script(steps, args.trace, args.shots).encode(),
                         capture_output=True, env=env, timeout=60 + len(steps) * STEP_TIMEOUT_MS / 1000)
    output = run.stdout.decode(errors="replace").splitlines()
    marks = [line.split() for line in output if line.startswith("step ")]
    stopped = any(line.startswith("stop ") for line in output)
    if run.returncode != 0 or (len(marks) != len(steps) and not stopped):
        sys.exit("the device shell stopped early:\n" + (run.stdout + run.stderr).decode(errors="replace"))
    trace = subprocess.run(adb + ["shell", "cat", args.trace], capture_output=True).stdout.decode()
    records = [json.loads(line) for line in trace.splitlines() if line.strip()]
    failed = 0
    earlier = []  # each step's last record
    for (step, *expect), (_, _, before, after) in zip(steps, marks):
        added = records[int(before):int(after)]
        passive = step.startswith(("wait:", "shot:"))
        last = added[-1] if added else (records[int(after) - 1] if passive and int(after) else None)
        wanted = expect[0] if expect else None
        bad = [key for key, value in (wanted or {}).items()
               if last is None or not matches(last, key, value, earlier)]
        earlier.append(last)
        failed += bool(bad)
        shown = {k: last.get(k) for k in ("page", "popup", "focus", "index", "scroll")} if last else None
        print("%-4s %-14s %s%s" % ("FAIL" if bad else "ok", step, json.dumps(shown),
                                   "  wanted %s" % json.dumps({k: wanted[k] for k in bad}) if bad else ""))
    if stopped:
        print("stopped: the rest (%d steps) did not run" % (len(steps) - len(marks)))
    sys.exit(1 if failed or stopped else 0)


if __name__ == "__main__":
    main()
