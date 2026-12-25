import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from azur import seeds, seed_shelf
import azur_workflow


class SeedShelfTests(unittest.TestCase):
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
              patch.object(seeds,"minimap_position",return_value=None),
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
