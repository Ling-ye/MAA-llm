"""Flight controls shared by Azur tasks. The caller owns target and arrival evidence."""

import time


def flight_mode(frame):
    from azp.flight import detect_mount_state
    from azur_cloud import observed_hud
    from azur_navigation import grounded_mount

    hud = observed_hud(frame)
    if not hud["in_world_hud"] or hud["loading"] or hud["confirm_dialog"]:
        return "unknown"
    mode = detect_mount_state(frame, hud)
    if mode == "unknown" and grounded_mount(frame, hud):
        return "grounded_mount"
    return mode


def climb(client, seconds):
    """Climb in place, and release the key as soon as flight is interrupted."""
    from azp.vision import check_hud_state

    def can_climb():
        client.check()
        hud = check_hud_state(client.frame())
        return (
            hud["in_world_hud"]
            and hud["is_flying"]
            and not any(
                hud[k]
                for k in ("loading", "confirm_dialog", "in_combat", "hazard_vignette")
            )
        )

    if not can_climb():
        return False
    backend, window = client.backend, client.window
    if not backend.key_down("space", gw=window):
        raise RuntimeError("Flight climb input did not arrive")
    try:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if not can_climb():
                return False
            time.sleep(min(0.15, max(0, end - time.monotonic())))
    finally:
        backend.key_up("space", gw=window)
    return True


def descend(client, seconds):
    client.check()
    if not client.backend.hold_keys(["ctrl"], seconds, gw=client.window):
        raise RuntimeError("Flight descent not delivered")


def dismount(client):
    client.key("t")
    client.wait(
        lambda frame: flight_mode(frame) == "on_foot",
        description="on-foot controls after dismount",
    )


def land_on_foot(client, *, distance=None, above_confirmed=False):
    from azur_cloud import ScreenTimeout
    from azur_flight_height import stationary_terrain_patches

    mode = flight_mode(client.frame())
    if mode == "on_foot":
        return True
    if mode == "flying":
        for attempt in range(6):
            before = client.frame()
            if flight_mode(before) != "flying":
                break
            descend(client, 1.0)
            time.sleep(0.25)
            after = client.frame()
            before_mark = distance(before) if distance else None
            after_mark = distance(after) if distance else None
            at_floor = (
                before_mark is not None
                and after_mark is not None
                and max(before_mark, after_mark) <= 9
                and abs(before_mark - after_mark) <= 1
            )
            if attempt >= 1 and (at_floor or stationary_terrain_patches(before, after)):
                break
        else:
            # Grass and foliage animate at the landing. After the horizontal arrival
            # fix and six verified descent pulses, use the game's dismount feedback.
            final = client.frame()
            guide = distance(final) if distance else None
            if not (
                above_confirmed
                and guide is not None
                and guide <= 15
                and flight_mode(final) == "flying"
            ):
                return False
    mode = flight_mode(client.frame())
    if mode in ("grounded_mount", "flying"):
        try:
            dismount(client)
        except ScreenTimeout:
            return False
    return flight_mode(client.frame()) == "on_foot"
