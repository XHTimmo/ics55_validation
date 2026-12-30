"""Independent open-loop, follower and rejection tests. Values use SI units in traces."""
import cmath
import itertools
import math


def cases(s,smoke):
    corners=[('tt',3.3,27)] if smoke else itertools.product(s['mos'],s['supply_V'],s['temp_C'])
    return [dict(mos=m,res=m if m in ('ff','ss') else 'tt',bjt='tt',vdd=v,temp=t,cl=load)
            for m,v,t in corners for load in s['load_pF']]


def fixture(s,c):
    # Independent copies. DC feedback is buffered and low-passed at 0.16 nHz.
    # AC differential drive is symmetric; supply and common-mode tests use 1 V.
    v,cl,b=c['vdd'],c['cl'],s['bias_V']
    lines=[f'.temp {c["temp"]}',f'Vdc rail 0 {v}',f'Vps noisy 0 {v} ac 1']
    for prefix,rail,plus,minus in [('d','rail',.5,-.5),('c','rail',1,1),('p','noisy',0,0)]:
        lines.extend([f'V{prefix}plus {prefix}p 0 {b} ac {plus}',
                      f'E{prefix}buf {prefix}b 0 {prefix}o 0 1',
                      f'R{prefix}dc {prefix}b {prefix}f 1g',f'C{prefix}dc {prefix}f 0 1',
                      f'V{prefix}minus {prefix}n {prefix}f 0 ac {minus}',
                      f'X{prefix} {rail} 0 {prefix}p {prefix}n {prefix}o {s["top"]}',
                      f'C{prefix}l {prefix}o 0 {cl}p'])
    # Use a separate supply monitor on the follower. No DUT internal probes.
    lo,hi=s['step_V']
    lines.extend([f'Vdd vdd 0 {v}',f'Vstep inp 0 pwl(0 {b} 3u {b} 3.01u {lo} 13u {lo} 13.01u {hi} 23u {hi} 23.01u {lo})',
                  f'Xfollow vdd 0 inp y y {s["top"]}',f'Cl y 0 {cl}p'])
    return '\n'.join(lines),[('ac dec 50 1 1G','gain.dat','v(do) v(co) v(po)'),
                            ('tran .01u 33u 0 .01u','wave.dat','v(inp) v(y) i(vdd) v(vdd)')]


def loop_metrics(points):
    if not points or points[0][1].real<=0 or abs(points[-1][1])>=1:
        raise ValueError('wrong gain sign or incomplete loop sweep')
    indices=[i for i in range(1,len(points)) if abs(points[i-1][1])>=1>abs(points[i][1])]
    if len(indices)!=1: raise ValueError('expected one falling unity crossing')
    n=indices[0]
    f0,z0=points[n-1]; f1,z1=points[n]
    ratio=math.log(abs(z0))/math.log(abs(z0/z1))
    angle=cmath.phase(points[0][1])+sum(cmath.phase(points[i][1]/points[i-1][1]) for i in range(1,n))
    pm=180+math.degrees(angle+ratio*cmath.phase(z1/z0))
    return dict(gain_dB=20*math.log10(abs(points[0][1])),unity_MHz=f0*(f1/f0)**ratio/1e6,pm_deg=pm)


def slew(rows,start,low,high):
    scaled=[(r[0],(r[2]-low)/(high-low)) for r in rows if start<=r[0]<start+10]
    def crossing(level):
        for (t0,y0),(t1,y1) in zip(scaled,scaled[1:]):
            if y0<=level<y1: return t0+(t1-t0)*(level-y0)/(y1-y0)
        raise ValueError('step crossing absent')
    bad=[t for t,y in scaled if abs(1-y)>.01]
    return .8*abs(high-low)/(crossing(.9)-crossing(.1)),max(bad,default=start)-start+.01


def measure(s,c,folder):
    from measurements import read,require,score,time_axis,window
    ac=read(folder/'gain.dat',7)
    require(len(ac)==451 and all(math.isclose(r[0],10**(i/50),rel_tol=1e-7) for i,r in enumerate(ac)),'frequency grid')
    points=[(r[0],complex(r[1],r[2])) for r in ac]
    multiple=sum(abs(a)>=1>abs(b) for (_,a),(_,b) in zip(points,points[1:]))>1
    # A measured multi-crossing response is a design failure. Never report a
    # single phase margin for it. Still check current and the transient traces.
    metrics={} if multiple else loop_metrics(points)
    _,a,b,x,y,u,v=ac[150]
    metrics.update(cmrr_1k_dB=20*math.log10(math.hypot(a,b)/math.hypot(x,y)),
                   psrr_1k_dB=20*math.log10(math.hypot(a,b)/math.hypot(u,v)))
    rows=time_axis(read(folder/'wave.dat',5),33,.01)
    require(all(abs(r[4]-c['vdd'])<1e-6 for r in rows),'wrong supply')
    low,high=s['step_V']
    initial=window(rows,1,2)
    steady=window(rows,11.5,12.5)+window(rows,21.5,22.5)+window(rows,31.5,32.5)
    rise,tr=slew(rows,13,low,high);fall,tf=slew(rows,23,high,low)
    metrics.update(iq_uA=max(-r[3]*1e6 for r in initial),offset_mV=(initial[-1][2]-s['bias_V'])*1000,
                   rise_V_us=rise,fall_V_us=fall,settle_us=max(tr,tf),
                   tracking_mV=max(abs(r[1]-r[2])*1000 for r in steady))
    issues=['multiple_unity_crossings'] if multiple else []
    return [dict(peak_V=max(r[2] for r in rows),**score(s,metrics,issues))]
