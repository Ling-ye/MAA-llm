import copy
import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from endfield_cargo_growth import review
from supervised_evidence import Blocked, sha


class CargoGrowthTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.now = dt.datetime(2026,12,23,8,0,tzinfo=dt.timezone.utc)
        self.first, self.second = 'runs/cargo-inspection-'+'a'*32+'/inspection.json', 'runs/cargo-inspection-'+'b'*32+'/inspection.json'
        self.facts = {}; self.count = 0
        self.scope = dict(schema=1, controller='CloudWeb', region='valleyiv', game_day='2026-12-23',
                          node='OriginiumSciencePark', pid=10, same_region_reviewed=True,
                          same_empty_order_reviewed=True, no_intervening_navigation_or_action_reviewed=True,
                          region_evidence=self.image('region.png',-85), node_evidence=self.image('node.png',-80))
        self.inspection(self.first,-70,39000,39003)
        self.inspection(self.second,-40,39006,39009)

    def image(self, name, offset):
        p = self.root/name; p.parent.mkdir(parents=True,exist_ok=True)
        self.count += 1; Image.new('RGB',(1280,720),(self.count,0,0)).save(p)
        at = self.now+dt.timedelta(seconds=offset); os.utime(p,(at.timestamp(),at.timestamp()))
        return dict(path=str(p),sha256=sha(p.read_bytes()),captured_at=at.isoformat())

    def inspection(self, name, offset, card, detail, **overrides):
        p = self.root/name; folder = p.parent.relative_to(self.root)
        evidence = {f:self.image(folder/f,offset+j) for j,f in enumerate(('before.png','detail.png','released.png'))}
        raw = dict(status='detail_review_required',empty_indicators_unchanged=True,pid=10,cell=[5,1],
                   node='OriginiumSciencePark', capacity=8000, before=evidence['before.png']['path'],
                   detail=evidence['detail.png']['path'],screen=evidence['released.png']['path'],
                   frame_hashes={f:e['sha256'] for f,e in evidence.items()})
        raw.update(overrides)
        p.write_text(json.dumps(raw), encoding='utf8')
        self.facts[p] = dict(status='stock_conflict',game_action_performed=False,hashes_bound_at_capture=True,
                             inspection_sha256=sha(p.read_bytes()),frame_hashes=raw['frame_hashes'],node=raw['node'],
                             capacity=raw['capacity'],item_name='精选荞愈胶囊',item_volume=50,
                             card_stock=card,detail_stock=detail,quantity=raw['capacity']//50)

    def check(self, scope=None):
        return review(self.root,self.first,self.second,self.scope if scope is None else scope,
                      now=self.now,reader=lambda root,p:self.facts[p])

    def test_positive_is_a_floor_never_reservation(self):
        row=self.check()
        self.assertEqual(row['status'],'growth_lower_bound_review_only')
        self.assertEqual(row['sufficient_stock_lower_bound'],39006)
        self.assertFalse(row['reservation_eligible']); self.assertFalse(row['exact_stock_verified'])
        self.assertFalse(row['game_action_performed']); self.assertNotIn('stock_quantity',row)

    def test_cross_region_or_unreviewed_rejected(self):
        for key,value in [('region','wuling'),('same_region_reviewed',False),('pid',9),
                          ('no_intervening_navigation_or_action_reviewed',False)]:
            with self.subTest(key=key),self.assertRaises(Blocked):
                self.check(dict(self.scope,**{key:value}))

    def test_wrong_node_capacity_cell_and_process_rejected(self):
        for overrides in [dict(node='PowerPlateau'),dict(capacity=9000),dict(cell=[3,3]),dict(pid=11)]:
            self.inspection(self.second,-40,39006,39009,**overrides)
            with self.subTest(overrides=overrides),self.assertRaises(Blocked): self.check()

    def test_not_sufficient_monotone_or_bounded(self):
        for card,detail in [(150,151),(39006,347),(39006,39030),(39100,39102),(39000,39000)]:
            self.inspection(self.second,-40,card,detail)
            with self.subTest(card=card,detail=detail),self.assertRaises(Blocked):self.check()

    def test_modified_evidence_or_stale_rejected(self):
        p=(self.root/self.second).parent/'detail.png'
        p.write_bytes((p.parent/'before.png').read_bytes())
        with self.assertRaises(Blocked): self.check()
        self.inspection(self.second,-40,39006,39009)
        scope=copy.deepcopy(self.scope); scope['region_evidence']['captured_at']=(self.now-dt.timedelta(minutes=6)).isoformat()
        with self.assertRaises(Blocked): self.check(scope)


if __name__=='__main__': unittest.main()
