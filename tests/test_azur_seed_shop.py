import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from azur import seeds, seed_shelf
import azur_workflow


class SeedShelfTests(unittest.TestCase):
    def test_fresh_daily_pack_is_new_work_not_an_old_order_retry(self):
        from azur.state import Journal
        from runner import game_day
        for name, price in (("月麻种子",20), ("金麦种子",10)):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as folder:
                today = Journal("daily-"+game_day(), Path(folder))
                old = Journal("daily-2000-01-01",today.root)
                key = f"seed/{name}/本日/{price}"
                old.save(key,status="pending",intent=dict(item=name+"*10",packages=2,units=20,spent=2*price))
                original = old.path.read_bytes()
                offer = dict(name=name, label=name+"10", limit="本日", stock=3, price=price)
                q = dict(name=name+"×10",quantity=3,quota=("本日",3),button=(5,6),cost=3*price,
                         balance=100,wallet=dict(display="100",exact=100))
                client = Mock()
                self.assertIn(name,seeds.held_seed_names(today,offer=offer))
                with (patch.object(seeds,"daily_packs",return_value={name:dict(pack_size=10,price=price)}),
                      patch.object(seeds,"quote",return_value=q),
                      patch.object(seeds,"shop_open",return_value=True),
                      patch.object(seeds,"single_item_mode",return_value=(True,)),
                      patch("azur.state.frame_file")):
                    route = seeds.seed_route(today)
                    self.assertEqual(route["daily_quota_checks"],[name])
                    self.assertEqual(route["retained_orders"][0]["status"],"pending")
                    for change in ({"limit":"本周"},{"limit":None},{"price":0},{"price":price+1},
                                   {"label":name},{"label":name+"*5"}):
                        with self.assertRaisesRegex(RuntimeError,"Unresolved purchase"):
                            seeds.buy_offer(client,today,None,dict(offer,**change),3)
                    with patch.object(seeds,"quote",return_value=dict(q,name=name+"*5")):
                        with self.assertRaisesRegex(RuntimeError,"pack changed"):
                            seeds.buy_offer(client,today,None,offer,3)
                    client.click.assert_not_called()
                    client.wait.side_effect = RuntimeError("confirmation lost")
                    with self.assertRaisesRegex(RuntimeError,"confirmation lost"):
                        seeds.buy_offer(client,today,None,offer,3)
                    self.assertEqual(today.rows[key]["status"],"pending")
                    self.assertEqual(seeds.seed_route(today)["held_products"],[name])
                    with self.assertRaisesRegex(RuntimeError,"Unresolved purchase"):
                        seeds.buy_offer(client,today,None,dict(offer,limit="每日"),3)
                    self.assertEqual(old.path.read_bytes(),original)
                    client.click.assert_called_once_with((5,6))

    def test_other_pending_pack_or_current_receipt_keeps_daily_hold(self):
        from azur.state import Journal
        with tempfile.TemporaryDirectory() as folder, patch.object(
                seeds,"daily_packs",return_value={"月麻种子":dict(pack_size=10,price=20)}):
            today = Journal("daily-2026-05-04",Path(folder))
            old = Journal("daily-2026-05-03",today.root)
            key = "seed/月麻种子/本日/20"
            intent = dict(item="月麻种子*10",packages=1,units=10,spent=20)
            old.save(key,status="pending",intent=intent)
            self.assertEqual(seeds.seed_route(today)["daily_quota_checks"],["月麻种子"])
            today.save(key,status="verified",unbought=0)
            self.assertEqual(seeds.seed_route(today)["held_products"],["月麻种子"])
            later = Journal("daily-2026-05-05",today.root)
            old.save("seed/月麻种子/永久/20",status="unknown",intent=intent)
            self.assertEqual(seeds.seed_route(later)["held_products"],["月麻种子"])

    def test_shelf_inspection_is_separate_from_checkout_and_return(self):
        with patch("azur.session.connect") as connect:
            for extra in (["--stage","home-shop"],["--finish-activity"],["--close-on-finish"]):
                with self.assertRaises(SystemExit):
                    azur_workflow.main(["daily","--stage","home-shop-review","--execute",*extra])
            connect.assert_not_called()

    def test_unresolved_order_remains_partial_after_safe_window_close(self):
        from contextlib import nullcontext
        client=Mock()
        with (patch("azur.session.connect",return_value=nullcontext(client)),
              patch.object(azur_workflow,"Journal",return_value=Mock(rows={})),
              patch.object(azur_workflow,"run_daily",return_value={"home-shop-review":{
                  "status":"partial","purchase_submitted":False}}),
              patch("azur.handoff.close_daily_idle",return_value={"status":"closed"}) as close):
            report,code=azur_workflow.main(["daily","--stage","home-shop-review",
                                             "--close-window-only","--execute"])
            self.assertEqual(code,2)
            self.assertEqual(report["status"],"partial")
            self.assertEqual(report["window_close"]["status"],"closed")
            close.assert_called_once()

    def test_approach_uses_actual_motion_not_a_turning_avatar(self):
        from types import ModuleType
        mini = ModuleType("azp.minimap")
        mini.estimate_player_heading = Mock(return_value=180)
        client = Mock()
        x,y = seeds.SHOP
        positions = [(x+120,y),(x+120,y+18),(x+100,y),(x+45,y)]
        with (patch.dict(sys.modules,{"azp.minimap":mini}),
              patch.object(seeds,"home_field",return_value=True),
              patch.object(seeds,"merchant_prompt",side_effect=[False]*8+[True]),
              patch.object(seeds,"home_atlas"),
              patch.object(seeds,"home_map_position",side_effect=[(xy,"field") for xy in positions]),
              patch("azur_cloud.output"),patch("time.sleep")):
            seeds.find_merchant(client,"field")
        mini.estimate_player_heading.assert_called_once()
        calls=client.backend.hold_keys.call_args_list
        self.assertEqual(calls[0].args[0],["d"])
        self.assertEqual(calls[-1].args[0],["s"])
        self.assertTrue(all(0 < c.args[1] <= 1.25 for c in calls))
        client.backend.turn_camera.assert_not_called()
        client.click.assert_not_called()

    def test_stall_or_location_jump_stops_without_interaction(self):
        from types import ModuleType
        mini = ModuleType("azp.minimap")
        mini.estimate_player_heading = lambda _:0
        for positions in ([(4110,3300)]*6, [(4100,3300),(5100,3300)]):
            client=Mock()
            with (patch.dict(sys.modules,{"azp.minimap":mini}),
                  patch.object(seeds,"home_field",return_value=True),
                  patch.object(seeds,"merchant_prompt",return_value=False),
                  patch.object(seeds,"home_atlas"),
                  patch.object(seeds,"home_map_position",side_effect=[(xy,"field") for xy in positions]),
                  patch("azur_cloud.output"),patch("time.sleep"),self.assertRaises(RuntimeError)):
                seeds.find_merchant(client,"field")
            self.assertLessEqual(client.backend.hold_keys.call_count,5)
            client.key.assert_not_called()
            client.click.assert_not_called()

    def test_same_name_free_card_not_the_daily_pack(self):
        order=dict(day="2026-01-03",key="seed/稻米种子/本日/8",name="稻米种子",
                   intent=dict(item="稻米种子×10",stock_before=12))
        paid=dict(name=order["name"],label="稻米种子10",price=8,stock=12,limit="本日",state="available")
        free=dict(paid,label="稻米种子",price=0,limit=None,state="sold",stock=None)
        def review(last, day=order["day"]):
            result=seeds.review_holds([order],day,[[free,paid],last])[0]
            self.assertTrue(result["do_not_replay"])
            return result["observation"]
        self.assertEqual(review([paid,free]),"same_day_quota_unchanged")
        self.assertEqual(review([paid],"2026-01-04"),"different_game_day")
        for ambiguous in ([free],[paid,paid],[dict(paid,stock=11)],[dict(paid,price=9)],
                          [dict(paid,label="稻米种子*5")],[dict(paid,limit="本周")]):
            self.assertEqual(review(ambiguous),"unconfirmed")

    def test_seed_pending_can_close_after_two_field_frames_without_resolving(self):
        from azur import handoff
        from azur.state import Journal
        from runner import game_day
        client = Mock()
        with (tempfile.TemporaryDirectory() as folder,
              patch.object(seeds,"shop_open",return_value=False),
              patch("azur.daily_tasks.activity_recovery_surface",return_value="field") as surface,
              patch.object(handoff,"close_bound_window",return_value={"status":"closed"}) as close):
            j=Journal("daily-"+game_day(),Path(folder))
            key="seed/稻米种子/本日/8"
            j.save(key,status="pending",intent={"item":"稻米种子*10"})
            original=j.path.read_bytes()
            self.assertEqual(handoff.close_daily_idle(client,j)["status"],"closed")
            self.assertEqual(surface.call_count,2)
            self.assertEqual(close.call_args.kwargs["retained_orders"],[key])
            self.assertEqual(original,j.path.read_bytes())
            close.reset_mock()
            with patch.object(seeds,"shop_open",return_value=True),self.assertRaises(ValueError):
                handoff.close_daily_idle(client,j)
            surface.side_effect=["field",None]
            with self.assertRaises(ValueError):
                handoff.close_daily_idle(client,j)
            j.save("weapon-dungeon",status="verified",mutation_open=True)
            with self.assertRaises(ValueError):
                handoff.close_daily_idle(client,j)
            j.save("weapon-dungeon",status="unknown")
            with self.assertRaises(ValueError):
                handoff.close_daily_idle(client,j)
            close.assert_not_called()

    def test_review_cannot_close_or_purchase_from_basket(self):
        client = Mock()
        with (tempfile.TemporaryDirectory() as tmp, patch.object(seeds,"pending_orders",return_value=[]),
              patch.object(seeds,"enter_shop"),patch.object(seeds,"empty_shelf",return_value=False),
              patch("time.sleep"),self.assertRaises(RuntimeError)):
            seeds.inspect_seed_shop(client,Mock(root=Path(tmp)))
        client.key.assert_not_called()
        client.click.assert_not_called()

    def test_old_purchase_holds_just_its_product_and_preserves_pending(self):
        import json
        from azur.state import Journal
        with tempfile.TemporaryDirectory() as tmp:
            j = Journal("daily-2026-05-03", Path(tmp))
            j.path.parent.mkdir(parents=True)
            old = j.path.with_name("daily-2026-05-02.json")
            data = {"seed/月麻种子/本日/20":{"status":"pending","intent":{"item":"月麻种子*10"}},
                    "seed/红茄种子/本日/10":{"status":"verified"},
                    "home-refill-seeds":{"status":"pending"}}
            old.write_text(json.dumps(data), encoding="utf8")
            self.assertEqual(seeds.held_seed_names(j), {"月麻种子"})
            self.assertEqual(json.loads(old.read_bytes()), data)
            data["seed/月麻种子/本日/20"]["intent"]["item"] = "未知"
            old.write_text(json.dumps(data), encoding="utf8")
            with self.assertRaises(RuntimeError):
                seeds.held_seed_names(j)

    def test_wallet_and_split_ocr_preserve_what_the_game_displays(self):
        self.assertEqual(seed_shelf.wallet("1m")["display"], "1m")
        self.assertIsNone(seed_shelf.wallet("1m")["exact"])
        self.assertGreater(seed_shelf.wallet("1m")["minimum"], 8300)
        self.assertEqual(seed_shelf.wallet("8,300")["exact"], 8300)
        self.assertIsNone(seed_shelf.wallet("1m?"))
        for text, number in (("本日限购：1","15"), ("本日限购：2","25"), ("本日限购","15")):
            self.assertEqual(seeds.quota([(text,(1680,750)),(number,(1743,750))]),("本日",int(number)))
        self.assertIsNone(seeds.quota([("本日限购：2",(1680,750)),("15",(1743,750))]))
        self.assertEqual(seed_shelf.price_text("$10"),10)

    def test_seed_merchant_uses_large_home_map_when_minimap_cannot_register(self):
        from types import ModuleType
        minimap = ModuleType("azp.minimap")
        minimap.estimate_player_heading = lambda _: 0
        client = Mock()
        with (patch.dict(sys.modules, {"azp.minimap":minimap}),
              patch.object(seeds,"merchant_prompt",side_effect=[False,False,True]),
              patch.object(seeds,"home_field",return_value=True),
              patch.object(seeds,"home_atlas",return_value=object()),
              patch.object(seeds,"home_map_position",return_value=((4061.1,3350),"field")) as large_map,
              patch("azur_cloud.output"), patch("time.sleep")):
            seeds.find_merchant(client,"field")
        large_map.assert_called_once()
        client.backend.hold_keys.assert_called_once()
        self.assertEqual(client.backend.hold_keys.call_args.args[0],["w"])

    def test_bottom_price_strip_is_visible_under_translucent_rail(self):
        from PIL import Image, ImageDraw
        image=Image.new("RGB",(1920,1080),(118,128,135))
        draw=ImageDraw.Draw(image)
        for x in (180,359,538):
            draw.rectangle((x-78,762,x+78,977),fill=(95,98,105))
            draw.rectangle((x-78,944,x+78,977),fill=(20,24,27))
        slots=seed_shelf.card_slots(image)
        self.assertEqual({x for x,y in slots if 950<=y<=967},{180,359,538})
        cards=[{"xy":(x,y-173)} for x,y in slots]
        self.assertFalse(seed_shelf.clipped_row_below(image,cards))

    def test_overlapping_rows_count_each_physical_offer_once(self):
        def card(label,price,x,y):
            return {"label":label,"price":price,"state":"sold","xy":(x,y)}
        a=card("因子果树种子",50000,180,280)
        b=card("因子果树种子",100000,359,280)
        c=card("月麻种子*10",20,180,515)
        blurry=dict(c,price=None)
        d=card("云棉种子10",40,180,750)
        combined,continuous=seed_shelf.merge_catalog([{"cards":[a,b,blurry]},{"cards":[c,d]}],seeds.seed_name)
        self.assertTrue(continuous)
        self.assertEqual([x["price"] for x in combined],[50000,100000,20,40])
        self.assertFalse(seed_shelf.merge_catalog([{"cards":[a]},{"cards":[d]}],seeds.seed_name)[1])

    def test_reward_and_coin_evidence_cannot_disagree(self):
        approximate = seed_shelf.wallet("1m")
        seeds.verify_purchase(approximate,approximate,[250],250,250)
        seeds.verify_purchase(approximate,approximate,[],250,250,stock_verified=True)
        with self.assertRaisesRegex(RuntimeError, "No seed quantity"):
            seeds.verify_purchase(approximate,approximate,[],250,250)
        with self.assertRaisesRegex(RuntimeError, "reward quantity"):
            seeds.verify_purchase(approximate,approximate,[25],250,250)
        with self.assertRaisesRegex(RuntimeError, "debit"):
            seeds.verify_purchase(seed_shelf.wallet("1000"),seed_shelf.wallet("900"),[250],250,250)

    def test_full_sweep_restarts_after_reorder_and_finds_late_stock(self):
        bought = []
        position = 2
        def card(name,active=False):
            return {"name":name,"label":name,"price":10,"limit":"本日","stock":2 if active else 0,
                    "state":"available" if active else "sold","xy":(180,282)}
        def cards(*_):
            pages=[["金麦种子","新月薯种子"],["新月薯种子","红茄种子"],["红茄种子","月麻种子"]]
            return [dict(card(n,n in {"金麦种子","月麻种子"} and n not in bought),xy=(180,282+235*i))
                    for i,n in enumerate(pages[position])]
        def move(client,frame,direction,_):
            nonlocal position
            old=position
            position=min(2,max(0,position-direction))
            return position,old!=position
        def buy(client,journal,frame,offer,quantity):
            bought.append(offer["name"])
            journal.rows["seed/"+offer["name"]]={"status":"verified","packages":quantity,"units":quantity*10,"spent":quantity*10}
        with tempfile.TemporaryDirectory() as temp:
            journal=Mock(root=Path(temp),rows={},path=Path(temp)/"daily-2026-05-03.json")
            journal.save.side_effect=lambda key,**v:v
            client=Mock()
            client.wait.side_effect=lambda *a,**kw:position
            with (patch.object(seeds,"enter_shop"),patch.object(seeds,"ensure_shop_mode",return_value=2),
                  patch.object(seeds,"shop_open",return_value=True),patch.object(seeds,"quote",return_value={"button":None}),
                  patch.object(seeds,"texts",return_value=[]),patch.object(seed_shelf,"shelf_cards",side_effect=cards),
                  patch.object(seed_shelf,"move_shelf",side_effect=move),
                  patch.object(seed_shelf,"clipped_row_below",return_value=False),
                  patch.object(seeds,"balance_reading",return_value=seed_shelf.wallet("1m")),
                  patch.object(seeds,"open_offer",side_effect=lambda c,o:(position,o)),patch.object(seeds,"buy_offer",side_effect=buy),
                  patch("azur.state.frame_file"),patch.object(seeds,"world",return_value=True)):
                r=seeds.buy_seeds(client,journal)
            self.assertEqual(bought,["金麦种子","月麻种子"])
            self.assertEqual((r["status"],r["pages"],r["packages"],r["units"]),("verified",3,4,40))
            self.assertTrue(all(c["state"]=="sold" for v in r["shelf_pages"] for c in v["cards"]))

    def test_pending_warehouse_only_allows_shop_from_two_safe_frames(self):
        from types import SimpleNamespace
        shop=Mock(return_value={"status":"verified"})
        stage=SimpleNamespace(name="home-shop",run=shop)
        for pending,surfaces,expected in (({"home-refill-seeds"},["field","field"],"verified"),
                                       ({"home-refill-seeds"},["field",None],"blocked"),
                                       ({"seed/金麦种子"},[],"skipped")):
            with self.subTest(pending=pending,surfaces=surfaces), patch.object(
                    azur_workflow,"Journal",return_value=Mock(rows={k:{"status":"pending"} for k in pending})), patch(
                    "azur.daily_tasks.activity_recovery_surface",side_effect=surfaces), patch.object(seeds,"shop_open",return_value=False):
                shop.reset_mock()
                r=azur_workflow.run_daily(Mock(),["home-shop"],definitions={"home-shop":stage})
                self.assertEqual(r["home-shop"]["status"],expected)
                self.assertEqual(shop.call_count,int(expected=="verified"))
