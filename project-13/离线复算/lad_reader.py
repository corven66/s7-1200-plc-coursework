"""只读解释本题归档导出的 LAD 元件与连线；支持实际用到的指令。"""
from collections import defaultdict
import operator
from xml.etree import ElementTree as ET


COMPARE = {"Eq":operator.eq,"Ne":operator.ne,"Lt":operator.lt,"Le":operator.le,"Gt":operator.gt,"Ge":operator.ge}


def xml(path):
    root = ET.parse(path).getroot()
    for node in root.iter():
        node.tag = node.tag.rsplit("}",1)[-1]
    return root


def operand(a):
    if a.get("Scope") in ("TypedConstant","LiteralConstant"):
        text = a.findtext("Constant/ConstantValue").upper()
        if text in ("TRUE","FALSE"):
            return ("const",text=="TRUE")
        typ, _, value = text.partition("#")
        if typ in ("T","TIME"):
            for suffix, scale in (("MS",1),("S",1000),("H",3600000),("D",86400000)):
                if value.endswith(suffix): return ("const",int(value[:-len(suffix)])*scale)
        if "#" in value:
            base, num = value.split("#")
            return ("const",int(num,int(base)))
        return ("const",int(value or typ))
    assert a.get("Scope") in ("GlobalVariable","LocalVariable"),a.attrib
    return ("var",".".join(n.attrib["Name"] for n in a.findall("Symbol/Component")))


class Block:
    def __init__(self,path):
        root = xml(path)
        block = next(b for b in root if b.tag in ("SW.Blocks.OB","SW.Blocks.FB"))
        self.name = block.findtext("AttributeList/Name")
        self.members = {s.get("Name"):[m.get("Name") for m in s.findall("Member")]
                        for s in block.findall("AttributeList/Interface/Sections/Section")}
        self.actions = []
        for unit in block.findall("ObjectList/SW.Blocks.CompileUnit"):
            assert unit.findtext("AttributeList/ProgrammingLanguage")=="LAD"
            self.actions.extend(self.parse_net(unit.find(".//FlgNet")))

    @staticmethod
    def parse_net(net):
        parts = {p.get("UId"):p for p in net.find("Parts") if p.tag in ("Call","Part")}
        accesses = {a.get("UId"):operand(a) for a in net.findall("Parts/Access")}
        source, data, roots = {}, {}, []
        branch = defaultdict(list)
        for wire in net.findall("Wires/Wire"):
            pins = [(n.get("UId"),n.get("Name")) for n in wire.findall("NameCon")]
            if wire.find("Powerrail") is not None:
                roots.extend(u for u,_ in pins)
                source.update((pin,None) for pin in pins)
            elif wire.find("IdentCon") is not None:
                for pin in pins:data[pin]=accesses[wire.find("IdentCon").get("UId")]
            elif wire.find("OpenCon") is None:
                origin, = [p for p in pins if p[1] in ("out","eno","Q")]
                for pin in pins:
                    if pin!=origin:
                        source[pin]=origin
                        branch[origin[0]].append(pin[0])
        def expr(pin):
            ref=source[pin]
            if ref is None: return ("rail",)
            u, port=ref
            obj=parts[u]; kind=obj.get("Name")
            if kind=="Contact":
                return ("contact",expr((u,"in")),data[u,"operand"],obj.find("Negated") is not None)
            if kind in COMPARE:
                return ("cmp",expr((u,"pre")),kind,data[u,"in1"],data[u,"in2"])
            if kind=="O":
                return ("or",tuple(expr((u,"in"+str(j))) for j in range(1,int(obj.findtext("TemplateValue[@Name='Card']"))+1)))
            if kind=="TON" and port=="Q":
                return ("contact",("rail",),("var",obj.find("Instance/Component").get("Name")+".Q"),False)
            raise ValueError((kind,port))
        seen=set()
        def visit(uid):
            if uid in seen:return
            seen.add(uid)
            yield uid
            for dest in branch[uid]:yield from visit(dest)
        result=[]
        for r in roots:
            for u in visit(r):
                obj=parts[u];kind=obj.get("Name")
                if kind in COMPARE or kind in ("Contact","O"):continue
                if obj.tag=="Call":
                    ci=obj.find("CallInfo")
                    result.append(("Call",expr((u,"en")),{p.get("Name"):data[u,p.get("Name")] for p in ci.findall("Parameter")}))
                    continue
                pin="in" if kind in ("Coil","SCoil","RCoil") else ("IN" if kind=="TON" else "en")
                args={p[1]:v for p,v in data.items() if p[0]==u}
                if kind=="TON":args["instance"]=obj.find("Instance/Component").get("Name")
                result.append((kind,expr((u,pin)),args))
        assert seen==set(parts),"未连接的指令"
        return result

    def scan(self, memory, stamp, timer_starts, call=None):
        def read(v):return v[1] if v[0]=="const" else memory[v[1]]
        def gate(e):
            if e[0]=="rail":return True
            if e[0]=="or":return any(gate(b) for b in e[1])
            if e[0]=="contact":return gate(e[1]) and (bool(read(e[2]))!=e[3])
            if e[0]=="cmp":return gate(e[1]) and COMPARE[e[2]](read(e[3]),read(e[4]))
            raise ValueError(e)
        for name in self.members.get("Temp",[]):memory[name]=0
        for kind,power,args in self.actions:
            on=gate(power)
            if kind=="Coil":memory[args["operand"][1]]=on
            elif kind in ("SCoil","RCoil"):
                if on:memory[args["operand"][1]]=kind=="SCoil"
            elif kind=="TON":
                key=args["instance"]
                if on:timer_starts.setdefault(key,stamp)
                else:timer_starts.pop(key,None)
                pt=read(args["PT"]);et=min(pt,stamp-timer_starts.get(key,stamp))
                memory[key+".Q"]=bool(on and et>=pt);memory[key+".ET"]=et
                for port in ("Q","ET"):
                    if port in args:memory[args[port][1]]=memory[key+"."+port]
            elif kind=="Call":
                if on:call(args)
            elif kind in ("Move","Convert"):
                if on:
                    value=read(args["in"])
                    for pin,dst in args.items():
                        if pin.startswith("out"):memory[dst[1]]=value
            elif kind in ("Add","Sub","Mul","Div","Mod"):
                if on:
                    a,b=read(args["in1"]),read(args["in2"])
                    op={"Add":operator.add,"Sub":operator.sub,"Mul":operator.mul,"Div":operator.floordiv,"Mod":operator.mod}[kind]
                    memory[args["out"][1]]=op(a,b)
            else:raise ValueError(f"未支持的指令 {kind}")
