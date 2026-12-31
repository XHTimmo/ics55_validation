"""Independent hardware-loop audit. Read DUT evidence; never import its analyzers."""
import argparse
import csv
import math
from itertools import product
import json
from measurements import require
from validate import ROOT, digest, git, dump

RC=('typ','cbest','cworst','rcbest','rcworst')
END={'boot':1150,'nonmono':1480,'loss':2600,'dip':2600,'prebias':2800,'takeover':2800,
     'overload':2800,'modes':3800,'load':1350}


def matrix():
    base=[('boot',m,v,t,tr,'schematic') for (m,v,t),tr in product(
          [('tt',3.3,27),('ss',3,-40),('ff',3.6,125)],[.1,10,100])]
    return set(base+[(s,'tt',3.3,27,10,'schematic') for s in END if s!='boot']+
               [('boot','tt',3.3,27,10,rc) for rc in RC])


def trajectory(path,report):
    name=report['scenario']; first=[];down=[];prev=None;active=False;clk=False
    phase=set();reasons=set();pulses=0;minimum=100;peak=0;overlap=0;early=0;started=False;charge=0
    sequence=[]
    with path.open() as stream:
        for row in csv.DictReader(stream):
            t=float(row['us']);v=float(row['core']);rst=float(row['cpu_reset'])>.8
            aon=float(row['aon']);actual_clk=float(row['cpu_clk'])>.8
            state=int(row['phase']);phase.add(state)
            switch=float(row['swt']);dump_gate=float(row['dump']);en=float(row['en']);iav=float(row['iav'])
            require(all(map(math.isfinite,(v,t,aon,switch,dump_gate,en,iav,float(row['cpu_reset']),float(row['cpu_clk'])))),'nonfinite sample')
            if prev is None: require(t==0,'start time')
            else:
                require(0<=t-prev[0]<=.20001,'time gap')
                if name=='loss' and 1150<=t<=1350:charge+=max(0,iav+prev[1])*(t-prev[0])*500
            if state==12:reasons.add(int(row['reason']))
            peak=max(peak,aon);overlap=max(overlap,min(switch,dump_gate))
            if not started and int(row['ldo_en']):started=True
            if not started:early=max(early,en,switch)
            if len(sequence)<3 and int(row[('buf_en','watch_en','ldo_en')[len(sequence)]]):sequence.append(t)
            if int(row['dump_cmd']) and int(row['link_cmd']):raise ValueError('gate conflict')
            if not int(row['ldo_en']):pulses=0
            if actual_clk and not clk:pulses+=1
            if rst and not active:
                first.append(t)
                require(state==5 and pulses>=2 and 1.164<=v<=1.236,'premature or false reset release')
                require(min(float(row[k]) for k in ('refok','pvdok','pgok','porlv','uvok','valid','rst'))>.75,'invalid feedback')
            if active and not rst: down.append(t)
            if rst:
                minimum=min(v,minimum)
                require(1.1<=v<=1.3 and 1.08<=aon<=1.32,'active rail')
            if name=='modes':
                if 1300<t<1380 or 1900<t<1950: require(rst and not actual_clk,'retention clock')
                if 1900<t<1950: require(float(row['low'])>2.5 and float(row['isocore'])<.2,'STOP not isolated')
                if 2500<t<2540:require(max(v,switch,en,float(row['buf']))<.15,'standby still powered')
            if name in ('prebias','takeover') and 1180<t<1280:require(not rst and switch<.25 and v>1.1,'takeover not isolated')
            if name=='overload' and 1160<t<1240:require(not rst and v<.25 and switch<.25,'overload not isolated')
            if name=='load' and 1090<t<1145:require(rst and 1.164<=v<=1.236,'load regulation')
            if name in ('loss','dip') and 1170<t<1330:require(not rst and switch<.25,'power loss')
            active=rst;clk=actual_clk;prev=(t,iav)
    require(prev and abs(prev[0]-END[name])<.001 and active and state==5,'incomplete run')
    require(len(sequence)==3 and sequence[0]>=float(report['ramp_us'])+100 and sequence[1]-sequence[0]>=25 and
            sequence[2]-sequence[1]>=20,'startup sequencing')
    expected=2 if name in ('loss','dip','takeover','modes','overload') else 1
    require(len(first)==expected and len(down)==expected-1,'boot count')
    require(reasons=={'prebias':{7},'takeover':{6},'overload':{4}}.get(name,set()),'fault class')
    require(peak<=1.32 and early<.7 and overlap<.7,'unsafe bootstrap or switch overlap')
    if name=='modes':require({7,8,9,11}<=phase,'missing low power phase')
    if name=='overload':require(1150<down[0]<1150.1,'overload response')
    if name=='loss':require(charge<1 and abs(charge-float(report['loss_charge_nC']))<1e-6,'reverse charge')
    if name=='nonmono':require(first[0]>330,'false boot')
    for key,x in [('min_active_V',minimum),('first_us',first[0]),('last_us',first[-1]),('aon_peak_V',peak),
                  ('early_gate_peak_V',early),('overlap_peak_V',overlap)]:
        require(math.isclose(x,float(report[key]),abs_tol=1e-7),'summary mismatch: '+key)
    return minimum


def cdl_audit(dut):
    """Recompute the release from accepted analog samples, not the mixed-signal bridge."""
    result=json.loads((dut/'reports/cdl_boot.json').read_text())
    folder=dut/'build/transistor'
    paths={'wave':folder/'wave','log':folder/'log','deck':folder/'boot.cir','mapped':dut/'build/9t.json'}
    require(result['sha256']=={key:digest(path) for key,path in paths.items()},'changed CDL evidence')
    deck=[l.strip().lower() for l in paths['deck'].read_text().splitlines() if not l.lstrip().startswith('*')]
    require([l for l in deck if l.startswith(('v','i','.ic ','.nodeset '))]==['vav av 0 pwl(0 0 10u 3.3)'],'unexpected stimulus')
    require(not any(' external' in l for l in deck),'mixed-signal source in CDL deck')
    models={};current=None
    for line in deck:
        if line.startswith('.subckt '):current=line.split()[1];models[current]=0
        elif line.startswith('.ends'):current=None
        elif current and line.startswith('xm'):models[current]+=1
    cells=[l.split()[-1] for l in deck if l.startswith(('xgate','xiso_inv ')) and l.split()[-1].endswith('_9tsvt')]
    require(len(cells)==result['logic_cells']==438 and sum(models[x] for x in cells)==result['logic_mos']==4528,'CDL binding')
    prev=None;clocks=[];releases=[];sequence=[];n=0;minimum=10;peak=0;low=10
    for line in paths['wave'].read_text().splitlines():
        row=list(map(float,line.split()));n+=1
        require(len(row)==12 and all(map(math.isfinite,row)),'bad transistor trace')
        t,av,aon,lsi,ready,buf,watch,ldo,core,rst,clk,i=row
        require(abs(av-3.3*min(t/10e-6,1))<1e-5,'wrong AVDD ramp')
        if prev is None: require(t==0 and rst<.1,'bad initial state')
        else:
            require(0<t-prev[0]<=.301e-6,'CDL sample gap')
            for k in (5,6,7):
                if prev[k]<=.8<row[k]: sequence.append((k,t*1e6))
            if prev[10]<=.8<clk:clocks.append(t*1e6)
            if prev[9]<=.8<rst:
                require(len(clocks)>=2 and len(sequence)==3 and 1.164<=core<=1.236,'early CDL reset')
                releases.append(t*1e6)
        if rst>.8:
            require(1.10<=core<=1.30 and 1.08<=aon<=1.32 and ready>.8,'CDL rail failure')
            minimum=min(minimum,core)
        peak=max(peak,-i*1000);low=min(low,aon);prev=row
    require(n==result['samples'] and prev and abs(prev[0]-900e-6)<1e-10 and prev[9]>.8,'incomplete CDL trace')
    require([k for k,t in sequence]==[5,6,7] and len(releases)==1,'CDL edge sequence')
    require(releases==result['releases_us'] and [t for k,t in sequence]==result['sequence_us'],'CDL timing disagreement')
    require(len(clocks)==result['clock_edges'] and minimum==result['minimum_active_V'],'CDL clocks or core')
    require(low==result['minimum_aon_V'] and peak==result['peak_avdd_mA'],'CDL transient disagreement')
    return dict(status='PASS',release_us=releases[0],minimum_active_V=minimum,peak_avdd_mA=peak,minimum_aon_V=low)


def audit(dut):
    manifest=json.loads((dut/'reports/island_sources.json').read_text())
    require(len(manifest['runs'])==39,'expected 39 evidence sets')
    for name,sha in manifest['sources'].items():
        require(digest(dut/name)==sha,'source changed: '+name)
    for key,files in manifest['runs'].items():
        require(set(files)=={'live.cir','log','trace.csv'},'missing raw evidence')
        for f,sha in files.items():
            require(digest(dut/'build'/key/f)==sha,'raw capture changed: '+key+'/'+f)
    rows=[]
    for filename in ('island.csv','island_pex.csv'):
        with (dut/'reports'/filename).open() as f: rows.extend(csv.DictReader(f))
    actual={(r['scenario'],r['corner'],float(r['vdd']),int(r['temp_C']),float(r['ramp_us']),r['rc']) for r in rows}
    require(actual==matrix() and len(rows)==22 and len({r['case'] for r in rows})==22,'live coverage')
    minimum=10
    with (dut/'reports/mapped.csv').open() as f: mapped=list(csv.DictReader(f))
    expected={r['case']:r for r in rows if r['rc']=='schematic'}
    require(len(mapped)==17 and {r['case'] for r in mapped}==set(expected),'9T coverage')
    require(set(manifest['runs'])=={'mapped/'+r['case'] for r in mapped}|{'island/'+r['case'] for r in rows},'case list')
    for r in mapped:
        key=r['case']
        require(r['scenario']==expected[key]['scenario'] and not r['failures'],'9T condition mismatch')
        directory=dut/'build/mapped'/key
        require('failed=0' in (directory/'log').read_text(errors='replace'),'9T simulator error')
        trajectory(directory/'trace.csv',r)
        require(abs(float(r['first_us'])-float(expected[key]['first_us']))<1,'9T release mismatch')
    for r in rows:
        require(not r['failures'],'reported failure')
        name='_'.join(r[k] for k in ('scenario','corner','vdd','temp_C','ramp_us'))+'_'+('' if r['rc']=='schematic' else r['rc'])
        require(name==r['case'],'condition mismatch')
        directory=dut/'build/island'/name
        require('failed=0' in (directory/'log').read_text(errors='replace'),'simulator error')
        minimum=min(minimum,trajectory(directory/'trace.csv',r))
    results={}
    for macro in ('lsi','aon'):
        root=dut.parent/('ics55_'+macro)
        meta=json.loads((root/'reports/physical.json').read_text())
        require(meta['gds_sha256']==digest(root/'build/physical/core.gds'),'GDS mismatch')
        require(meta['schematic_sha256']==digest(root/f'views/ics55_{macro}.sp'),'netlist mismatch')
        results[macro]=dict(revision=git(root,'rev-parse','HEAD'),erc=meta['erc'])
    return dict(status='PASS',schematic=17,mapped_logic=17,extracted_cold_boot=5,minimum_active_V=minimum,macros=results,
                transistor_cold_boot=cdl_audit(dut),gate='BLOCKED',
                blockers=['AON/BGR/PVD/LDO ERC review','inrush, undershoot, all-corner power integrity and reset timing',
                                         'bridge, boot buffer, switches and top-level physical signoff'])


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--gate',action='store_true')
    args=parser.parse_args()
    dut=ROOT.parent/'ics55_pmu'
    target=ROOT/'runs/pmu/island.json';target.parent.mkdir(parents=True,exist_ok=True)
    target.unlink(missing_ok=True)
    try:
        result=dict(revision=git(dut,'rev-parse','HEAD'),**audit(dut))
    except FileNotFoundError as ex:
        result=dict(status='BLOCKED',gate='BLOCKED',reason=str(ex))
    except (ValueError,KeyError,TypeError,OSError) as ex:
        result=dict(status='ERROR',gate='BLOCKED',reason=str(ex))
    dump(target,result);print(result)
    if result['status']!='PASS' or (args.gate and result['gate']!='PASS'): raise SystemExit(1)
