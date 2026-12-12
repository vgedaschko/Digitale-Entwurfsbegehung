import re,sys
L=sys.argv[1]; lines=open(L,encoding='utf-8',errors='ignore').read().split('\n')
starts=[(i,l.split('PROFIL ')[1].strip()) for i,l in enumerate(lines) if 'LogPython: PROFIL ' in l]
res={}
for i,name in starts:
    d={}; pipe=None
    for l in lines[i+1:i+6000]:
        if 'LogPython: PROFIL ' in l: break
        m=re.search(r'(Graphics|Compute) pipeline (\d)',l)
        if m: pipe=m.group(1)[0]+m.group(2)
        if '┃' not in l: continue
        p=[x.strip() for x in l.split('┃')]
        if len(p)<5: continue
        m=re.search(r'([\d.]+) ms',p[2]); ev=p[3]
        if not m or not ev: continue
        depth=(len(l.split('┃')[3])-len(l.split('┃')[3].lstrip()))
        k=(pipe,ev)
        if k not in d: d[k]=(float(m.group(1)),depth)
    res[name]=d
names=[n for _,n in starts]
base=res[names[0]]
for n in names: print(n, 'root', [round(v[0],2) for k,v in res[n].items() if k[1]=='<root>'])
keys=sorted(base, key=lambda k:-base[k][0])
print('%-70s'%'pass', *['%9s'%n.split('__')[1][:9] for n in names])
for k in keys:
    vals=[res[n].get(k,(0,0))[0] for n in names]
    if max(vals)<0.15 or base[k][1]>22: continue
    print('%-70s'%(k[0]+' '+' '*(base[k][1]//3)+k[1][:55]), *['%9.2f'%v for v in vals])
