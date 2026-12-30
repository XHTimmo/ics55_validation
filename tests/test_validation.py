import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import validate as v
from audit import index, match
from benches import plan, render
from measurements import edges, pvd, read, score, time_axis


class ContractTests(unittest.TestCase):
    def test_coverage(self):
        for ip,minimum in [('bgr',45),('cmp',180),('pvd',45)]:
            cases=plan(v.spec(ip),False)
            self.assertEqual(len(cases),minimum)
            self.assertEqual(len({json.dumps(c,sort_keys=True) for c in cases}),minimum)

    def test_lock(self):
        with patch('validate.digest',return_value='changed'):
            with self.assertRaisesRegex(ValueError,'lock'): v.spec('cmp')

    def test_reject_nan_and_short_records(self):
        with tempfile.TemporaryDirectory() as name:
            f=Path(name)/'test.dat'
            for text in ('','1 nan','1 inf','1','1 2 3'):
                f.write_text(text)
                with self.assertRaises(ValueError): read(f,2)

    def test_require_time_axis(self):
        for series in ([0,1,1,2],[0,2],[0,1],[0,1,.8,2]):
            with self.assertRaises(ValueError): time_axis([(t*1e-6,) for t in series],2,1)

    def test_threshold_interp(self):
        self.assertEqual(edges([(0,1,0),(2,3,3),(4,5,0)],3),[('+',1,2),('-',3,4)])

    def test_reject_chatter(self):
        s=v.spec('pvd'); rows=[]
        for t in range(8001):
            x=t%1000
            rows.append((t,3,3 if 220<=x<700 and not 302<=t<305 else 0,-1e-5,3,int(20<=x<946)*3))
        self.assertIn('unexpected crossings (4)',pvd(s,{'vdd':3},rows)[0]['failures'])

    def test_legacy_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            location=Path(tmp)/'reports';location.mkdir()
            for data in ('','1,\n1,\n','2,\n','1,fail\n'):
                (location/'mc.csv').write_text('seed,failures\n'+data)
                with self.assertRaises(ValueError): index(Path(tmp),'mc',['seed'],[('1',)])
        with self.assertRaises(ValueError): match(dict(iq='20'),iq=21)

    def test_budget(self):
        s=v.spec('bgr')
        self.assertEqual(score(s,{'output_V':1.224})['status'],'PASS')
        self.assertEqual(score(s,{'tc_ppm_C':50.01})['status'],'FAIL')


class ReplayTests(unittest.TestCase):
    """Synthetic files exercise the evidence contract without a PDK."""
    def setUp(self):
        directory=tempfile.TemporaryDirectory(); self.addCleanup(directory.cleanup)
        base=self.base=Path(directory.name)
        s=self.spec=v.spec('bgr'); cases=plan(s,True)
        net='* test only\n'; (base/'dut.sp').write_text(net)
        self.header=''.join(f'.lib dummy tt_{k}\n' for k in ('mos','res','bjt','mom'))+net
        (base/'tt_tt_tt.inc').write_text(self.header)
        v.dump(base/'spec.json',s)
        self.meta=dict(ip='bgr',suite='smoke',cases=cases,code=v.code_hashes(),errors=[None],
                       specification_sha256=v.digest(v.ROOT/'specs/bgr.json'),netlist_sha256=v.digest(base/'dut.sp'))
        v.dump(base/'run.json',self.meta)
        f=self.folder=base/'000';f.mkdir()
        for mode in v.modes(s):
            (f/(mode+'.log')).write_text('')
            (f/(mode+'.cir')).write_text(render(self.header,s,cases[0],None if mode=='trim' else 10,mode))
        (f/'trim.dat').write_text(''.join(f'{i} {1.19+i*.001} -1e-5 3.3\n' for i in range(32)))
        (f/'start.dat').write_text(''.join(f'{i*1e-7} {1.2 if i>=100 else 0} -1e-5 {min(3.3,i*.033)}\n' for i in range(1401)))
        (f/'ac.dat').write_text('1000 0.001 0\n')
        for supply in s['supply_V']:
            (f/f'{supply}.dat').write_text(''.join(f'{t} 1.2 -1e-5 {supply}\n' for t in range(-40,126,5)))
        self.result=v.analyze(base,self.meta)
        self.assertEqual(self.result['status'],'PASS')
        v.dump(base/'results.json',self.result); self.seal()

    def seal(self): v.dump(self.base/'manifest.json',v.snapshot(self.base))

    def test_replay(self): self.assertEqual(v.replay(self.base),self.result)

    def test_rewritten_result_and_manifest(self):
        self.result['extrema']['iq_uA']['max']=0
        v.dump(self.base/'results.json',self.result); self.seal()
        with self.assertRaisesRegex(ValueError,'verdict'): v.replay(self.base)

    def test_missing_wave(self):
        (self.folder/'start.dat').unlink()
        with self.assertRaisesRegex(ValueError,'hash'): v.replay(self.base)

    def test_changed_corner(self):
        (self.base/'tt_tt_tt.inc').write_text(self.header.replace('tt_mos','ff_mos'))
        self.assertEqual(v.analyze(self.base,self.meta)['status'],'ERROR')

    def test_changed_trim(self):
        (self.folder/'ac.cir').write_text(render(self.header,self.spec,self.meta['cases'][0],12,'ac'))
        self.assertEqual(v.analyze(self.base,self.meta)['status'],'ERROR')

    def test_temperature_outlier(self):
        path=self.folder/'3.3.dat'
        path.write_text(path.read_text().replace(' 1.2 ',' 1.21 ',1))
        result=v.analyze(self.base,self.meta)
        self.assertEqual(result['status'],'FAIL')
        self.assertIn('tc_ppm_C',result['records'][1]['failures'])

    def test_late_relapse(self):
        path=self.folder/'start.dat'; rows=path.read_text().splitlines()
        rows[-10]=rows[-10].replace(' 1.2 ',' 0.9 ')
        path.write_text('\n'.join(rows))
        self.assertIn('settling_us',v.analyze(self.base,self.meta)['records'][-1]['failures'])
