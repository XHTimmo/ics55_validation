"""Independent ngspice fixtures. No imports from DUT repositories."""
import itertools
import re


def plan(s, smoke):
    if s['id']=='ldo':
        from ldo import cases
        return cases(s,smoke)
    if s['id']=='ota':
        from ota import cases
        return cases(s,smoke)
    if s['id']=='bgr':
        groups=[('tt','tt','tt')] if smoke else itertools.product(s['mos'],s['passive'],s['passive'])
        return [dict(mos=m,bjt=b,res=r) for m,b,r in groups]
    groups=[('tt',3.3,27)] if smoke else itertools.product(s['mos'],s['supply_V'],s['temp_C'])
    extra=[{}]
    if s['id']=='cmp':
        extra=[dict(cm=cm,hys=h) for cm,h in itertools.product([1] if smoke else s['cm_V'],s['hys'])]
    return [dict(mos=m,vdd=v,temp=t,**x) for m,v,t in groups for x in extra]


def conditioned_mom(lib):
    # Same numerical conditioning as ICS55 BGR's Apache-2.0 sim.py, applied
    # locally to the supplied model. No copy of the model is distributed.
    src=(lib.parent/'mom/mom.ckt').read_text()
    body=src[src.index('.subckt mom_3t'):src.index('.ends mom_3t')]
    def rescale(m):
        tag,a,b,expr=m.groups()
        return (f'E{tag} state{tag} 0 {b} {a} 1\nC{tag} state{tag} 0 1p\n'
                f'B{tag} {a} {b} I={{i(E{tag})*1e12*({expr})}}')
    body,n=re.subn(r"(?m)^c(\w+) (\w+) (\w+) '([^']+)'",rescale,body)
    if n!=3: raise ValueError('unsupported MOM library')
    return (body+'.ends mom_3t\n').replace('mom_3t','validation_mom')


def preamble(lib,netlist,case):
    m=case['mos']
    r=case.get('res',m if m in ('ss','ff','tt') else 'tt')
    sections=[m+'_mos',r+'_res']
    if 'bjt' in case: sections.extend([case['bjt']+'_bjt',r+'_mom'])
    header=['Independent ICS55 verification']+[f".lib '{lib}' {name}" for name in sections]
    if 'bjt' in case: header.append(conditioned_mom(lib))
    header.extend([netlist.replace('mom_3t','validation_mom'),'.options reltol=1e-5 abstol=1e-13 method=gear'])
    return '\n'.join(header)+'\n'


def fixture(s,c,trim=None,mode='main'):
    """Return circuit and list of (analysis, filename, probes)."""
    if s['id']=='ldo':
        from ldo import fixture as ldo_fixture
        return ldo_fixture(s,c,mode)
    if s['id']=='bgr': return bgr(s,trim,mode)
    if s['id']=='ota':
        from ota import fixture as ota_fixture
        return ota_fixture(s,c)
    v=c['vdd']
    lines=[f'.temp {c["temp"]}', f'Vs rail 0 {v}',f'Cout q 0 {s["load_pF"]}p']
    if s['id']=='cmp':
        cm=c['cm']; step=s['step_mV']/1000
        low,high=cm-.020,cm+.020
        span=40/s['ramp_mV_us']
        if span!=400: raise ValueError('fixture timing requires 400 us sweep')
        lines.extend([f'Vref ref 0 {cm}',
            f'Vsig stim 0 pwl(0 {low} 20u {low} 420u {high} 440u {high} 840u {low}',
            f'+ 850u {cm-step} 860u {cm-step} 860.01u {cm+step} 880u {cm+step} 880.01u {cm-step}',
            f'+ 900u {cm-step} 900.01u {cm+step})',
            f'Ven en 0 pwl(0 0 2u 0 2.1u {v} 920u {v} 920.1u 0 940u 0 940.1u {v})',
            f'Xd rail 0 stim ref en {"rail" if c["hys"] else "0"} q {s["top"]}'])
        stop,dt=960,.5
    else:
        a,b=s['divider_ohm']
        lines.extend([f'Vref ref 0 {s["reference_V"]}',f'R1 stim sense {a}',f'R2 sense 0 {b}',
                      'Xd rail 0 ref sense en q '+' '.join(f's{i}' for i in range(8))+' '+s['top']])
        def pwl(net,pts):
            return f'V{net} {net} 0 pwl('+' '.join(f'{t}u {x}' for t,x in pts)+')'
        sig=[]; en=[]
        for k,i in enumerate(ORDER):
            base=k*1000; center=(s['up_V'][i]+s['down_V'][i])/2
            delta=.21*s['ramp_mV_us']
            lo,hi=center-delta,center+delta
            sig.extend([(base,lo),(base+60,lo),(base+480,hi),(base+500,hi),(base+920,lo),(base+960,lo)])
            en.extend([(base+20,0),(base+21,v),(base+945,v),(base+946,0)])
            lines.append(pwl(f's{i}',[(base+5,0),(base+6,v),(base+951,v),(base+952,0)]))
        lines.extend([pwl('stim',sig),pwl('en',en)])
        stop,dt=8000,2
    return '\n'.join(lines),[(f'tran {dt}u {stop}u 0 {dt}u','wave.dat','v(stim) v(q) i(vs) v(rail) v(en)')]


# Nonsequential order exercises changes on multiple select bits.
ORDER=(7,0,5,2,6,1,4,3)


def bgr(s,trim,mode):
    cal=s['trim']; v=cal['voltage_V']; temp=cal['temp_C']
    lines=[f'.temp {temp}', f'Cl ref 0 {s["load_pF"]}p']
    vectors='v(ref) i(vs) v(rail)'
    if trim is None:
        lines.extend([f'Vs rail 0 {v}','Vcode code 0 0'])
        for bit in range(5):
            lines.append(f'B{bit} t{bit} 0 v=v(rail)*(floor(v(code)/{2**bit})-2*floor(v(code)/{2**(bit+1)}))')
        pins='t0 t1 t2 t3 t4'
        tests=[(f'dc Vcode 0 {cal["codes"]-1} 1','trim.dat',vectors)]
    else:
        pins=' '.join('rail' if trim&(1<<i) else '0' for i in range(5))
        if mode=='start':
            lines.append(f'Vs rail 0 pwl(0 0 {s["ramp_us"]}u {v})')
            tests=[('tran .1u 140u 0 .1u','start.dat',vectors)]
        elif mode=='ac':
            lines.append(f'Vs rail 0 {v} ac 1')
            tests=[('ac lin 1 1k 1k','ac.dat','v(ref)')]
        else:
            lines.append(f'Vs rail 0 {float(mode)}')
            low,high,step=s['thermal_C']
            tests=[(f'dc temp {low} {high} {step}',f'{mode}.dat',vectors)]
    lines.append(f'Xd rail 0 ref {pins} {s["top"]}')
    return '\n'.join(lines),tests


def render(header,s,c,trim=None,mode='main'):
    body,tests=fixture(s,c,trim,mode)
    lines=[header,body,'.control','set wr_singlescale','set numdgt=14']
    for analysis,name,probes in tests:
        lines.extend([analysis,f'wrdata {name} {probes}'])
    return '\n'.join(lines+['quit','.endc','.end',''])
