"""Independent scan-level checks of the course FB and offline HMI. Times in ms."""
from collections import defaultdict
from pathlib import Path
import re
import json
import subprocess
import os

SCL = Path(__file__).with_name("reference.scl")

def expression(source):
    # This evaluator accepts only the operators and literal types used in this FB.
    assert re.fullmatch(r"[ #A-Za-z0-9_()+<>=-]+",source),source
    value=re.sub(r"BYTE#16#([\dA-F]+)",lambda m:str(int(m[1],16)),source)
    value=re.sub(r"T#(\d+)s",lambda m:str(int(m[1])*1000),value)
    value=re.sub(r"DINT#(\d+)",r"\1",value)
    value=value.replace(" AND "," & " if "BYTE#16#" in source else " and ")
    value=value.replace(" OR "," or ").replace("NOT ","not ").replace("TRUE","True").replace("FALSE","False")
    value=value.replace("<>","!=")
    value=re.sub(r"(?<![<>=!])=(?!=)","==",value)
    return re.sub(r"#([A-Za-z]\w*)",r"s['\1']",value)

def compile_course_fb(text):
    block=text.split("\nBEGIN",1)[1].split("END_FUNCTION_BLOCK",1)[0]
    program=["def scan(s,ton):"]
    indent=1
    frames=[]
    for raw in block.splitlines():
        line=raw.split("//")[0].strip()
        if not line: continue
        def emit(src, level=None):
            program.append("    "*(indent if level is None else level)+src)
        if line.startswith("IF "):
            assert line.endswith(" THEN"),line
            emit("if "+expression(line[3:-5])+":"); frames.append(["if",indent]);indent+=1
        elif line.startswith("ELSIF "):
            assert line.endswith(" THEN") and frames[-1][0]=="if",line
            emit("elif "+expression(line[6:-5])+":",frames[-1][1])
        elif line=="ELSE":
            emit("else:",frames[-1][1]);indent=frames[-1][1]+1
        elif line in ("END_IF;","END_CASE;"):
            context=frames.pop(); assert context[0]==("if" if line=="END_IF;" else "case")
            indent=context[1]
        elif line.startswith("CASE "):
            frames.append(["case",indent,expression(line[5:-3]),0])
        elif re.fullmatch(r"\d+:",line):
            context=frames[-1];assert context[0]=="case"
            emit(("if " if context[3]==0 else "elif ")+context[2]+" == "+line,context[1])
            indent=context[1]+1;context[3]+=1
        elif match:=re.fullmatch(r"#(\w+)\(IN := (.*), PT := (.*), ET => #(\w+)\);",line):
            emit(f"s['{match[4]}'] = ton('{match[1]}', {expression(match[2])}, {expression(match[3])})")
        else:
            match=re.fullmatch(r"#(\w+) := (.*);",line);assert match,line
            emit(f"s['{match[1]}'] = "+expression(match[2]))
    assert not frames
    defs={};exec(compile("\n".join(program),"<course_scl>","exec"),{"__builtins__":{}},defs)
    return defs["scan"]

# Expected transition edges are tabulated from the project instructions.
# At 36 s of pattern 4 the first output drops, 42..43 s is the dark interval.
EDGES={
    1:([0,2,4,6],[8,12,14,15],24),
    2:([0,2,4,6],[1,3,7,15],36),
    3:([0,3,6,9,12,15],[5,10,5,10,5,15],45),
    4:([0,2,4,6,36,38,40,42,43,45,47,49],[1,3,7,15,14,12,8,0,8,12,14,15],79)
}
def inputs(pattern):return {"Select"+str(i): i==pattern for i in range(1,5)}
def row(at,change,**expected):return [at,change,expected]
def traces():
    out={}
    for pat,(edges,masks,end) in EDGES.items():
        seq=[row(0,{"Permit":1,**inputs(pat)},Running=0)]
        for k,(edge,mask) in enumerate(zip(edges,masks)):
            if k:
                seq.append(row(1000*edge+9,{},Mask=masks[k-1],Stage=k))
            seq.append(row(1000*edge+10,{"StartPB":int(k==0)},Mask=mask,Stage=k+1,ActivePattern=pat,Running=1))
        seq.extend([row(end*1000+9,{},Mask=masks[-1],CompletedCycles=0),
                    row(end*1000+10,{},Running=0,Mask=0,Stage=0,CompletedCycles=1),
                    row(end*1000+11,{"StartPB":1},Running=1,Mask=masks[0],CycleET=0,CompletedCycles=0)])
        out[f"花样{pat}全部边界和紧接重启"]=seq
        start=[row(0,{"Permit":1,"Continuous":1,**inputs(pat)},Running=0),
               row(10,{"StartPB":1},Mask=masks[0]),row(20,{"StartPB":0},CycleET=10)]
        span=end*1000
        out[f"花样{pat}连续两周期"]=start+[
            row(10+span,{},CompletedCycles=1,Stage=1,Mask=masks[0],Running=1),
            row(20+span,{},CycleET=0,Stage=1),row(19+span*2,{},Running=1,CompletedCycles=1),
            row(20+span*2,{},Running=1,CompletedCycles=2,Stage=1,Mask=masks[0])]
    out["选择开关零位和冲突"]=[
        row(0,{"Permit":1},SelectionInvalid=1),
        row(5,{"StartPB":1,"Select2":1,"Select4":1},Running=0,SelectionInvalid=1),
        row(10,{"Select2":0},Running=0,SelectedPattern=4),row(15,{"StartPB":0},Running=0),
        row(20,{"StartPB":1},Running=1,Mask=1)]
    out["停止优先和启动防自复位"]=[
        row(0,{"Permit":1,"StartPB":1,**inputs(2)},Running=0),
        row(10,{"StartPB":0},Running=0),row(20,{"StopPB":1,"StartPB":1},Running=0),
        row(30,{"StopPB":0},Running=0),row(40,{"StartPB":0},Running=0),
        row(50,{"StartPB":1},Running=1),row(1000,{"Permit":0},Running=0,Mask=0),
        row(1100,{"Permit":1},Running=0),row(1110,{"StartPB":0},Running=0),
        row(1120,{"StartPB":1},Stage=1,Running=1,Mask=1)]
    out["连续运行边界采样新花样"]=[
        row(0,{"Permit":1,"Continuous":1,**inputs(1)},Running=0),
        row(10,{"StartPB":1},ActivePattern=1),row(20,{"StartPB":0},ActivePattern=1),
        row(9010,inputs(3),ActivePattern=1,SelectedPattern=3,Mask=15),
        row(24010,{},ActivePattern=3,Mask=5,CompletedCycles=1),row(24020,{},CycleET=0),
        row(27020,{},Mask=10),row(50000,{"Continuous":0},Running=1),
        row(69020,{},Running=0,Mask=0,CompletedCycles=2)]
    out["循环边界选择冲突和中途停车"]=[
        row(0,{"Permit":1,"Continuous":1,**inputs(4)},Running=0),
        row(10,{"StartPB":1},Running=1),
        row(42010,{"StartPB":0,"Select2":1},Running=1,Mask=0,Stage=8,SelectionInvalid=1),
        row(43010,{},Mask=8),row(79010,{},Running=0,CompletedCycles=1),
        row(79020,{"Select4":0,"StartPB":1},Running=1,ActivePattern=2),
        row(79990,{"StartPB":0,"StopPB":1},Running=0,Mask=0,CompletedCycles=0)]
    return out

