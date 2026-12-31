import csv
from pathlib import Path
import tempfile
import unittest
from island import matrix,trajectory


class IslandAudit(unittest.TestCase):
    def test_matrix(self):
        self.assertEqual(len(matrix()),22)
        self.assertEqual(sum(p[-1]!='schematic' for p in matrix()),5)

    def test_reset_and_overlap(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'trace.csv'
            rows=[]
            for i in range(5751):
                t=i/5
                r=dict(us=t,core=1.2 if t>=400 else 0,cpu_reset=1.2 if t>=700 else 0,aon=1.2,
                       cpu_clk=1.2 if t>=600 and int(t)%26<13 else 0,phase=5 if t>=600 else 0,
                       swt=3.3 if t>=400 else 0,dump=0,en=3.3 if t>=400 else 0,iav=-.0001,
                       buf_en=int(t>=200),watch_en=int(t>=300),ldo_en=int(t>=400),link_cmd=int(t>=400),dump_cmd=0)
                r.update({p:1.2 for p in ('refok','pgok','porlv','uvok','pvdok','valid','rst')})
                rows.append(r)
            def check():
                with path.open('w',newline='') as f:
                    w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
                return trajectory(path,dict(scenario='boot',ramp_us=10,min_active_V=1.2,first_us=700,last_us=700,
                                            early_gate_peak_V=0,overlap_peak_V=0,aon_peak_V=1.2))
            self.assertEqual(check(),1.2)
            rows[4300]['dump']=2.5
            with self.assertRaisesRegex(ValueError,'overlap'):check()
            rows[4300]['dump']=0;rows[3500]['pgok']=0
            with self.assertRaisesRegex(ValueError,'feedback'):check()
