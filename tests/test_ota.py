import cmath
import math
import unittest
from ota import cases,loop_metrics,slew
from validate import spec


class OTAMetrics(unittest.TestCase):
    def test_grid(self):
        s=spec('ota')
        self.assertEqual(len(cases(s,False)),135)
        self.assertEqual([p['cl'] for p in cases(s,True)],[1,5,10])

    def test_one_pole(self):
        points=[(f,1e4/(1+1j*f/100)) for f in (1,100,1e4,1e5,1e6,1e7)]
        metrics=loop_metrics(points)
        self.assertAlmostEqual(metrics['gain_dB'],80,places=2)
        self.assertAlmostEqual(metrics['unity_MHz'],1,places=5)
        self.assertAlmostEqual(metrics['pm_deg'],90,places=1)

    def test_multi_crossing(self):
        with self.assertRaises(ValueError): loop_metrics([(1,10),(2,.5),(4,2),(6,.1)])

    def test_unwrap(self):
        points=[(f,g*cmath.exp(1j*math.radians(p))) for f,g,p in
                [(1,100,0),(10,10,-120),(100,1,-210),(1000,.1,-240)]]
        self.assertAlmostEqual(loop_metrics(points)['pm_deg'],-30)

    def test_slew_and_relapse(self):
        points=[(i*.01,0,min(1,i*.01)) for i in range(1000)]
        self.assertAlmostEqual(slew(points,0,0,1)[0],1)
        points[950]=(9.5,0,.8)
        self.assertGreater(slew(points,0,0,1)[1],9)
        with self.assertRaises(ValueError): slew(points,0,0,2)
