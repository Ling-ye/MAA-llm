import contextlib
import copy
import datetime as dt
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'scripts'))
import endfield_valley_transfer as v
import test_gf2_supervised_daily as fixtures


class ValleyTransferTests(unittest.TestCase):
    def test_valley_buyer_rows_must_match_before_and_after(self):
        from daily_vision import Frame, Label
        def panel(*names):
            view = Frame.__new__(Frame)
            view._labels = []
            for i, name in enumerate(names):
                y = 163 + i * 84
                view._labels += [Label(name, .99, (780,y-30,930,y-15)),
                                 Label("查看位置", .99, (1070,y-10,1130,y+10))]
            return view
        for names in (("甲","乙"), ("甲","乙","丙")):
            self.assertTrue(v.same_valley_buyers(panel(*names),panel(*names)))
        base = panel("甲","乙","丙")
        for other in (panel("甲","乙"), panel("乙","甲","丙"), panel("甲","乙","丁"),
                      panel("甲","乙","丙","丁"), panel()):
            self.assertFalse(v.same_valley_buyers(base,other))
        base._labels.append(Label("额外买家", .95, (795,390,850,420)))
        self.assertFalse(v.same_valley_buyers(base, base))

    def setUp(self):
        self.f=fixtures.SupervisedDailyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.root=self.f.root;self.time=self.f.time;self.base=self.f.base
        (self.base/'interface.json').write_text('{"version":"v3.1.0"}')
        self.node='OriginiumSciencePark'

    def frame(self,state='quoted_unpublished',offset=0,node=None):
        node=node or self.node
        f=self.f.frame('unused',offset);f.pop('phase')
        f.update(game='endfield',version='v3.1.0',framework='v5.16.1',region='valleyiv',node=node,
                 node_name=v.NODES[node],dialog_unambiguous=True,node_order_bound=True,
                 order_reference='synthetic-reviewed-order-'+node,navigation_or_acceptance=False,tail_claim_action=False,
                 order_state=state,item_name='蓝铁装备原件',item_hover_verified=True,quantity_and_stock_same_item=True,
                 quantity=10,stock_quantity=90,capacity=200,item_volume=20,stock_basis='remaining_after_packing',
                 packed_quantity=10,already_published=False,paid_resources=False,control_enabled=True,
                 existing_quote=True,quote_bound_to_cargo=True,control_text='快速转交',control_color='white',
                 yellow_start_transport_selected=False,supporting_evidence={'item_identity':self.f.evidence(offset-5)})
        f['window'].update(title='明日方舟：终末地',executable=str(self.root/'Endfield.exe'),client_size=[1280,720])
        if state=='ready_to_pack':
            f.update(existing_quote=False,control_text='下一步',next_step_has_side_effect=True,
                     stock_basis='available_before_packing',stock_quantity=100)
        if state=='posted_waiting':
            f.update(panel_title='我转交的委托',publish_text='已发布',acceptance_text='等待接单中',tail_state='pending_acceptance',
                     tail_payment_received=False,deposit_observed=False,expiry_text='合成：2天后过期')
        return f

    def act(self,action,frame=None,**kwargs):
        return v.record(self.root,self.node,action,frame,self.base,self.root/'Endfield.exe',
                        moment=self.time,inspect=kwargs.pop('inspect',lambda:copy.deepcopy(frame['window'])),**kwargs)

    def test_expired_hold_is_bound_to_one_never_submitted_pack(self):
        from maa_source import PINS
        earlier=self.time-dt.timedelta(seconds=330)
        node=self.node
        target=v.path(self.root,node,self.time)
        target.parent.mkdir(parents=True,exist_ok=True)
        full=self.frame("ready_to_pack",-340)
        full.update(controller="CloudWeb",version=PINS["endfield"][1],framework="v6.0.0-beta.3",
                    cargo_check={"hashes_bound_at_capture":True,"status":"consistent"})
        empty=copy.deepcopy(full)
        empty.update(order_state="empty_box",control_text="选择要放入的货物",filled_volume=0,
                     evidence=self.f.evidence(-360))
        for frame in (empty,full):
            frame["supporting_evidence"]["node_selection"]=self.f.evidence(-380)
            image=frame["supporting_evidence"]["item_identity"]
            copy_to=self.root/"cargo-inspection-test"/"detail.png"
            copy_to.parent.mkdir(exist_ok=True)
            copy_to.write_bytes((self.root/image["path"]).read_bytes())
            image["path"]="cargo-inspection-test/detail.png"
        day=v.day(self.time)
        row=dict(game="endfield",node=node,game_day=day,transport="cloud",status="manual_pack_reserved",
                 before=full,latest=full,events=[dict(action="reserve-fill",evidence=empty),
                 dict(action="reserve",at=earlier.isoformat(),evidence=full)])
        v.e.save(target,row)
        def inspect(moment=self.time, digest=None):
            return v.expired_pack(self.root,node,moment,digest or v.e.sha(target.read_bytes()))
        with patch("endfield_cargo_review.check_reservation") as cargo:
            self.assertEqual(inspect()["quantity"],10)
            cargo.assert_called_once()
            with self.assertRaises(v.e.Blocked): inspect(digest="wrong")
            with self.assertRaises(v.e.Blocked): inspect(moment=self.time-dt.timedelta(seconds=41))
            receipt=self.root/"state"/f"endfield-cloud-depot-{day}-{node}-manual_pack_reserved.json"
            receipt.write_text('{"status":"unknown"}')
            with self.assertRaises(v.e.Blocked): inspect()
            row["events"].append(dict(action="refresh-fill",evidence=empty))
            v.e.save(target,row)
            with self.assertRaises(v.e.Blocked): inspect()

    def test_valley_capped_material_scope(self):
        for node,size in zip(v.NODES,(8000,13000,14000)):
            full=dict(node=node,region="valleyiv",item_name="精选荞愈胶囊",quantity=size//50,
                      capacity=size,filled_volume=size,stock_quantity=80000,item_volume=50)
            proof=dict(box_value=size,capped_inventory_reviewed=True,same_material_reviewed=True,
                       same_quote_reopened=True,cell=[1,1],packed_quantity_seen=size//50)
            quote=dict(stock_quantity=80000)
            self.assertTrue(v.capped_valley_capsules(full,quote,proof))
            self.assertFalse(v.capped_valley_capsules(full,dict(stock_quantity=79999),proof))
            for key,value in dict(quantity=1,node="TestArea",stock_quantity=79999,item_volume=20,
                                  region="wuling",item_name="蓝铁装备原件",filled_volume=size-50).items():
                self.assertFalse(v.capped_valley_capsules({**full,key:value},quote,proof))
            for key in proof:
                self.assertFalse(v.capped_valley_capsules(full,quote,{**proof,key:None}))

    def test_empty_box_hold_cannot_be_an_input_or_reused(self):
        from endfield_cloud_regions import DEPOT_SUBMIT
        self.assertNotIn("manual_fill_reserved", DEPOT_SUBMIT)
        empty = self.frame("ready_to_pack")
        empty.update(controller="CloudWeb",order_state="empty_box",filled_volume=0,
                     control_text="选择要放入的货物",cargo_check={"hashes_bound_at_capture":True,"status":"consistent"})
        empty["supporting_evidence"] = {"node_selection": self.f.evidence(-6),
                                        "item_identity":{"path":"cargo-inspection-test/detail.png"}}
        v.fill_ready(empty)
        for change in (dict(existing_quote=True),dict(filled_volume=1),dict(cargo_check={}),
                       dict(stock_quantity=1),dict(paid_resources=True)):
            with self.assertRaises(v.e.Blocked):
                v.fill_ready(dict(empty,**change))
        full = dict(empty,order_state="ready_to_pack",control_text="下一步",evidence=self.f.evidence(2))
        hold = dict(status="manual_fill_reserved",latest=empty)
        v.match_fill(hold,full)
        for row, selection in (({},full),(dict(hold,status="manual_pack_reserved"),full),
                               (hold,dict(full,stock_quantity=99)),(hold,dict(full,quantity=1)),
                               (hold,dict(full,cargo_check={})),(hold,empty)):
            with self.assertRaises(v.e.Blocked):
                v.match_fill(row,selection)

    def test_cloud_production_review_is_not_a_general_stock_tolerance(self):
        before = self.frame("ready_to_pack")
        before.update(controller="CloudWeb",region="wuling",item_name="赤铜耐压罐",item_volume=50,
                      quantity=160,capacity=8000,stock_quantity=5000,
                      cargo_check={"status":"consistent","hashes_bound_at_capture":True})
        before["supporting_evidence"]["item_identity"]["path"]="cargo-inspection-test/detail.png"
        names = ("initial_bid","quoted_node","stock_list","first_detail","item_identity")
        images = {k:self.f.evidence(n) for k,n in zip(names,(3,10,27,45,75))}
        proof = dict(same_quote_reopened=True,same_material_reviewed=True,box_value=8000,
                     packed_quantity_seen=160,seconds_per_unit=2,listed=4851,first=4860)
        q = dict(before,stock_quantity=4874,evidence=self.f.evidence(80),
                 supporting_evidence=images,production_review=proof)
        self.assertTrue(v.replenishing_stock(before,q))
        for fields in (dict(region="valleyiv"),dict(controller="PC"),dict(item_name="蓝铁装备原件"),
                       dict(cargo_check={}),dict(quantity=150)):
            self.assertFalse(v.replenishing_stock(dict(before,**fields),q))
        for fields in (dict(stock_quantity=4860),dict(stock_quantity=4999),dict(stock_quantity=4880),
                       dict(production_review=dict(proof,same_quote_reopened=False)),
                       dict(production_review=dict(proof,listed=4859)),dict(supporting_evidence={}),
                       dict(supporting_evidence=dict(images,item_identity=images["first_detail"]))):
            self.assertFalse(v.replenishing_stock(before,dict(q,**fields)))

    def test_cloud_wuling_observation_keeps_tail_pending(self):
        frame=self.frame("posted_waiting")
        node="WulingCity"
        frame.update(version="v3.4.0-beta.5",framework="v6.0.0-beta.3",controller="CloudWeb",
                     node=node,node_name=v.WULING[node],region="wuling")
        result=v.record(self.root,node,"observe",frame,moment=self.time,transport="cloud")
        self.assertEqual(result["status"],"already_transferred_observed")
        self.assertFalse(result["tail_payment_received"])
        self.assertFalse(result["script_executed_game_action"])

    def test_capped_quote_requires_the_exact_single_native_pack(self):
        from endfield_cloud_regions import DEPOT_SUBMIT, reserved_pack_button
        from maa_source import PINS
        from PIL import Image
        import os
        day = "2026-01-02"
        node = "TestArea"
        state = self.root / "state"
        state.mkdir(exist_ok=True)
        stem = state / f"endfield-cloud-depot-{day}-{node}-manual_pack_reserved.json"
        target = state / "reserved.json"
        target.write_bytes(b"{}")
        run = self.root / "runs" / "fixture"
        run.mkdir(parents=True)
        before = dict(node=node, region="wuling", item_name="灼铜装备原件", item_volume=500, quantity=24,
                      capacity=12000, stock_quantity=90000, game_day=day, evidence={"path":"first.png"})
        entry, config = DEPOT_SUBMIT["manual_pack_reserved"]
        override = reserved_pack_button(entry, config, before)
        override["DotReservedDepotStart"] = {"next":[entry], "timeout":3000}
        request = dict(controller="CloudWeb", node=node, game_day=day, entry="DotReservedDepotStart",
                       commit=PINS["endfield"][2], reservation_sha256=v.e.sha(target.read_bytes()), override=override)
        info = dict(request, status="awaiting_order_review", run=str(run))
        for role, name, color in (("before", "first.png", "red"), ("after", "last.png", "green")):
            src = run / (role + ".png")
            Image.new("RGB", (1280, 720), color).save(src)
            (self.root / name).write_bytes(src.read_bytes())
            info[role+"_sha256"] = v.e.sha(src.read_bytes())
        os.utime(run/"after.png", (1000,1000))
        def mark(seconds):
            return {"captured_at": dt.datetime.fromtimestamp(seconds, dt.timezone.utc).isoformat()}
        proof = dict(same_quote_reopened=True, capped_inventory_reviewed=True, packed_quantity_seen=24)
        quote = dict(stock_quantity=90000, production_review=proof, evidence=dict(mark(1003),path="last.png"),
                     supporting_evidence={"item_identity": mark(1001), "quoted_node": mark(1002)})
        def check():
            data = json.dumps(request).encode()
            (run/"request.json").write_bytes(data)
            info["request_sha256"] = v.e.sha(data)
            stem.write_text(json.dumps(info), encoding="utf8")
            proof["native_sha256"] = v.e.sha(stem.read_bytes())
            return v.confirmed_capped_quote(self.root, target, before, quote)
        self.assertTrue(check())
        override[entry]["max_hit"] = 2
        self.assertFalse(check())
        override[entry]["max_hit"] = 1
        Image.new("RGB", (1280, 720), "blue").save(self.root / "last.png")
        self.assertFalse(check())
        (self.root / "last.png").write_bytes((run / "after.png").read_bytes())
        stem.with_name(stem.name.replace("manual_pack", "manual_transfer")).touch()
        self.assertFalse(check())

    def test_canister_backpack_samples_require_consistent_production(self):
        from unittest.mock import patch, Mock
        from PIL import Image
        import os
        images = {}
        for name,t in (("first_detail",1100),("item_identity",1120)):
            p = self.root/(name+".png")
            Image.new("RGB",(1280,720)).save(p)
            os.utime(p,(t,t))
            images[name] = {"path":p.name}
        before = dict(node="WulingCity",item_name="赤铜耐压罐",stock_quantity=90000,
                      capacity=9000,item_volume=50,quantity=180)
        q = dict(supporting_evidence=images,stock_quantity=89875)
        def run(first,second):
            reader = Mock()
            reader.return_value.text_rec.side_effect = [
                ([("赤铜耐压罐",.99)]*3+[(str(n),.99)]*3,None) for n in (first,second)]
            with patch.dict(sys.modules,{"rapidocr_onnxruntime":Mock(RapidOCR=reader)}):
                return v.producing_canisters(self.root,before,q,1000)
        self.assertTrue(run(89870,89875))
        for first,second in ((89860,89875),(89875,89875),(89870,89876),(89870,90000)):
            self.assertFalse(run(first,second))

    def test_cloud_transfer_rejects_a_pc_frame(self):
        with self.assertRaises(v.e.Blocked):
            v.record(self.root,self.node,"observe",self.frame("posted_waiting"),moment=self.time,transport="cloud")

    def test_plan_is_offline_and_execute_blocked(self):
        with patch.object(v,'ROOT',self.root),contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(v.main([]),0);self.assertEqual(v.main(['--execute']),2)
        self.assertFalse((self.root/'state').exists())

    def test_existing_quote_reserves_transfer_without_repacking(self):
        r=self.act('reserve',self.frame())
        self.assertEqual(r['status'],'manual_transfer_reserved')
        self.assertFalse(r['script_executed_game_action'])
        with self.assertRaises(v.e.Blocked):self.act('record-quote',self.frame(offset=20))

    def test_next_step_is_reserved_before_quote_and_transfer(self):
        self.assertEqual(self.act('reserve',self.frame('ready_to_pack'))['status'],'manual_pack_reserved')
        self.assertEqual(self.act('record-quote',self.frame(offset=20))['status'],'quote_recorded')
        self.assertEqual(self.act('reserve-transfer',self.frame(offset=40))['status'],'manual_transfer_reserved')
        r=self.act('verify',self.frame('posted_waiting',80))
        self.assertEqual(r['status'],'manual_transferred_pending');self.assertFalse(r['tail_payment_received'])

    def test_next_step_is_not_a_harmless_preview(self):
        f=self.frame('ready_to_pack');f['next_step_has_side_effect']=False
        with self.assertRaises(v.e.Blocked):self.act('reserve',f)

    def test_existing_quote_cannot_be_repacked(self):
        f=self.frame('ready_to_pack');f['existing_quote']=True
        with self.assertRaises(v.e.Blocked):self.act('reserve',f)

    def test_low_stock_stops_before_window_access(self):
        f=self.frame('ready_to_pack');f['stock_quantity']=9
        with self.assertRaises(v.e.Blocked):
            self.act('reserve',f,inspect=lambda:(_ for _ in ()).throw(AssertionError('window accessed')))

    def test_partial_unknown_and_published_cannot_reserve(self):
        for state in ('partially_packed','unknown','posted_waiting'):
            with self.subTest(state=state),self.assertRaises(v.e.Blocked):self.act('reserve',self.frame(state))

    def test_unknown_submission_cannot_replay_or_certify(self):
        self.act('reserve',self.frame());self.act('mark-unknown',reason='interrupted transfer')
        for action in ('reserve','verify','observe'):
            with self.subTest(action=action),self.assertRaises(v.e.Blocked):self.act(action,self.frame('posted_waiting',80))

    def test_exact_node_cargo_and_stock_required(self):
        for change in ({'node_name':'武陵'},{'node_order_bound':False},{'item_hover_verified':False},
                       {'item_name':'unreviewed'},{'quantity_and_stock_same_item':False},{'capacity':201},
                       {'quantity':True},{'stock_basis':'unknown'}):
            f=self.frame();f.update(change)
            with self.subTest(change=change),self.assertRaises(v.e.Blocked):self.act('reserve',f)

    def test_quick_transfer_must_not_select_yellow_transport(self):
        for change in ({'control_text':'开始运送'},{'control_color':'yellow'},{'yellow_start_transport_selected':True},
                       {'navigation_or_acceptance':True},{'tail_claim_action':True},{'paid_resources':True}):
            f=self.frame();f.update(change)
            with self.subTest(change=change),self.assertRaises(v.e.Blocked):self.act('reserve',f)

    def test_quote_stock_delta_must_match_reserved_item(self):
        self.act('reserve',self.frame('ready_to_pack'))
        f=self.frame(offset=20);f['stock_quantity']=89
        with self.assertRaises(v.e.Blocked):self.act('record-quote',f)

    def test_changed_material_or_order_stops_resume(self):
        self.act('reserve',self.frame('ready_to_pack'))
        for change in ({'item_name':'精选养愈胶囊'},{'order_reference':'different'}):
            f=self.frame(offset=20);f.update(change)
            with self.subTest(change=change),self.assertRaises(v.e.Blocked):self.act('record-quote',f)

    def test_only_transfer_reservation_can_verify_publication(self):
        self.act('reserve',self.frame('ready_to_pack'))
        with self.assertRaises(v.e.Blocked):self.act('verify',self.frame('posted_waiting',80))

    def test_published_observation_locks_node_and_keeps_tail_unpaid(self):
        r=self.act('observe',self.frame('posted_waiting'))
        self.assertEqual(r['status'],'already_transferred_observed');self.assertFalse(r['tail_payment_received'])
        with self.assertRaises(v.e.Blocked):self.act('reserve',self.frame(offset=80))

    def test_deposit_cannot_be_reported_as_tail_income(self):
        for change in ({'tail_payment_received':True},{'tail_state':'paid'},{'deposit_observed':True,'deposit_amount':50}):
            f=self.frame('posted_waiting');f.update(change)
            with self.subTest(change=change),self.assertRaises(v.e.Blocked):self.act('observe',f)

    def test_blocked_observation_preserves_unknown_order(self):
        f=self.frame('partially_packed');f['blocked_reason']='synthetic low stock after interruption'
        r=self.act('observe-blocked',f)
        self.assertEqual(r['latest']['order_state'],'partially_packed')
        with self.assertRaises(v.e.Blocked):self.act('reserve',self.frame(offset=80))

    def test_window_switch_blocks_reservation(self):
        f=self.frame();reads=iter([f['window'],{**f['window'],'pid':999}])
        with self.assertRaises(v.e.Blocked):self.act('reserve',f,inspect=lambda:next(reads))

    def test_wrong_version_stop_and_stale_evidence(self):
        (self.base/'interface.json').write_text('{"version":"unknown"}')
        with self.assertRaises(v.e.Blocked):self.act('reserve',self.frame())
        (self.base/'interface.json').write_text('{"version":"v3.1.0"}')
        f=self.frame();f['evidence']['captured_at']=(self.time-dt.timedelta(minutes=6)).isoformat()
        with self.assertRaises(v.e.Blocked):self.act('reserve',f)
        (self.root/'STOP').touch()
        with self.assertRaises(v.e.Blocked):self.act('reserve',self.frame())

    def test_legacy_node_attempt_and_backup_block_reservation(self):
        p=self.root/'state'/f'endfield-extras-{v.day(self.time)}-delivery.valleyiv.{self.node}.0.attempt.json.bak'
        p.parent.mkdir();p.write_text('{}')
        with self.assertRaises(v.e.Blocked):self.act('reserve',self.frame())

    def test_legacy_ad_hoc_game_day_blocks_even_after_midnight(self):
        p=self.root/'runs/endfield-extra-after-midnight/summary.json';p.parent.mkdir(parents=True)
        p.write_text(json.dumps({'game_day':v.day(self.time)}))
        with self.assertRaises(v.e.Blocked):self.act('reserve',self.frame())

    def test_old_recycle_arrays_require_a_previous_dated_summary(self):
        folder = self.root/"runs/endfield-extra-recycle-20000101"
        folder.mkdir(parents=True)
        summary = folder/"summary.json"
        (folder/"node-evidence.json").write_text('["ResourceRecycleStationStart"]')
        (folder/"full-node-evidence.json").write_text('[{"name":"ResourceRecycleStationStart"}]')
        with self.assertRaises(v.e.Blocked):
            v.legacy_guard(self.root,self.node,self.time)
        summary.write_text('{"game_day":"2000-01-01"}')
        v.legacy_guard(self.root,self.node,self.time)
        summary.write_text(json.dumps({"game_day":v.day(self.time)}))
        with self.assertRaises(v.e.Blocked):
            v.legacy_guard(self.root,self.node,self.time)
        summary.write_text('{"game_day":"2000-01-01"}')
        (folder/"unidentified.json").write_text("[]")
        with self.assertRaises(v.e.Blocked):
            v.legacy_guard(self.root,self.node,self.time)

    def test_nodes_have_independent_daily_attempts(self):
        for node in v.NODES:
            self.node=node;self.act('observe',self.frame('posted_waiting',node=node))
        self.assertEqual(len(list((self.root/'state').glob('*.attempt.json'))),3)

    def test_ledger_or_evidence_tamper_blocks_audit(self):
        f=self.frame('posted_waiting');self.act('observe',f)
        (self.root/f['evidence']['path']).write_bytes(b'changed')
        with self.assertRaises(v.e.Blocked):v.status(self.root,self.node,self.time)

    def test_original_evidence_is_checked_before_step_resume(self):
        f=self.frame('ready_to_pack');self.act('reserve',f)
        (self.root/f['evidence']['path']).write_bytes(b'changed')
        with self.assertRaises(v.e.Blocked):self.act('record-quote',self.frame(offset=20))


if __name__=='__main__':unittest.main()
