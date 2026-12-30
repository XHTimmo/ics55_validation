import tempfile
import unittest
from pathlib import Path
from ldo import cases, measure
from validate import spec


class LDOTest(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path=Path(d.name)
        self.s=spec('ldo')
        self.case=cases(self.s,True)[0]
        self.dc=[]
        for i in range(11):
            self.dc.append([i/10,1.2,1.2,-.00005-.001*i,-.00003-.00001*i,3.3,3.3,.022,-1e-9,0,0])
        self.wave=[]
        for i in range(3701):
            self.wave.append([i*1e-7,3.3,1.2 if i>=700 else 0,3.3 if 700<=i<3410 else 0,
                              3.3 if 170<=i<3410 else 0,-.00005])
        (self.path/'psrr.dat').write_text('1000 0.001 0 0.002 0 0.003 0\n')

    def verdict(self):
        for name,rows in [('dc',self.dc),('wave',self.wave)]:
            (self.path/(name+'.dat')).write_text(''.join(' '.join(map(str,row))+'\n' for row in rows))
        return measure(self.s,self.case,self.path)[0]['failures']

    def test_pg_sequence(self):
        self.assertEqual(len(cases(self.s,False)),90)
        self.assertEqual(self.verdict(),[])
        self.wave[2600][3]=0
        self.assertIn('pg_sequence',self.verdict())

    def test_short(self):
        self.dc[0][7]=.040
        self.assertIn('short_mA',self.verdict())

    def test_droop(self):
        self.wave[2800][2]=1.05
        self.assertCountEqual(self.verdict(),['load_min_V','recovery'])

    def test_no_low_power(self):
        self.dc[0][4]=self.dc[0][3]
        self.assertIn('low_ratio',self.verdict())
