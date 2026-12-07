"""Local catalogs and licensed recognition resources are supplied at deployment."""

import os
from pathlib import Path
from azur_map import MARKERS, SOURCES


def catalog(name):
    return Path(os.environ.get("AZUR_QUEST_DATA", MARKERS)) / name


def source_root():
    return Path(os.environ.get("AZUR_QUEST_SOURCES", SOURCES))
