from pathlib import Path
import json,sys,traceback
from collections import defaultdict
from lad_reader import Block
def check(src,xml):
 p=json.loads(src.read_text('utf-8-sig'))
 fb=Block(xml/'控制逻辑.xml');ob=Block(xml/'主程序.xml')
 results=[];problems=[]
 for title,steps in p['cases']:
  m=defaultdict(int);g=defaultdict(int);tm={};now=0;scans=0
  def call(pins):
   for k in fb.members['Input']:m[k]=g[pins[k][1]]
   fb.scan(m,now,tm)
   for k in fb.members['Output']:g[pins[k][1]]=m[k]
  checks=[]
  for t,ins,expect in steps:
   assert set(ins)<=set(p['di']+p['wi']),set(ins)-set(p['di']+p['wi'])
   assert set(expect)<=set(p['types']),set(expect)-set(p['types'])
   g.update(ins)
   left=t
   while True:
    ob.scan(g,now,{},call);scans+=1
    if left<=0:break
    now+=min(left,10);left-=10
   actual={k:int(g[k] if k in p['wo']+p['do'] else m[k]) for k in expect}
   if actual!=expect:problems.append((title,now,expect,actual))
   checks.append(dict(时刻毫秒=now,输入变化=ins,预期=expect,实测=actual))
  results.append(dict(工况=title,扫描次数=scans,检查点=checks))
 return dict(通过=not problems,扫描次数=sum(x['扫描次数'] for x in results),工况记录=results,差异=problems)
if __name__=='__main__':
 base=Path(__file__).resolve().parent
 for x in sys.argv[1:] or ['.']:
  try:
   if x=='.':src=base;xml=base.parent/'原生回读'
   else:
    src=base/f'g/{int(x):02}';xml=Path((src/'path.txt').read_text('utf8'))/'原生回读' if (src/'path.txt').exists() else src
   result=check(src/'data.json',xml)
   print(x,result['通过'],result['扫描次数'],str(result['差异'])[:420])
   (src/'逐扫描复算.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
  except Exception:print(x,traceback.format_exc()[-350:])
