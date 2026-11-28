"""Where the app keeps its files.

Running from source: next to the code (as before).
Installed app (PyInstaller build): %APPDATA%\\CardDrop, since Program Files isn't writable. 1.x kept its
data in %APPDATA%\\YugiohVintedLister; that folder is renamed on first start.
"""
import os
import sys
from pathlib import Path

APP_NAME = "CardDrop"
OLD_APP_NAME = "YugiohVintedLister"
FROZEN = getattr(sys, "frozen", False)
MIGRATION_NOTICE = ""  # set when the old data folder couldn't be moved; the app logs it at startup


def _migrate() -> Path:
    """One-time move of the pre-CardDrop data folder, unless the new one already exists.

    Returns the folder to use: the old one when it couldn't be moved (e.g. a file in it is open).
    A rename on the same drive either happens completely or not at all, so no half-moved data.
    """
    global MIGRATION_NOTICE
    base = Path(os.environ.get("APPDATA", Path.home()))
    old, new = base / OLD_APP_NAME, base / APP_NAME
    if old.is_dir() and not new.exists():
        try:
            os.rename(old, new)
        except OSError as e:
            MIGRATION_NOTICE = f"Couldn't move your data to CardDrop folder: {e} — using the old folder"
            return old
    return new


if FROZEN:
    DATA_DIR = _migrate()
else:
    DATA_DIR = Path(__file__).parent
DATA_DIR.mkdir(parents=True, exist_ok=True)

NAMES_CSV = DATA_DIR / "names.csv"
DONE_FILE = DATA_DIR / "done.json"
SETTINGS = DATA_DIR / "settings.json"
DB_CACHE = DATA_DIR / "cards_db_v4.json"  # v4: rarities kept
UPLOAD_CACHE = DATA_DIR / ".upload_cache"
DEFAULT_CARDS = (Path.home() / "Pictures" / "Yugioh cards") if FROZEN else Path(__file__).parent / "cards"
PRICE_DIR = DATA_DIR / "cardmarket"
