"""Validate v1 exchange fixtures. Requires Python >=3.10 and jsonschema >=4.18."""
import json
import math
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

from protocol_checks import check_alert, check_protocol

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def rows(name):
    return [json.loads(line) for line in (EXAMPLES / name).read_text(encoding="utf-8-sig").splitlines()]


def check(ok, message):
    if not ok:
        raise ValueError(message)


def validate_scene(scene):
    Draft202012Validator(SCHEMA["$defs"]["scene"] | {"$defs": SCHEMA["$defs"]}).validate(scene)
    entities = scene["devices"] + scene["points"] + scene["zones"] + [scene["robot"], scene["charger"]]
    check(len({item["id"] for item in entities}) == len(entities), "duplicate ID")
    equipment = {item["id"] for item in scene["devices"]}
    check(all(p["device_id"] in equipment for p in scene["points"]), "unknown device")
    check({d["kv"] for d in scene["devices"]} == {10, 35, 110, 220, 500}, "sample voltage coverage")
    for i, device in enumerate(scene["devices"]):
        x, y = device["center"]["x_m"], device["center"]["y_m"]
        w, h = device["width_m"] / 2, device["height_m"] / 2
        check(w <= x <= scene["width_m"] - w and h <= y <= scene["height_m"] - h, "device outside")
        for other in scene["devices"][:i]:
            check(abs(x - other["center"]["x_m"]) >= w + other["width_m"] / 2 or
                  abs(y - other["center"]["y_m"]) >= h + other["height_m"] / 2, "overlap")
        for point in [p["at"] for p in scene["points"]] + [scene["robot"]["initial"], scene["charger"]["at"]]:
            distance = math.hypot(max(0, abs(x - point["x_m"]) - w), max(0, abs(y - point["y_m"]) - h))
            check(distance >= {10: .7, 35: 1, 110: 1.5, 220: 3, 500: 5}[device["kv"]] + .2, "sample clearance")
    print(f"PASS {scene['scene_id']}: {len(equipment)} devices, {len(scene['points'])} points")


def validate_stream(events, run, scene_id, rules=None):
    # Only the teaching fixtures use this small versioned rule catalog.
    scene = read(EXAMPLES / "scene.json")
    rules = rules if rules is not None else read(EXAMPLES / "rule-limits.json")
    check(scene["scene_id"] == scene_id and events and events[0]["type"] == "run.created", "unknown fixture")
    version = None
    commands, inputs = set(), set()
    for seq, event in enumerate(events, 1):
        VALIDATORS["event"].validate(event)
        label = f"{run} seq={seq}"
        check((event["scene_id"], event["run_id"]) == (scene_id, run), label + " scope")
        check(event["seq"] == seq, label + " sequence")
        check(event["sim_time_ms"] == event["tick"] * 200, label + " clock")
        if seq > 1:
            check(event["tick"] >= events[seq - 2]["tick"], label + " reversed tick")
        check(all(0 < parent < seq for parent in event["cause_seqs"]), label + " cause")
        t, payload = event["type"], event["payload"]
        if t in {"run.created", "rules.changed"}:
            check(t != "run.created" or seq == 1, "duplicate creation")
            version = payload["rules_version"]
            check(version in rules, "unknown rule version")
        elif t == "command.result":
            check(payload["command_id"] not in commands and payload["input_seq"] not in inputs,
                  "duplicate command or input")
            commands.add(payload["command_id"])
            inputs.add(payload["input_seq"])
        elif t == "safety.decision":
            check(payload["rules_version"] == version, "inactive rule")
            check(payload["verdict"] != "BLOCK" or payload["action"] == "REJECT", "unsafe decision")
        elif t == "plan.confirmed":
            plan = payload["plan"]
            check(plan["rules_version"] == version and plan["scene_id"] == scene_id
                  and plan["plan_id"] == event["entity_id"], "invalid confirmation")
        if event["type"] == "alarm.raised":
            check_alert(events, event, scene, rules)
        if event["type"] == "sensor.sample":
            check(event["payload"]["sample_tick"] == event["tick"], label + " sample")


def ancestors(events, seq):
    found = set()
    pending = list(events[seq - 1]["cause_seqs"])
    while pending:
        parent = pending.pop()
        if parent not in found:
            found.add(parent)
            pending.extend(events[parent - 1]["cause_seqs"])
    return sorted(found)


def verify_case(case, scene, commands):
    run = case["run_id"]
    events = rows(run + ".jsonl")
    validate_stream(events, run, scene["scene_id"])
    check(len(events) == case["through_seq"], run + " cutoff")
    suffix = [e["seq"] for e in events if e["seq"] > case["resume_after"]]
    check(suffix == case["expected_suffix"], run + " resume")
    pending = {c["command_id"]: c for c in commands if c["run_id"] == run}
    check(len(pending) == sum(c["run_id"] == run for c in commands), run + " duplicate command")
    points = {p["id"]: p["actions"] for p in scene["points"]}
    receipts = {}
    counts = dict(arrivals=0, alarms=0, blocks=0)
    status = None
    for e in events:
        t, p = e["type"], e["payload"]
        if t == "command.result":
            command = pending.pop(p["command_id"])
            check(command["kind"] == p["kind"] and p["status"] == "APPLIED", run + " receipt")
            receipts[e["seq"]] = command
        if t == "plan.confirmed":
            plan = p["plan"]
            check(plan == receipts[e["cause_seqs"][0]]["args"]["plan"], run + " plan changed")
            for no, step in enumerate(plan["steps"], 1):
                check(step["no"] == no, run + " step")
                check(step["target"] in points and step["action"] in ["GOTO", *points[step["target"]]], run + " target")
        if t == "point.reached":
            counts["arrivals"] += 1
        if t == "alarm.raised":
            counts["alarms"] += 1
        if t == "task.changed":
            status = p["status"]
        if t == "safety.decision" and p["verdict"] == "BLOCK":
            counts["blocks"] += 1
    check(not pending and counts == case["report"], run + " commands or counts")
    check(status == case["expected_task_status"], run + " task")
    if "alarm_seq" in case:
        check(ancestors(events, case["alarm_seq"]) == case["ancestors"], run + " trace")
        observed = next(e["payload"]["values"]["rh_pct"] for e in events if e["type"] == "sensor.sample")
        check(observed == case["initial_rh_pct"] > 80, run + " humidity")
        check(not any(e["type"] in {"point.reached", "action.finished", "route.changed"} for e in events), run + " rejected task ran")
    print(f"PASS {run}: {len(events)} events, {counts}")
    return events


def negative_checks(events):
    for field, bad_value in [("seq", 99), ("sim_time_ms", 1), ("cause_seqs", [2]),
                             ("run_id", "other"), ("type", "unknown"), ("payload", {})]:
        changed = [events[0], events[1] | {field: bad_value}, *events[2:]]
        try:
            validate_stream(changed, events[0]["run_id"], events[0]["scene_id"])
        except (ValueError, ValidationError):
            continue
        raise ValueError(f"negative case accepted: {field}")
    route = dict(task_id="T01", revision=1, step=1, based_on_tick=0, request_seq=5,
                 rules_version="R1", path=[dict(x_m=6.7, y_m=20), dict(x_m=7, y_m=20)])
    command = rows("commands.jsonl")[0] | dict(kind="INSTALL_ROUTE", args=route)
    VALIDATORS["command"].validate(command)
    VALIDATORS["command"].validate(command | dict(args=route | {"path": []}))
    payload = dict(task_id="T01", step=2, action="THERMAL", duration_ticks=5, reading=52, unit="°C")
    measure = events[1] | dict(type="action.finished", payload=payload)
    VALIDATORS["event"].validate(measure)
    invalid = [
        ("event", events[1] | dict(source="02B")),
        ("event", events[-1] | dict(cause_seqs=[])),
        ("command", command | dict(args={k: v for k, v in route.items() if k != "revision"})),
        ("command", command | dict(args=route | dict(request_seq=0))),
        ("event", measure | dict(payload={k: v for k, v in payload.items() if k != "unit"})),
        ("event", measure | dict(payload={k: v for k, v in payload.items() if k not in ("reading", "unit")})),
    ]
    for entry, bad in invalid:
        check(not VALIDATORS[entry].is_valid(bad), f"negative case accepted: {bad}")
    print(f"PASS {6 + len(invalid)} negative protocol cases")


SCHEMA = read(ROOT / "platform.schema.json")
Draft202012Validator.check_schema(SCHEMA)
VALIDATORS = {key: Draft202012Validator({"$defs": SCHEMA["$defs"], "$ref": "#/$defs/" + key})
              for key in ("command", "event")}

if __name__ == "__main__":
    scene = read(EXAMPLES / "scene.json")
    validate_scene(scene)
    load_scene = read(EXAMPLES / "scene-30.json")
    validate_scene(load_scene)
    check(len(scene["devices"]) == 20 and len(load_scene["devices"]) == 30, "scene sizes")
    commands = rows("commands.jsonl")
    for command in commands:
        VALIDATORS["command"].validate(command)
        check(command["scene_id"] == scene["scene_id"], "command scope")
    cases = read(EXAMPLES / "expected.json")["cases"]
    check({c["run_id"] for c in commands} == {case["run_id"] for case in cases}, "case scope")
    for case in cases:
        stream = verify_case(case, scene, commands)
    negative_checks(stream)
    check_protocol(SCHEMA, read, rows, EXAMPLES, validate_stream)
