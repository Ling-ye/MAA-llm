"""Synthetic page labels and markers only."""
import argparse
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from daily_vision import Frame, Label
import gf2_box_review as box
import gf2_dispatch_week as week
import gf2_earned as earned
import gf2_garden_daily as garden
import gf2_study_review as study
import gf2_coverage as coverage
import gf2_exercise as exercise
import gf2_relic_review as relic
import gf2_activity_level as activity
import gf2_challenge as challenge
import gf2_boss_team as boss_team
import gf2_tea_review as tea_review
import mumu_guest as guest
import workflow
from supervised_evidence import Blocked


def screen(*labels):
    from PIL import Image
    page = object.__new__(Frame)
    page._labels = [Label(text,1,(x-2,y-3,x+2,y+3)) for text,x,y in labels]
    page.image = Image.new("RGB",(1280,720),(25,40,60))
    return page


def room(claimed=(5,), progress=15):
    from PIL import ImageDraw
    labels = [("调度收益",789,640),("调度考核",528,641),(f"本周派遣次数{progress}/25",143,505)]
    page = screen(*labels,*[(str(t),x,586) for t,x in zip((5,10,15,25),(137,233,329,425))])
    pen = ImageDraw.Draw(page.image)
    for t,x in zip((5,10,15,25),(137,233,329,425)):
        if t in claimed:
            pen.line([(x-6,551),(x-2,555),(x+7,546)],fill=(42,213,112),width=3)
        elif t<=progress:
            pen.rectangle((x+10,524,x+22,537),fill=(253,125,45))
    return page


class DispatchTests(unittest.TestCase):
    def test_travel_xp_separate_from_free_treasure_and_locked_track(self):
        from PIL import ImageDraw
        def header(level,xp,balance):
            return [("游历记录",177,171),("寻宝奖励",960,96),("冒险任务",1145,96),
                    ("探险等级",177,317),(str(level),173,488),(str(xp)+"/800",177,551),
                    (str(balance),1153,40)]
        def goals(level,xp,ready):
            fields=header(level,xp,800)
            if ready:
                fields.append(("全部领取",1070,657))
            for i in range(2):
                y=186+112*i
                fields.extend([("完成战役推进困难DF-5-"+str(i+(1 if ready else 3)),620,y),
                               ("1/1" if ready else "0/1",428,y),("+200",933,y+12),
                               ("领取" if ready else "前往",1152,y)])
            return screen(*fields)
        source=goals(11,600,True)
        start,pt=earned.travel_xp(source)
        self.assertEqual(pt,(1070,657))
        self.assertEqual(earned.result_for("travel-xp",start,goals(12,200,False))["gain"],400)
        self.assertRaises(Blocked,earned.result_for,"travel-xp",start,goals(12,0,False))
        self.assertRaises(Blocked,earned.travel_free,source)
        def treasure(marked,balance):
            f=screen(*header(12,200,balance),("浅层宝藏",760,161),("隐匿密宝",1080,162),
                     ("解锁1280",1091,430),("11",526,341),("12",526,439),("13",526,536),("150",759,463))
            pen=ImageDraw.Draw(f.image)
            if marked:
                pen.rectangle((786,396,799,408),fill=(235,121,23))
            else:
                pen.rectangle((751,433,764,445),fill=(43,193,97))
            return f
        current=treasure(True,800)
        claim,pt=earned.travel_free(current)
        self.assertEqual(pt,(759,439))
        self.assertRaises(Blocked,earned.travel_xp,current)
        self.assertRaises(Blocked,earned.travel_free,treasure(False,950))
        self.assertRaises(Blocked,earned.result_for,"travel-free",claim,treasure(True,950))
        self.assertRaises(Blocked,earned.result_for,"travel-free",claim,treasure(False,800))
        self.assertFalse(earned.result_for("travel-free",claim,treasure(False,950))["ready"])
        self.assertRaises(Blocked,earned.check_amounts,"travel-free",claim,screen(("50",640,393)))

    def test_recheck_dispatch_requires_five_identical_leaders_and_terminal_timers(self):
        from gf2_native import dispatch_history
        from PIL import ImageDraw
        common=[("调度考核",528,640),("同时可派遣5/5",1144,508)]
        ready=screen(*common,("一键领取",1093,552))
        end=screen(*common)
        result=screen(("派遣完成",640,81),("再次派遣",888,640))
        for name,x,y in [("前线支援",354,384),("紧急谈判",488,223),("遗迹探索",763,194),
                         ("物资运输",692,429),("绝境评测",976,348)]:
            for f,label in ((ready,"派遣完成"),(end,"19小时59分")):
                ImageDraw.Draw(f.image).rectangle((x-15,y-13,x+15,y+13),fill="white")
                f._labels.extend([Label(name,1,(x-4,y-51,x+4,y-48)),Label(label,1,(x-3,y+70,x+3,y+75))])
        self.assertEqual(dispatch_history(ready,result,end)["running"],5)
        self.assertRaises(Blocked,dispatch_history,ready,ready,end)
        end.image.putpixel((976,348),(0,0,0))
        self.assertRaises(Blocked,dispatch_history,ready,result,end)
        end.image=ready.image.copy()
        end._labels.pop()
        self.assertRaises(Blocked,dispatch_history,ready,result,end)

    def test_medal_successor_requires_matching_score_reward_and_counter(self):
        def panel(rank,amount,score,count):
            return screen(("危途见证",980,49),("征程丰碑",1161,49),("战勋记录",100,133),
                          (f"{score}/1000",1161,139),("猎手"+rank,390,225),
                          (f"{amount}/{amount}",908,223),("领取",1149,258),("20",992,280),
                          ("一键领取",1121,657),("流亡战纪",96,390),(f"{count}/99",91,416))
        original=panel("IV",20,380,17)
        before=earned.achievement_claim(original)[0]
        after=panel("V",25,400,18)
        prize=screen(("20",640,392))
        def verify(page,award=prize):
            return earned.result_for("achievements",before,page,source=original,prize=award)
        self.assertEqual(verify(after)["next_goal"],"猎手V")
        for bad in (panel("IV",25,400,18),panel("V",25,410,18),panel("V",25,400,17),panel("V",20,400,18)):
            self.assertRaises(Blocked,verify,bad)
        self.assertRaises(Blocked,verify,after,screen(("10",640,392)))

    def test_voyage_mileage_needs_progress_and_cannot_unlock_track(self):
        from PIL import ImageDraw
        def missions(lv=12,xp=15,gems=125,ready=True):
            labels=[("远航巡录",540,40),("沿途行动",740,40),(f"里程Lv.{lv}",110,113),
                    (f"{xp}/100",1190,113),(f"{gems}+",1169,36),("每日行动",154,222),
                    ("每周行动",154,307),("航标校准",154,390)]
            if ready:
                labels.extend([("领取",1102,287),("50K/50K",413,287),("120",937,315),
                               ("一键领取",1070,668)])
            f=screen(*labels)
            pen=ImageDraw.Draw(f.image)
            for y in (222,390):
                pen.point((261,y),fill="white")
            return f
        source=missions()
        before,point=earned.mileage_claim(source)
        self.assertEqual(point,(1070,668))
        settled=earned.result_for("voyage-mileage",before,missions(15,45,ready=False))
        self.assertEqual(settled["gain"],330)
        self.assertFalse(settled["track_rewards_verified"])
        for bad in (source,missions(13,20,ready=False),missions(17,0,120,False)):
            self.assertRaises(Blocked,earned.result_for,"voyage-mileage",before,bad)
        source._labels.append(Label("前往解锁",1,(899,221,903,229)))
        self.assertRaises(Blocked,earned.mileage_claim,source)

    def test_voyage_resources_use_free_row_not_batch_or_choice_boxes(self):
        from PIL import ImageDraw
        def track(done,amount="8000"):
            f=screen(("远航巡录",542,144),("通行证",503,257),("航线解锁",221,653),
                     ("里程Lv.25",501,195),("124+",1168,36),("10/100",1138,196),
                     ("一键领取",1078,654),("1",620,352),(amount,710,352),
                     *((str(n),620+90*(n-24),256) for n in range(24,30)))
            pen=ImageDraw.Draw(f.image)
            pen.rectangle((643,299,652,311),fill=(254,118,38))
            if done:
                pen.rectangle((706,327,715,336),fill=(70,198,92))
            else:
                pen.rectangle((737,299,746,311),fill=(254,118,38))
                pen.rectangle((682,360,737,362),fill=(72,160,91))
            return f
        f=track(False)
        with patch.object(f,"read",return_value="8000") as read:
            before,point=earned.voyage_resource(f)
            read.assert_called_once_with((687,344,733,361),"8000",threshold=.86)
        self.assertEqual((before["tier"],point),(25,(710,331)))
        self.assertTrue(earned.result_for("voyage-resource",before,track(True))["claimed"])
        self.assertRaises(Blocked,earned.result_for,"voyage-resource",before,f)
        self.assertRaises(Blocked,earned.voyage_resource,track(False,"1"))
        self.assertRaises(Blocked,earned.voyage_resource,track(True))
        ImageDraw.Draw(f.image).rectangle((682,360,737,362),fill=(203,170,11))
        self.assertRaises(Blocked,earned.voyage_resource,f)

    def test_training_stars_check_the_active_stage_and_never_certify_loot(self):
        from PIL import ImageDraw
        f=screen(("模拟习练",170,130),("推荐角色",945,108),("前往挑战",1072,657),
                 ("关卡奖励",143,656),*(("模拟习练!",137,y) for y in (222,294,366,438,510)))
        pen=ImageDraw.Draw(f.image)
        pen.rectangle((68,270,240,310),fill=(195,191,197))
        for x,y in [(257,222),(279,222),(301,222),(257,294),(279,294),(910,287),(910,352)]:
            pen.rectangle((x-6,y-6,x+6,y+6),fill=(237,163,39))
        info=coverage.training(f)
        self.assertEqual(info["stars"],[3,2,0,0,0])
        self.assertEqual(info["stage"],2)
        self.assertEqual(info["rewards"],"unknown")
        self.assertFalse(info["inspect_rewards"])
        pen.rectangle((215,632,224,644),fill=(238,121,21))
        self.assertTrue(coverage.training(f)["inspect_rewards"])
        pen.rectangle((902,313,918,329),fill=(241,164,37))
        self.assertRaises(Blocked,coverage.training,f)

    def test_training_rewards_require_selected_tab_and_three_visible_stars(self):
        from PIL import ImageDraw
        def rewards(stage=2, marked=(2,), states=("领取",)*3):
            labels=[("关卡奖励",640,91)]
            for i in range(5):
                labels.append(("模拟习练!",195,180+i*84))
            for n,status in enumerate(states,1):
                y=84+n*110
                labels.append((str(n)+"星通关模拟习练I",480,y))
                if status:
                    labels.append((status,1067,y))
            if marked:
                labels.append(("一键领取",1038,590))
            f=screen(*labels)
            pen=ImageDraw.Draw(f.image)
            for i,y in enumerate((180,264,348,432,516),1):
                pen.rectangle((120,y-30,345,y+30),fill=(55,75,83) if i==stage else (190,190,190))
                if i==stage:
                    pen.rectangle((331,y-10,335,y+10),fill=(233,169,34))
                if i in marked:
                    pen.rectangle((347,y-38,358,y-24),fill=(246,113,18))
            for y,s in zip((194,304,414),states):
                if not s:
                    pen.ellipse((1052,y-15,1082,y+15),fill=(46,181,103))
                    pen.line([(1061,y),(1065,y+4),(1074,y-5)],fill="white",width=3)
            return f
        current=rewards()
        with patch.object(current,"read",return_value="50") as read:
            before,point=earned.training_claim(current)
            self.assertEqual(point,(1038,590))
            read.assert_called_once_with((820,316,845,333),"50")
        done=rewards(2,(),(None,)*3)
        self.assertEqual(earned.result_for("training-rewards",before,done)["stage"],2)
        for other in [rewards(1,(2,)),rewards(2,(2,3)),done,rewards(states=("领取","领取","未完成"))]:
            self.assertRaises(Blocked,earned.training_claim,other)
        self.assertRaises(Blocked,earned.result_for,"training-rewards",before,rewards(1,(),(None,)*3))
        self.assertRaises(Blocked,earned.result_for,"training-rewards",before,current)
        earned.check_amounts("training-rewards",before,screen(("50",340,392),("10000",459,392)))
        self.assertRaises(Blocked,earned.check_amounts,"training-rewards",before,screen(("50",340,392)))

    def test_morph_uses_one_earned_row_and_verifies_the_same_named_goal(self):
        from PIL import ImageDraw
        def list_page(order, claimed):
            rows=[("完成所有任务可领取活动专属生长数据",217,113)]
            for i,key in enumerate(order):
                y=158+100*i
                rows.extend([("拟态图谱:性能拓研"+key,152,y),("1/1",497,y),("20",569,y+47)])
                rows.append((coverage.MORPH_TASKS[key],207,y+23))
                if key not in claimed:
                    rows.append(("领取",771,y+26))
            f=screen(*rows)
            pen=ImageDraw.Draw(f.image)
            for key in claimed:
                y=184+order.index(key)*100
                pen.ellipse((757,y-13,783,y+13),fill=(48,178,99))
                pen.line([(764,y),(768,y+4),(776,y-5)],fill="white",width=3)
            return f
        overview=list_page("二三四一","一")
        before,point=earned.morph_claim(overview)
        self.assertEqual(point,(771,184))
        done=list_page("三四一二","一二")
        done._labels[11]=Label("拟态图谱:性能拓研",1,(150,356,154,360))
        after=earned.result_for("morph-goals",before,done)
        self.assertEqual(after["available"],["三","四"])
        self.assertRaises(Blocked,earned.result_for,"morph-goals",before,list_page("二四一三","一三"))
        self.assertRaises(Blocked,earned.morph_claim,list_page("一二三四","一二三四"))
        self.assertRaises(Blocked,earned.morph_claim,list_page("二二三一","一"))
        overview._labels[2]=Label("0/1",1,(495,156,499,160))
        self.assertRaises(Blocked,earned.morph_claim,overview)
        self.assertRaises(Blocked,earned.check_amounts,"morph-goals",before,
                          screen(("20",580,392),("100",700,392)))
        prize=screen(("20",580,392))
        self.assertRaises(Blocked,earned.check_amounts,"morph-goals",before,prize)
        pen=ImageDraw.Draw(prize.image)
        pen.rectangle((650,310,750,410),fill=(160,160,160))
        pen.rectangle((654,315,671,332),fill=(37,37,37))
        pen.line((656,317,669,330),fill="white",width=3)
        pen.rectangle((675,338,729,382),fill=(52,55,72))
        pen.rectangle((651,402,749,407),fill=(44,133,166))
        earned.check_amounts("morph-goals",before,prize)
        pen.rectangle((675,338,729,382),fill=(24,77,232))
        earned.check_amounts("morph-goals",before,prize)
        pen.rectangle((663,332,734,387),fill=(41,42,42))
        self.assertRaises(Blocked,earned.check_amounts,"morph-goals",before,prize)
        pen.rectangle((675,338,729,382),fill=(160,160,160))
        pen.rectangle((657,388,742,400),fill=(18,24,31))
        self.assertRaises(Blocked,earned.check_amounts,"morph-goals",before,prize)
        earned.check_amounts("morph-goals",after,screen(("20",580,392),("100",700,392)))
        total=list_page("一二三四","一二三四")
        total._labels.append(Label("领取",1,(1070,631,1074,635)))
        self.assertRaises(Blocked,earned.morph_claim,total)
        ImageDraw.Draw(total.image).rectangle((930,612,1160,656),fill=(227,172,52))
        state,point=earned.morph_claim(total)
        self.assertEqual(point,(1072,633))
        self.assertTrue(state["total"])
        self.assertRaises(Blocked,earned.result_for,"morph-goals",state,total)
        settled=list_page("一二三四","一二三四")
        settled._labels.append(Label("已领取",1,(1088,631,1092,635)))
        self.assertRaises(Blocked,earned.result_for,"morph-goals",state,settled)
        draw=ImageDraw.Draw(settled.image)
        draw.ellipse((1017,620,1043,646),fill=(48,178,99))
        draw.line([(1024,633),(1028,637),(1036,628)],fill="white",width=3)
        self.assertTrue(earned.result_for("morph-goals",state,settled)["total_claimed"])
        self.assertRaises(Blocked,earned.morph_claim,settled)

    def test_hunter_replay_cards_and_final_reward_are_distinct(self):
        def field(done, state, replays):
            labels=[("外围战场",190,152),(f"{done}/4",958,615),(state,979,642)]
            for n in range(4):
                x=319+254*n
                labels.extend([("烽火联调"+"I"*(n+1),x-98,258),("回顾" if n<replays else "挑战",x,494)])
            return screen(*labels)
        for n in range(4):
            self.assertEqual(coverage.hunter_array(field(n,"考评进度",n))["next_stage"],n+1)
        for state in ("可领取","奖励已领取"):
            data=coverage.hunter_array(field(4,state,4))
            self.assertIsNone(data["next_stage"])
            self.assertEqual(data["reward"],state)
        self.assertRaises(Blocked,coverage.hunter_array,field(3,"考评进度",4))
        self.assertRaises(Blocked,coverage.hunter_array,field(3,"可领取",3))

    def test_array_goals_follow_row_titles_and_block_unreviewed_unlocks(self):
        from PIL import ImageDraw
        def goals(order, available, settled):
            labels=[("兵蚁莫莫",96,537),("支援学者",276,338)]
            if available:
                labels.append(("一键领取",1090,649))
            for i,name in enumerate(order):
                y=164+i*100
                total=3 if name=="五" else 1
                n=total if name in available+settled else 0
                labels.extend([("协同阵列:引导任务"+name,535,y),(f"{n}/{total}",796,y)])
                if name not in settled:
                    labels.append(("领取" if name in available else "前往",1153,y+20))
            f=screen(*labels)
            draw=ImageDraw.Draw(f.image)
            draw.rectangle((960,630,1040,668),fill=(211,156,34))
            for name in settled:
                y=184+order.index(name)*100
                draw.ellipse((1139,y-13,1165,y+13),fill=(48,178,99))
                draw.line([(1146,y-1),(1150,y+4),(1158,y-5)],fill="white",width=3)
            return f
        ready=goals("五三四一二","五","一二")
        before,xy=earned.array_claim(ready)
        self.assertEqual((before["available"],xy),(["五"],(1090,649)))
        done=goals("三四一二五","","一二五")
        self.assertFalse(earned.result_for("array-goals",before,done)["available"])
        self.assertRaises(Blocked,earned.array_claim,done)
        self.assertRaises(Blocked,earned.array_claim,goals("一二三四五","一二",""))
        self.assertRaises(Blocked,earned.array_claim,goals("五三三一二","五","一二"))
        self.assertRaises(Blocked,earned.result_for,"array-goals",before,goals("三四一二五","","一二四"))
        self.assertRaises(Blocked,earned.result_for,"array-goals",before,ready)
        self.assertRaises(Blocked,earned.check_amounts,"array-goals",before,screen(("40",520,399)))
        ready._labels.append(Label("点击使用",1,(952,97,1005,123)))
        self.assertRaises(Blocked,earned.array_claim,ready)

    def test_tea_claim_requires_points_badges_and_same_portrait(self):
        from PIL import ImageDraw
        def rewards(ready):
            frame=screen(("美味等级满级奖励",640,100),("5400",1143,304),("未完成",958,461))
            pen=ImageDraw.Draw(frame.image)
            for i,y in enumerate((185,277,369,461),1):
                frame._labels.append(Label("美味等级Lv."+str(i),1,(290,y,310,y+1)))
                if i==4:
                    continue
                if i in ready:
                    pen.rectangle((891,y-17,1021,y+17),(199,110,48))
                    frame._labels.append(Label("领取",1,(937,y,978,y+1)))
                else:
                    pen.ellipse((944,y-13,971,y+14),(171,117,63))
            if ready:
                frame._labels.append(Label("一键领取",1,(901,576,949,618)))
            return frame
        ready=rewards([2,3])
        done=rewards([])
        before,point=earned.tea_claim(ready)
        self.assertEqual((point,before["tiers"]),((925,597),[2,3]))
        earned.check_amounts("tea-level-rewards",before,screen(("20",521,392)))
        self.assertEqual(earned.result_for("tea-level-rewards",before,done)["tiers"],[])
        self.assertRaises(Blocked,earned.tea_claim,done)
        self.assertRaises(Blocked,earned.result_for,"tea-level-rewards",before,ready)
        self.assertRaises(Blocked,earned.check_amounts,"tea-level-rewards",before,screen(("15",521,392)))
        ImageDraw.Draw(done.image).point((99,200),(255,0,0))
        self.assertRaises(Blocked,earned.result_for,"tea-level-rewards",before,done)
        ready._labels.append(Label("确认",1,(719,558,783,574)))
        self.assertRaises(Blocked,earned.tea_claim,ready)

    def test_ordinary_drill_rewards(self):
        def panel(total,tiers,labels):
            data=[("实练奖励",640,80),("一键领取",908,610)]
            for y,tier,text in zip((193,321,449),tiers,labels):
                data.extend([(str(total)+"/"+str(tier),371,y),(text,941,y),("50",613,y+24)])
            return screen(*data)
        ready=panel(16,[4,8,12],["领取"]*3)
        before,button=earned.drill_claim(ready)
        more=panel(20,[16,20,24],["","领取","未达成"])
        with patch.object(more,"green_tick",side_effect=lambda x,y,r:y==193):
            self.assertEqual(earned.drill_claim(more)[0],dict(total=20,tiers=[20]))
        self.assertRaises(Blocked,earned.drill_claim,panel(20,[20,24,28],["领取","未达成","未达成"]))
        self.assertEqual((before,button),({"total":16,"tiers":[4,8,12,16]},(908,610)))
        earned.check_amounts("drill-rewards",before,screen(("200",640,393)))
        done=screen(("实练奖励",640,80),*((f"16/{n}",371,193+128*i) for i,n in enumerate(before["tiers"])))
        with patch.object(done,"green_tick",return_value=True):
            self.assertEqual(earned.result_for("drill-rewards",before,done)["visible_ticks"],before["tiers"])
        self.assertRaises(Blocked,earned.result_for,"drill-rewards",before,done)
        self.assertRaises(Blocked,earned.result_for,"drill-rewards",before,ready)
        self.assertRaises(Blocked,earned.check_amounts,"drill-rewards",before,screen(("100",640,393)))
        for page in (done,panel(12,[4,8,16],["领取"]*3),panel(16,[4,4,8],["领取"]*3),
                     panel(20,[4,12,16],["领取"]*3),panel(16,[4,8,12],["未达成"]*3)):
            self.assertRaises(Blocked,earned.drill_claim,page)

    def test_sports_claim_requires_selected_tab_complete_rows_and_return(self):
        heading=[("奖励详情",640,91),("擂台挑战",369,177),("运动转播站",931,177)]
        def panel(*rows,cast=False):
            f=screen(*heading,*rows)
            f.image.putpixel((777 if cast else 200,175),(187,212,12))
            return f
        buttons=[("领取",1125,281),("一键领取",1020,602)]
        ready=panel(("训练索菲亚一次(1/1)",245,281),*buttons)
        before,point=earned.sports_claim(ready)
        self.assertEqual((before["rows"],point),(["训练索菲亚一次"],(1020,602)))
        cleared=panel(("卧推挑战中挑战索米一次(0/1)",350,281))
        earned.result_for("sports-rewards",before,cleared)
        with self.assertRaises(Blocked):
            earned.result_for("sports-rewards",before,ready)
        for title in ("训练索菲亚一次(0/1)","已转播不同比赛3次(3/3)","其他活动(1/1)"):
            with self.assertRaises(Blocked):
                earned.sports_claim(panel((title,276,281),*buttons))
        paid=panel(("已转播不同比赛3次(3/3)",312,281),*buttons,cast=True)
        self.assertEqual(earned.sports_claim(paid)[0]["tab"],"运动转播站")
        paid.image.putpixel((200,175),(189,222,21))
        with self.assertRaises(Blocked):
            earned.sports_claim(paid)

    def test_new_drink_review_requires_same_commander_before_free_meal(self):
        from PIL import ImageDraw
        def identity(name):
            f=screen(("智能导航光屏",641,74),(name,184,114),("Lv.52",177,138))
            ImageDraw.Draw(f.image).rectangle((71,104,92,148),fill="white")
            return f
        a=identity("测试一")
        tea_review.match_account(a,identity("测试一"))
        with self.assertRaises(Blocked):
            tea_review.match_account(a,identity("测试二"))
        changed=identity("测试一")
        ImageDraw.Draw(changed.image).rectangle((95,111,118,139),fill="white")
        with self.assertRaises(Blocked):
            tea_review.match_account(a,changed)
        effect=screen(("菜品档案",640,95),("饮用效果",279,286),
                      ("每消耗10情报拼图,可获取2~3数据链路",475,379),
                      ("增益效果将于每日05:00重置",638,608),("用餐完成后可获取",332,223))
        with patch.object(effect,"read",return_value="红枣茶"):
            tea_review.drink(effect)
            effect._labels.pop()
            with self.assertRaises(Blocked):
                tea_review.drink(effect)

    def test_conquest_lineup_has_five_slots_and_support_bonus(self):
        from PIL import ImageDraw
        powers=[7102,6317,6251,5769,4510,4310,4020,3271,3261,3100,2821,1900]
        labels=[("使用整备室配置",174,142),("武装小组",1169,460),("出战",1167,663),
                ("战区·红石区",722,148),("29810/31000",691,109),
                ("小队作战效能"+str(15000+sum(powers[:5])),636,460)]
        controls=[(x,y) for y in (293,431,569) for x in (109,223,337,451)]
        page=screen(*labels,*[(str(p),x,y) for p,(x,y) in zip(powers,controls)],
                    *((str(p),600+i*113,602) for i,p in enumerate(powers[:5])))
        pen=ImageDraw.Draw(page.image)
        for x,y in controls[:5]:
            pen.rectangle((x+28,y-109,x+44,y-93),fill=(248,116,27))
        with patch.object(page,"read",return_value="x1"):
            team=coverage.frontier(page)
            self.assertEqual(team["lineup"],powers[:5])
            self.assertEqual(team["zone"],"红石区")
            page._labels.pop()
            with self.assertRaises(Blocked):
                coverage.frontier_roster(page)

    def test_all_five_influence_rewards_must_shift_to_checkmarks(self):
        from PIL import ImageDraw
        def page(collected=False):
            ys=[(283 if collected else 219)+92*i for i in range(5)]
            rows=[("开拓目标",976,41),("拓界事件",115,111),("征讨期",90,151),
                  ("奖励总览",537,ys[0]-59),("势力排名奖励",275,666)]
            rows.extend((f"本势力影响力指数达到{n}%",590,y) for n,y in zip(range(20,101,20),ys))
            if not collected:
                rows.extend(("领取",1132,y) for y in ys)
                rows.append(("一键领取",1151,665))
            f=screen(*rows)
            if collected:
                pen=ImageDraw.Draw(f.image)
                for y in ys:
                    pen.ellipse((1119,y-13,1145,y+13),fill=(45,195,78))
                    pen.line([(1125,y),(1129,y+4),(1138,y-5)],fill="white",width=3)
            return f
        before,control=earned.influence_claim(page())
        self.assertEqual(control,(1151,665))
        self.assertEqual(earned.result_for("frontier-goals",before,page(True))["claimed"],
                         [20,40,60,80,100])
        with self.assertRaises(Blocked):
            earned.check_amounts("frontier-goals",before,screen(("100",280,392),("1500",869,392)))
        failed=page(True)
        ImageDraw.Draw(failed.image).rectangle((1114,634,1150,666),fill="black")
        with self.assertRaises(Blocked):
            earned.result_for("frontier-goals",before,failed)

    def test_suppression_orders_are_not_exploration_or_district_tasks(self):
        header=[("事务清单",640,105),("每日事务",418,169),("地区开拓",863,169)]
        rows=[(name,326,257+i*103) for i,name in enumerate(coverage.RAID_TASKS.values())]
        missing=screen(*header,*rows,("未达成",992,243),("未达成",992,348))
        self.assertFalse(coverage.frontier(missing)["complete"])
        with self.assertRaises(Blocked):
            earned.raid_orders(missing)
        ready=screen(*header,*rows,("领取",992,243),("未达成",992,348))
        state,xy=earned.raid_orders(ready)
        self.assertEqual((state["key"],xy),("raid",(992,243)))
        payout=screen(("15",581,392),("400",699,392))
        earned.check_amounts("frontier-raid-orders",state,payout)
        with self.assertRaises(Blocked):
            earned.check_amounts("frontier-raid-orders",dict(key="experience"),payout)
        with self.assertRaises(Blocked):
            earned.result_for("frontier-raid-orders",state,ready)
        wrong=screen(*header,rows[0],("在1次征讨行动中获得1600点以上的开拓经验",326,360),
                     ("领取",992,243),("领取",992,348))
        with self.assertRaises(Blocked):
            earned.raid_orders(wrong)

    def test_conquest_experience_is_a_preview_until_confirmed(self):
        f=screen(("任务完成",1010,119),("战区·白滩区",1008,167),("开拓经验",1008,292),
                 ("60",1008,331),("作战奖励",1008,461),("重新挑战",906,640),("确认",1111,640))
        state=coverage.frontier(f)
        self.assertFalse(state["threshold_met"] or state["retry"])
        self.assertEqual(state["rewards"],"unknown")
        f._labels.pop()
        with self.assertRaises(Blocked):
            coverage.frontier(f)

    def test_bounty_is_per_district_and_requires_combined_rewards(self):
        def district(score="34197", done=False, active=2):
            from PIL import ImageDraw
            rows=[("战区·"+name,130,126+i*76) for i,name in enumerate(coverage.ZONES)]
            rows += [("战区·旧镇区",551,146),(score,535,115)]
            if not done:
                rows.append(("一键领取",1175,672))
            for i,(title,n) in enumerate(zip(("常规","优越","破格","超群"),(6000,12000,18000,25000))):
                y=282+i*102
                rows += [(title+"报酬",407,y),(f"{n}/{n}",749,y)]
                if not done:
                    rows.append(("领取",1154,y+18))
            f=screen(*rows)
            f.image.putpixel((81,111+active*76),(250,250,250))
            if done:
                pen=ImageDraw.Draw(f.image)
                for i in range(4):
                    y=300+i*102
                    pen.ellipse((1141,y-13,1167,y+13),fill=(45,195,78))
                    pen.line([(1147,y),(1151,y+4),(1160,y-5)],fill="white",width=3)
            return f
        info,_=earned.bounty_claim(district())
        self.assertEqual(info["available"],[6000,12000,18000,25000,31000])
        earned.check_amounts("frontier-bounty",info,screen(("50",581,392),("1450",820,393)))
        with self.assertRaises(Blocked):
            earned.check_amounts("frontier-bounty",info,screen(("40",581,392),("950",820,393)))
        result=earned.result_for("frontier-bounty",info,district(done=True))
        self.assertEqual(result["claimed"],info["available"])
        self.assertEqual(len(earned.bounty_claim(district("30106/31000"))[0]["available"]),4)
        for page in (district(active=0),district("25049"),district("25049/35000"),district(done=True)):
            with self.assertRaises(Blocked):
                earned.bounty_claim(page)
        with self.assertRaises(Blocked):
            earned.result_for("frontier-bounty",info,district("34198",done=True))

    def test_frontline_passes_only_the_previous_receipt_and_stops_on_uncertainty(self):
        rows=[dict(status="verified",probe="second",item="frontline-login",points=1010),
              dict(status="verified",probe="third",item="frontline-supply",points=1030),
              dict(status="input_sent_effect_unverified",probe="fourth")]
        with patch.object(guest,"frontline_once",side_effect=rows) as step:
            answer=guest.frontline_rows(None,None,"initial",None,6)
            self.assertEqual([call.args[2] for call in step.call_args_list],["initial","second","third"])
            self.assertEqual(len(answer["claims"]),2)
            self.assertTrue(answer["do_not_retry"])
        with patch.object(guest,"frontline_once",side_effect=[rows[0],dict(status="no_visible_first_claim",points=1010)]):
            answer=guest.frontline_rows(None,None,"initial",None,4)
            self.assertEqual(answer["status"],"no_visible_first_claim")
            self.assertTrue(answer["game_action_performed"])
            self.assertEqual(answer["probe"],"second")
        for n in (0,True,7):
            with self.assertRaises(Blocked):
                guest.frontline_rows(None,None,"first",None,n)

    def test_frontline_requires_all_chests_even_above_one_thousand(self):
        from PIL import ImageDraw
        xs=(223,373,522,671,820)
        f=screen(("前线召集令",102,116),("POINTS",81,579),("1080",83,632),("已领取",1084,613),
                 *((str(200*(i+1)),x,695) for i,x in enumerate(xs)))
        pen=ImageDraw.Draw(f.image)
        for x in xs:
            with self.assertRaises(Blocked):
                coverage.frontline_full(f)
            pen.line([(x-10,615),(x-4,622),(x+11,607)],fill=(49,215,118),width=5)
        self.assertEqual(coverage.frontline_full(f)["points"],1080)

    def test_dispatch_uses_a_threshold_and_independent_material_cost(self):
        def level(progress,materials,action):
            return screen(("当前等级",271,168),("Lv.7",280,356),(progress,282,391),
                          (materials,296,575),(action,288,640),("同调数据上限350/3330",664,649))
        self.assertTrue(coverage.dispatch_level(level("350/300","20/6","升级"))["can_preview_upgrade"])
        self.assertEqual(coverage.dispatch_level(level("350/400","20/6","升级预览"))["missing_data"],50)
        with self.assertRaises(Blocked):
            coverage.dispatch_level(level("400/300","20/6","升级"))

    def test_boss_party_handles_split_and_combined_full_count(self):
        from PIL import ImageDraw
        labels=[("可部署人形",977,40),("攻击首领获取挑战点数",186,115),("作战开始",640,640)]
        slots=((1006,148),(1121,148),(1237,148),(1006,288))
        def team(header,total):
            frame=screen(*labels,*header,(str(total),785,42),
                         *((str(4000+i),x-36,y+103) for i,(x,y) in enumerate(slots)))
            pen=ImageDraw.Draw(frame.image)
            for x,y in slots:
                pen.rectangle((x-8,y-8,x+8,y+8),fill=(249,133,44))
            return frame
        for header in [[("4/4",604,42),("作战效能",684,41)],[("4/4|作战效能",655,41)]]:
            self.assertEqual(coverage.boss_deployment(team(header,16006))["total"],16006)
            with self.assertRaises(Blocked):
                coverage.boss_deployment(team(header,16009))
        with self.assertRaises(Blocked):
            coverage.boss_deployment(team([("3/4|作战效能",655,41)],16006))

    def test_lt_extra_mission_needs_a_full_bar_and_exact_three_rewards(self):
        from PIL import ImageDraw
        labels=[("剧情模式·上篇",130,135),("物资模式·上篇",130,220),("挑战模式·上篇",130,307),
                ("通关挑战模式关卡LT-1-1",429,153),("1/1",724,126),("领取",1150,151),
                ("1000",800,174),("6000",886,173),("6000",971,173),("一键领取",1122,657)]
        frame=screen(*labels)
        with self.assertRaises(Blocked):
            earned.destiny_claim(frame)
        ImageDraw.Draw(frame.image).rectangle((337,178,726,185),fill=(228,141,51))
        state,point=earned.destiny_claim(frame)
        self.assertEqual((state["earned"],point),(["LT-1-1"],(1122,657)))
        for bad in (0,2000):
            loot=screen(("6000",520,392),(str(bad),640,392),("6000",760,392))
            with self.assertRaises(Blocked):
                earned.check_amounts("destiny-goals",state,loot)
        earned.check_amounts("destiny-goals",state,screen(("6000",520,392),("1000",640,392),("6000",760,392)))
        with self.assertRaises(Blocked):
            earned.result_for("destiny-goals",state,frame)

    def test_boss_score_preview_and_advance_are_not_a_sweep(self):
        common=[("常规挑战",980,49),("歧路挑战",1161,49),("当前层级3/9",109,150),
                ("消耗2/1",1089,603),("自律",855,655)]
        for progress,control,state in (("0/5","未完成","review_first_attempt"),
                                       ("5/5","可领取","review_earned"),
                                       ("5/5","进阶至下一层级","review_advance")):
            page=screen(*common,("挑战目标"+progress,1019,337),(control,1103,412))
            self.assertEqual(coverage.boss(page)["status"],state)
        score=[("任务完成",1010,119),("OT-4-1层级四·争锋",1008,166),("挑战点数",1008,397),
               ("20000",1009,445),("最高挑战点数:0",993,520),
               ("重新挑战",906,640),("确认结算",1111,640)]
        with self.assertRaises(Blocked):
            coverage.boss_score(screen(*score))
        info=coverage.boss_score(screen(*score,("新纪录!",1003,487)))
        self.assertFalse(info["settled"])
        self.assertTrue(info["new_record"])

    def test_only_an_empty_selected_boss_squad_can_be_filled(self):
        slots=[{"power":1000+i,"selected":False,"center":[110+120*(i%4),180+130*(i//4)]}
               for i in range(12)]
        view=dict(cards=slots,squads=[[None]*4 for _ in range(3)],active=2,mode="branch")
        wanted=[1000,1002,1003,1001]
        self.assertEqual(len(boss_team.approved_slots(view,2,wanted)),4)
        changed=[dict(c,selected=i==0) for i,c in enumerate(slots)]
        second=[[None]*4,[1000,None,None,None],[None]*4]
        current=dict(view,squads=second,cards=changed)
        boss_team.check_progress(view,current,2,wanted,1)
        for wrong in (dict(view,active=1),current,dict(view,squads=[second[1],[None]*4,[None]*4]),
                      dict(view,cards=slots+[slots[1]])):
            with self.assertRaises(Blocked):
                boss_team.approved_slots(wrong,2,wanted)
        with self.assertRaises(Blocked):
            boss_team.check_progress(view,dict(current,cards=slots),2,wanted,1)
        with self.assertRaises(Blocked):
            boss_team.approved_slots(view,2,[1000]*4)

    def test_boss_earned_goal_rejects_unmet_or_repeated_offer(self):
        def goal(title, count, label):
            return screen(("挑战目标",635,90),("完成所有挑战目标后可提升挑战层级",649,635),
                          (f"挑战评级达到{title}(采集点数达到10000)",345,183),(count,707,183),
                          ("65",802,222),(label,1047,198))
        ready=goal("优秀","1/1","领取")
        info,pt=earned.boss_goal_claim(ready)
        self.assertEqual(pt,(1047,198))
        with self.assertRaises(Blocked):
            earned.result_for("boss-goals",info,ready)
        with self.assertRaises(Blocked):
            earned.boss_goal_claim(goal("优秀","0/1","领取"))
        locked=goal("极佳","0/1","未完成")
        self.assertFalse(earned.result_for("boss-goals",info,locked)["available"])
        with self.assertRaises(Blocked):
            earned.boss_goal_claim(locked)

    def test_branch_only_claims_participation_and_rechecks_same_boss(self):
        def goal(name="壁瘤棘虫", second=None, amount=100, count="1/1", kill=False):
            first=f"阶段一击杀{name}1次" if kill else f"完成{name}挑战1次"
            stage="二" if kill else "一"
            return screen(("挑战目标",635,90),("岐路挑战",1164,46),(first,259,183),
                          (f"阶段{stage}击杀{second or name}1次",268,309),
                          (count,707,183),(str(amount),802,221),
                          ("未完成" if count=="0/1" else "领取",1047,198))
        state,point=earned.boss_goal_claim(goal())
        self.assertEqual(point,(1047,198))
        self.assertFalse(earned.result_for("boss-goals",state,
                         goal(kill=True,amount=120,count="0/1"))["available"])
        for bad in (goal(second="蓝雪球"),goal(amount=120),goal(count="0/1"),goal(kill=True)):
            with self.assertRaises(Blocked):
                earned.boss_goal_claim(bad)
        for bad in (goal(),goal("蓝雪球",kill=True)):
            with self.assertRaises(Blocked):
                earned.result_for("boss-goals",state,bad)

    def test_challenge_stage_rejects_cost_or_mismatched_number(self):
        from PIL import ImageDraw
        headers=[("挑战模式·上篇",640,38),("挑战模式",640,67),("特殊奖励",937,457),
                 ("绝境应战I",946,115),("推荐等级50",939,82),("挑战",1087,661),("100",935,549)]
        def stage(*extra):
            frame=screen(*headers,*extra)
            draw=ImageDraw.Draw(frame.image)
            draw.rectangle((107,180,110,580),fill=(224,48,30))
            draw.ellipse((202,512,230,540),outline=(136,136,136),width=2)
            return frame
        match=("LT-1-1",216,430)
        self.assertEqual(challenge.stage_info(stage(match))["stage"],"LT-1-1 绝境应战I")
        for labels in [(("LT-1-2",216,430),), (match,("消耗1",1034,608)),
                       (match, ("确认购买",631,581)),(match,("自律",901,653))]:
            with self.assertRaises(Blocked):
                challenge.stage_info(stage(*labels))

    def test_challenge_preset_needs_all_four_selections_and_sum(self):
        from PIL import ImageDraw
        labels=[("我的人形",984,40),("使用整备室配置",1036,93),("部署人形",490,42),
                ("4/4",608,41),("全部歼灭",116,115),("作战效能",686,42),("作战开始",640,640)]
        slots=((1006,206),(1120,206),(1239,206),(1006,346))
        for i,(x,y) in enumerate(slots):
            labels.extend([("预设人形",x-34,y+71),(str(4000+i),x-34,y+101)])
        def deploy(total):
            frame=screen(*labels,(str(total),784,42))
            pen=ImageDraw.Draw(frame.image)
            for x,y in slots:
                pen.rectangle((x-8,y-8,x+8,y+8),(249,133,44))
            pen.rectangle((495,622,788,661),(229,174,52))
            return frame
        self.assertEqual(challenge.preset(deploy(16006)),[4000,4001,4002,4003])
        with self.assertRaises(Blocked):
            challenge.preset(deploy(16008))
        page=deploy(16006)
        ImageDraw.Draw(page.image).rectangle((990,328,1020,364),(97,96,105))
        with self.assertRaises(Blocked):
            challenge.preset(page)

    def test_lt3_requires_fifth_slot_and_existing_support(self):
        from PIL import ImageDraw
        frame=screen(("我的人形",984,40),("使用整备室配置",1036,93),("部署人形",490,42),
                     ("好友助战",1125,40),("全部歼灭",116,115),("作战开始",640,640),("26006",784,42))
        pen=ImageDraw.Draw(frame.image)
        for i,(x,y) in enumerate(((1006,206),(1120,206),(1239,206),(1006,346))):
            frame._labels.append(Label(str(4000+i),1,(x-35,y+98,x-33,y+100)))
            pen.rectangle((x-8,y-8,x+8,y+8),(249,133,44))
        pen.rectangle((495,622,788,661),(229,174,52))
        with patch.object(frame,"read",return_value="5/5"):
            self.assertRaises(Blocked,challenge.preset,frame,support=3)
            pen.rectangle((345,398,353,405),(249,170,44))
            self.assertEqual(challenge.preset(frame,support=3),[4000,4001,4002,4003,10000])
            self.assertRaises(Blocked,challenge.preset,frame)
            pen.rectangle((990,328,1020,364),(97,96,105))
            self.assertRaises(Blocked,challenge.preset,frame,support=3)

    def test_challenge_box_pair_checks_codes_even_in_reverse_order(self):
        from PIL import ImageDraw
        def pair(dx,dy):
            frame=screen()
            pen=ImageDraw.Draw(frame.image)
            for x in (934+dx,1026+dx):
                pen.rectangle((x+18,533+dy,x+35,546+dy),(34,177,210))
                pen.rectangle((x-35,600+dy,x+35,604+dy),(202,163,26))
                pen.rectangle((x-20,550+dy,x+18,560+dy),(232,232,232))
            return frame
        offer,loot=pair(0,0),pair(28,-147)
        with patch.object(loot,"read",side_effect=["1","02","1","01"]), \
                patch.object(offer,"read",side_effect=["1","01","1","02"]):
            challenge.box_pair(loot,3,offer)
        for n,codes in ((3,["1","01","1","01"]),(4,["1","01","1","02"])):
            with patch.object(offer,"read",side_effect=codes):
                self.assertRaises(Blocked,challenge.box_pair,offer,n)

    def test_auto_requires_off_switch_and_live_combat_controls(self):
        import numpy as np
        from PIL import ImageDraw
        frame=screen(("行动结束",1170,529),("击杀所有敌方单位10/13",190,145),
                     ("助战队员",210,580),("3000/3000",315,693))
        template=np.full((24,31,3),220,dtype=int)
        self.assertRaises(Blocked,challenge.paused_turn,frame,template)
        ImageDraw.Draw(frame.image).rectangle((1071,26,1101,49),(220,220,220))
        self.assertEqual(challenge.paused_turn(frame,template)[1],"助战队员")
        frame._labels.append(Label("重演中",1,(1100,19,1178,55)))
        self.assertRaises(Blocked,challenge.paused_turn,frame,template)

    def test_lt5_frame_reward_requires_the_reviewed_icon(self):
        from PIL import ImageDraw
        def make(x,y,color):
            frame=screen()
            pen=ImageDraw.Draw(frame.image)
            pen.rectangle((x-39,y-43,x+39,y+42),(170,162,153))
            pen.rectangle((x-32,y-28,x+32,y+28),outline=color,width=4)
            pen.rectangle((x+18,y-35,x+35,y-22),(34,177,210))
            pen.rectangle((x-35,y+31,x+35,y+35),(202,163,26))
            return frame
        offer=make(934,566,(90,35,31))
        challenge.special_loot(make(1008,419,(90,35,31)),5,offer)
        with self.assertRaises(Blocked):
            challenge.special_loot(make(1008,419,(255,255,255)),5,offer)
        self.assertRaises(Blocked,challenge.special_loot,screen(),5)

    def test_challenge_wallet_tracks_stamina_digits(self):
        from PIL import ImageDraw
        for value,offset in (("7",20),("23",10),("112",0)):
            frame=screen(("战役推进",1103,95),("委托",836,666))
            pen=ImageDraw.Draw(frame.image)
            pen.rectangle((302-offset,668,313-offset,675),(34,177,210))
            with patch.object(frame,"read",side_effect=[value+"/240","12345"]) as read:
                self.assertEqual(challenge.home(frame),(int(value),12345))
                self.assertEqual(read.call_args.args[0],(318-offset,656,375-offset,689))
            with patch.object(frame,"read",return_value="1234/240"):
                self.assertRaises(Blocked,challenge.home,frame)
            pen.rectangle((268,668,281,675),(34,177,210))
            self.assertRaises(Blocked,challenge.home,frame)

    def test_first_clear_does_not_exit_another_stage_or_request_repeat(self):
        title=[("任务完成",1010,119),("LT-1-2绝境应战II",1008,164)]
        roster=screen(*title,("指挥官等级50",133,632))
        payout=[("作战奖励",1008,356),("100",1009,446),("伤害统计",149,641),("确认",1008,640)]
        self.assertEqual(challenge.result(roster,2,loot=False),(922,676))
        self.assertEqual(challenge.result(screen(*title,*payout),2,loot=True),(1008,640))
        for n,extra in ((1,[]),(2,[("再次挑战",891,638)]),(2,[("100",1003,436)])):
            with self.assertRaises(Blocked):
                challenge.result(screen(*title,*payout,*extra),n,loot=True)

    def test_pending_exercise_and_activation_are_not_successes(self):
        from tempfile import TemporaryDirectory
        from datetime import datetime,timezone
        from supervised_evidence import save
        from gf2_native import journal_root
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            now=datetime(2026,12,31,4,0,tzinfo=timezone.utc)
            folder=journal_root(root)/"2026-12-31"
            folder.mkdir(parents=True)
            save(folder/"exercise-2.json",dict(day="2026-12-31",phase="exercise",ticket=2,
                                               status="reserved_no_replay"))
            save(folder/"earned-orders-2.json",dict(phase="earned-orders",status="effect_unverified"))
            self.assertEqual(exercise.audit(root,now),dict(status="unresolved_no_replay",verified_wins=[]))
            self.assertEqual(earned.audit(root,now)["earned-orders"],dict(status="unresolved_no_replay",verified=0))

    def test_weights_and_slots_never_imply_claim_outcome(self):
        labels=[("仓库",117,36),("转移全部",308,664),("整理背包",491,664)]
        info=coverage.relic_warehouse(screen(*labels,("仓库(19/20)",813,106),("K45.2/45.0",523,100)))
        self.assertEqual(info["free_slots"],1)
        self.assertTrue(info["overweight"])
        self.assertEqual(info["claim_status"],"unknown")
        with self.assertRaises(Blocked):
            coverage.relic_warehouse(screen(*labels,("仓库(41/20)",813,106),("K22.3/56.2",523,100)))

    def test_level_resolution_only_follows_the_interrupted_native_claim(self):
        broken={"status":"effect_unverified","phase":"daily-rewards","result_image":{"path":"name"},
                "do_not_retry":True}
        handled={"status":activity.STATUS,"do_not_retry":True}
        with patch.object(activity,"complete",return_value=handled) as recover:
            for code, value in [(0,broken),(3,dict(broken,phase="mail")),
                                (3,dict(broken,result_image=None)),(3,dict(broken,do_not_retry=False))]:
                response=dict(result=value)
                self.assertEqual(workflow.settle_gf2_activity(code,response),(code,response))
            recover.assert_not_called()
            code,result=workflow.settle_gf2_activity(3,{"attempts":1,"result":broken})
            self.assertEqual((code,result["result"],result["attempts"]),(0,handled,1))
            self.assertEqual(result["native_status"],"effect_unverified")
            recover.assert_called_once()
            self.assertIs(recover.call_args.kwargs["native"],broken)
        with patch.object(activity,"complete",side_effect=Blocked("different popup")):
            code,result=workflow.settle_gf2_activity(3,{"result":broken})
            self.assertEqual((code,result["result"],result["level_review"]),(3,broken,"different popup"))

    def test_relic_still_available_is_a_failure_and_cannot_be_a_reward(self):
        from PIL import ImageDraw
        labels=[("索米的关怀",645,146),("当前探遗深度2,可获取以下权益",680,190),
                ("每日补给",664,253),("每日紧急援助",964,253),("今日剩余:2次",964,521)]
        def panel(*extra):
            frame=screen(*labels,*extra)
            ImageDraw.Draw(frame.image).rectangle((589,504,729,543),fill=(250,214,72))
            return frame
        claim=("领取",663,521)
        self.assertEqual(relic.still_claimable(panel(claim),2)[0],"今日剩余:2次")
        invalid=[panel(("今日已领取",663,521)),panel(claim,("获得道具",668,145)),
                 panel(("领取",964,521)),screen(*labels,claim)]
        for frame in invalid:
            with self.assertRaises(Blocked):
                relic.still_claimable(frame,2)
        with self.assertRaises(Blocked):
            relic.still_claimable(panel(claim),3)

    def test_commander_level_and_four_separate_activity_checks(self):
        from PIL import ImageDraw
        level=[("指挥官等级提升",660,415),("情报拼图+30",612,530),("32",638,284)]
        activity.read_level(screen(*level),32)
        with self.assertRaises(Blocked):
            activity.read_level(screen(*level),31)
        with self.assertRaises(Blocked):
            activity.read_level(screen(*level,("确认",631,636)),32)
        positions=(68,149,229,309)
        page=screen(("每日订单",626,49),("日活跃度报酬",147,122),("80/80",220,173),
                    ("已全部领取",177,296),*((str(n*20),x,234) for n,x in enumerate(positions,1)))
        pen=ImageDraw.Draw(page.image)
        for x in positions:
            with self.assertRaises(Blocked):
                activity.read_chests(page,True)
            pen.ellipse((x-11,248,x+11,270),fill=(244,101,27))
            pen.line([(x-6,258),(x-2,262),(x+7,253)],fill=(249,249,249),width=4)
        self.assertEqual(activity.read_chests(page,True),80)

    def test_mail_navigation_needs_specific_icons_and_has_no_claim_controls(self):
        import numpy as np
        import gf2_cycle as flow
        for phase in ("open-smart-screen","open-smart-mail","enter-daily"):
            anchors=flow.NAV[phase]
            def scan(roi,expr):
                return ["yes"] if (roi,expr) in anchors else []
            self.assertEqual(flow.classify(phase,scan)["state"],"ready")
            self.assertEqual(flow.classify(phase,lambda *a: [])["state"],"unknown")
            self.assertNotIn(phase,flow.WRITE_ANCHORS)
        image=np.zeros((720,1280,3),dtype=np.uint8)
        for mail in (True,False):
            with self.assertRaises(Blocked):
                coverage.smart_icon(image,mail=mail)
        image[521:543,87:99]=(88,201,221)
        self.assertEqual(coverage.smart_icon(image,mail=False),(92,532))
        image[138:153,958:983]=210
        with self.assertRaises(Blocked):
            coverage.smart_icon(image,mail=True)
        image[145:147,968:974]=57
        self.assertEqual(coverage.smart_icon(image,mail=True),(970,145))
        with self.assertRaises(Blocked):
            coverage.smart_icon(image[:600],mail=True)

    def test_achievement_tab_needs_exact_row_and_higher_score_after_reward(self):
        tabs = [("危途见证",980,49),("征程丰碑",1161,49)]
        for title, y in (("里程碑",248), ("战勋记录",258)):
            def page(count, *, row=None, button=False, tab=title):
                labels = [*tabs,(tab,93,132),(f"{count}/1000",1190,138)]
                if row:
                    labels.extend([(row,910,223),("领取",1151,y)])
                if button:
                    labels.append(("一键领取",1122,657))
                return screen(*labels)
            for wrong in (page(11,row="3/4",button=True),page(11,row="4/4"),page(11,button=True)):
                with self.assertRaises(Blocked):
                    earned.achievement_claim(wrong)
            before, xy = earned.achievement_claim(page(11,row="4/4",button=True))
            merged=page(".11",row="4/4",button=True)
            with patch.object(merged,"read",return_value="11/1000"):
                if title=="战勋记录":
                    self.assertEqual(earned.achievement_claim(merged)[0],before)
                else:
                    self.assertRaises(Blocked,earned.achievement_claim,merged)
            with patch.object(merged,"read",return_value="111/1000"):
                self.assertRaises(Blocked,earned.achievement_claim,merged)
            self.assertEqual(xy,(1122,657))
            self.assertEqual(earned.result_for("achievements",before,page(13))["score"],13)
            other="里程碑" if title=="战勋记录" else "战勋记录"
            for wrong in (page(11), page(13,button=True), page(13,tab=other)):
                with self.assertRaises(Blocked):
                    earned.result_for("achievements",before,wrong)

    def test_exercise_caps_and_excludes_finished_cards(self):
        labels=[("2/3",1220,41),("免费5/5",1020,671),("刷新",1166,671)]
        for i in range(5):
            x=88+248*i
            labels.extend([("作战效能",x,388),("当前积分",x,455),(str(1500+i),x,417),
                           ("挑战成功" if i==0 else f"胜利+{12-i}",x,350)])
        page=coverage.attack_list(screen(*labels))
        self.assertEqual(page["finished"],[1])
        self.assertEqual(exercise.opponent(page,1600)["power"],1501)
        for limit in (1500,0,-1,True,None):
            with self.assertRaises(Blocked):
                exercise.opponent(page,limit)
        with self.assertRaises(Blocked):
            exercise.opponent(dict(page,tickets=0),1600)

    def test_exercise_promotions_are_separate_results(self):
        promoted=screen(("您已晋升至精英·一",639,533),("点击屏幕任意位置继续",641,659))
        self.assertTrue(exercise.promotion(promoted))
        with self.assertRaises(Blocked):
            exercise.victory(promoted,score=True)
        score=screen(("对战胜利",1007,360),("伤害统计",150,642),("积分:381/421",883,397))
        self.assertIsNone(exercise.promotion(score))
        self.assertEqual(exercise.victory(score,score=True),"积分:381/421")

    def test_third_supply_requires_exact_daily_title_and_source(self):
        controls=[("班组领取记录",129,107),("分配中",705,105),("领取全部",979,640),
                  ("要务补给·一",594,155),("领取",1126,254),("要务补给·一",594,317),
                  ("领取",1126,416),("每日补给·五",596,478)]
        correct = [("来源:每日刷新",1165,478),("领取",1126,577)]
        self.assertEqual(coverage.squad_daily_button(screen(*controls,*correct)),[1688,864])
        for invalid in ([("来源:委托触发",1165,478),correct[1]],correct[:1],
                        [correct[0],("领取",1127,557)],correct+[("每日补给·五",599,317)]):
            with self.assertRaises(Blocked):
                coverage.squad_daily_button(screen(*controls,*invalid))

    def test_stock_rejects_overflow_and_other_refills(self):
        from PIL import ImageDraw
        controls=[("情报拼图补充",640,151),("快速取出调度室储存情报拼图",640,386),
                  ("取消",485,547),("确认",829,547),("1000",1213,40),("1000",873,323),
                  ("40/40",128,427),("40",406,323),("取出数量40",641,427)]
        page = screen(*controls,("200/240",1057,40))
        with self.assertRaises(Blocked):
            coverage.stored_puzzle(page)
        draw = ImageDraw.Draw(page.image)
        for x in (342,465):
            draw.rectangle((x,226,x+3,343),fill=(240,132,42))
        self.assertEqual(coverage.stored_puzzle(page)["stored"],40)
        page._labels[-1]=Label("201/240",1,(1055,38,1059,42))
        with self.assertRaises(Blocked):
            coverage.stored_puzzle(page)

    def test_expanded_storage_reads_sixty_and_rejects_one_point_overflow(self):
        from PIL import ImageDraw
        page=screen(("情报拼图补充",640,151),("快速取出调度室储存情报拼图",640,386),
                    ("取消",485,547),("确认",829,547),("1000",1213,40),("1000",873,323),
                    ("60/60",128,427),("60",406,323),("取出数量60",641,427),("180/240",1057,40))
        for x in (342,465):
            ImageDraw.Draw(page.image).rectangle((x,226,x+3,343),fill=(240,132,42))
        self.assertEqual(coverage.stored_puzzle(page)["storage_capacity"],60)
        page._labels[-1]=Label("181/240",1,(1055,38,1059,42))
        with self.assertRaises(Blocked):
            coverage.stored_puzzle(page)

    def test_plant_reward_has_its_own_counter_and_checkmark(self):
        labels=[("种植奖励",640,77),("花朵盛放值",289,222),("累积浇灌7天(8/7)",571,152),
                ("累积浇灌30天(15/30)",600,296),("未达成",1028,337),
                ("累积浇灌60天(46/60)",600,441),("未达成",1028,482)]
        before,point=earned.plant_claim(screen(*labels,("领取",1028,193)))
        self.assertEqual(point,(1028,193))
        after=screen(*labels)
        after.green_tick=lambda x,y,r: y==193
        self.assertTrue(earned.result_for("plant-rewards",before,after)["claimed"])
        with self.assertRaises(Blocked):
            earned.plant_claim(after)
        with self.assertRaises(Blocked):
            earned.plant_claim(screen(*labels,("领取",1028,337)))

    def test_viii_requires_selection_three_goals_and_active_auto(self):
        from PIL import ImageDraw
        page = screen(("决策构象",152,149),("08",99,630),("异维构象VIII",233,624),
                      ("推荐等级55",209,659),("作战奖励",894,482),("20",1069,600),("自律",905,653))
        pen = ImageDraw.Draw(page.image)
        pen.rectangle((45,589,788,591),fill=(238,145,54))
        for y in (230,261,293):
            pen.rectangle((850,y-5,862,y+5),fill=(244,186,38))
        with self.assertRaises(Blocked):
            study.top_tier(page)
        pen.rectangle((840,629,896,658),fill=(204,204,211))
        self.assertEqual(study.top_tier(page),"异维构象VIII")
        pen.rectangle((845,277,878,313),fill="black")
        with self.assertRaises(Blocked):
            study.top_tier(page)

    def test_defense_page_is_not_an_attack_list(self):
        labels=[("3/3",1220,41),("免费5/5",1020,671),("刷新",1166,671)]
        for i in range(5):
            x=88+248*i
            labels.extend([("作战效能",x,388),("当前积分",x,455),("胜利+9",x,351),(str(6300+i),x,417)])
        self.assertEqual(coverage.attack_list(screen(*labels))["tickets"],3)
        for invalid in (labels[:-1],labels+[("布设防御",833,664)],labels+[("确认",617,310)]):
            with self.assertRaises(Blocked):
                coverage.attack_list(screen(*invalid))

    def test_grouped_rewards_are_observed_once(self):
        start = week.read(room())
        end = week.read(room((5,10,15)))
        self.assertEqual(week.next_tier(start[1]),10)
        week.check_change(start,end,10)
        self.assertIsNone(week.next_tier(end[1]))
        self.assertEqual(end[1][25],"locked")
        for result in (start,week.read(room((5,10),10)),week.read(room((10,15)))):
            with self.assertRaises(Blocked):
                week.check_change(start,result,10)

    def test_wrong_tier_or_missing_marker_blocks(self):
        for f in (room((5,25)),room((5,10),5)):
            with self.assertRaises(Blocked):
                week.read(f)
        facts = dict(tier=10,progress=15,exact_weekly_tier_only=True)
        self.assertEqual(guest.weekly_dispatch_target("dispatch-weekly-10",facts),[349,827])
        for invalid in (dict(tier=15),dict(progress=5),dict(tier=True),dict(progress=26)):
            with self.assertRaises(Blocked):
                guest.weekly_dispatch_target("dispatch-weekly-10",{**facts,**invalid})

    def test_routes_require_proof_and_no_raw_coordinates(self):
        for name in ("dispatch-milestones","dispatch-assessment"):
            step = workflow.GF_PROFILE_STEPS[name]
            args = argparse.Namespace()
            self.assertNotIn("--execute",workflow.step_command("gf2",step,args,"preview"))
            with self.assertRaises(ValueError):
                workflow.step_command("gf2",step,args,"execute")
            args.probe_proof = "frame.json"
            self.assertIn("--execute",workflow.step_command("gf2",step,args,"execute"))
            args.xy = [1,2]
            with self.assertRaises(ValueError):
                workflow.step_command("gf2",step,args,"execute")

    def test_disconnected_desktop_lock_is_unknown(self):
        with patch.object(garden,"guest_host_session",return_value=dict(state="disconnected")):
            self.assertEqual(garden.desktop_state(),"unknown")

    def test_paid_neighbor_is_only_an_archived_effect(self):
        before = screen(("每日补给箱",480,144),("免费",1090,154),("日限购1/1",225,331),
                        ("购买",844,604),("320",1187,36))
        post = screen(("每日补给箱",144,62),("每日晶条礼包",458,146),("购买",830,606),("320",1187,36))
        reward = screen(("获得道具",616,113),("点击空白处关闭",626,619),("500",617,392))
        hit = screen(("500",617,392))
        self.assertEqual(box.inspect_frames(before,hit,reward,post),(320,500))
        with self.assertRaises(Blocked):
            box.inspect_frames(before,screen(("501",617,392)),reward,post)
        post._labels.pop()
        with self.assertRaises(Blocked):
            box.inspect_frames(before,hit,reward,post)

    def test_assessment_never_trains_or_gives_a_gift(self):
        from PIL import ImageDraw
        frame = screen(("调度考核",229,125),("考核清单",513,170),("考核进度",224,342),
                       ("测试员",334,206),("0/3",401,343),("等级提升",513,234),("前往",1000,244),
                       ("心意赠礼",511,335),("1/1",749,335),("领取",1005,346),
                       ("作战记录",511,438),("前往",1009,448),("一键领取",963,535))
        with self.assertRaises(Blocked):
            earned.assessment_claim(frame)
        pen=ImageDraw.Draw(frame.image)
        for x,y in ((1005,346),(963,535)):
            pen.rectangle((x-43,y-15,x+43,y+15),fill=(247,170,24))
        before,point = earned.assessment_claim(frame)
        self.assertEqual((before["rows"],point),(["心意赠礼"],(963,535)))
        after = dict(before,rows=[],completed=1)
        earned.verify_assessment(before,after)
        for wrong in (before,dict(after,name="其他"),dict(after,completed=0)):
            with self.assertRaises(Blocked):
                earned.verify_assessment(before,wrong)
        frame._labels.append(Label("消耗坍塌晶条",1,(322,225,460,253)))
        with self.assertRaises(Blocked):
            earned.assessment_claim(frame)

    def test_total_is_separate_from_progress(self):
        total = dict(name="测试员",completed=3,total=True,claimed=False,rows=[])
        with self.assertRaises(Blocked):
            earned.verify_assessment(total,total)
        earned.verify_assessment(total,dict(total,total=False,claimed=True))

    def test_claim_is_separate_from_activity_chests(self):
        def page(count, points, ready):
            labels = [("每日订单",615,49),("日活跃度报酬",114,126),(f"每日指标{count}/13",464,125),
                      (f"{points}/80",236,192),("每日指标:签到",568,464),("1/1",440,479),
                      ("一键领取",1084,641),("领取全部",191,302)]
            if ready:
                labels.append(("领取",1141,479))
            return screen(*labels)
        before,point = earned.earned_orders(page(0,0,True))
        self.assertEqual(point,(1084,641))
        result = earned.order_change(before,page(3,40,False))
        self.assertFalse(result["claimed_all"])
        for bad in (page(0,20,False),page(3,0,False)):
            with self.assertRaises(Blocked):
                earned.order_change(before,bad)
        with self.assertRaises(Blocked):
            earned.earned_orders(page(3,40,False))
