"""只读盘点单个 PLC 的 TIA V20 Openness 块导出，使用 Python 3.9+ 标准库。"""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET


BLOCKS = {"OB": "OB", "FB": "FB", "FC": "FC", "GlobalDB": "DB", "InstanceDB": "DB"}
FLGNET = re.compile(r"\{http://www\.siemens\.com/automation/Openness/SW/NetworkSource/FlgNet/v\d+\}FlgNet")


def text_at(element, path):
    return (element.findtext(path) or "").strip()


def inventory_network(unit, item, errors, prefix):
    language = text_at(unit, "AttributeList/ProgrammingLanguage")
    if language != "LAD":
        errors.append(f"{prefix}：程序段语言为 {language or '未知'}。")
        return
    source = unit.find("AttributeList/NetworkSource")
    if source is None or len(source) != 1 or not FLGNET.fullmatch(source[0].tag):
        errors.append(f"{prefix}：缺少唯一的西门子原生 FlgNet 正文。")
        return
    net = source[0]
    ns = net.tag.split("}")[0] + "}"
    parts = net.findall(f"{ns}Parts/{ns}Part")
    calls = net.findall(f"{ns}Parts/{ns}Call")
    wires = net.findall(f"{ns}Wires/{ns}Wire")
    if not (parts or calls) or not wires or any(len(wire) < 2 for wire in wires):
        errors.append(f"{prefix}：元件或接线不完整。空程序段请在博途中单独核实并解释。")
    for part in parts:
        name = part.get("Name")
        if not name:
            errors.append(f"{prefix}：出现无名称的指令元件。")
            continue
        item["instructions"][name] += 1
        types = {t.get("Name"): (t.text or "").strip() for t in part.findall(ns + "TemplateValue")}
        if name.lower() in ("convert", "conv") or ("DestType" in types and "SrcType" in types):
            item["conversions"].add(f"{name} {types.get('SrcType', '?')} → {types.get('DestType', '?')}")
    for call in calls:
        info = call.find(ns + "CallInfo")
        if info is None or not info.get("Name"):
            errors.append(f"{prefix}：块调用缺少 CallInfo 或块名。")
        else:
            item["calls"].add(f"{info.get('BlockType', '?')} {info.get('Name')}")
    for component in net.iter(ns + "Component"):
        if component.get("SliceAccessModifier"):
            item["slices"].add(f"{component.get('Name', '?')}.%{component.get('SliceAccessModifier')}")


def inspect_block(block, kind, filename, errors):
    number = text_at(block, "AttributeList/Number")
    name = text_at(block, "AttributeList/Name")
    language = text_at(block, "AttributeList/ProgrammingLanguage")
    if not re.fullmatch(r"[0-9]+", number) or not name:
        errors.append(f"{filename}：块名称或编号缺失。")
    identifier = kind + (str(int(number)) if number.isascii() and number.isdigit() else "?")
    units = block.findall("ObjectList/SW.Blocks.CompileUnit")
    item = dict(id=identifier, name=name, language=language, file=filename, networks=len(units),
                instructions=Counter(), calls=set(), slices=set(), conversions=set())
    if kind == "DB":
        if units or language != "DB":
            errors.append(f"{filename}：数据块包含程序段或语言字段异常。")
    else:
        if language != "LAD" or not units:
            errors.append(f"{filename}：可执行块须为 LAD 且至少有一个可读程序段；当前为 {language or '未知'}、{len(units)} 段。")
        for i, unit in enumerate(units, 1):
            inventory_network(unit, item, errors, f"{identifier} 第 {i} 段")
    for field in ("calls", "slices", "conversions"):
        item[field] = sorted(item[field])
    return item


def audit(directory, limit, expected):
    errors, blocks = [], []
    if not directory.is_dir():
        errors.append(f"目录不存在：{directory}")
    for file in sorted(directory.rglob("*.xml")):
        relative = file.relative_to(directory).as_posix()
        try:
            root = ET.parse(file).getroot()
        except (ET.ParseError, OSError) as ex:
            errors.append(f"{relative}：无法读取 XML（{ex}）。")
            continue
        for block in root:
            if not block.tag.startswith("SW.Blocks."):
                continue
            suffix = block.tag[len("SW.Blocks."):]
            if suffix not in BLOCKS:
                errors.append(f"{relative}：未支持的块类型 {suffix}，需人工核对。")
                continue
            blocks.append(inspect_block(block, BLOCKS[suffix], relative, errors))
    if not any(b["id"].startswith(("OB", "FB", "FC")) for b in blocks):
        errors.append("没有找到可执行块的博途导出。")
    actual = Counter(b["id"] for b in blocks)
    for key, count in actual.items():
        if count > 1:
            errors.append(f"{key} 出现 {count} 次。请选择一个 CPU 的一次完整回读。")
    if expected:
        for key in sorted(set(expected) - set(actual)):
            errors.append(f"缺少清单中的 {key}。")
        for key in sorted(set(actual) - set(expected)):
            errors.append(f"导出中发现清单外的 {key}。")
    total = sum(b["networks"] for b in blocks if not b["id"].startswith("DB"))
    if total > limit:
        errors.append(f"可执行程序段合计 {total}，超过上限 {limit}。")
    status = "不通过" if errors else ("通过" if expected else "待核对块清单")
    return dict(status=status, networks=total, limit=limit, expected=expected or [], blocks=blocks,
                errors=errors, scope="核对给定 XML 和程序块清单。需另验导出来源、工程编译、功能及课件授课范围。")


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog="退出码：0 清单和静态检查通过；1 检查失败；2 参数错误或未提供工程树清单。")
    parser.add_argument("directory", type=Path, help="单个 CPU 的原生回读目录；递归读取 XML，可含同批 HMI 和标签导出")
    parser.add_argument("--limit", type=int, default=8, help="全部 OB、FB、FC 的 Network 上限（默认 8）")
    parser.add_argument("--expect-block", nargs="+", metavar="ID", help="从归档恢复后的程序块树独立抄录，例如 OB1 FB1 DB1")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出到标准输出")
    args = parser.parse_args()
    if args.limit < 0:
        parser.error("上限必须为非负整数。")
    expected = [k.upper() for k in args.expect_block or []]
    if len(expected) != len(set(expected)) or any(not re.fullmatch(r"(?:OB|FC|FB|DB)(?:0|[1-9][0-9]*)", k) for k in expected):
        parser.error("清单应为互不重复的块编号，例如 OB1 FB1 DB1。")
    result = audit(args.directory, args.limit, expected)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for block in result["blocks"]:
            print(f"{block['id']} {block['name']}  {block['language']}  {block['networks']} 段")
            for label, field in (("指令", "instructions"), ("块调用", "calls"), ("位选择", "slices"), ("类型转换", "conversions")):
                if block[field]:
                    print(f"  {label}：{'、'.join(sorted(block[field]))}")
        print(f"合计 {result['networks']} 段，上限 {args.limit} 段。{result['status']}")
        for message in result["errors"]:
            print(message)
        print(result["scope"])
    return 1 if result["errors"] else (0 if expected else 2)


if __name__ == "__main__":
    raise SystemExit(main())
