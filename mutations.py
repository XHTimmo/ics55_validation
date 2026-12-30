"""Run known-bad netlists in separate directories. Simulator errors do not count as kills."""
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
import tempfile
from validate import ROOT, execute, require, dump, digest

FAULTS={
    'ldo':('current limit sense resistance reduced','l=11u mr=1','l=5u mr=1','short_mA'),
    'ota':('bias reference width halved','Xbias_ref bp bp vdd vdd pmod3p3_lp w=4u',
           'Xbias_ref bp bp vdd vdd pmod3p3_lp w=2u','iq_uA'),
    'ota_rz':('compensation resistor shortened','l=15u mr=1','l=1u mr=1','pm_deg'),
    'bgr':('PTAT resistor length +20%', 'l=36.035u','l=43.24u','tc_ppm_C'),
    'cmp':('feedback control stuck low','Xhyst fb hys g g','Xhyst fb g g g','on_window_mV'),
    'pvd':('PLS 0 rising tap shifted','Xmuxrise0 rise0 s0','Xmuxrise0 fall0 s0','up_error_mV'),
}


def main():
    results=[]
    args=SimpleNamespace(suite='smoke',model=Path(os.environ['MODEL']),
                         ngspice=shutil.which(os.getenv('NGSPICE','ngspice')),jobs=2,
                         output=ROOT/'runs/mutations')
    require(args.ngspice,'ngspice not found')
    for fault,(label,old,new,metric) in FAULTS.items():
        ip=fault.split('_')[0]
        dut=f'ics55_{ip}/views/ics55_{ip}.sp'
        src=ROOT.parent/dut
        with tempfile.TemporaryDirectory() as tmp:
            args.workspace=Path(tmp)
            target=args.workspace/dut
            target.parent.mkdir(parents=True)
            text=src.read_text()
            require(text.count(old)==1,'mutation site changed: '+ip)
            target.write_text(text)
            baseline=execute(ip,args)
            require(baseline['status']=='PASS','baseline failed: '+ip)
            target.write_text(text.replace(old,new))
            result=execute(ip,args)
            triggers=sorted({failure for row in result['records'] for failure in row['failures']})
            killed=result['status']=='FAIL' and metric in triggers
            results.append(dict(ip=ip,fault=label,baseline=digest(src),mutant=digest(target),
                                detected=killed,triggered=triggers,status=result['status']))
    dump(args.output/'summary.json',results)
    print(json.dumps(results,indent=2))
    require(all(r['detected'] for r in results),'undetected or invalid mutation')


if __name__=='__main__': main()
