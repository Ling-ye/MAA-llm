"""Verify the active preset and observe leader switches on a search route."""
import re
import time

from azur_cloud import ScreenTimeout, field, observed_hud, output, words, world
from azur_flight_scan import Patrol, SWITCH_SECONDS
from azur_flight_trial import roster_list_proof
from azur_navigation import position, travel
from .assets import ok_module
from .patrol_area import excluded, patrol_travel
from .takeoff import recover
from project_paths import runtime_root


def open_formation(client, atlas, landing=None, destination=None, *, avoid_patrol_city=True):
    frame = field(client)
    hud = observed_hud(frame)
    if hud["in_combat"] or hud["hazard_vignette"]:
        raise RuntimeError("Unsafe field for formation inspection")
    if hud["is_flying"]:
        # L is rejected while airborne. Use a verified teleport landing before
        # opening formation; dropping a mount at an unknown height can cause damage.
        if landing is None:
            if destination is None:
                destination, _ = position(client, atlas)
            transfer = patrol_travel if avoid_patrol_city else travel
            landing = transfer(client, atlas, destination)
        if avoid_patrol_city and excluded(atlas.map["Id"], landing["position"]):
            raise RuntimeError("Formation landing is inside the multiplayer city buffer")
        client.watch.fix(atlas, landing["position"])
        frame = field(client)
        landed = observed_hud(frame)
        if landed["in_combat"] or landed["hazard_vignette"]:
            raise RuntimeError("Safe ground for formation inspection not confirmed after teleport")
        if landed["is_flying"]:
            controls = "".join(r["text"] for r in words(frame, (1540, 555, 1900, 851)))
            if "退出骑乘" not in controls:
                raise RuntimeError("Dismount control missing at verified teleport landing")
            client.key("t")
            from azp.flight import detect_mount_state
            client.wait(lambda im: detect_mount_state(im, observed_hud(im)) == "on_foot",
                        description="on foot at the teleport landing")
    client.key("l")


def verify_pair(client, atlas, landing=None, destination=None, *, avoid_patrol_city=True):
    open_formation(client, atlas, landing, destination, avoid_patrol_city=avoid_patrol_city)
    def names(im, area):
        return {r["text"]: r["center"] for r in words(im, area)
                if re.fullmatch(r"第[一二三四五六七八九十0-9]+小队", r["text"])}
    header = (1500, 2, 1880, 110)
    frame = client.wait(lambda im: len(names(im, header)) == 1, description="selected formation")
    active, center = next(iter(names(frame, header).items()))
    # Clicking the name opens its rename dialog. The list button sits to its
    # right in the 1920-wide logical coordinates of the bound cloud backend.
    client.click((1770, center[1]))
    area = (42, 103, 820, 1020)
    selected = client.wait(lambda im: len(names(im, area))>=2, description="preset list")
    for _ in range(3):
        if active in names(selected, area):
            break
        if active not in names(selected, header):
            raise RuntimeError("Selected preset changed")
        client.check()
        w,h = selected.size
        if not client.maa.post_swipe(round(.33*w),round(.77*h),round(.33*w),round(.23*h),500).wait().succeeded:
            raise RuntimeError("Could not scroll the preset list")
        time.sleep(.9)
        selected = client.frame()
    if active not in names(selected,area):
        raise RuntimeError("Active row missing from preset list")
    active_y = names(selected, area)[active][1]*selected.height/1080

    def empty_companions(im):
        import numpy as np
        rows = names(im, area)
        if active not in names(im, header):
            return False
        return any(roster_list_proof(np.asarray(selected), active_y, p[1]*im.height/1080,
                                     reference_rgb=np.asarray(im), allow_third=True)["ok"]
                   for name, p in rows.items() if name != active and p[1] + 115 < 900)
    if not empty_companions(selected):
        # Later presets may be clipped below the list. Keep the selected row
        # in memory and use the same panel's newly visible empty reference.
        client.check()
        w,h = selected.size
        if not client.maa.post_swipe(round(.35*w),round(.72*h),round(.35*w),round(.37*h),460).wait().succeeded:
            raise RuntimeError("Preset list drag failed")
        client.wait(empty_companions, description="confirmed empty reference and all active companion slots empty")
    client.key("esc")
    client.wait(lambda im: active in names(im, header))
    client.key("esc")
    return client.wait(world)


class Refresh:
    def remember_team(self, frame):
        """Only keep portraits in memory while this connected session owns input."""
        import numpy as np

        module = ok_module("team_portraits")
        image = np.asarray(frame.convert("RGB"))[:, :, ::-1]
        slots = self.read_hud(image)
        if not all(slots[:2]):
            return
        self.team = {i: module.slot_portrait(image, i) for i, value in enumerate(slots) if value}
        self.owner = self.client.window.hwnd, self.client.window.pid

    def same_team(self, client):
        import numpy as np
        from .takeoff import mount_mode

        if client is not self.client or getattr(self, "owner", None) != (
            client.window.hwnd,
            client.window.pid,
        ):
            return False
        module = ok_module("team_portraits")
        for _ in range(2):
            client.check()
            frame = client.frame()
            if mount_mode(frame) not in ("on_foot", "flying", "grounded_mount"):
                return False
            image = np.asarray(frame.convert("RGB"))[:, :, ::-1]
            slots = self.read_hud(image)
            if {i for i, v in enumerate(slots) if v} != self.team.keys():
                return False
            for i, ref in self.team.items():
                if not module.portrait_score(module.slot_portrait(image, i), ref) >= 0.82:
                    return False
            time.sleep(0.15)
        return True

    @classmethod
    def airborne(cls, client):
        """Reattach after an operator check of the current aerial preset. No cached slot guesses."""
        instance = cls.__new__(cls)
        instance.client = client
        instance.read_hud = ok_module("team_portraits").read_team_hud
        instance.confirmed_switches = 0
        instance.hp_by_slot = {}
        instance.label_by_slot = {}
        instance.patrol = Patrol(time.monotonic()+SWITCH_SECONDS)
        frame = client.frame()
        if instance.badge(frame) is None:
            import numpy as np
            for im in (frame,client.frame()):
                hud = observed_hud(im)
                slots = instance.read_hud(np.asarray(im.convert("RGB"))[:,:,::-1])
                if not (hud["in_world_hud"] and hud["is_flying"] and
                        not any(hud[k] for k in ("in_combat","loading","confirm_dialog","hazard_vignette"))
                        and len(slots)==3 and all(25<v<100 for v in slots)):
                    raise RuntimeError("Cannot confirm the airborne roster on resume")
            client.key("1")
            time.sleep(.45)
            frame, sample = instance.flight_sample(expected=1)
        else:
            frame, sample = instance.flight_sample(frame)
        instance.flight_sample(client.frame(), expected=sample["leader"])
        instance.remember_team(frame)
        return instance

    def __init__(self, client, atlas, landing=None, destination=None, record_takeoff=output, *, avoid_patrol_city=True):
        self.read_hud = ok_module("team_portraits").read_team_hud
        self.client = client
        self.confirmed_switches = 0
        self.hp_by_slot = {}
        self.label_by_slot = {}
        frame = verify_pair(client, atlas, landing, destination, avoid_patrol_city=avoid_patrol_city)
        # The cloud game dims all three badges on some mounts. Learn the two
        # current characters' HP readouts while their ground badges are clear.
        slot = self.badge(frame)
        if slot is None:
            frame = client.wait(lambda im: self.badge(im) is not None, description="on-foot leader badge")
            slot = self.badge(frame)
        for target in (1, 2):
            if target != slot:
                client.key(str(target))
                frame = client.wait(lambda im: self.badge(im) == target, description="on-foot leader switch")
                slot = target
            readings = []
            def settled_health(im):
                hp = max_hp(im) if self.badge(im) == target else None
                readings.append(hp)
                return hp is not None and len(readings) >= 2 and readings[-2] == hp
            try:
                frame = client.wait(settled_health, description=f"stable health reading for leader {slot}")
                self.hp_by_slot[slot] = readings[-1]
            except ScreenTimeout:
                # HP is a fallback on mounts that dim the leader badges. A
                # legible badge still positively identifies the active slot.
                frame = client.wait(lambda im: self.badge(im) == target, description="confirmed on-foot leader")
                self.hp_by_slot[slot] = None
            self.label_by_slot[slot] = health_label(frame)
        if getattr(getattr(client,"watch",None),"survey",False) is True:
            self.remember_team(frame)
        self.ensure_flight(atlas,frame,record_takeoff,avoid_patrol_city)
        output({"rare_preflight": "verified", "distinct_hp_readouts": None not in self.hp_by_slot.values()
                and len(set(self.hp_by_slot.values())) == 2})

    def ensure_flight(self, atlas, frame, record_takeoff, avoid_patrol_city=True):
        client = self.client
        template = runtime_root() / "config" / "azur" / "rare-flight-mount.png"
        recover(client, atlas, frame, record=record_takeoff,
                template=template if template.is_file() else None, avoid_patrol_city=avoid_patrol_city)
        self.patrol = Patrol(time.monotonic()+SWITCH_SECONDS)

    def badge(self, frame):
        import numpy as np
        slots = self.read_hud(np.asarray(frame.convert("RGB"))[:, :, ::-1])
        return badge_leader(slots)

    def leader(self, frame):
        badge = self.badge(frame)
        if badge is not None:
            if getattr(self, "fast_label", False):
                self.label_by_slot[badge] = health_label(frame)
            return badge
        values = list(self.hp_by_slot.values())
        if getattr(self, "fast_label", False):
            slot = self.match_label(frame)
            if slot is not None:
                return slot
        if None not in values and len(set(values)) == 2:
            hp = max_hp(frame, values)
            if hp in values:
                return next(slot for slot, value in self.hp_by_slot.items() if value == hp)
        # When both badges dim, match the small health label to the confirmed
        # on-foot slots. Compression sometimes merges digits even at full HP.
        return self.match_label(frame)

    def match_label(self, frame):
        label = health_label(frame)
        scores = sorted(((float((label*ref).sum()),slot) for slot,ref in self.label_by_slot.items()),reverse=True)
        if len(scores) >= 2 and scores[0][0] >= .85 and scores[0][0]-scores[1][0] >= .18:
            return scores[0][1]


    def flight_sample(self, frame=None, expected=None):
        """Hover through a transient HUD; return one coherent, input-ready observation."""
        sample = {}

        def ready(im):
            hud = observed_hud(im)
            in_field = hud["in_world_hud"] and not hud["loading"] and not hud["confirm_dialog"]
            combat = hud["in_combat"] or hud["hazard_vignette"]
            flying = hud["is_flying"]
            if in_field and not combat and not flying:
                from azp.flight import detect_mount_state
                flying = detect_mount_state(im, hud) == "flying"
            leader = self.leader(im) if in_field and flying and not combat else None
            sample.update(in_field=in_field, flying=flying, combat=combat, leader=leader)
            return leader is not None and (expected is None or leader == expected)

        if frame is None or not ready(frame):
            self.client.release()
            try:
                frame = self.client.wait(ready, description="clear flight HUD and confirmed leader")
            except ScreenTimeout as exc:
                raise ScreenTimeout(f"Flight observation unresolved: {sample}, expected leader={expected}") from exc
        return frame, sample

    def observe(self, frame, atlas, xy):
        self.client.watch.fix(atlas, xy)
        frame, sample = self.flight_sample(frame)
        actions = self.patrol.observe(time.monotonic(), **sample, companions_stowed=True, safe_switch_pair=True)
        if "notify_unsafe_state" in actions or "notify_switch_unconfirmed" in actions:
            raise RuntimeError("Flight or safe leader pair is no longer observable")
        for action in actions:
            if action.startswith("switch_leader_"):
                target = int(action[-1])
                self.client.key(str(target))
                frame, confirmed = self.flight_sample(expected=target)
                self.patrol.confirm_switch(confirmed["leader"], time.monotonic())
                self.confirmed_switches += 1
        return frame


def badge_leader(slots):
    if not (slots[0] and slots[1]):
        return None
    present = sorted(value for value in slots if value)
    if present[1]-present[0] >= 25:
        return slots.index(present[0])+1


def health_label(frame):
    import cv2
    import numpy as np
    patch = np.array(frame.convert("L").resize((1280,720)).crop((624,660,684,674)), dtype="float32")
    patch -= np.median(patch,axis=1,keepdims=True)
    patch -= cv2.GaussianBlur(patch,(5,5),0)
    return patch / max(float(np.linalg.norm(patch)),1.)


def parse_max_hp(text, known=()):
    text = "".join(text.split())
    ratio = re.fullmatch(r"(\d{1,6})[/／|Il](\d{1,6})", text)
    if ratio and 0 < int(ratio[1]) <= int(ratio[2]):
        return int(ratio[2])
    # At full HP the same number is printed twice. Compression can turn
    # the slash into a decimal digit. Never infer a max from a single number.
    full = re.fullmatch(r"([1-9]\d{2,5})\d?\1", text)
    if full:
        return int(full[1])
    # The narrow streaming HUD can misread one glyph in a repeated full-HP
    # value. Require the other copy verbatim, all remaining digits and a
    # unique previously measured ground value; never substitute one digit for another.
    matches = []
    for hp in known:
        digits = str(hp)
        if len(text) != 2*len(digits)+1 or text[len(digits)] not in "0123456789/／|Il":
            continue
        left, right = text[:len(digits)], text[-len(digits):]
        fragment = right if left == digits else left if right == digits else ""
        if (fragment and sum(not c.isdigit() for c in fragment) == 1
                and all(c == d or not c.isdigit() for c, d in zip(fragment, digits))):
            matches.append(hp)
    return matches[0] if len(matches) == 1 else None


def max_hp(frame, known=()):
    from azp.ocr_engine import get_ocr
    import cv2
    import numpy as np
    w, h = frame.size
    box = (round(w*558/1280), round(h*650/720), round(w*745/1280), round(h*681/720))
    crop = np.asarray(frame.crop(box).convert("RGB"))
    rows, _ = get_ocr()(cv2.resize(crop, (561, 93), interpolation=cv2.INTER_CUBIC))
    values = {v for _, text, score in (rows or []) if score >= .7 and (v := parse_max_hp(text, known))}
    return values.pop() if len(values) == 1 else None
