"""Route known story controls out of quest-navigation waits."""

from .vision import story_skip_point


class StoryAtPin(Exception):
    def __init__(self, frame):
        super().__init__("Story controls appeared during quest navigation")
        self.frame = frame


def settle_quest_field(client, frame):
    from azur_cloud import stable_field

    def watch_for_story(image):
        if story_skip_point(image):
            raise StoryAtPin(image)

    return stable_field(client, frame, observe=watch_for_story)
