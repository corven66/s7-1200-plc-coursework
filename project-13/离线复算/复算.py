"""执行从博途归档读回的 OB1 与 FB1，在每次扫描之后检查物理输出及反馈。"""
import argparse
import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path
from lad_reader import Block, xml


def sequence():
    center = []
    value = 0
    for j in range(8):
        value |= 1 << j
        center.extend([value] * (10 if j == 7 else 1))
    for j in reversed(range(8)):
        value &= ~(1 << j)
        center.extend([value] * (2 if j == 0 else 1))
    for j in reversed(range(8)):
        value |= 1 << j
        center.extend([value] * (20 if j == 0 else 1))
    for j in range(8):
        value &= ~(1 << j)
        center.extend([value] * (2 if j == 7 else 1))
    edge = [1,2,4,8,16,32] * 3 + [32,16,8,4,2,1] * 3
    assert len(center)==62 and len(edge)==36
    return center,edge


class Bench:
    def __init__(self, directory):
        files=sorted(directory.rglob("*.xml"))
        self.tag={}
        self.hashes={}
        blocks={}
        for file in files:
            root=xml(file)
            for t in root.iter("SW.Tags.PlcTag"):
                addr=t.findtext("AttributeList/LogicalAddress")
                self.tag[addr]=t.findtext("AttributeList/Name")
            for typ in ("OB","FB"):
                if root.find("SW.Blocks."+typ) is not None:
                    assert typ not in blocks,"请提供单份最终回读"
                    blocks[typ]=Block(file)
                    self.hashes[typ]=hashlib.sha256(file.read_bytes()).hexdigest()
        self.ob,self.fb=blocks["OB"],blocks["FB"]
        self.global_mem=defaultdict(int);self.local=defaultdict(int);self.timers={}
        self.time=0;self.scans=0
        self.center,self.edge=sequence()
    def cycle(self, dt=10, writes=None):
        self.time+=dt
        for addr,v in (writes or {}).items():self.global_mem[self.tag[addr]]=v
        def call(bind):
            for k in self.fb.members["Input"]:self.local[k]=self.global_mem[bind[k][1]]
            self.fb.scan(self.local,self.time,self.timers)
            for k in self.fb.members["Output"]:self.global_mem[bind[k][1]]=self.local[k]
        self.ob.scan(self.global_mem,self.time,{},call)
        self.scans+=1
    def expect(self, sec=None):
        def read(a):return self.global_mem[self.tag[a]]
        q0=sum(int(read(f"%Q0.{k}"))<<k for k in range(8))
        q8=sum(int(read(f"%Q8.{k}"))<<k for k in range(6))
        got=(bool(read("%M21.0")),read("%MW22"),read("%MW24"),q0,q8)
        expected=(False,0,0,0,0) if sec is None else (True,sec%62,sec%36,self.center[sec%62],self.edge[sec%36])
        assert got==expected,(self.scans,self.time,got,expected)


def tests(folder):
    b=Bench(folder)
    b.cycle();b.expect()
    b.cycle(writes={"%I0.0":1});b.expect(0)
    b.cycle(writes={"%I0.0":0});b.expect(0)
    # One full joint period: every position of both independently wrapping sequences.
    for t in range(1,1117):
        b.cycle(writes={"%I0.3":1});b.expect(t)
        b.cycle(27);b.expect(t)
        b.cycle(writes={"%I0.3":0});b.expect(t)
    b.cycle(writes={"%I0.1":1,"%I0.0":1,"%I0.3":1});b.expect()
    b.cycle(writes={"%I0.1":0});b.expect()
    b.cycle(writes={"%I0.0":0,"%I0.3":0,"%I0.2":1});b.expect()
    b.cycle(writes={"%I0.0":1});start=b.time;b.expect(0)
    rng=random.Random(1314)
    while b.time-start<1116000:
        b.cycle(rng.randint(40,211),{"%I0.0":0});b.expect((b.time-start)//1000)
    sec=(b.time-start)//1000
    b.cycle(writes={"%I0.2":0});b.expect(sec)
    b.cycle(150);b.expect(sec)
    b.cycle(writes={"%I0.3":1});sec+=1;b.expect(sec)
    b.cycle(writes={"%M20.4":1,"%M20.3":1});b.expect(sec)
    b.cycle(writes={"%M20.3":0,"%I0.3":0});b.expect(sec)
    b.cycle(writes={"%M20.3":1});sec+=1;b.expect(sec)
    b.cycle(writes={"%I0.1":1});b.expect()
    b.cycle(writes={"%I0.1":0,"%M20.3":0});b.expect()
    b.cycle(writes={"%I0.0":1});b.expect()
    b.cycle(writes={"%M20.0":1,"%M20.2":1});b.expect(0)
    b.cycle(999,{"%M20.0":0});b.expect(0)
    b.cycle(1);b.expect(1)
    b.cycle(writes={"%M20.1":1});b.expect()
    return {"通过":True,"逐扫描核对次数":b.scans,"中心周期秒":62,"边框周期秒":36,
            "联合周期秒":1116,"每次核对":"8个中心输出、6个外围组输出、运行标志、两个时刻反馈",
            "覆盖":["单步完整联合周期","按住单步不重复","连续抖动扫描覆盖完整联合周期","停止优先及重启","模式切换","换源防假沿","现场、面板停止","999/1000 ms边界"],
            "回读块SHA256":b.hashes,"环境":"Python 离线解释原生 LAD 线网和模拟 TON 时间"}


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder",nargs="?",type=Path,default=Path(__file__).resolve().parents[1]/"验证"/"原生回读")
    cli.add_argument("--save",type=Path)
    args=cli.parse_args();result=tests(args.folder)
    report=json.dumps(result,ensure_ascii=False,indent=2)
    if args.save:args.save.write_text(report,encoding="utf-8-sig")
    print(report)
