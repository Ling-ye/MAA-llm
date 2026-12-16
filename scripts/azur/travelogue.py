"""Claim F2 task experience first, then the rewards it may have unlocked."""
from .assets import point
from .daily_tasks import enter, exit_to_field


def control(frame, name):
    return point(frame, "battle-pass", name)


def page(frame):
    """Only the selected tab with a positively identified claim or empty layout."""
    if not control(frame, "title") or not control(frame, "close") or dismiss_point(frame):
        return None
    tabs = [tab for tab in ("tasks", "rewards") if control(frame, tab + "-tab")]
    if len(tabs) != 1:
        return None
    claim = control(frame, "claim-all")
    empty = control(frame, "empty-unlocked") or control(frame, "empty-unlock-label")
    if not claim and not empty and tabs == ["tasks"] and isinstance(getattr(frame, "size", None), tuple):
        # The seasonal art changes the button background. Require the same
        # selected task tab, title, close, login card and both claim labels.
        from .home_food import rows, unique
        def find(box, text):
            return unique(rows(frame, box), (text,))
        if (find((0, 0, 360, 105), "普罗米利亚游记")
                and find((260, 590, 480, 702), "登录游戏")
                and find((270, 828, 470, 899), "领取")):
            button = find((1500, 780, 1910, 930), "一键领取")
            if button and 1630 < button[1][0] < 1860 and 842 < button[1][1] < 881:
                claim = button[1]
    if bool(claim) != bool(empty):
        return tabs[0], claim


def dismiss_point(frame):
    for title, button in (("reward-title", "reward-dismiss"), ("special-title", "special-dismiss")):
        if control(frame, title):
            return control(frame, button)
    if control(frame, "level-title") and control(frame, "level-emblem"):
        return (960, 920)  # Blank area on the pass level-up overlay.


def select(client, frame, tab):
    current = page(frame)
    if not current:
        raise RuntimeError("Travelogue page unreadable before tab selection")
    if current[0] != tab:
        target = control(frame, tab + "-label")
        if not target:
            raise RuntimeError(f"Cannot identify travelogue {tab} tab")
        client.click(target)
        frame = client.wait(lambda im: (page(im) or (None,))[0] == tab,
                            description=f"selected travelogue {tab}")
    return frame


def claim_tab(client, journal, frame, tab):
    key = "travelogue/" + tab
    if not page(frame)[1]:
        old = journal.rows.get(key, {})
        if old.get("status") == "verified":
            return {"status":"nothing_available", "empty_layout":True, "previous_claim":old}, frame
        return journal.save(key, status="nothing_available", empty_layout=True), frame

    def claim():
        live = page(client.frame())
        if not live or live[0] != tab or not live[1]:
            raise RuntimeError(f"Travelogue {tab} claim changed")
        client.click(live[1])
        # A task level-up may return to Rewards; revisit Tasks to verify it.
        def transitioned(im):
            view = page(im)
            return dismiss_point(im) or (view and (view[0] != tab or not view[1]))
        after = client.wait(transitioned, description=f"travelogue {tab} claim result")
        seen = set()
        while (dismiss := dismiss_point(after)):
            if dismiss in seen:
                raise RuntimeError("Repeated travelogue reward overlay")
            seen.add(dismiss)
            client.click(dismiss)
            after = client.wait(lambda im: dismiss_point(im) != dismiss and
                                (dismiss_point(im) or page(im)), description="next travelogue layer")
        after = select(client, after, tab)
        if page(after) != (tab, None):
            raise RuntimeError(f"Travelogue {tab} claim did not clear")
        return {"status": "verified", "empty_layout": True}, after

    result = journal.submit(key, frame, claim)
    return result, client.wait(lambda im: page(im) == (tab, None))


def travelogue(client, journal):
    for tab in ("tasks", "rewards"):
        journal.require_resolved("travelogue/" + tab)
    frame = enter(client, "f2", page)
    results = {}
    for tab in ("tasks", "rewards"):
        frame = select(client, frame, tab)
        results[tab], frame = claim_tab(client, journal, frame, tab)
    exit_to_field(client)
    claimed = any(row["status"] == "verified" for row in results.values())
    return journal.save("travelogue", status="verified" if claimed else "nothing_available", **results)
