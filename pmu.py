"""Independent system audit of PMU raw outputs and replayed controls. No imports from PMU."""
import argparse
import csv
import json
import math
from pathlib import Path
from measurements import read, require, time_axis, window
from validate import ROOT, dump, digest, git

MODES={'modes':2,'loss':2,'brownout':2,'overload':2,'reverse':2,'nonmonotonic':1,'prebias':1}


def csv_data(dut,name):
    with (dut/'reports'/(name+'.csv')).open() as f: return list(csv.DictReader(f))


def check_state(events,controls):
    # Word[5] is reset_n, [4] isolation, [3] clock request, [7] pass gate.
    require(all(t1<t2 for (t1,_),(t2,_) in zip(controls,controls[1:])),'nonmonotonic control record')
    for ns,w in controls:
        if (w&64) and (w&128): raise ValueError('overlapping dump and pass gate')
        if w&32:
            require(w&128 and w&512 and w&1024 and w&2048,'release without complete power chain')
            if w&256: require(w&16 and not w&8,'low bias without isolation')
    for ns,bits in events:
        if bits&0x3f00==0x3f00 and not bits&0x60: continue
        # The asynchronous inhibit has to be visible at the very same event,
        # not at the next AON clock. The gate-level trace has 1 ns resolution.
        status=next((w for t,w in reversed(controls) if t<=ns),0)
        require(not status&32,f'fault ignored at {ns} ns')


def check_scenario(dut,row):
    name=row['scenario'];folder=dut/'build/closed'/name
    last=int(row['passes'])
    require(1<=last<8,'iteration limit')
    events=[];ctrl=[]
    for filename,target,base in [('events.txt',events,2),('control.txt',ctrl,16)]:
        p=folder/str(last)/filename
        require(digest(p)==digest(dut/'reports/events'/name/filename),'changed trace '+name)
        for line in p.read_text().splitlines():
            t,word=line.split();target.append((int(t),int(word,base)))
    check_state(events,ctrl)
    end=1100 if name=='modes' else 880
    wave=time_axis(read(folder/str(last-1)/'data',11),end,.2)
    active=[];index=0
    for r in wave:
        while index+1<len(ctrl) and ctrl[index+1][0]<=r[0]*1000: index+=1
        if ctrl[index][1]&32:
            active.append(r[6])
            require(r[1]>=2.99 and 1.14<=r[3]<=1.26 and r[7]>=r[1]*.55 and r[8]>=r[6]*.65,'unqualified supply')
    require(active and min(active)>=1.10 and max(active)<=1.30,'unsafe active core voltage')
    require(math.isclose(float(row['min_active_V']),min(active),abs_tol=1e-8),'different minimum voltage')
    releases=[b[0] for a,b in zip(ctrl,ctrl[1:]) if not a[1]&32 and b[1]&32]
    require(len(releases)==MODES[name] and ctrl[-1][1]&32,'wrong boot count '+name)
    if name=='modes':
        require({7,8,9,11}<={word>>16 for _,word in ctrl},'incomplete low power sequence')
        for a,b in [(335,355),(450,480)]:
            require(all(1.164<=r[6]<=1.236 for r in window(wave,a,b)),'retention voltage')
        require(max(r[6] for r in window(wave,670,690))<.1,'standby discharge')
    if name in ('reverse','prebias','overload'):
        require(any(w>>16==12 for t,w in ctrl),'fault not latched')
        require(not any(w&128 for t,w in ctrl if 351000<t<520000),'premature reconnection')
    return min(active)


def audit(dut):
    data=csv_data(dut,'cosim')
    require(len(data)==7 and {r['scenario'] for r in data}==set(MODES),'scenario coverage')
    minimum=min(check_scenario(dut,r) for r in data)
    reverse=csv_data(dut,'reverse')
    require(len(reverse)==18,'reverse coverage')
    for r in reverse:
        folder='_'.join(r[k] for k in ('corner','temp_C','avdd'))
        hold=window(time_axis(read(dut/'build/reverse'/folder/'data',5),100,.2),70,100)
        require(max(abs(x[1]-1.32) for x in hold)<.001 and max(abs(x[2]) for x in hold)<.1
                and max(x[3] for x in hold)<1e-6,'reverse prebias')
    for name,n in [('loss',9),('unprotected',3)]:
        samples=csv_data(dut,name);require(len(samples)==n,name+' coverage')
        for r in samples:
            folder='_'.join(r[k] for k in ('corner','fall_us','protected'))
            off=window(time_axis(read(dut/'build/loss_check'/folder/'data',6),500,.15),350,500)
            charge=sum(max(0,x[-1]+y[-1])*(y[0]-x[0])*500 for x,y in zip(off,off[1:]))
            require(math.isclose(charge,float(r['back_nC']),abs_tol=.001),'reverse charge')
            require((charge<1 if name=='loss' else charge>100),'invalid protection comparison')
    return dict(controls='PASS',scenarios=len(data),active_min_V=minimum,reverse_cases=len(reverse),
                supply_loss_cases=9,negative_controls=3,gate='BLOCKED',
                blockers=['AON monitors and clock are boundary assumptions','new switches and guard lack physical signoff',
                          'upstream BGR/PVD/LDO ERC reviews open'])


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--gate',action='store_true')
    parser.add_argument('--dut',type=Path,default=ROOT.parent/'ics55_pmu')
    args=parser.parse_args()
    out=ROOT/'runs/pmu';out.mkdir(exist_ok=True,parents=True)
    (out/'audit.json').unlink(missing_ok=True)
    result=dict(revision=git(args.dut,'rev-parse','HEAD'),**audit(args.dut))
    dump(out/'audit.json',result)
    print(json.dumps(result,indent=2))
    if args.gate and result['gate']!='PASS': raise SystemExit(1)
