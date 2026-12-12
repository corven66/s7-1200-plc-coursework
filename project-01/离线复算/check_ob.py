"""Exercise the final OB1 first network up to (and including the pin mapping of) its FB call."""
from pathlib import Path
import itertools,json,sys,hashlib,random
from collections import defaultdict
from check_fb import normalize, build_scan, run_lad

here=Path(__file__).resolve().parent
file=Path(sys.argv[1])
doc=normalize(file)
aliases=json.loads((here/"symbols.json").read_text(encoding="utf-8-sig"))
names={v:k for k,v in aliases.items()}
units=doc.findall(".//SW.Blocks.CompileUnit")
assert len(units)==2
obj=doc.find(".//SW.Blocks.OB/ObjectList")
obj.remove(units[1])
net=units[0].find(".//FlgNet")
for c in net.iter("Component"):
    c.set("Name",names.get(c.get("Name"),c.get("Name")))
access={a.get("UId"):a for a in net.findall("Parts/Access")}
call,=net.findall("Parts/Call")
uid=call.get("UId")
pins={}
call_on_rail=False
for w in list(net.find("Wires")):
    for t in list(w):
        if t.tag=="NameCon" and t.get("UId")==uid:
            if w.find("Powerrail") is not None:
                rail=w.findall("NameCon")
                assert t is rail[-1] and t.get("Name")=="en"
                call_on_rail=True
                w.remove(t)
            else:
                src=access[w.find("IdentCon").get("UId")]
                pins[names[t.get("Name")]]=src.find("Symbol/Component").get("Name")
                net.find("Wires").remove(w)
assert call_on_rail and len(pins)==12
net.find("Parts").remove(call)
actions,_=build_scan(doc,1,"OB")
def run(i):
    state=defaultdict(int,i)
    run_lad(actions,state,None)
    expected={}
    panel=i["PanelMode"]
    expected["StopPB"]=i["Stop"] or i["PanelStop"] or (panel!=i["PanelModeOld"])
    expected["StartPB"]=i["PanelStart"] if panel else i["Start"]
    expected["Continuous"]=i["PanelContinuous"] if panel else i["Continuous"]
    expected["Permit"]=i["Permit"]
    order=next((j for j in range(1,5) if i[f"Order{j}"]),0)
    default=i["PanelPattern"] if 1<=i["PanelPattern"]<=4 else 1
    wanted=(order or default) if panel else i["PanelPattern"]
    assert state["PanelModeOld"]==panel and state["PanelPattern"]==wanted
    for j in range(1,5):
        expected[f"Select{j}"]=(wanted==j) if panel else i[f"Select{j}"]
        assert pins[f"Valve{j}"]==f"Valve{j}"
    assert all(state[pins[key]]==value for key,value in expected.items()), (i,state,expected)
rng=random.Random(1214)
total=0
# Exhaust every fresh/previous owner, all four simultaneous pattern commands,
# all valid and invalid stored selections, individual local/panel stop/start/continuous/permit combinations.
for panel,previous,pattern,command,control in itertools.product(range(2),range(2),[-1,0,1,2,3,4,5],range(16),range(128)):
    i=dict(PanelMode=panel,PanelModeOld=previous,PanelPattern=pattern)
    for j,k in enumerate(("Start","PanelStart","Stop","PanelStop","Continuous","PanelContinuous","Permit")):
        i[k]=bool(control&(1<<j))
    for j in range(1,5):
        i[f"Order{j}"]=bool(command&(1<<(j-1)))
        i[f"Select{j}"]=rng.getrandbits(1)
    run(i);total+=1
data=dict(通过=True,输入组合数=total,输入主程序SHA256=hashlib.sha256(file.read_bytes()).hexdigest(),检查="按归档回读线路执行主程序第一段，核对 FB 八个输入的现场与面板选择、切换停机、停止、许可、选档优先级、模式记忆及四个阀门输出落点。",方式="离线解释 LAD 线路。")
(here/"ob_arb.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
print(total,"cases passed")
