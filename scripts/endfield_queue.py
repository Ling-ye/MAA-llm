"""Observe only the official CloudWeb launch. No controller or game input here."""
from dataclasses import dataclass, field

QUEUE = "__ScenePrivateCloudWebQueue"
STARTING = "__ScenePrivateCloudWebStarting"
STREAM = "__ScenePrivateCloudWebEnterGameSuccess"
AUTH = "CloudAuthenticationExpired"
ENDED = "CloudIdleSessionEnded"
MANUAL = {
    AUTH: "Cloud authentication expired. Sign in manually.",
    ENDED: "Cloud session ended due to inactivity.",
    "__ScenePrivateCloudWebLoginRequired": "Cloud account sign-in required.",
    "__ScenePrivateLoginAgreementUpdate": "Login agreement needs manual review.",
    "__ScenePrivateLoginMaintenance": "Game server maintenance.",
}
PHASES = {
    QUEUE: "queued", STARTING: "connecting", STREAM: "login",
    "__ScenePrivateLogin": "login", "__ScenePrivateLoginContinue": "login",
    "__ScenePrivateLoginContinueDisappeared": "loading",
    "SceneWaitLoadingExit": "loading",
    "__ScenePrivateLoginSuccess": "world", "__ScenePrivateAnyEnterWorldSuccess": "world",
}


@dataclass
class LaunchWatch:
    started: float
    phase: str = "portal"
    since: float = 0
    last_queue: float | None = None
    reason: str = ""
    changes: tuple = field(default_factory=tuple)

    def transition(self, phase, now):
        if phase != self.phase:
            self.phase, self.since = phase, now
            self.changes = (*self.changes[-31:], (phase, round(now - self.started, 1)))

    def observe(self, node, now):
        if self.reason:
            return
        if node in MANUAL:
            self.reason = MANUAL[node]
            self.transition("manual", now)
            return
        phase = PHASES.get(node)
        if not phase:
            return
        if phase == "queued":
            self.last_queue = now
        self.transition(phase, now)

    def check(self, now):
        if self.reason:
            raise RuntimeError(self.reason)
        # Queue OCR must keep succeeding. A noisy frame must not lose a position.
        if self.phase == "queued":
            if now - self.last_queue >= 180:
                raise RuntimeError("Queue no longer recognized. Inspect the existing window.")
        elif now - (self.since or self.started) >= (300 if self.phase in ("login","loading") else 180):
            raise RuntimeError(f"Cloud {self.phase} timed out. Inspect the existing window.")

    def status(self, now):
        return {"phase": self.phase, "elapsed_seconds": int(now - self.started),
                "phase_seconds": int(now - (self.since or self.started)),
                "last_queue_age": None if self.last_queue is None else int(now - self.last_queue),
                "transitions_seconds": list(self.changes), "reason": self.reason}


def configure_login(overrides, login):
    portal = overrides.get("__ScenePrivateCloudWebLogin")
    if not portal:
        return
    def ocr(roi, *text):
        return {"recognition": "OCR", "roi": roi, "expected": list(text)}
    def notice(roi, message, button_roi, button):
        return {"recognition": "And", "all_of": [ocr(roi, message), ocr(button_roi, button)],
                "action": "DoNothing", "next": []}

    overrides[AUTH] = notice([345,285,600,140], "登录认证已失效|请重新登录", [485,440,310,95], "确认")
    overrides[ENDED] = notice([465,310,355,78], "长时间未操作|本次游戏已自动", [470,385,350,65], "知道了")
    # Require the queue dialog and its control. Ignore promotions on the portal.
    overrides[QUEUE] = {"recognition": "And", "all_of": [
        ocr([450,180,635,176], "排队中", "预计等待时间", "正在加速排队"),
        ocr([650,430,450,105], "退出排队")],
        "action": "DoNothing", "post_delay": 1800}
    portal["any_of"][:0] = [AUTH, ENDED]
    portal["next"][:0] = [AUTH, ENDED]
    for node in ("__ScenePrivateLoginContinue", "__ScenePrivateLoginContinueDisappeared"):
        overrides[node] = {"next": [AUTH, ENDED, *login[node]["next"]]}
    # Maintenance needs review. Do not let the generic confirmation branch run.
    overrides["__ScenePrivateLoginMaintenance"] = {"action":"DoNothing", "next":[], "pre_delay":0}
