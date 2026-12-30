"""Independent simulation and offline evidence replay. Python 3.10+."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from benches import plan, render, preamble
from measurements import calibrate, measure, require

ROOT=Path(__file__).resolve().parent
IPS=('bgr','cmp','pvd','ota','ldo')


def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()


def dump(path,obj):
    path.write_text(json.dumps(obj,indent=2,sort_keys=True,allow_nan=False)+'\n')


def git(path,*args):
    p=subprocess.run(['git','-C',str(path),*args],capture_output=True,text=True)
    return p.stdout.strip() if not p.returncode else None


def spec(ip):
    src=ROOT/'specs'/f'{ip}.json'
    locked=json.loads((ROOT/'specs/lock.json').read_text())[ip]
    require(digest(src)==locked,'specification differs from lock')
    s=json.loads(src.read_text())
    require(s['id']==ip and s['top']=='ics55_'+ip,'invalid IP metadata')
    return s


def snapshot(folder):
    return {p.relative_to(folder).as_posix():digest(p) for p in sorted(folder.rglob('*'))
            if p.is_file() and p!=folder/'manifest.json'}


def modes(s):
    if s['id']=='ldo': return ['dc','psrr','wave']
    return ['trim','start','ac',*map(str,s['supply_V'])] if s['id']=='bgr' else ['wave']


def simulate(job):
    i,c,s,header,base,ng=job
    folder=base/f'{i:03}'
    folder.mkdir()
    (folder/'.spiceinit').write_text('set ngbehavior=hsa\nset num_threads=1\nsetseed 7777\n')
    try:
        code=None
        for mode in modes(s):
            deck=folder/(mode+'.cir')
            deck.write_text(render(header,s,c,code,mode))
            logfile=folder/(mode+'.log')
            with logfile.open('w') as log:
                result=subprocess.run([ng,'-b',deck.name],cwd=folder,stdout=log,stderr=subprocess.STDOUT,timeout=300)
            text=logfile.read_text(errors='replace').lower()
            if result.returncode or not (folder/(mode+'.dat')).is_file() or any(
                    msg in text for msg in ('error:', 'simulation(s) aborted','timestep too small','fatal error')):
                raise ValueError(f'check {i:03}/{mode}.log')
            if mode=='trim': code=calibrate(s,folder)[0]
        return None
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        return str(exc)


def analyze(base,meta):
    s=spec(meta['ip'])
    require(s==json.loads((base/'spec.json').read_text()),'unapproved spec')
    require(meta['suite'] in ('smoke','standard'),'unknown suite')
    cases=plan(s,meta['suite']=='smoke')
    require(cases==meta['cases'] and len(meta['errors'])==len(cases),'plan coverage mismatch')
    require(meta['specification_sha256']==digest(ROOT/'specs'/f"{s['id']}.json"),'spec hash')
    require(digest(base/'dut.sp')==meta['netlist_sha256'],'DUT hash')
    netlist=(base/'dut.sp').read_text().replace('mom_3t','validation_mom')
    require({p.name for p in base.iterdir() if p.is_dir()}=={f'{i:03}' for i in range(len(cases))},'case directory mismatch')
    records=[]
    warnings=0
    for i,c in enumerate(cases):
        folder=base/f'{i:03}'
        try:
            if meta['errors'][i]: raise ValueError(meta['errors'][i])
            code=calibrate(s,folder)[0] if s['id']=='bgr' else None
            header=(base/(c['mos']+'_'+c.get('bjt','na')+'_'+c.get('res','na')+'.inc')).read_text()
            require(netlist in header,'DUT missing in deck')
            corner=c['mos']
            res=c.get('res',corner if corner in ('tt','ss','ff') else 'tt')
            expected=[corner+'_mos',res+'_res']
            if 'bjt' in c: expected.extend([c['bjt']+'_bjt',res+'_mom'])
            require([l.split()[-1] for l in header.splitlines() if l.startswith('.lib ')]==expected,'model corner mismatch')
            for mode in modes(s):
                actual=(folder/(mode+'.cir')).read_text()
                require(actual==render(header,s,c,None if mode=='trim' else code,mode),'stimulus or trim mismatch')
                warnings+=(folder/(mode+'.log')).read_text(errors='replace').lower().count('warning:')
            data=measure(s,c,folder)
        except (OSError,ValueError,ArithmeticError) as exc:
            data=[dict(status='ERROR',failures=[str(exc)],metrics={})]
        records.extend(dict(case=i,**row) for row in data)
    status=next((key for key in ('ERROR','FAIL','PASS') if any(row['status']==key for row in records)),'ERROR')
    extrema={}
    for name in s['limits']:
        vals=[(r['metrics'][name],r['case']) for r in records if name in r['metrics']]
        if vals:
            extrema[name]=dict(min=min(vals)[0],max=max(vals)[0],min_case=min(vals)[1],max_case=max(vals)[1],samples=len(vals))
    if status=='PASS': require(set(extrema)==set(s['limits']),'missing metric')
    return dict(ip=s['id'],suite=meta['suite'],status=status,cases=len(cases),warnings=warnings,
                failed=sum(r['status']!='PASS' for r in records),extrema=extrema,records=records)


def replay(folder):
    manifest=json.loads((folder/'manifest.json').read_text())
    require(snapshot(folder)==manifest,'evidence hash or file set changed')
    meta=json.loads((folder/'run.json').read_text())
    require(meta['code']==code_hashes(),'replay requires the original validation code')
    fresh=analyze(folder,meta)
    require(fresh==json.loads((folder/'results.json').read_text()),'stored verdict differs from independent replay')
    return fresh


def code_hashes():
    return {name:digest(ROOT/name) for name in ('validate.py','measurements.py','benches.py','ota.py','ldo.py')}


def execute(ip,args):
    s=spec(ip)
    dut=args.workspace/('ics55_'+ip)
    source=dut/'views'/(s['top']+'.sp')
    if not source.is_file() or not args.model.is_file() or not shutil.which(args.ngspice):
        raise FileNotFoundError('check DUT checkout, MODEL and NGSPICE')
    netlist=source.read_text()
    require([line.split()[1:] for line in netlist.splitlines() if line.lower().startswith('.subckt ')]==[[s['top'],*s['ports'].split()]],'port order')
    version=subprocess.check_output([args.ngspice,'-v'],text=True,stderr=subprocess.STDOUT)
    name=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8]
    base=args.output/ip/name
    base.mkdir(parents=True)
    dump(base/'spec.json',s)
    (base/'dut.sp').write_text(netlist)
    cases=plan(s,args.suite=='smoke')
    model=args.model.resolve()
    headers={}
    tasks=[]
    for i,c in enumerate(cases):
        key=c['mos']+'_'+c.get('bjt','na')+'_'+c.get('res','na')+'.inc'
        if key not in headers:
            headers[key]=preamble(model,netlist,c)
            (base/key).write_text(headers[key])
        tasks.append((i,c,s,headers[key],base,args.ngspice))
    meta=dict(ip=ip,suite=args.suite,cases=cases,dut_revision=git(dut,'rev-parse','HEAD'),
              netlist_modified=bool(git(dut,'status','--porcelain','--',str(source.resolve()))),
              validation_revision=git(ROOT,'rev-parse','HEAD'),code=code_hashes(),netlist_sha256=digest(source),
              specification_sha256=digest(ROOT/'specs'/f'{ip}.json'),simulator=version,
              model_tree={str(p.relative_to(model.parent)):digest(p) for p in sorted(model.parent.rglob('*')) if p.is_file()})
    print(ip,args.suite,len(cases),'cases',base,flush=True)
    with ThreadPoolExecutor(args.jobs) as pool: meta['errors']=list(pool.map(simulate,tasks))
    dump(base/'run.json',meta)
    dump(base/'results.json',analyze(base,meta))
    dump(base/'manifest.json',snapshot(base))
    return replay(base)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('suite',choices=['smoke','standard','replay'])
    parser.add_argument('--ip',choices=(*IPS,'all'),default='all')
    parser.add_argument('--run',type=Path)
    parser.add_argument('--workspace',type=Path,default=ROOT.parent)
    parser.add_argument('--output',type=Path,default=ROOT/'runs')
    parser.add_argument('--ngspice',default=os.getenv('NGSPICE','ngspice'))
    parser.add_argument('--model',type=Path,default=Path(os.getenv('MODEL','')))
    parser.add_argument('--jobs',type=int,default=8)
    args=parser.parse_args()
    if args.jobs<1 or (args.suite=='replay' and not args.run): parser.error('invalid jobs or missing --run')
    if shutil.which(args.ngspice): args.ngspice=str(Path(shutil.which(args.ngspice)).resolve())
    rc=0
    for ip in ([args.ip] if args.ip!='all' or args.suite=='replay' else IPS):
        try:
            result=replay(args.run) if args.suite=='replay' else execute(ip,args)
            require(ip=='all' or ip==result['ip'],'wrong IP for replay')
            print(result['ip'],result['status'],'failed records:',result['failed'],flush=True)
            if result['status']!='PASS': rc=max(rc,1 if result['status']=='FAIL' else 2)
        except FileNotFoundError as exc:
            print(ip,'ERROR' if args.suite=='replay' else 'BLOCKED',exc,file=sys.stderr);rc=2
        except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError) as exc:
            print(ip,'ERROR',exc,file=sys.stderr);rc=2
    return rc


if __name__=='__main__': sys.exit(main())
