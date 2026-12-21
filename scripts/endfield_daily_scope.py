"""Private selections for CloudWeb daily capabilities, disabled in public profiles."""
import json

from project_paths import config_path


def enabled(key):
    path = config_path("endfield-daily-scope.json")
    if not path.is_file():
        return False
    profile = json.loads(path.read_text("utf-8-sig"))
    return profile.get(key) is True
