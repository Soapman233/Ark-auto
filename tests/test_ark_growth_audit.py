"""Synthetic missing-range and replay protection checks for the fresh cohorts."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import ark_growth_audit as review

class Ranges(unittest.TestCase):
    def groups(self,part):
        first,n=review.growth.RANGES[part]
        return [dict(seed=first+i,block=i%5,cohort=review.GROUPS[i%5]) for i in range(n)]

    def test_no_overlap_at_either_boundary(self):
        for k,(start,n) in review.growth.RANGES.items():
            groups=self.groups(k)
            for first in (start-1,start+n):
                review.disjoint(dict(blockedStartCount=[[1,16332],[first,1]],blockedUnique=16333),k,groups)
            for bad in (start,start+n-1):
                with self.assertRaisesRegex(ValueError,"Reused"):
                    review.disjoint(dict(blockedStartCount=[[1,16332],[bad,1]],blockedUnique=16333),k,groups)

    def test_groups_and_inventory_are_complete(self):
        valid=dict(blockedStartCount=[[10,16333]],blockedUnique=16333)
        for k in review.PINS:
            groups=self.groups(k)
            for bad in (groups[:-1],groups[::-1],groups+[groups[-1]],groups[:-1]+[groups[0]]):
                with self.assertRaises(ValueError):
                    review.disjoint(valid,k,bad)
            for field,value in (("block",False),("seed",float(groups[0]["seed"])),("cohort","yan")):
                case=deepcopy(groups)
                case[0][field]=value
                with self.assertRaises(ValueError):
                    review.disjoint(valid,k,case)
            with self.assertRaises(ValueError):
                review.disjoint(dict(valid,blockedStartCount=[[10,16332]]),k,groups)


if __name__=="__main__":
    unittest.main()
