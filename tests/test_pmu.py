import unittest
from pmu import check_state


class PMUTest(unittest.TestCase):
    def test_reset_must_dominate(self):
        check_state([(100,0x3f00),(120,0x1f00)],[(100,0xeac),(120,0x10)])
        for bit in (8,9,10,11,12,13):
            with self.assertRaisesRegex(ValueError,'fault ignored'):
                check_state([(120,0x3f00^(1<<bit))],[(100,0xeac),(121,0x10)])

    def test_dump_overlap(self):
        with self.assertRaisesRegex(ValueError,'overlapping'): check_state([],[(100,0xc0)])

    def test_unsafe_stop(self):
        with self.assertRaisesRegex(ValueError,'isolation'): check_state([],[(100,0xfac)])

    def test_drop_rail(self):
        with self.assertRaisesRegex(ValueError,'incomplete|without complete'): check_state([],[(100,0x20)])
