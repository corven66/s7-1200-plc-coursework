"""Parse TIA Portal read-back Chinese LAD XML (出入库控制.xml) and run exhaustive scan-by-scan verification."""
from collections import Counter
import csv
from hashlib import sha256
import json
import operator
from pathlib import Path
import random
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
DELIVER = HERE / "deliver"
SOURCES = HERE / "V18原生回读"
QA_DIR = DELIVER / "qa"

def rung_order(net, parts):
    """Walk rail connections and their ordered fan-outs. Ignore data pins."""
    roots = []
    downstream = {}
    for wire in net.findall("Wires/Wire"):
        pins = [(p.get("UId"), p.get("Name")) for p in wire.findall("NameCon")]
        if wire.find("Powerrail") is not None:
            roots.extend(uid for uid, pin in pins)
        elif wire.find("IdentCon") is None and wire.find("OpenCon") is None:
            outputs = [(u, n) for u, n in pins if n in ("out", "eno", "Q", "QU", "QD")]
            assert len(outputs) == 1, pins
            origin = outputs[0]
            downstream.setdefault(origin[0], []).extend(u for u,n in pins if (u,n) != origin)

    ordered = {}
    def visit(uid):
        if uid in ordered:
            return
        ordered[uid] = parts[uid]
        for child in downstream.get(uid, []):
            visit(child)
    for root in roots:
        visit(root)
    assert ordered.keys() == parts.keys(), "Unreachable instruction"
    return ordered

COMPARE_OPS = {
    "Eq": operator.eq,
    "Ne": operator.ne,
    "Gt": operator.gt,
    "Lt": operator.lt,
    "Ge": operator.ge,
    "Le": operator.le,
}


def strip_ns(tree):
    for node in tree.iter():
        if "}" in node.tag:
            node.tag = node.tag.rsplit("}", 1)[-1]
    return tree


def parse_constant(literal: str):
    up = literal.strip().upper()
    if up in ("TRUE", "BOOL#1", "BOOL#TRUE"):
        return True
    if up in ("FALSE", "BOOL#0", "BOOL#FALSE"):
        return False
    typ, val = up.split("#", 1)
    if typ == "T":
        if val.endswith("MS"):
            return int(val[:-2])
        if val.endswith("S"):
            return 1000 * int(val[:-1])
        raise ValueError(f"Unsupported TIME literal: {literal}")
    if typ in ("WORD", "BYTE"):
        if "#" in val:
            radix, digits = val.split("#", 1)
            return int(digits.replace("_", ""), int(radix))
        return int(val)
    if typ in ("INT", "DINT", "UINT"):
        return int(val)
    raise ValueError(f"Unsupported typed constant: {literal}")


def read_access(node):
    scope = node.get("Scope")
    if scope in ("TypedConstant", "LiteralConstant"):
        val = node.findtext("Constant/ConstantValue")
        return ("const", parse_constant(val))
    assert scope == "LocalVariable", f"Unexpected scope {scope} in FB1"
    comps = node.findall("Symbol/Component")
    names = [c.get("Name") for c in comps]
    last_slice = comps[-1].get("SliceAccessModifier")
    if last_slice:
        assert last_slice.upper().startswith("X"), last_slice
        return ("slice", ".".join(names), int(last_slice[1:]))
    return ("var", ".".join(names))


def compile_lad_xml(xml_path: Path):
    tree = strip_ns(ET.parse(xml_path))
    fb = tree.find(".//SW.Blocks.FB")
    assert fb is not None, "SW.Blocks.FB missing"
    assert fb.findtext("AttributeList/ProgrammingLanguage") == "LAD"
    assert fb.findtext("AttributeList/Name") == "出入库控制"
    assert not tree.findall(".//StructuredText"), "SCL StructuredText forbidden!"

    iface = {}
    for sec_name in ("Input", "Output", "InOut", "Static", "Temp"):
        sec = fb.find(f"AttributeList/Interface/Sections/Section[@Name='{sec_name}']")
        members = []
        if sec is not None:
            for m in sec.findall("Member"):
                members.append((m.get("Name"), m.get("Datatype")))
        iface[sec_name] = members

    units = fb.findall(".//SW.Blocks.CompileUnit")
    assert len(units) in (4,26), len(units)

    compiled_networks = []
    inst_counts = Counter()

    for idx, unit in enumerate(units, 1):
        assert unit.findtext("AttributeList/ProgrammingLanguage") == "LAD"
        title_el = unit.find("ObjectList/MultilingualText[@CompositionName='Title']")
        title = ""
        if title_el is not None:
            for item in title_el.findall("ObjectList/MultilingualTextItem"):
                if item.findtext("AttributeList/Culture") == "zh-CN":
                    title = item.findtext("AttributeList/Text") or ""
        assert title, f"Network {idx} missing Chinese title"

        net = unit.find("AttributeList/NetworkSource/FlgNet")
        assert net is not None, f"Network {idx} missing FlgNet"
        accesses = {a.get("UId"): read_access(a) for a in net.findall("Parts/Access")}
        parts = {p.get("UId"): p for p in net.findall("Parts/Part")}

        bindings = {}
        power_sources = {}
        open_pins = set()

        for w in net.findall("Wires/Wire"):
            name_cons = [(nc.get("UId"), nc.get("Name")) for nc in w.findall("NameCon")]
            ident = w.find("IdentCon")
            has_rail = w.find("Powerrail") is not None
            has_open = w.find("OpenCon") is not None

            if ident is not None:
                uid_acc = ident.get("UId")
                for target in name_cons:
                    bindings[target] = accesses[uid_acc]
            elif has_rail:
                for target in name_cons:
                    power_sources[target] = ("rail", None)
            elif has_open:
                for target in name_cons:
                    open_pins.add(target)
            else:
                # Wire between Part output pin (out / eno / Q / QU / QD) and downstream input pin(s)
                out_candidates = [nc for nc in name_cons if nc[1] in ("out", "eno", "Q", "QU", "QD")]
                assert len(out_candidates) == 1, f"NW{idx} ambiguous wire: {name_cons}"
                src_pin = out_candidates[0]
                for dst_pin in name_cons:
                    if dst_pin != src_pin:
                        power_sources[dst_pin] = ("pin", src_pin)

        def eval_expr(pin_tuple):
            kind, ref = power_sources[pin_tuple]
            if kind == "rail":
                return ("rail",)
            uid, out_pin_name = ref
            p = parts[uid]
            pname = p.get("Name")
            if pname == "Contact":
                neg = p.find("Negated") is not None
                return ("contact", eval_expr((uid, "in")), bindings[(uid, "operand")], neg)
            if pname in COMPARE_OPS:
                return ("cmp", eval_expr((uid, "pre")), pname, bindings[(uid, "in1")], bindings[(uid, "in2")])
            if pname == "O":
                card = int(p.findtext("TemplateValue[@Name='Card']"))
                branches = [eval_expr((uid, f"in{i}")) for i in range(1, card + 1)]
                return ("or", branches)
            raise ValueError(f"Unsupported upstream logic part {pname} in NW{idx}")

        net_ops = []
        for uid, p in rung_order(net, parts).items():
            pname = p.get("Name")
            inst_counts[pname] += 1
            if pname in ("Contact", "O") or pname in COMPARE_OPS:
                continue
            if pname in ("Coil", "SCoil", "RCoil"):
                net_ops.append((pname, eval_expr((uid, "in")), [bindings[(uid, "operand")]]))
            elif pname == "Move":
                card_txt = p.findtext("TemplateValue[@Name='Card']") or "1"
                card = int(card_txt)
                outs = [bindings[(uid, f"out{i}")] for i in range(1, card + 1)]
                net_ops.append(("Move", eval_expr((uid, "en")), [bindings[(uid, "in")], *outs]))
            elif pname in ("Add", "Sub", "Mul", "Div"):
                net_ops.append((
                    pname,
                    eval_expr((uid, "en")),
                    [bindings[(uid, "in1")], bindings[(uid, "in2")], bindings[(uid, "out")]],
                ))
            elif pname == "TON":
                inst_name = p.find("Instance/Component").get("Name")
                et_target = bindings.get((uid, "ET"))
                q_targets = [
                    dst for dst, src in power_sources.items() if src == ("pin", (uid, "Q"))
                ]
                assert not q_targets, "Expected TON.Q evaluated via instance.Q or open"
                net_ops.append(("TON", eval_expr((uid, "IN")), [inst_name, bindings[(uid, "PT")], et_target]))
            elif pname == "CTUD":
                inst_name = p.find("Instance/Component").get("Name")
                cu_expr = eval_expr((uid, "CU")) if (uid, "CU") in power_sources else ("const_bool", False)
                cd_expr = eval_expr((uid, "CD")) if (uid, "CD") in power_sources else ("const_bool", False)
                r_expr = eval_expr((uid, "R")) if (uid, "R") in power_sources else ("const_bool", False)
                ld_expr = eval_expr((uid, "LD")) if (uid, "LD") in power_sources else ("const_bool", False)
                pv_arg = bindings[(uid, "PV")]
                cv_target = bindings.get((uid, "CV"))
                net_ops.append(("CTUD", (cu_expr, cd_expr, r_expr, ld_expr), [inst_name, pv_arg, cv_target]))
            else:
                raise ValueError(f"Unsupported action part {pname} in NW{idx}")

        compiled_networks.append((idx, title, net_ops))

    return iface, compiled_networks, dict(inst_counts)


class LadSimulator:
    def __init__(self, iface, networks):
        self.iface = iface
        self.networks = networks
        self.reset_plc_memory()

    def reset_plc_memory(self):
        self.state = {}
        for sec in ("Input", "Output", "Static", "Temp"):
            for name, dtype in self.iface[sec]:
                if dtype == "Bool":
                    self.state[name] = False
                elif dtype in ("Int", "Word", "Time"):
                    self.state[name] = 0
                elif dtype == "TON_TIME":
                    self.state[f"{name}.IN"] = False
                    self.state[f"{name}.Q"] = False
                    self.state[f"{name}.ET"] = 0
                    self.state[f"{name}.PT"] = 0
                elif dtype in ("IEC_COUNTER", "CTUD_INT"):
                    self.state[f"{name}.CU"] = False
                    self.state[f"{name}.CD"] = False
                    self.state[f"{name}.R"] = False
                    self.state[f"{name}.LD"] = False
                    self.state[f"{name}.QU"] = False
                    self.state[f"{name}.QD"] = True
                    self.state[f"{name}.PV"] = 0
                    self.state[f"{name}.CV"] = 0
                    self.state[f"{name}._prev_cu"] = False
                    self.state[f"{name}._prev_cd"] = False

    def read_val(self, operand):
        kind = operand[0]
        if kind == "const":
            return operand[1]
        if kind == "var":
            return self.state[operand[1]]
        if kind == "slice":
            _, var_name, bit = operand
            return bool((int(self.state[var_name]) >> bit) & 1)
        raise ValueError(operand)

    def write_val(self, operand, val):
        assert operand[0] == "var", operand
        self.state[operand[1]] = val

    def eval_gate(self, expr):
        tag = expr[0]
        if tag == "rail":
            return True
        if tag == "const_bool":
            return expr[1]
        if tag == "contact":
            _, up, op, neg = expr
            if not self.eval_gate(up):
                return False
            v = bool(self.read_val(op))
            return (not v) if neg else v
        if tag == "cmp":
            _, up, op_name, left, right = expr
            if not self.eval_gate(up):
                return False
            return COMPARE_OPS[op_name](self.read_val(left), self.read_val(right))
        if tag == "or":
            return any(self.eval_gate(b) for b in expr[1])
        raise ValueError(expr)

    def scan(self, inputs: dict, dt_ms: int = 100):
        # Clear Temp section every scan
        for name, dtype in self.iface["Temp"]:
            self.state[name] = False if dtype == "Bool" else 0
        for k, v in inputs.items():
            self.state[k] = v

        for _, _, ops in self.networks:
            for pname, gate, args in ops:
                if pname == "Coil":
                    self.write_val(args[0], self.eval_gate(gate))
                elif pname == "SCoil":
                    if self.eval_gate(gate):
                        self.write_val(args[0], True)
                elif pname == "RCoil":
                    if self.eval_gate(gate):
                        self.write_val(args[0], False)
                elif pname == "Move":
                    if self.eval_gate(gate):
                        v = self.read_val(args[0])
                        for dst in args[1:]:
                            self.write_val(dst, int(v) & 0xFFFF if dst[1].endswith("字码") else v)
                elif pname == "Add":
                    if self.eval_gate(gate):
                        self.write_val(args[2], int(self.read_val(args[0])) + int(self.read_val(args[1])))
                elif pname == "Sub":
                    if self.eval_gate(gate):
                        self.write_val(args[2], int(self.read_val(args[0])) - int(self.read_val(args[1])))
                elif pname == "Mul":
                    if self.eval_gate(gate):
                        self.write_val(args[2], int(self.read_val(args[0])) * int(self.read_val(args[1])))
                elif pname == "Div":
                    if self.eval_gate(gate):
                        a, b = int(self.read_val(args[0])), int(self.read_val(args[1]))
                        self.write_val(args[2], int(a / b) if b != 0 else 0)
                elif pname == "TON":
                    inst, pt_op, et_op = args
                    en = self.eval_gate(gate)
                    pt = int(self.read_val(pt_op))
                    prev_in = self.state[f"{inst}.IN"]
                    if not en:
                        et = 0
                        q = False
                    else:
                        et = 0 if not prev_in else min(pt, self.state[f"{inst}.ET"] + dt_ms)
                        q = et >= pt
                    self.state[f"{inst}.IN"] = en
                    self.state[f"{inst}.PT"] = pt
                    self.state[f"{inst}.ET"] = et
                    self.state[f"{inst}.Q"] = q
                    if et_op is not None:
                        self.write_val(et_op, et)
                elif pname == "CTUD":
                    cu_e, cd_e, r_e, ld_e = gate
                    inst, pv_op, cv_op = args
                    cu = self.eval_gate(cu_e)
                    cd = self.eval_gate(cd_e)
                    r = self.eval_gate(r_e)
                    ld = self.eval_gate(ld_e)
                    pv = int(self.read_val(pv_op))
                    cv = self.state[f"{inst}.CV"]
                    prev_cu = self.state[f"{inst}._prev_cu"]
                    prev_cd = self.state[f"{inst}._prev_cd"]
                    if r:
                        cv = 0
                    elif ld:
                        cv = pv
                    else:
                        if cu and not prev_cu and cv < 32767:
                            cv += 1
                        if cd and not prev_cd and cv > -32768:
                            cv -= 1
                    self.state[f"{inst}._prev_cu"] = cu
                    self.state[f"{inst}._prev_cd"] = cd
                    self.state[f"{inst}.CU"] = cu
                    self.state[f"{inst}.CD"] = cd
                    self.state[f"{inst}.R"] = r
                    self.state[f"{inst}.LD"] = ld
                    self.state[f"{inst}.PV"] = pv
                    self.state[f"{inst}.CV"] = cv
                    self.state[f"{inst}.QU"] = cv >= pv
                    self.state[f"{inst}.QD"] = cv <= 0
                    if cv_op is not None:
                        self.write_val(cv_op, cv)
        return dict(self.state)


class ReferenceModel:
    """Independent mathematical specification of Garage Control FB1."""

    def __init__(self):
        self.running = False
        self.prev_start = False
        self.prev_clear = False
        self.prev_in_sel = False
        self.prev_fwd_sel = False
        self.stage = 0
        self.retreating = False
        self.ton_in = False
        self.ton_et = 0
        self.count = 0
        self.prev_cu = False
        self.prev_cd = False
        self.total_add = 0
        self.total_sub = 0

    def step(self, inp, dt_ms=100):
        start_pb = bool(inp["启动按钮"])
        stop_pb = bool(inp["停止按钮"])
        clear_pb = bool(inp["清零按钮"])
        in_sel = bool(inp["入库选择"])
        fwd_sel = bool(inp["前进选择"])
        s1 = bool(inp["一号传感器"])
        s2 = bool(inp["二号传感器"])

        start_edge = start_pb and not self.prev_start
        self.prev_start = start_pb

        clear_edge = clear_pb and not self.prev_clear
        self.prev_clear = clear_pb

        mode_changed = (in_sel != self.prev_in_sel) or (fwd_sel != self.prev_fwd_sel)
        self.prev_in_sel = in_sel
        self.prev_fwd_sel = fwd_sel

        if start_edge and not stop_pb:
            self.running = True
        if stop_pb:
            self.running = False

        # Timeout TON: active when running, stage in {1, 3}, not retreating, and both sensors unblocked
        ton_cond = self.running and (self.stage in (1, 3)) and (not self.retreating) and (not s1) and (not s2)
        if not ton_cond:
            self.ton_et = 0
            ton_q = False
        else:
            self.ton_et = 0 if not self.ton_in else min(15000, self.ton_et + dt_ms)
            ton_q = self.ton_et >= 15000
        self.ton_in = ton_cond

        prev_stage = self.stage
        pass_12 = False
        pass_21 = False

        if (not self.running) or clear_pb or (mode_changed and prev_stage != 0) or ton_q:
            self.stage = 0
            self.retreating = False
        else:
            if prev_stage == 0:
                if s1 and not s2:
                    self.stage = 1
                    self.retreating = False
                elif s2 and not s1:
                    self.stage = 3
                    self.retreating = False
            elif prev_stage == 1:
                if s2:
                    self.stage = 2
                    self.retreating = False
                elif self.retreating and (not s1) and (not s2):
                    self.stage = 0
                    self.retreating = False
            elif prev_stage == 2:
                if s1 and not s2:
                    self.stage = 1
                    self.retreating = True
                elif (not s1) and (not s2):
                    self.stage = 0
                    self.retreating = False
                    pass_12 = True
            elif prev_stage == 3:
                if s1:
                    self.stage = 4
                    self.retreating = False
                elif self.retreating and (not s1) and (not s2):
                    self.stage = 0
                    self.retreating = False
            elif prev_stage == 4:
                if s2 and not s1:
                    self.stage = 3
                    self.retreating = True
                elif (not s1) and (not s2):
                    self.stage = 0
                    self.retreating = False
                    pass_21 = True

        mode_add = (in_sel and fwd_sel) or ((not in_sel) and (not fwd_sel))
        mode_sub = (in_sel and (not fwd_sel)) or ((not in_sel) and fwd_sel)

        cu_in = self.running and (not clear_pb) and mode_add and pass_12 and (self.count < 99)
        cd_in = self.running and (not clear_pb) and mode_sub and pass_21 and (self.count > 0)

        if clear_pb:
            self.count = 0
            self.total_add = 0
            self.total_sub = 0
        else:
            if cu_in and not self.prev_cu:
                self.count += 1
                self.total_add += 1
            if cd_in and not self.prev_cd:
                self.count -= 1
                self.total_sub += 1
        self.prev_cu = cu_in
        self.prev_cd = cd_in

        tens = self.count // 10
        units = self.count % 10
        return {
            "系统运行": self.running,
            "通行状态码": self.stage,
            "当前车辆数": self.count,
            "十位数值": tens,
            "个位数值": units,
            "累计加次数": self.total_add,
            "累计减次数": self.total_sub,
            "仓库空显示": self.count == 0,
            "运行指示灯": self.running,
            "满库指示灯": self.count >= 99,
            "个位码A": bool(units & 1),
            "个位码B": bool(units & 2),
            "个位码C": bool(units & 4),
            "个位码D": bool(units & 8),
            "十位码A": bool(tens & 1),
            "十位码B": bool(tens & 2),
            "十位码C": bool(tens & 4),
            "十位码D": bool(tens & 8),
        }


CHECK_FIELDS = [
    "系统运行", "通行状态码", "当前车辆数", "十位数值", "个位数值",
    "累计加次数", "累计减次数", "仓库空显示", "运行指示灯", "满库指示灯",
    "个位码A", "个位码B", "个位码C", "个位码D",
    "十位码A", "十位码B", "十位码C", "十位码D",
]


def bcd_byte(state):
    bits = [
        "个位码A", "个位码B", "个位码C", "个位码D",
        "十位码A", "十位码B", "十位码C", "十位码D",
    ]
    return sum((1 << i) for i, b in enumerate(bits) if state[b])


def main(baseline_path, xml_path, output_dir):
    global QA_DIR
    QA_DIR = output_dir
    QA_DIR.mkdir(parents=True, exist_ok=True)
    iface, networks, inst_counts = compile_lad_xml(xml_path)
    base_iface, base_networks, _ = compile_lad_xml(baseline_path)
    assert len(base_networks) == 26 and len(networks) == 4
    assert base_iface == iface
    base_ops = [op for _,_,ops in base_networks for op in ops]
    new_ops = [op for _,_,ops in networks for op in ops]
    assert base_ops == new_ops, "Rung-order instruction or enable/data connection differs"
    baseline = LadSimulator(base_iface, base_networks)
    sim = LadSimulator(iface, networks)
    ref = ReferenceModel()

    csv_rows = []
    total_scans = 0

    def step(scenario, note, dt_ms=100, **kw):
        nonlocal total_scans
        inp = {
            "启动按钮": kw.get("start", False),
            "停止按钮": kw.get("stop", False),
            "清零按钮": kw.get("clear", False),
            "入库选择": kw.get("in_sel", True),
            "前进选择": kw.get("fwd_sel", True),
            "一号传感器": kw.get("s1", False),
            "二号传感器": kw.get("s2", False),
        }
        actual = sim.scan(inp, dt_ms=dt_ms)
        old = baseline.scan(inp, dt_ms=dt_ms)
        assert actual == old, (total_scans + 1, scenario, note, {
            k: (v, old.get(k)) for k,v in actual.items() if v != old.get(k)
        })
        expected = ref.step(inp, dt_ms=dt_ms)
        total_scans += 1
        for f in CHECK_FIELDS:
            assert actual[f] == expected[f], (
                f"Scan {total_scans} [{scenario} - {note}] field {f}: LAD={actual[f]} != REF={expected[f]}"
            )
        if note:
            qb8 = bcd_byte(actual)
            csv_rows.append([
                total_scans,
                scenario,
                note,
                int(inp["入库选择"]),
                int(inp["前进选择"]),
                int(inp["一号传感器"]),
                int(inp["二号传感器"]),
                int(actual["系统运行"]),
                actual["通行状态码"],
                actual["当前车辆数"],
                actual["十位数值"],
                actual["个位数值"],
                f"0x{qb8:02X}",
                f"{qb8:08b}",
                int(actual["仓库空显示"]),
                int(actual["运行指示灯"]),
                int(actual["满库指示灯"]),
                "PASS",
                dt_ms, int(inp["启动按钮"]), int(inp["停止按钮"]), int(inp["清零按钮"]),
            ])
        return actual

    def pass_1_to_2(scenario, overlap=True, in_sel=True, fwd_sel=True, tag=""):
        if overlap:
            step(scenario, f"{tag}1#遮挡", in_sel=in_sel, fwd_sel=fwd_sel, s1=True, s2=False)
            step(scenario, f"{tag}1#+2#重叠遮挡", in_sel=in_sel, fwd_sel=fwd_sel, s1=True, s2=True)
            step(scenario, f"{tag}仅2#遮挡", in_sel=in_sel, fwd_sel=fwd_sel, s1=False, s2=True)
            return step(scenario, f"{tag}完全驶离结算", in_sel=in_sel, fwd_sel=fwd_sel, s1=False, s2=False)
        else:
            step(scenario, f"{tag}1#遮挡(非重叠)", in_sel=in_sel, fwd_sel=fwd_sel, s1=True, s2=False)
            step(scenario, f"{tag}两传感器间隙", in_sel=in_sel, fwd_sel=fwd_sel, s1=False, s2=False)
            step(scenario, f"{tag}2#遮挡(非重叠)", in_sel=in_sel, fwd_sel=fwd_sel, s1=False, s2=True)
            return step(scenario, f"{tag}完全驶离结算", in_sel=in_sel, fwd_sel=fwd_sel, s1=False, s2=False)

    def pass_2_to_1(scenario, overlap=True, in_sel=True, fwd_sel=False, tag=""):
        if overlap:
            step(scenario, f"{tag}2#遮挡", in_sel=in_sel, fwd_sel=fwd_sel, s1=False, s2=True)
            step(scenario, f"{tag}2#+1#重叠遮挡", in_sel=in_sel, fwd_sel=fwd_sel, s1=True, s2=True)
            step(scenario, f"{tag}仅1#遮挡", in_sel=in_sel, fwd_sel=fwd_sel, s1=True, s2=False)
            return step(scenario, f"{tag}完全驶离结算", in_sel=in_sel, fwd_sel=fwd_sel, s1=False, s2=False)
        else:
            step(scenario, f"{tag}2#遮挡(非重叠)", in_sel=in_sel, fwd_sel=fwd_sel, s1=False, s2=True)
            step(scenario, f"{tag}两传感器间隙", in_sel=in_sel, fwd_sel=fwd_sel, s1=False, s2=False)
            step(scenario, f"{tag}1#遮挡(非重叠)", in_sel=in_sel, fwd_sel=fwd_sel, s1=True, s2=False)
            return step(scenario, f"{tag}完全驶离结算", in_sel=in_sel, fwd_sel=fwd_sel, s1=False, s2=False)

    # 1. Initial idle & 0 lower-bound check
    s = step("01_初始待机与空库", "上电初始待机")
    assert s["当前车辆数"] == 0 and s["仓库空显示"] is True and s["系统运行"] is False

    # Start system
    step("01_初始待机与空库", "按下启动按钮", start=True)
    s = step("01_初始待机与空库", "释放启动按钮进入运行", start=False)
    assert s["系统运行"] is True and s["运行指示灯"] is True

    # 0 lower-bound protection under Mode 3 (出库前进 2#->1#)
    s = pass_2_to_1("02_零辆下限保护", overlap=True, in_sel=False, fwd_sel=True, tag="空库尝试减计数_")
    assert s["当前车辆数"] == 0 and s["仓库空显示"] is True

    # 2. Mode 1: 入库前进 (in=1, fwd=1) -> 1#->2# adds 1 (overlapping + non-overlapping)
    s = pass_1_to_2("03_模式一_入库前进", overlap=True, in_sel=True, fwd_sel=True, tag="重叠波形车1_")
    assert s["当前车辆数"] == 1 and s["仓库空显示"] is False and bcd_byte(s) == 0x01
    s = pass_1_to_2("03_模式一_入库前进", overlap=False, in_sel=True, fwd_sel=True, tag="非重叠波形车2_")
    assert s["当前车辆数"] == 2 and bcd_byte(s) == 0x02
    # Wrong direction 2#->1# in Mode 1 must not change count
    s = pass_2_to_1("03_模式一_入库前进", overlap=True, in_sel=True, fwd_sel=True, tag="反向2至1不动作_")
    assert s["当前车辆数"] == 2

    # 3. Mode 4: 出库后退 (in=0, fwd=0) -> 1#->2# adds 1 (overlapping + non-overlapping)
    step("04_模式四_出库后退", "切换至出库后退", in_sel=False, fwd_sel=False)
    s = pass_1_to_2("04_模式四_出库后退", overlap=True, in_sel=False, fwd_sel=False, tag="重叠波形车3_")
    assert s["当前车辆数"] == 3 and bcd_byte(s) == 0x03
    s = pass_1_to_2("04_模式四_出库后退", overlap=False, in_sel=False, fwd_sel=False, tag="非重叠波形车4_")
    assert s["当前车辆数"] == 4 and bcd_byte(s) == 0x04

    # 4. Mode 2: 入库后退 (in=1, fwd=0) -> 2#->1# subtracts 1 (overlapping + non-overlapping)
    step("05_模式二_入库后退", "切换至入库后退", in_sel=True, fwd_sel=False)
    s = pass_2_to_1("05_模式二_入库后退", overlap=True, in_sel=True, fwd_sel=False, tag="重叠波形减1_")
    assert s["当前车辆数"] == 3 and bcd_byte(s) == 0x03
    s = pass_2_to_1("05_模式二_入库后退", overlap=False, in_sel=True, fwd_sel=False, tag="非重叠波形减1_")
    assert s["当前车辆数"] == 2 and bcd_byte(s) == 0x02

    # 5. Mode 3: 出库前进 (in=0, fwd=1) -> 2#->1# subtracts 1 (overlapping + non-overlapping)
    step("06_模式三_出库前进", "切换至出库前进", in_sel=False, fwd_sel=True)
    s = pass_2_to_1("06_模式三_出库前进", overlap=True, in_sel=False, fwd_sel=True, tag="重叠波形减1_")
    assert s["当前车辆数"] == 1 and bcd_byte(s) == 0x01
    s = pass_2_to_1("06_模式三_出库前进", overlap=False, in_sel=False, fwd_sel=True, tag="非重叠波形减至空库_")
    assert s["当前车辆数"] == 0 and s["仓库空显示"] is True and bcd_byte(s) == 0x00

    # 6. Single-sensor bounce & 15s TON timeout auto-reset
    step("07_单传感器折返与超时", "切回入库前进", in_sel=True, fwd_sel=True)
    step("07_单传感器折返与超时", "仅遮挡1#传感器", in_sel=True, fwd_sel=True, s1=True, s2=False)
    s = step("07_单传感器折返与超时", "1#释放退回(0ms)", in_sel=True, fwd_sel=True, s1=False, s2=False, dt_ms=100)
    assert s["当前车辆数"] == 0 and s["通行状态码"] == 1
    s = step("07_单传感器折返与超时", "等待14.9秒未超时", in_sel=True, fwd_sel=True, s1=False, s2=False, dt_ms=14900)
    assert s["通行状态码"] == 1 and s["当前车辆数"] == 0
    s = step("07_单传感器折返与超时", "满15.0秒超时自动复位空闲", in_sel=True, fwd_sel=True, s1=False, s2=False, dt_ms=100)
    assert s["通行状态码"] == 0 and s["当前车辆数"] == 0

    # 7. Halfway retreat (1# -> 1#+2# -> 1# -> exit) and (2# -> 2#+1# -> 2# -> exit)
    step("08_半途退回首传感器", "1#进入", in_sel=True, fwd_sel=True, s1=True, s2=False)
    step("08_半途退回首传感器", "1#+2#同时遮挡", in_sel=True, fwd_sel=True, s1=True, s2=True)
    step("08_半途退回首传感器", "退回仅1#遮挡", in_sel=True, fwd_sel=True, s1=True, s2=False)
    s = step("08_半途退回首传感器", "完全退出门道不计数", in_sel=True, fwd_sel=True, s1=False, s2=False)
    assert s["当前车辆数"] == 0 and s["通行状态码"] == 0
    # Immediately poke 2# afterwards to prove no dangling state 1!
    step("08_半途退回首传感器", "紧接单碰2#验证无残留态", in_sel=True, fwd_sel=True, s1=False, s2=True)
    s = step("08_半途退回首传感器", "2#释放仍为0辆", in_sel=True, fwd_sel=True, s1=False, s2=False, dt_ms=15100)
    step("08_半途退回首传感器", "超时归零", in_sel=True, fwd_sel=True, s1=False, s2=False, dt_ms=15100)
    assert sim.state["当前车辆数"] == 0

    # 8. All 100 values (00..99) 8421 BCD verification + 99 upper-bound protection!
    bcd_verified_values = set()
    # Record 00 first
    assert bcd_byte(sim.state) == 0x00
    bcd_verified_values.add(0)

    for target_n in range(1, 100):
        s = pass_1_to_2("09_00至99全量BCD与上限验证", overlap=(target_n % 2 == 1), in_sel=True, fwd_sel=True,
                        tag=f"入库至{target_n:02d}辆_" if target_n in (1, 9, 10, 19, 25, 58, 98, 99) else "")
        assert s["当前车辆数"] == target_n
        expected_bcd = ((target_n // 10) << 4) | (target_n % 10)
        assert bcd_byte(s) == expected_bcd, f"BCD mismatch at {target_n}: got 0x{bcd_byte(s):02X}"
        assert s["满库指示灯"] == (target_n >= 99)
        assert s["仓库空显示"] is False
        bcd_verified_values.add(target_n)

    assert len(bcd_verified_values) == 100, "Must verify all 100 values 00..99!"

    # Attempt 100th car at 99 -> upper bound protection!
    s = pass_1_to_2("09_00至99全量BCD与上限验证", overlap=True, in_sel=True, fwd_sel=True, tag="满库99辆上限保护_")
    assert s["当前车辆数"] == 99 and s["满库指示灯"] is True and bcd_byte(s) == 0x99

    # 9. Stop retention (停机保持当前在库数，清除半途通行态)
    step("10_停机保持与清零验证", "半途遮挡1#", in_sel=True, fwd_sel=True, s1=True, s2=False)
    s = step("10_停机保持与清零验证", "按下停止按钮停机保持99辆", stop=True, in_sel=True, fwd_sel=True, s1=True, s2=False)
    assert s["系统运行"] is False and s["通行状态码"] == 0 and s["当前车辆数"] == 99
    # Sensor movement while stopped does not count
    s = pass_2_to_1("10_停机保持与清零验证", overlap=True, in_sel=False, fwd_sel=True, tag="停机期间传感器变化_")
    assert s["当前车辆数"] == 99

    # 10. Clear button resets counter to 0 and lights 仓库空显示 = 1
    s = step("10_停机保持与清零验证", "按下清零按钮归零", clear=True)
    assert s["当前车辆数"] == 0 and s["仓库空显示"] is True and bcd_byte(s) == 0x00 and s["满库指示灯"] is False
    step("10_停机保持与清零验证", "释放清零按钮", clear=False)

    step('12_十进制进借位','重新启动',start=True,in_sel=True,fwd_sel=True)
    step('12_十进制进借位','释放启动',in_sel=True,fwd_sel=True)
    for value in range(1,11):
        s=pass_1_to_2('12_十进制进借位', tag=f'进入{value}辆_')
        assert s['当前车辆数']==value and bcd_byte(s)==((value//10)*16+value%10)
    step('12_十进制进借位','空闲换出库前进',in_sel=False,fwd_sel=True)
    s=pass_2_to_1('12_十进制进借位',in_sel=False,fwd_sel=True,tag='10减至09_')
    assert s['当前车辆数']==9 and bcd_byte(s)==0x09

    for in_sel, fwd_sel in ((True, True),(True, False),(False, True),(False, False)):
        mode = dict(in_sel=in_sel, fwd_sel=fwd_sel)
        scenario = "14_四模式拒绝反向及折返"
        before = step(scenario, "空闲切换模式", **mode)["当前车辆数"]
        wrong_way = pass_2_to_1 if in_sel == fwd_sel else pass_1_to_2
        for overlap in (True, False):
            s = wrong_way(scenario, overlap=overlap, tag="反向驶离", **mode)
            assert s["当前车辆数"] == before and s["通行状态码"] == 0
        for first, second in ((True,False), (False,True)):
            for a,b in ((first,second),(True,True),(first,second),(False,False)):
                s = step(scenario, "双束遮挡后原路折返", s1=a, s2=b, **mode)
            assert s["当前车辆数"] == before and s["通行状态码"] == 0

    # Explicit simultaneous commands at the settlement scan.
    for stop, clear in ((True, False), (False, True), (True, True)):
        step("13_结算同拍优先级", "释放命令")
        step("13_结算同拍优先级", "启动", start=True)
        before = step("13_结算同拍优先级", "稳定选择")["当前车辆数"]
        step("13_结算同拍优先级", "一号遮挡", s1=True)
        step("13_结算同拍优先级", "双束遮挡", s1=True, s2=True)
        step("13_结算同拍优先级", "二号遮挡", s2=True)
        s = step("13_结算同拍优先级", "完全驶离并发命令", start=True, stop=stop, clear=clear)
        assert s["当前车辆数"] == (0 if clear else before)
        assert s["通行状态码"] == 0
        if stop:
            assert not s["系统运行"]

    # 11. Differential random fuzzing: 5,000 random scans
    rng = random.Random(20261209)
    for _ in range(5000):
        step(
            "11_随机差分扫描",
            "",
            dt_ms=rng.choice([50, 100, 500, 2000, 8000]),
            start=rng.random() < 0.08,
            stop=rng.random() < 0.03,
            clear=rng.random() < 0.02,
            in_sel=rng.random() < 0.5,
            fwd_sel=rng.random() < 0.5,
            s1=rng.random() < 0.45,
            s2=rng.random() < 0.45,
        )

    with (QA_DIR / "出入库_离线扫描明细.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "扫描序号", "测试场景", "步骤说明", "入库选择", "前进选择", "1#传感器", "2#传感器",
            "系统运行", "通行状态码", "当前车辆数", "十位数值", "个位数值",
            "QB8_HEX", "QB8_BCD二进制", "仓库空Q0.0", "运行灯Q0.1", "满库灯Q0.2", "判定结果",
            "步长ms", "启动", "停止", "清零",
        ])
        w.writerows(csv_rows)

    summary = {
        "原26网络回读SHA256": sha256(baseline_path.read_bytes()).hexdigest(),
        "顺序核对": "由母线端点和输出导线端点的文档顺序遍历可达指令，按连线解析条件。两份回读的全部动作、使能条件、操作数按此顺序一致。此解释模型不等于虚拟CPU实测。",
        "逐扫描比对": "四网络与26网络比较所有已建模变量，同时与独立状态机比较验收字段。",
        "验证结论": "100% 通过",
        "被测回导文件": str(xml_path.relative_to(DELIVER) if xml_path.is_relative_to(DELIVER) else xml_path.name),
        "回导文件SHA256": sha256(xml_path.read_bytes()).hexdigest(),
        "程序块名称": "出入库控制 [FB1]",
        "编程语言": "LAD (原生中文梯形图，0 SCL)",
        "编译单元网络数": len(networks),
        "梯形图指令统计": inst_counts,
        "总对比扫描周期数": total_scans,
        "关键明细记录行数": len(csv_rows),
        "全量BCD编码验证范围": "00～99 共 100 个数值全部逐一验证通过 (0x00～0x99)",
        "专项验证覆盖项": [
            "模式① 入库前进 (10004=1, 10005=1): 1#→2# 重叠与非重叠波形加1，反向不动作",
            "模式② 入库后退 (10004=1, 10005=0): 2#→1# 重叠与非重叠波形减1，反向不动作",
            "模式③ 出库前进 (10004=0, 10005=1): 2#→1# 重叠与非重叠波形减1，反向不动作",
            "模式④ 出库后退 (10004=0, 10005=0): 1#→2# 重叠与非重叠波形加1，反向不动作",
            "单传感器遮挡折返计数器不动作 + 15s TON 通行超时自动复位",
            "半途退回首传感器 (1#→1#+2#→1#→全离 / 2#→2#+1#→2#→全离) 不计数且无残留状态",
            "模式切换清除未完成通行步",
            "0 辆下限防负保护与 Q0.0 仓库空显示=1 联锁",
            "99 辆上限防溢出保护与 Q0.2 满库指示灯=1 联锁",
            "停机保持在库车辆数并清除半途状态",
            "清零按钮复位 CTUD 计数器至 0 并点亮仓库空显示",
            "5000 拍随机输入与随机时间步长差分比对零偏差",
        ],
    }
    (QA_DIR / "离线扫描验证记录.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Offline LAD verification PASSED: {len(networks)} networks, {total_scans} scans, 100/100 BCD values verified.")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    for name in ("baseline", "candidate", "output_dir"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    main(args.baseline, args.candidate, args.output_dir)
