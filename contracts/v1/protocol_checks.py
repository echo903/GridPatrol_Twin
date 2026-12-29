"""Executable protocol examples. No network, worker or database is required."""

from copy import deepcopy

from jsonschema import Draft202012Validator, ValidationError


def require(ok, why):
    if not ok:
        raise ValueError(why)


def check_alert(events, event, scene, rules):
    """The structural check has already established parent bounds and scope."""
    direct = [events[i - 1] for i in event["cause_seqs"]]
    code = event["payload"]["code"]
    entity = event["entity_id"]
    related = event["payload"]["related"]

    def latest(kind, before, predicate):
        return next((e for e in reversed(events[:before - 1])
                     if e["type"] == kind and predicate(e)), None)

    def parents(kind):
        return [e for e in direct if e["type"] == kind]

    def matching(kind):
        return [e["payload"] for e in parents(kind) if e["entity_id"] == entity]

    if code == "TASK_BLOCKED":
        for d in parents("safety.decision"):
            p = d["payload"]
            task = p["task_id"]
            if p["verdict"] != "BLOCK" or task not in related or d["entity_id"] != entity:
                continue
            for t in parents("task.changed"):
                state = t["payload"]
                if (t["entity_id"] != task or state["task_id"] != task or
                        state["status"] != "BLOCKED" or d["seq"] not in t["cause_seqs"]):
                    continue
                require(p["action"] == "REJECT", "blocked action cannot be allowed")
                humidity = p["rule_id"] in {"HUM-THERMAL", "HUM-PHOTO"}
                if p["metric"] == "humidity" or p["unit"] == "%RH" or p["reason"] == "HIGH_HUMIDITY":
                    require(humidity, "humidity verdict with unrelated rule")
                if humidity:
                    evidence = [events[i - 1] for i in d["cause_seqs"]]
                    plans = [e["payload"]["plan"] for e in evidence if e["type"] == "plan.confirmed"
                             and e["payload"]["plan"]["plan_id"] == task]
                    samples = [e["payload"] for e in evidence if e["type"] == "sensor.sample"
                               and e["entity_id"] == event["scene_id"] and e["payload"]["sensor"] == "ENVIRONMENT"]
                    require(len(plans) == len(samples) == 1, "missing humidity evidence")
                    plan = plans[0]
                    require(plan["scene_id"] == event["scene_id"] and t["seq"] > d["seq"]
                            and state["step"] <= state["total"] == len(plan["steps"]), "wrong plan")
                    step = plan["steps"][state["step"] - 1]
                    point = next((x for x in scene["points"] if x["id"] == step["target"]), None)
                    require(point and point["device_id"] in related and entity == scene["robot"]["id"]
                            and step["action"] in point["actions"], "wrong target device")
                    require(p["limit"] == rules.get(p["rules_version"], {}).get(p["rule_id"]),
                            "wrong rule threshold")
                    current = latest("sensor.sample", d["seq"], lambda x: x["entity_id"] == event["scene_id"]
                                     and x["payload"]["sensor"] == "ENVIRONMENT")
                    active = latest("plan.confirmed", d["seq"], lambda x: x["entity_id"] == task)
                    require(current in evidence and active in evidence, "stale plan or reading")
                    require(step["target"] in related and p["rule_id"] == "HUM-" + step["action"],
                            "wrong blocked action")
                    require(p["metric"] == "humidity" and p["unit"] == "%RH" and
                            samples[0]["values"]["rh_pct"] == p["value"] > p["limit"], "humidity evidence")
                return
        raise ValueError("blocked task evidence")
    if code in ("OVERHEAT", "DRIFT_RISK"):
        hot = code == "OVERHEAT"
        fact = latest("device.state" if hot else "sensor.sample", event["seq"],
                      lambda e: e["entity_id"] == entity and (hot or e["payload"]["sensor"] == "ODOMETRY"))
        require(fact and fact in direct, "missing current fact")
        for decision in parents("safety.decision"):
            if decision["entity_id"] != entity or fact["seq"] not in decision["cause_seqs"]:
                continue
            d = decision["payload"]
            if hot:
                threshold = rules.get(d["rules_version"], {}).get("TEMP-OVER")
                if (d["rule_id"] == "TEMP-OVER" and d["unit"] == "°C" and d["limit"] == threshold
                        and fact["payload"]["temp_c"] == d["value"] >= d["limit"]):
                    return
            elif d["verdict"] in ("CORRECT", "ESTOP"):
                return
        raise ValueError("wrong risk evidence")
    elif code in ("COMMS_LOSS", "DRIVE"):
        fault = latest("fault.changed", event["seq"], lambda x: x["entity_id"] == entity
                       and x["payload"]["fault"] == code)
        state = latest("robot.state", event["seq"], lambda x: x["entity_id"] == entity)
        require(fault and state and fault in direct and state in direct and fault["payload"]["enabled"]
                and fault["seq"] < state["seq"] and entity == scene["robot"]["id"], "stale fault")
        r = state["payload"]
        require(not r["online"] if code == "COMMS_LOSS" else r["state"] in {"FAULT", "ESTOP"},
                "hard fault state")
    elif code == "RUNNER_ERROR":
        require(any(matching(k) for k in ("command.result", "robot.state", "device.state", "control.changed")),
                "runner error evidence")
    else:
        raise ValueError("unsupported alarm")


def check_status(status):
    end = status["T"]
    require(status["ack_seq"] <= status["H"], "invalid confirmed prefix")
    if end is not None:
        require(status["H"] == end, "terminal H must equal T")
    if status["archive"] == "PURGED":
        require(status["ack_seq"] == end, "purged before handover")


def acknowledge(status, ack):
    require(status["run_id"] == ack["run_id"], "wrong run")
    require(status["archive"] == "AVAILABLE", "archive not readable")
    seq = ack["contiguous_seq"]
    require(seq >= status["ack_seq"], "ACK_REGRESSION")
    require(seq <= status["H"], "ACK_OUT_OF_RANGE")
    return status | {"ack_seq": seq}


def check_snapshot(replay):
    engine = replay["engine"]
    for key in ("v", "scene_id", "run_id", "through_seq", "tick", "scene_version", "rules_version"):
        require(replay[key] == engine[key], "snapshot " + key)
    refs = replay["trajectory_seqs"] + [a["seq"] for a in replay["alarms"]]
    require(all(i <= replay["through_seq"] for i in refs), "future snapshot reference")


def check_guard(guard, observation, earlier=()):
    require(observation["next_tick"] == observation["tick"] + 1, "expected next tick")
    known = {d["local_id"] for d in earlier}
    decisions = []
    for draft in guard["drafts"]:
        key = draft["local_id"]
        require(key not in known, "duplicate draft")
        for parent in draft["parents"]:
            if "local_id" in parent:
                require(parent["local_id"] in known, "forward draft reference")
            else:
                require(parent["seq"] in observation["refs"], "unknown fact")
        known.add(key)
        if draft["type"] == "safety.decision":
            decisions.append(draft["payload"])
    candidate = guard.get("approved")
    if candidate:
        mission = observation["mission"]
        require(mission and mission["status"] == "ACTIVE" and mission["step"] == candidate["step"]
                and mission["plan"]["plan_id"] == candidate["task_id"], "mission mismatch")
        require(candidate["step"] <= len(mission["plan"]["steps"]), "unknown step")
        step = mission["plan"]["steps"][candidate["step"] - 1]
        require(all(step[k] == candidate[k] for k in ("action", "target")), "action mismatch")
        require(any(d["task_id"] == candidate["task_id"] and d["rules_version"] == observation["rules_version"]
                    for d in decisions) and all(d["verdict"] in ("PASS", "CORRECT")
                                               and d["action"] in ("ALLOW", "SLOW") for d in decisions),
                "invalid approval")


def project_demo(scene, events):
    """Project the stationary demo-block fixture at the given prefix."""
    pose = scene["robot"]["initial"]
    robot = dict(truth=pose, estimate=pose, speed_mps=0, battery_pct=scene["robot"]["battery_pct"],
                 state="IDLE", online=True, hv_mode=False, task_id=None)
    devices = {d["id"]: dict(temp_c=scene["environment"]["temp_c"] + d["load_rate"] * d["base_rise_k"],
                              load_rate=d["load_rate"], status=d["status"]) for d in scene["devices"]}
    samples, tasks, plans, alarms = {}, {}, {}, []
    control = dict(mode="READY", factor=1)
    for event in events:
        kind, body = event["type"], event["payload"]
        if kind == "robot.state":
            robot = body
        elif kind == "control.changed":
            control = body
        elif kind == "sensor.sample":
            samples.setdefault(event["entity_id"], {})[body["sensor"]] = body
        elif kind == "plan.confirmed":
            plan = body["plan"]
            plans[plan["plan_id"]] = plan["revision"]
        elif kind == "task.changed":
            tasks[body["task_id"]] = body
        elif kind == "alarm.raised":
            alarms.append(dict(seq=event["seq"], acknowledged=False))
    last = events[-1]
    prefix = {k: last[k] for k in ("v", "scene_id", "run_id", "tick")}
    prefix.update(through_seq=last["seq"], scene_version="S01-rh85",
                  rules_version=events[0]["payload"]["rules_version"])
    engine = dict(**prefix, kind="ENGINE", robot=robot, devices=devices, samples=samples, faults=[], control=control)
    return dict(**prefix, kind="REPLAY", engine=engine, tasks=list(tasks.values()), paths={},
                alarms=alarms, plan_revisions=plans, trajectory_seqs=[], audit_cutoff=0)


def bind_result(command, response):
    receipt, result = response["receipt"], response["result"]
    for key in ("run_id", "command_id"):
        require(receipt[key] == command[key], "receipt scope")
    if result is None:
        return
    for key in ("scene_id", "run_id"):
        require(result[key] == command[key], "result scope")
    payload = result["payload"]
    require(payload["command_id"] == command["command_id"] and payload["kind"] == command["kind"]
            and payload["input_seq"] == receipt["input_seq"] and result["tick"] == receipt["effective_tick"],
            "command result mismatch")


def apply_page(log, item, cursor, page):
    """Check one unfiltered page against the durable log before committing."""
    require(item["archive"] == "AVAILABLE" and item["ack_seq"] <= cursor <= item["H"], "invalid cursor")
    require(page["through_seq"] == item["H"], "different page cutoff")
    for event in page["items"]:
        seq = event["seq"]
        require(event["run_id"] == item["run_id"] and event["scene_id"] == item["scene_id"], "wrong stream")
        require(1 <= seq <= min(cursor + 1, item["H"], len(log)), "gap or out of range")
        require(log[seq - 1] == event, "conflicting duplicate")
        cursor = max(cursor, seq)
    require(page["has_more"] == (cursor < item["H"]) == (page["next_cursor"] is not None), "page end")
    return cursor


def check_exchange(request, response, validate):
    validate("WorkerRequest", request)
    validate("WorkerResponse", response)
    require(request["id"] == response["id"], "wrong request")
    if not response["ok"]:
        return
    op, given, body = request["op"], request["body"], response["body"]
    expected = {"LIST_RUNS": "RunPage", "SUBMIT": "Receipt", "COMMAND_STATUS": "CommandStatus"}
    validate(expected.get(op, "Status"), body)
    returned = body["receipt"] if op == "COMMAND_STATUS" else body
    for key in ("run_id", "command_id"):
        if key in given:
            require(returned[key] == given[key], "wrong response key")
    if op == "ACK_PERSISTED":
        require(body["ack_seq"] == given["contiguous_seq"], "unexpected confirmed progress")


def merge_audit(snapshot, events, target_seq, cutoff, audit):
    """Restore dispositions for both existing and newly revealed alarms."""
    base = snapshot["audit_cutoff"]
    require(base <= cutoff and snapshot["through_seq"] <= target_seq, "snapshot ahead of target")
    seen = {a["seq"]: a["acknowledged"] for a in snapshot["alarms"]}
    initial = set(seen)
    for event in events[snapshot["through_seq"]:target_seq]:
        require(event["run_id"] == snapshot["run_id"], "wrong audit scope")
        if event["type"] == "alarm.raised":
            seen[event["seq"]] = False
    for change in sorted(audit, key=lambda row: row["audit_id"]):
        key = change["alarm_seq"]
        lower = base if key in initial else 0
        if (change["run_id"] == snapshot["run_id"] and key in seen
                and lower < change["audit_id"] <= cutoff):
            seen[key] = change["acknowledged"]
    return seen


def check_protocol(schema, read, rows, examples, validate_stream):
    def validate(name, value):
        Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/" + name}).validate(value)

    def reject(fn, *args):
        try:
            fn(*args)
        except (ValidationError, ValueError):
            return
        raise AssertionError(f"unexpected success: {fn.__name__}")

    data = read(examples / "protocol.json")
    for name, value in data.items():
        validate(name, value)
        if isinstance(value, dict):
            reject(validate, name, value | {"unexpected": 0})
    status = data["Status"]
    receipt = data["Receipt"]
    sample = data["RunPage"]["items"]
    require(sample[0] == status and len(sample) == 2, "expected two runs")
    obs, guard = data["Observation"], data["GuardResult"]
    check_guard(guard, obs)
    reject(check_guard, guard, obs | {"next_tick": 2})
    precheck = data["PrecheckResult"]
    check_guard(precheck, obs)
    wrong = deepcopy(precheck)
    wrong["drafts"][0]["parents"] = [{"local_id": "warn"}]
    reject(check_guard, wrong, obs)
    replay = data["ReplaySnapshot"]
    check_snapshot(replay)
    require(replay["engine"] == data["EngineSnapshot"], "inconsistent engine state")
    reject(check_snapshot, replay | {"through_seq": 11})
    reject(validate, "ReplaySnapshot", replay["engine"])
    reject(validate, "EngineSnapshot", replay)
    reject(validate, "PersistAck", data["BrowserAck"])
    reject(validate, "Status", status | {"T": None})
    reject(check_status, status | {"T": 11})
    reject(validate, "Receipt", receipt | {"status": "APPLIED"})
    reject(validate, "Error", data["Error"] | {"code": "UNDEFINED"})
    reject(validate, "event", rows("demo-ok.jsonl")[0] | {"seq": 2**53})
    reject(validate, "command", data["command"] | {"expected_tick": 2**53})

    blocked = rows("demo-block.jsonl") + rows("termination.jsonl")
    streams = {"demo-block": blocked, "demo-ok": rows("demo-ok.jsonl")}
    require(blocked[-2]["payload"]["mode"] == "TERMINATED" and blocked[-2]["seq"] < status["T"],
            "terminal control cannot be used as final cursor")
    require(receipt == data["CommandStatus"]["receipt"] and data["CommandStatus"]["result"] == blocked[9],
            "receipt mismatch")
    bind_result(data["command"], data["CommandStatus"])
    reject(bind_result, data["command"] | {"kind": "PAUSE"}, data["CommandStatus"])
    reject(bind_result, data["command"] | {"scene_id": "S30"}, data["CommandStatus"])
    scene = read(examples / "scene.json")
    scene["environment"]["rh_pct"] = 85
    manifest = dict(run_id="demo-block", effective_scene=scene, scene_version="S01-rh85",
                    contract_revision="v0.4-draft", initial_rules_version="R1")
    validate("RunManifest", manifest)
    require(project_demo(scene, blocked) == replay and replay["through_seq"] == status["T"], "wrong projection")
    audit = [dict(run_id="demo-block", alarm_seq=9, audit_id=1, acknowledged=True),
             dict(run_id="demo-ok", alarm_seq=9, audit_id=2, acknowledged=False)]
    earlier = project_demo(scene, blocked[:6])
    world = earlier["engine"]
    require(merge_audit(replay, blocked, 12, 0, audit) == {9: False}, "report cutoff")
    require(merge_audit(replay, blocked, 12, 2, audit) == {9: True}, "post-termination disposition")
    require(merge_audit(earlier | {"audit_cutoff": 1}, blocked, 12, 2, audit) == {9: True},
            "missing prior disposition for a newly visible alarm")
    require(merge_audit(earlier, blocked, 8, 2, audit) == {}, "future disposition")
    reject(merge_audit, earlier | {"audit_cutoff": 2}, blocked, 12, 1, audit)
    require(obs == {k: world[k] for k in ("run_id", "scene_id", "tick", "rules_version",
                                          "robot", "devices", "samples", "faults")}
            | dict(next_tick=1, missing_heartbeats=0, mission=None, refs=[5, 6]), "observation mismatch")
    require(data["BrowserAck"] == dict(op="ACK", run_id=status["run_id"], last_seq=4), "wrong browser")
    require(precheck["blocked_step"] == 2 and len(precheck["drafts"]) == 3, "precheck mismatch")
    engine_draft = data["EngineDraft"]
    reject(validate, "PlannerDraft", engine_draft)
    require(engine_draft["payload"] == blocked[5]["payload"], "sample draft")
    resolved = {}
    for event, draft in zip(blocked[6:9], precheck["drafts"]):
        for k in ("type", "source", "entity_id", "payload"):
            require(event[k] == draft[k], "draft payload mismatch")
        parents = [r["seq"] if "seq" in r else resolved[r["local_id"]] for r in draft["parents"]]
        require(event["cause_seqs"] == parents, "draft link mismatch")
        resolved[draft["local_id"]] = event["seq"]
    same_batch = deepcopy(precheck)
    same_batch["drafts"][0]["parents"][1] = {"local_id": engine_draft["local_id"]}
    check_guard(same_batch, obs, [engine_draft])
    reject(check_guard, same_batch, obs)
    for index, field, value in [(6, "limit", 70), (6, "action", "ALLOW"), (6, "rules_version", "R2"),
                                (8, "related", ["T01", "P01", "D02"]), (3, "input_seq", 1)]:
        wrong = deepcopy(blocked)
        wrong[index]["payload"][field] = value
        reject(validate_stream, wrong, "demo-block", "S01")
    validate("WorkerRequest", dict(id="list", op="LIST_RUNS", body={"cursor": None}))
    check_exchange(data["WorkerRequest"], data["WorkerResponse"], validate)
    reject(check_exchange, data["WorkerRequest"], data["WorkerResponse"] | {"body": receipt}, validate)
    # A previously enabled but now cleared drive fault cannot explain a later stop.
    fault = blocked[0] | dict(type="fault.changed", entity_id="R1", seq=2, cause_seqs=[1],
                              payload=dict(fault="DRIVE", enabled=True))
    stopped = blocked[-1] | dict(seq=3, cause_seqs=[2], payload=blocked[-1]["payload"] | {"state": "ESTOP"})
    alarm = blocked[8] | dict(seq=4, cause_seqs=[2, 3], source="02A",
                              payload=dict(level="EMERGENCY", related=["R1"], code="DRIVE", message="drive"))
    validate_stream([blocked[0], fault, stopped, alarm], "demo-block", "S01")
    cleared = fault | dict(seq=3, cause_seqs=[2], payload=dict(fault="DRIVE", enabled=False))
    reject(validate_stream, [blocked[0], fault, cleared, stopped | dict(seq=4, cause_seqs=[3]),
                             alarm | dict(seq=5, cause_seqs=[2, 4])], "demo-block", "S01")
    wrong = deepcopy(blocked)
    wrong[6]["payload"]["rule_id"] = "OTHER"
    wrong[6]["cause_seqs"] = [1]
    reject(validate_stream, wrong, "demo-block", "S01")
    for cause in ([1], [7], [8], [1, 8]):
        wrong = deepcopy(blocked)
        wrong[8]["cause_seqs"] = cause
        reject(validate_stream, wrong, "demo-block", "S01")
    wrong = deepcopy(blocked)
    wrong[5]["payload"]["values"]["rh_pct"] = 60
    reject(validate_stream, wrong, "demo-block", "S01")
    reject(validate_stream, blocked[:6] + blocked[7:], "demo-block", "S01")

    # Simulate independent durable cursors and recovery from a missed notification.
    committed = {"demo-block": 5, "demo-ok": 7}
    for item in sample:
        check_status(item)
        run = item["run_id"]
        log = streams[run]
        validate_stream(log, run, item["scene_id"])
        cursor = committed[run]
        require(item["ack_seq"] <= cursor <= item["H"] == len(log), "unexpected bounds")
        suffix = log[cursor:item["H"]]
        require([e["seq"] for e in suffix] == list(range(cursor + 1, item["H"] + 1)), "gap")
        require(item["tick"] == log[-1]["tick"] and
                item["mode"] == next(e["payload"]["mode"] for e in reversed(log)
                                     if e["type"] == "control.changed"), "stale run status")
        prefix = dict(through_seq=item["H"], has_more=True, next_cursor="next", items=suffix[:2])
        rest = dict(through_seq=item["H"], has_more=False, next_cursor=None, items=suffix[2:])
        validate("Page", prefix)
        validate("Page", rest)
        reject(validate, "Page", prefix | {"next_cursor": None})
        reject(apply_page, log, item, cursor, prefix | {"through_seq": 0})
        reject(apply_page, log, item, cursor, prefix | {"items": suffix[1:2]})
        reject(apply_page, log, item, cursor, prefix | {"items": [suffix[0] | {"run_id": "other"}]})
        reject(apply_page, log, item | {"archive": "UNAVAILABLE"}, cursor, prefix)
        mid = apply_page(log, item, cursor, prefix)
        require(apply_page(log, item, mid, prefix) == mid, "duplicate page")
        committed[run] = apply_page(log, item, mid, rest)
        # Lost acknowledgement after a complete commit: no suffix to apply.
        require(apply_page(log, item, committed[run], rest | {"items": []}) == item["H"], "empty suffix")
        ack = dict(run_id=run, contiguous_seq=committed[run])
        final = acknowledge(item, ack)
        require(acknowledge(final, ack) == final, "duplicate acknowledgement")
        reject(acknowledge, final, ack | {"contiguous_seq": cursor})
        reject(acknowledge, item, ack | {"contiguous_seq": item["H"] + 1})
        reject(acknowledge, item | {"archive": "UNAVAILABLE"}, ack)
        reject(acknowledge, item, ack | {"run_id": "other"})
        if item["T"] is not None:
            require(data["WorkerRequest"]["body"] == data["PersistAck"] == ack
                    and data["WorkerRequest"]["id"] == data["WorkerResponse"]["id"]
                    and data["WorkerResponse"]["body"] == final, "acknowledgement mismatch")
    require(committed == {"demo-block": 12, "demo-ok": 13}, "handover")
    print("PASS v0.4: protocol objects, alert evidence and two-run recovery fixtures")
