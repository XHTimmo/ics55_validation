"""Independent LDO fixture. All current readings include the PG circuit on VDD."""
from itertools import product
import math


def cases(s,smoke):
    groups=[('tt',3.3,27)] if smoke else product(s['mos'],s['supply_V'],s['temp_C'])
    return [dict(mos=m,vdd=v,temp=t,cap=cap,esr=esr) for m,v,t in groups
            for cap,esr in zip(s['cap_uF'],s['esr_ohm'],strict=True)]


def fixture(s,c,mode):
    v=c['vdd']
    lines=[f'.temp {c["temp"]}',f'Vref target 0 {s["reference_V"]}']
    if mode=='wave':
        # Demand load only after the no-load startup. Drop and reassert EN with
        # a switched bleed resistor to avoid forcing current into an unpowered rail.
        lines += [f'Vs av 0 {v}',f'Ven en 0 pwl(0 0 15u 0 17u {v} 340u {v} 342u 0)',
                  'Xd av 0 target en 0 y pg ics55_ldo','Cpg pg 0 100f',
                  f'Cesr cap 0 {c["cap"]}u',f'Resr y cap {c["esr"]}',
                  'Istep y 0 pwl(0 0 235u 0 235.5u 10m 285u 10m 285.5u 0)']
        tests=[('tran .12u 370u 0 .2u','wave.dat','v(av) v(y) v(pg) v(en) i(vs)')]
    elif mode=='dc':
        lines+=['Vrefload load 0 0',f'Vshort sc 0 {v}', 'Xsc sc 0 target sc 0 fault pgf ics55_ldo',
                'Vfault fault 0 0',f'Voff od 0 {v}','Xoff od 0 target 0 0 off pgd ics55_ldo']
        for n,low in [('n','0'),('l','vl')]:
            lines.extend([f'V{n} v{n} 0 {v}', f'X{n} v{n} 0 target v{n} {low} y{n} pg{n} ics55_ldo',
                          f'G{n} y{n} 0 load 0 '+('0.01' if n=='n' else '0.0001')])
        tests=[('dc Vrefload 0 1 .1','dc.dat','v(yn) v(yl) i(vn) i(vl) v(pgn) v(pgl) i(vfault) i(voff) v(pgd) v(pgf)')]
    elif mode=='psrr':
        lines.append(f'Vs av 0 {v} ac 1')
        probes=[]
        for j,(low,amps) in enumerate([(0,0),(0,10),(1,.1)]):
            lines.extend([f'X{j} av 0 target av {"av" if low else "0"} o{j} p{j} ics55_ldo',
                          f'R{j} o{j} c{j} {c["esr"]}',f'C{j} c{j} 0 {c["cap"]}u',f'I{j} o{j} 0 {amps}m'])
            probes.append(f'v(o{j})')
        tests=[('ac lin 1 1k 1k','psrr.dat',' '.join(probes))]
    else: raise ValueError(mode)
    return '\n'.join(lines),tests


def measure(s,c,folder):
    from measurements import read,require,time_axis,window,score,edges
    v=c['vdd']
    dc=read(folder/'dc.dat',11)
    require(len(dc)==11 and all(abs(i*.1-r[0])<1e-7 for i,r in enumerate(dc)),'load axis')
    psrr=read(folder/'psrr.dat',7)
    require(len(psrr)==1 and psrr[0][0]==1000,'PSRR axis')
    ripple=max(math.hypot(psrr[0][i],psrr[0][i+1]) for i in (1,3,5))
    require(ripple>0 and dc[0][3]<0,'zero excitation or supply current')
    rows=time_axis(read(folder/'wave.dat',6),370,.2)
    require(all(abs(r[1]-v)<1e-5 for r in rows),'supply mismatch')
    lo,hi=s['limits']['dc_min_V']
    last=max((i for i,r in enumerate(rows) if r[0]<230 and not lo<=r[2]<=hi),default=-1)
    startup=rows[last+1][0]-17
    values=[z for r in dc for z in r[1:3]]
    transient=[r[2] for r in window(rows,230,339)]
    steady=window(rows,273,284)+window(rows,326,339)
    pg=edges([(r[0],r[2],r[3]) for r in rows],v)
    issues=[]
    if [p[0] for p in pg]!=['+','-'] or not(15<pg[0][1]<217 and 340<pg[1][1]<350): issues.append('pg_sequence')
    if any(not lo<=r[2]<=hi for r in steady): issues.append('recovery')
    if any(abs(r[10])>0.1*v for r in dc): issues.append('short_pg')
    metrics=dict(dc_min_V=min(values),dc_max_V=max(values),iq_uA=-1e6*dc[0][3],low_ratio=dc[0][4]/dc[0][3],
                 pg_ratio=min(min(r[5],r[6]) for r in dc)/v,psrr_1k_dB=-20*math.log10(ripple),
                 startup_us=max(0,startup),load_min_V=min(transient),load_max_V=max(transient),
                 short_mA=1000*dc[0][7],disabled_uA=abs(dc[0][8])*1e6,pg_disabled_ratio=abs(dc[0][9])/v)
    return [score(s,metrics,issues)]
