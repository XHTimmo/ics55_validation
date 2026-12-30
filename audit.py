"""Read local first-party evidence without importing or running any IP verification code."""
import argparse
import csv
import json
import math
import sys
from pathlib import Path
import xml.etree.ElementTree as ET
from measurements import edges, read, require, score, time_axis
from validate import ROOT, IPS, digest, dump, spec, git

RC=('typ','cbest','cworst','rcbest','rcworst')


def physical(dut,ip):
    p=dut/'build/physical'
    meta=json.loads((dut/'reports/physical.json').read_text())
    require(digest(p/'core.gds')==meta['gds_sha256'],'GDS differs from release')
    require(digest(p/'core.spice')==digest(dut/'views'/f'ics55_{ip}.sp')==
            meta.get('schematic_sha256',meta.get('netlist_sha256')),'layout schematic mismatch')
    for name,number in [('drc',629),('ant',28)]:
        require(f'{number} rules executed, 0 failed' in (p/(name+'.log')).read_text(),name+' incomplete')
        require(not ET.parse(p/(name+'.lyrdb')).findall('.//item'),name+' markers')
    require('Congratulations! Netlists match' in (p/'lvs.log').read_text(),'LVS mismatch')
    erc=ET.parse(p/'lvs.erc.lyrdb').findall('.//item')
    categories=[r.findtext('category') for r in erc]
    require(len(erc)==meta.get('erc',meta.get('erc_nTap_to_ground')),'changed ERC count')
    return dict(gds=meta['gds_sha256'],erc=len(erc),categories=sorted(set(categories)),
                status='BLOCKED' if erc else 'PASS')


def index(dut,name,keys,expected):
    with (dut/'reports'/(name+'.csv')).open() as f: rows=list(csv.DictReader(f))
    data={tuple(r[k] for k in keys):r for r in rows}
    require(len(rows)==len(data) and set(data)==set(expected),name+' missing, extra or duplicate row')
    require(all(r['failures']=='' for r in rows),name+' nonempty failure field')
    return data


def match(row,**measured):
    for key,value in measured.items():
        require(math.isclose(float(row[key]),value,rel_tol=1e-7,abs_tol=1e-7),f'{key} does not match waveform')


def bgr(dut,s):
    for first,name in [(1,'mc'),(1001,'mc_1001')]:
        reports=index(dut,name,['seed'],[(str(i),) for i in range(first,first+128)])
        for (seed,),row in reports.items():
            p=dut/'build/mc'/seed
            data=read(p/'trim/data',8)
            require([r[0] for r in data]==list(range(32)),'trim coverage')
            code=min(range(32),key=lambda n:abs(data[n][2]-1.2))
            step=min(1000*(b[2]-a[2]) for a,b in zip(data,data[1:]))
            require(step>0,'nonmonotonic trim')
            match(row,code=code,calibrated=data[code][2],min_step_mV=step)
            pins=' '.join('rail' if code&(1<<i) else '0' for i in range(5))
            require(f'Xd rail 0 ref {pins} ics55_bgr' in (p/'temp/test.cir').read_text(),'trim changed')
            thermal(p/'temp/data',8,3.3,row,s)
    data=index(dut,'post',['rc','vdd'],[(rc,v) for rc in RC for v in ('3','3.3','3.6')])
    for (rc,v),row in data.items(): thermal(dut/'build/post'/rc/v/'data',4,float(v),row,s)
    return dict(mc_samples=256,post_sweeps=15)


def thermal(path,width,vdd,row,s):
    rows=read(path,width)
    require([r[0] for r in rows]==list(range(-40,126,5)) and all(abs(r[1]-vdd)<1e-6 for r in rows),'temperature/supply')
    vs=[r[2] for r in rows]; iq=max(-r[3]*1e6 for r in rows)
    tc=1e6*(max(vs)-min(vs))/(165*s['nominal_V'])
    match(row,vmin=min(vs),vmax=max(vs),tc_ppm=tc,iq_uA=iq)
    require(not score(s,dict(output_V=max(vs,key=lambda x:abs(x-1.2)),tc_ppm_C=tc,iq_uA=iq))['failures'],'thermal limit')


def cmp(dut,s):
    for mode,keys,cases in [('mc',['seed'],[(str(i),) for i in range(1,129)]),
                           ('post',['rc','hys'],[(k,h) for k in RC for h in ('0','1')])]:
        for key,row in index(dut,mode,keys,cases).items():
            rows=time_axis(read(dut/'build'/mode/'_'.join(key)/'data',4),880,.8)
            events=[e for e in edges(rows,3.3) if e[1]>=5]
            require(''.join(e[0] for e in events)=='+-+-+-+','comparator chatter')
            a,b=[(r[2]-1)*1e3 for r in events[:2]]
            delay=max((e[1]-t-.005)*1000 for e,t in zip(events[2:5],(830,840,850)))
            match(row,rise_mV=a,fall_mV=b,delay_ns=delay,offset_mV=(a+b)/2,window_mV=a-b)
            metric='on_window_mV' if row['hys']=='1' else 'off_window_mV'
            require(not score(s,{'midpoint_mV':(a+b)/2,metric:a-b,'delay_ns':delay})['failures'],'CMP limit')
    return dict(mc_samples=128,post_sweeps=10)


def pvd(dut,s):
    for mode,keys,groups in [('mc',['seed'],[(str(i),) for i in range(1,65)]),('post',['rc'],[(k,) for k in RC]),
          ('chain',['rc','corner','vdd','temp_C','top_skew'],[(k,*point) for k in ('sch',*RC) for point in
            [('tt_tt_tt','3.3','27','0'),('ss_ss_ss','3','-40','0.001'),('ff_ff_ff','3.6','125','-0.001')]])]:
        reports=index(dut,mode,[*keys,'pls'],[(*g,str(i)) for g in groups for i in range(8)])
        for g in groups:
            v=float(g[2]) if mode=='chain' else 3.3
            points=time_axis(read(dut/'build'/mode/'_'.join(g)/'data',6),7930 if mode=='chain' else 7790,2)
            events=edges(points,v)
            require(''.join(e[0] for e in events)=='+-'*8,'PVD chatter '+str(g))
            for i in range(8):
                a,b=events[2*i][2],events[2*i+1][2]
                err=dict(up_error_mV=1000*(a-s['up_V'][i]),down_error_mV=1000*(b-s['down_V'][i]),hysteresis_mV=1000*(a-b))
                match(reports[(*g,str(i))],rise_V=a,fall_V=b,rise_error_mV=err['up_error_mV'],fall_error_mV=err['down_error_mV'])
                require(not score(s,err)['failures'],'PVD limit')
    return dict(mc_samples=64,post_sweeps=40,chain_pairs=144)


def check_ota(dut,s):
    from ota import loop_metrics
    for mode,first,count in [('mc',1,128),('post',0,15)]:
        reports=index(dut,mode,['index'],[(str(n),) for n in range(first,first+count)])
        for (n,),row in reports.items():
            folder=dut/'build'/mode/n
            if mode=='post':
                require((row['rc'],int(row['cl_pF']))==(RC[int(n)%5],(1,5,10)[int(n)//5]),'RC/CL coverage')
            data=read(folder/'loop.dat',5)
            require(len(data)==361 and all(math.isclose(r[0],10**(i/40),rel_tol=1e-7)
                                          for i,r in enumerate(data)),'OTA AC grid')
            require(all(complex(x,y)!=0 for _,_,_,x,y in data),'zero feedback response')
            ac=loop_metrics([(f,-complex(a,b)/complex(x,y)) for f,a,b,x,y in data])
            wave=time_axis(read(folder/'step.dat',4),32,.02)
            vals=dict(**ac,offset_mV=1000*(wave[0][1]-wave[0][3]),iq_uA=-1e6*wave[0][2])
            match(row,**vals,end_error_mV=abs(wave[-1][1]-.8)*1000)
            require(not score(s,dict(**vals,tracking_mV=abs(wave[-1][1]-.8)*1000))['failures'],'OTA limit')
    return dict(mc_samples=128,post_sweeps=15)


def check_ldo(dut,s):
    from ota import loop_metrics
    from itertools import product
    for name,keys,expected in [('mc',['seed'],[(str(n),) for n in range(1,129)]),
                               ('post',['rc','vdd','low'],list(product(RC,['3','3.3','3.6'],['0','1'])))]:
        for key,r in index(dut,name,keys,expected).items():
            case=key[0] if name=='mc' else f'{key[0]}_tt_{key[1]}_27_{key[2]}'
            raw=read(dut/'build'/name/case/'data',5)
            limit=.0001 if name=='post' and key[-1]=='1' else .01
            require(len(raw)==11 and all(abs(x[0]-j*limit/10)<1e-10 for j,x in enumerate(raw)),'LDO load grid')
            v=[x[1] for x in raw];pg=min(x[3] for x in raw)
            match(r,vmin=min(v),vmax=max(v),iq0_uA=-raw[0][2]*1e6,pg_min_V=pg)
            metrics=dict(dc_min_V=min(v),dc_max_V=max(v),iq_uA=-raw[0][2]*1e6,
                         pg_ratio=pg/(3.3 if name=='mc' else float(key[1])))
            require(not score(s,metrics)['failures'],'LDO voltage or PG')
    loads=[(0,0),(0,.01),(0,.1),(0,1),(0,5),(0,10),(1,0),(1,.1)]
    cases=list(product(s['mos'],s['supply_V'],s['temp_C'],loads,s['cap_uF'],s['esr_ohm']))
    reports=index(dut,'loop',['index'],[(str(i),) for i in range(len(cases))])
    for i,(corner,v,t,(lp,load),cap,esr) in enumerate(cases):
        r=reports[str(i),]
        require(r['corner']==corner,'MOS corner')
        match(r,vdd=v,temp_C=t,low=lp,load_mA=load,cap_uF=cap,esr_ohm=esr)
        data=read(dut/'build/loop'/str(i)/'data',5)
        require(len(data)==501 and all(math.isclose(x[0],10**(n/50-1),rel_tol=1e-7)
                and complex(x[3],x[4])!=0 for n,x in enumerate(data)),'LDO AC grid')
        loop=loop_metrics([(f,-complex(a,b)/complex(x,y)) for f,a,b,x,y in data])
        match(r,pm_deg=loop['pm_deg'],unity_Hz=loop['unity_MHz']*1e6)
        require(55<=loop['pm_deg']<180,'LDO stability')
    return dict(mc_samples=128,post_sweeps=30,loop_sweeps=len(cases))


def audit(workspace,ip):
    dut=workspace/('ics55_'+ip)
    result={}
    for key,fn in [('waveforms',lambda:dict(status='PASS',**{'cmp':cmp,'pvd':pvd,'bgr':bgr,'ota':check_ota,'ldo':check_ldo}[ip](dut,spec(ip)))),
                   ('physical',lambda:physical(dut,ip))]:
        try: result[key]=fn()
        except (ValueError,OSError,ET.ParseError,KeyError) as e:
            result[key]=dict(status='BLOCKED' if isinstance(e,FileNotFoundError) else 'ERROR',reason=str(e))
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--workspace',type=Path,default=ROOT.parent)
    parser.add_argument('--ip',choices=(*IPS,'all'),default='all')
    args=parser.parse_args()
    status=0
    for ip in IPS if args.ip=='all' else (args.ip,):
        result=audit(args.workspace,ip)
        target=ROOT/'runs'/ip
        target.mkdir(parents=True,exist_ok=True)
        dut=args.workspace/('ics55_'+ip)
        dump(target/'audit.json',dict(ip=ip,dut_revision=git(dut,'rev-parse','HEAD'),
                                      audit_sha256=digest(Path(__file__)),checks=result))
        print(ip,result,flush=True)
        if any(part['status']!='PASS' for part in result.values()): status=2
    sys.exit(status)
