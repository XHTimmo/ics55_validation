"""Waveform checks and scoring. Axes are validated before any limits are applied."""
import math
from benches import ORDER


def require(ok,message):
    if not ok: raise ValueError(message)


def read(path,width):
    rows=[]
    with path.open() as stream:
        for i,line in enumerate(stream,1):
            row=tuple(map(float,line.split()))
            require(len(row)==width and all(map(math.isfinite,row)),f'{path.name}:{i} invalid sample')
            rows.append(row)
    require(rows,f'{path.name} empty')
    return rows


def time_axis(rows,stop,max_step):
    points=[(r[0]*1e6,*r[1:]) for r in rows]
    require(abs(points[0][0])<1e-6 and abs(points[-1][0]-stop)<1e-5,'truncated time axis')
    require(all(0<b[0]-a[0]<=max_step+1e-5 for a,b in zip(points,points[1:])), 'time axis reversed or missing samples')
    return points


def edges(rows,vdd):
    result=[]
    for a,b in zip(rows,rows[1:]):
        if (a[2]<vdd/2)==(b[2]<vdd/2): continue
        ratio=(vdd*.5-a[2])/(b[2]-a[2])
        result.append(('+' if b[2]>a[2] else '-',a[0]+ratio*(b[0]-a[0]),a[1]+ratio*(b[1]-a[1])))
    return result


def score(s,values,issues=()):
    failed=list(issues)
    margins={}
    for key,val in values.items():
        require(math.isfinite(val),key+' nonfinite')
        lo,hi=s['limits'][key]
        margin=min(val-lo if lo is not None else math.inf,hi-val if hi is not None else math.inf)
        margins[key]=margin
        if margin<0: failed.append(key)
    return dict(status='FAIL' if failed else 'PASS',failures=failed,metrics=values,margin=margins)


def window(rows,a,b):
    samples=[r for r in rows if a<=r[0]<=b]
    require(samples,f'empty measurement window {a}..{b}')
    return samples


def comparator(s,c,rows):
    v=c['vdd']; cm=c['cm']
    require(all(abs(r[4]-v)<1e-5 for r in rows),'incorrect supply')
    events=[e for e in edges(rows,v) if e[1]>=10]
    if ''.join(e[0] for e in events)!='+-+-+-+':
        return [score(s,{},[f'unexpected edges ({len(events)})'])]
    require(all(a<=e[1]<=b for (a,b),e in zip([(20,420),(440,840),(860,870),(880,890),(900,910),(920,930),(940,950)],events)), 'crossing outside stimulus')
    rise,fall=[(e[2]-cm)*1000 for e in events[:2]]
    currents=window(rows,12,18)+window(rows,430,438)
    off=window(rows,935,939)
    require(all(r[5]<.1*v for r in off) and all(r[5]>.9*v for r in currents),'enable timing')
    vals={'midpoint_mV':(rise+fall)/2,('on_window_mV' if c['hys'] else 'off_window_mV'):rise-fall,
          'iq_uA':max(-r[3]*1e6 for r in currents),'disabled_nA':max(abs(r[3])*1e9 for r in off),
          'disabled_ratio':max(abs(r[2])/v for r in off),
          'delay_ns':max((e[1]-start-.005)*1000 for e,start in zip(events[2:5],(860,880,900)))}
    return [score(s,vals,[] if rows[-1][2]>.9*v else ['recovery'])]


def pvd(s,c,rows):
    v=c['vdd']; result=[]
    require(all(abs(r[4]-v)<1e-5 for r in rows),'incorrect supply')
    events=edges(rows,v)
    for k,i in enumerate(ORDER):
        base=k*1000
        pair=[e for e in events if base+30<=e[1]<base+944]
        off=window(rows,base+965,base+995)
        on=window(rows,base+485,base+495)
        require(all(r[5]<.1*v for r in off) and all(r[5]>.9*v for r in on),'enable timing')
        vals={'disabled_ratio':max(abs(r[2])/v for r in off),'iq_uA':max(-r[3]*1e6 for r in on)}
        issues=[]
        if [p[0] for p in pair]!=['+','-'] or not (base+60<=pair[0][1]<=base+480 and base+500<=pair[1][1]<=base+920):
            issues.append(f'unexpected crossings ({len(pair)})')
        else:
            up,down=pair[0][2],pair[1][2]
            vals.update(up_error_mV=1000*(up-s['up_V'][i]),down_error_mV=1000*(down-s['down_V'][i]),
                        hysteresis_mV=1000*(up-down))
        result.append(dict(pls=i,**score(s,vals,issues)))
    return result


def calibrate(s,folder):
    rows=read(folder/'trim.dat',4)
    require([r[0] for r in rows]==list(range(s['trim']['codes'])),'incomplete trim sweep')
    require(all(abs(r[3]-s['trim']['voltage_V'])<1e-5 for r in rows),'trim supply')
    code=min(range(len(rows)),key=lambda n:abs(rows[n][1]-s['nominal_V']))
    return code,min(1000*(b[1]-a[1]) for a,b in zip(rows,rows[1:]))


def bandgap(s,folder):
    code,step=calibrate(s,folder)
    low,high,inc=s['thermal_C']; vs=s['supply_V']; results=[]; sweeps=[]
    for supply in vs:
        rows=read(folder/f'{supply}.dat',4)
        require([r[0] for r in rows]==list(range(low,high+1,inc)), 'thermal coverage')
        require(all(abs(r[3]-supply)<1e-5 for r in rows),'thermal supply')
        out=[r[1] for r in rows]; sweeps.append(out)
        worst=max(out,key=lambda x:abs(x-s['nominal_V']))
        vals=dict(output_V=worst,tc_ppm_C=(max(out)-min(out))*1e6/(high-low)/s['nominal_V'],
                  iq_uA=max(-r[2]*1e6 for r in rows))
        results.append(dict(supply_V=supply,trim=code,min_V=min(out),max_V=max(out),**score(s,vals)))
    line=max(abs(b-a)*1000/(vs[i+1]-vs[i]) for i in range(len(vs)-1) for a,b in zip(sweeps[i],sweeps[i+1]))
    ac=read(folder/'ac.dat',3)
    require(len(ac)==1 and ac[0][0]==1000,'AC frequency')
    rejection=-20*math.log10(math.hypot(*ac[0][1:]))
    start=time_axis(read(folder/'start.dat',4),140,.1)
    ramp=s['ramp_us']; target=s['trim']['voltage_V']
    require(all(abs(r[3]-target*min(1,r[0]/ramp))<1e-4 for r in start),'startup supply')
    lo,hi=s['limits']['output_V']
    last=max((i for i,r in enumerate(start) if not lo<=r[1]<=hi),default=-1)
    settled=start[min(last+1,len(start)-1)][0]
    result=score(s,dict(trim_step_mV=step,line_mV_V=line,psrr_1k_dB=rejection,settling_us=max(0,settled-ramp)))
    results.append(dict(trim=code,peak_V=max(r[1] for r in start),**result))
    return results


def measure(s,c,folder):
    if s['id']=='ldo':
        from ldo import measure as ldo_metrics
        return ldo_metrics(s,c,folder)
    if s['id']=='bgr': return bandgap(s,folder)
    if s['id']=='ota':
        from ota import measure as ota_metrics
        return ota_metrics(s,c,folder)
    is_cmp=s['id']=='cmp'
    rows=time_axis(read(folder/'wave.dat',6),960 if is_cmp else 8000,.5 if is_cmp else 2)
    return (comparator if is_cmp else pvd)(s,c,rows)
