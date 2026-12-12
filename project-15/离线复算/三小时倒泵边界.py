"""在本题的离线复算目录执行。仅在时钟跳转的指定采样时刻扫描，不计入逐扫次数。"""
from collections import defaultdict
from pathlib import Path
from hashlib import sha256
import json
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
if len(sys.argv)>2:
    sys.path.insert(0, sys.argv[2])
from lad_reader import Block

root = Path(sys.argv[1]) if len(sys.argv)>1 else here.parent/'原生回读'
fb = Block(root/'控制逻辑.xml')
ob = Block(root/'主程序.xml')
m = defaultdict(int)
g = defaultdict(int)
tm = {}
def call(pins):
    for k in fb.members['Input']:
        m[k] = g[pins[k][1]]
    fb.scan(m, stamp, tm)
    for k in fb.members['Output']:
        g[pins[k][1]] = m[k]

res = []
g['生活启动'] = 1
for stamp, wanted in [(0,1),(10799990,1),(10800000,2),(10800010,2),(10800020,2),
                      (21600010,2),(21600020,3),(21600030,3),(21600040,3),(32400040,1)]:
    ob.scan(g, stamp, {}, call)
    actual = [int(g[a+'泵启动']) for a in '一二三']
    assert actual == [int(i==wanted) for i in (1,2,3)], (stamp, actual, wanted)
    res.append({'毫秒':stamp,'预期泵号':wanted,'实际三路启动':actual})
print(json.dumps({'核对':'不间断单泵运行，在时间边界跳时采样','通过':True,
                  '输入文件SHA256':{n:sha256((root/n).read_bytes()).hexdigest() for n in ['控制逻辑.xml','主程序.xml']},
                  '测点':res}, ensure_ascii=False,indent=2))
