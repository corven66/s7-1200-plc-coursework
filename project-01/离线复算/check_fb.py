"""Differential scan check against the prior FB, decoding the TIA read-back's actual LAD wires."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
import operator
from pathlib import Path
import random
import sys
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent
from fountain_checks import SCL, compile_course_fb, inputs, traces

NATIVE_XML = Path(sys.argv[1]).resolve()
OLD_XML = ROOT / "reference.xml"
COMPARE = {"Eq": operator.eq, "Gt": operator.gt, "Lt": operator.lt, "Ge": operator.ge}
VISIBLE = ["Running", "SelectedPattern", "SelectionInvalid", "ActivePattern", "Stage", "CycleET",
           "CyclePT", "Mask", "CompletedCycles", "StartArmed", "BankB", "StartPulse", "SelectedPT",
           "TimeA", "TimeB", "Valve1", "Valve2", "Valve3", "Valve4"]


def normalize(file):
    tree = ET.parse(file)
    for node in tree.iter():
        node.tag = node.tag.rsplit("}", 1)[-1]
    return tree


def get_interface(tree, category):
    members = tree.findall(f".//SW.Blocks.FB/AttributeList/Interface/Sections/Section[@Name='{category}']/Member")
    return [(m.get("Name"), m.get("Datatype"), m.get("Version")) for m in members]


def read_access(node):
    if node.get("Scope") == "TypedConstant":
        literal = node.findtext("Constant/ConstantValue").upper()
        typ, value = literal.split("#", 1)
        if typ == "T":
            assert value.endswith("S")
            return ("constant", 1000 * int(value[:-1]))
        elif typ == "BYTE":
            radix, digits = value.split("#")
            return ("constant", int(digits, int(radix)))
        assert typ in {"INT", "DINT"}
        return ("constant", int(value))
    assert node.get("Scope") in {"LocalVariable", "GlobalVariable"}
    component = node.find("Symbol/Component")
    bit = component.get("SliceAccessModifier")
    if bit:
        assert bit[0].upper() == "X"
        return ("bit", component.get("Name"), int(bit[1:]))
    return ("field", component.get("Name"))


def build_scan(tree, expected_networks=6, block_kind="FB"):
    actions = []
    counts = Counter()
    units = tree.findall(".//SW.Blocks.CompileUnit")
    assert len(units) == expected_networks
    assert not tree.findall(".//StructuredText")
    assert tree.findtext(f".//SW.Blocks.{block_kind}/AttributeList/ProgrammingLanguage") == "LAD"
    for unit in units:
        assert unit.findtext("AttributeList/ProgrammingLanguage") == "LAD"
        net = unit.find("AttributeList/NetworkSource/FlgNet")
        fields = {n.get("UId"): read_access(n) for n in net.findall("Parts/Access")}
        parts = {n.get("UId"): n for n in net.findall("Parts/Part")}
        bindings, predecessors = {}, {}
        for w in net.findall("Wires/Wire"):
            terminals = [(n.get("UId"), n.get("Name")) for n in w.findall("NameCon")]
            operand = w.find("IdentCon")
            if operand is not None:
                assert len(terminals) == 1
                bindings[terminals[0]] = fields[operand.get("UId")]
            elif w.find("Powerrail") is not None:
                predecessors.update((end, None) for end in terminals)
            elif w.find("OpenCon") is not None:
                # Only the two TON Q outputs may be open.
                assert len(terminals) == 1 and terminals[0][1] == "Q"
            else:
                out, = [endpoint for endpoint in terminals if endpoint[1] == "out"]
                for end in terminals:
                    if end != out:
                        predecessors[end] = out[0]

        def source(end):
            uid = predecessors[end]
            if uid is None:
                return ("rail",)
            item = parts[uid]
            kind = item.get("Name")
            if kind == "Contact":
                return ("contact", source((uid, "in")), bindings[uid, "operand"], item.find("Negated") is not None)
            if kind in COMPARE:
                return ("compare", source((uid, "pre")), COMPARE[kind], bindings[uid, "in1"], bindings[uid, "in2"])
            assert kind == "O", kind
            gate_inputs = [source(p) for p in predecessors if p[0] == uid]
            assert len(gate_inputs) == int(item.findtext("TemplateValue[@Name='Card']"))
            return ("or", gate_inputs)

        rail = []
        graph = defaultdict(set)
        for wire in net.findall("Wires/Wire"):
            pins = [end.get("UId") for end in wire if end.get("UId")]
            if wire.find("Powerrail") is not None:
                rail.extend(pins)
            else:
                for uid in pins:
                    graph[uid].update(pins)
        ordered = []
        seen = set()
        for node in rail:
            if node in seen:
                continue
            stack, circuit = [node], set()
            while stack:
                uid = stack.pop()
                if uid not in circuit:
                    circuit.add(uid)
                    stack.extend(graph[uid] - circuit)
            seen.update(circuit)
            ordered.extend(uid for uid in parts if uid in circuit)
        assert set(ordered) == set(parts) and len(ordered) == len(parts)
        for uid in ordered:
            p = parts[uid]
            kind = p.get("Name")
            counts[kind] += 1
            if kind in COMPARE or kind in {"Contact", "O"}:
                continue
            if kind in {"Coil", "SCoil", "RCoil"}:
                data = [bindings[uid, "operand"]]
                gate = source((uid, "in"))
            elif kind == "Move":
                outputs = int(p.findtext("TemplateValue[@Name='Card']"))
                data = [bindings[uid, "in"]] + [bindings[uid, f"out{i}"] for i in range(1, outputs + 1)]
                gate = source((uid, "en"))
            elif kind == "TON":
                data = [p.find("Instance/Component").get("Name"), bindings[uid, "PT"], bindings[uid, "ET"]]
                gate = source((uid, "IN"))
            elif kind == "Add":
                assert p.findtext("TemplateValue[@Name='Card']") == "2"
                data = [bindings[uid, "in1"], bindings[uid, "in2"], bindings[uid, "out"]]
                gate = source((uid, "en"))
            else:
                raise ValueError(kind)
            actions.append((kind, gate, data))
    return actions, dict(counts)


def read(state, operand):
    if operand[0] == "constant":
        return operand[1]
    value = state[operand[1]]
    if operand[0] == "bit":
        return bool(value & (1 << operand[2]))
    return value


def gate_value(state, gate):
    if gate[0] == "rail":
        return True
    if gate[0] == "contact":
        return gate_value(state, gate[1]) and (bool(read(state, gate[2])) != gate[3])
    if gate[0] == "compare":
        return gate_value(state, gate[1]) and gate[2](read(state, gate[3]), read(state, gate[4]))
    assert gate[0] == "or"
    return any(gate_value(state, branch) for branch in gate[1])


def write(state, operand, value):
    assert operand[0] == "field"
    state[operand[1]] = value


def run_lad(actions, state, ton):
    for instruction, gate, pins in actions:
        flag = gate_value(state, gate)
        if instruction == "TON":
            name, preset, elapsed = pins
            write(state, elapsed, ton(name, flag, read(state, preset)))
        elif instruction == "Coil":
            write(state, pins[0], flag)
        elif flag:
            if instruction == "Move":
                value = read(state, pins[0])
                for target in pins[1:]:
                    write(state, target, value)
            elif instruction == "Add":
                write(state, pins[2], read(state, pins[0]) + read(state, pins[1]))
            else:
                assert instruction in {"SCoil", "RCoil"}
                write(state, pins[0], instruction == "SCoil")


class Run:
    def __init__(self, scan):
        self.scan = scan
        self.fields = defaultdict(int)
        self.timers = {}

    def step(self, now, inputs):
        self.fields.update(inputs)

        def ton(name, enabled, preset):
            if not enabled:
                self.timers.pop(name, None)
                return 0
            start = self.timers.setdefault(name, now)
            return min(now - start, preset)

        self.scan(self.fields, ton)


def main():
    exported = normalize(NATIVE_XML)
    aliases = json.loads((ROOT / "symbols.json").read_text(encoding="utf-8-sig"))
    reverse = {zh: en for en, zh in aliases.items()}
    for el in exported.iter():
        for key, value in list(el.attrib.items()):
            el.set(key, reverse.get(value, value))
        el.text = reverse.get(el.text, el.text)
    original = normalize(OLD_XML)
    for category in ("Input", "Output", "Static"):
        assert get_interface(exported, category) == get_interface(original, category), category
    actions, kinds = build_scan(exported)
    original_scan = compile_course_fb(SCL.read_text(encoding="utf-8-sig"))
    totals, cases = Counter(), {}

    def check(label, steps):
        reference = Run(original_scan)
        actual = Run(lambda state, ton: run_lad(actions, state, ton))
        for now, updates, expected in steps:
            reference.step(now, updates)
            actual.step(now, updates)
            for field in VISIBLE:
                value = actual.fields[field]
                ref = reference.fields[field]
                assert value == ref, (label, now, field, value, ref)
            assert actual.timers == reference.timers, (label, now, "TON history")
            for field, value in expected.items():
                assert actual.fields[field] == value, (label, now, field, actual.fields[field], value)
            totals["scans"] += 1
        cases[label] = len(steps)

    for name, sequence in traces().items():
        check(name, sequence)
    course_scenarios = len(cases)
    course_scans = totals["scans"]

    def prepare(pattern, continuous=1):
        return [(0, {"Permit": 1, "Continuous": continuous, **inputs(pattern)}, {"Running": 0}),
                (1, {"StartPB": 1}, {"Running": 1}), (2, {"StartPB": 0}, {})]

    check("计数器最后一增与到顶保持", prepare(1) +
          [(24001, {"CompletedCycles": 2147483646}, {"CompletedCycles": 2147483647, "Running": 1}),
           (24002, {}, {"CycleET": 0}), (48002, {}, {"CompletedCycles": 2147483647, "Running": 1})])
    check("无效活动花样清零", prepare(1) + [(10, {"ActivePattern": 5}, {"ActivePattern": 0, "Mask": 0, "Running": 0})])
    bools = ["StartPB", "StopPB", "Continuous", "Select1", "Select2", "Select3", "Select4", "Permit"]
    # Every possible 8-input image: first scan, armed idle, a running stage and the exact boundary.
    for word in range(256):
        image = {name: bool(word & (1 << index)) for index, name in enumerate(bools)}
        check(f"输入字{word:02X}冷启动", [(0, image, {})])
        check(f"输入字{word:02X}待机", [(0, {}, {}), (1, image, {})])
        check(f"输入字{word:02X}运行", prepare(1) + [(12001, image, {})])
        check(f"输入字{word:02X}边界", prepare(1) + [(24001, image, {})])

    rng = random.Random(120055)
    changes, now = {**inputs(1), "Permit": 1}, 0
    random_steps = [(now, changes, {})]
    for _ in range(6000):
        now += rng.choice([1, 10, 49, 999, 1000, 3000, 15000, 24000, 36000, 45000, 79000])
        changes = {}
        if rng.random() < .32:
            changes.update(inputs(rng.randint(0, 4)))
            if rng.random() < .1:
                changes[f"Select{rng.randint(1, 4)}"] = 1
        for name, chance, positive in [("StartPB", .35, .52), ("StopPB", .16, .12),
                                       ("Permit", .18, .92), ("Continuous", .28, .7)]:
            if rng.random() < chance:
                changes[name] = rng.random() < positive
        random_steps.append((now, changes, {}))
    check("固定种子随机扫描", random_steps)

    result = {
        "result": "PASS", "source": NATIVE_XML.name,
        "readback_sha256": sha256(NATIVE_XML.read_bytes()).hexdigest(),
        "course_scenarios": course_scenarios, "course_expected_value_scans": course_scans,
        "input_images": 256, "initial_conditions_per_input_image": 4,
        "random_seed": 120055, "random_scans": 6001,
        "total_test_sequences": len(cases), "total_compared_scans": totals["scans"],
        "fields_compared_per_scan": VISIBLE,
        "timer_histories_compared": ["TimerA", "TimerB"],
        "compiled_networks": 6, "instruction_counts": kinds,
        "native_compile": "See separate V20 native station compilation record.",
        "method": "Offline evaluation of native TIA read-back wires and operands against the existing SCL control specification. TON histories use simulated scan timestamps.",
    }
    (ROOT / "readback_check.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("result", "total_test_sequences", "total_compared_scans", "compiled_networks")}))


if __name__ == "__main__":
    main()

