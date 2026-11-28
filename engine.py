"""Background worker: one run posts the cards that are queued when Start is pressed, then stops.

Used by both the desktop app (app.py) and `vinted_lister.py --watch`. The engine never scans or
extracts photos (the app's scanner does that); it only reads names.csv.
"""
from __future__ import annotations

import dataclasses
import random
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import cards
import platforms
import vinted_lister as v

# names.csv is touched by the worker and by the app's table edits.
CSV_LOCK = threading.RLock()


@dataclass
class Settings:
    folder: str
    platform: str = "vinted"
    site: str = "https://www.vinted.hr"
    language: str = "English"
    condition: str = "Near Mint"
    delay: float = 15.0
    cdp: str | None = None
    cardtrader_token: str = ""


class Engine:
    def __init__(self, settings: Settings, log=print, lister_factory=platforms.get):
        self.settings = settings  # shared with the UI; each run works on a copy taken at Start
        self.s = dataclasses.replace(settings)
        self.log = log
        self.lister_factory = lister_factory
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.status = "stopped"       # stopped | connecting | running | stopping | error
        self.current: str | None = None  # image being posted right now
        self.fails: dict[str, int] = {}
        self._done = 0
        self._total = 0

    @property
    def progress(self) -> tuple[int, int]:
        """(cards handled, cards queued) in the current or last run."""
        return self._done, self._total

    # -- control ---------------------------------------------------------------
    def start(self) -> str:
        """Start one run. Returns "" or the reason it can't start."""
        if self.thread and self.thread.is_alive():
            return ""
        try:
            cards.load_done()
        except cards.DoneFileError as e:
            self.log(str(e))
            self.status = "error"
            return str(e)
        self.s = dataclasses.replace(self.settings)  # settings changed during the run apply to the next one
        self.stop_event.clear()
        self._done = self._total = 0
        self.status = "connecting"
        self.thread = threading.Thread(target=self._run_safe, daemon=True)
        self.thread.start()
        return ""

    def stop(self) -> None:
        if self.thread and self.thread.is_alive():
            self.status = "stopping"
            self.stop_event.set()

    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def _sleep(self, seconds: float) -> bool:
        """Sleep, but wake up early on Stop. Returns False if we should stop."""
        return not self.stop_event.wait(max(0.0, seconds))

    # -- worker ----------------------------------------------------------------
    def _run_safe(self) -> None:
        try:
            self._run()
            if self.status != "error":
                self.status = "stopped"
        except SystemExit as e:  # browser listers report problems via sys.exit(message)
            self.log(str(e))
            self.status = "error"
        except Exception as e:
            self.log(f"Stopped because of an error: {e}")
            self.status = "error"
        finally:
            self.current = None

    def _queued(self) -> list[str]:
        """Images that are queued for this platform right now, in names.csv order."""
        with CSV_LOCK:
            rows = v.read_csv() if v.NAMES_CSV.exists() else []
        done = cards.load_done()
        return [r["image"] for r in rows
                if cards.state(r, self.s.platform, done) == "queued" and self.fails.get(r["image"], 0) < 2]

    def _fresh_queued_row(self, image: str) -> dict | None:
        """Re-read names.csv: you may have edited this card since Start was pressed."""
        with CSV_LOCK:
            rows = v.read_csv() if v.NAMES_CSV.exists() else []
        row = next((r for r in rows if r["image"] == image), None)
        if row and cards.state(row, self.s.platform, cards.load_done()) == "queued":
            return row
        return None

    def _run(self) -> None:
        s = self.s
        todo = self._queued()
        self._total = len(todo)
        if not todo:
            self.log("Nothing queued.")
            return

        self.status = "connecting"
        lister = self.lister_factory(s.platform)
        try:
            lister.open(s)
        except (Exception, SystemExit) as e:  # browser listers report problems via sys.exit(message)
            self.log(str(e))
            self.status = "error"
            return
        self.status = "running"
        self.log(f"Listing {len(todo)} card(s) on {s.platform}.")
        listed = failed = to_check = 0
        last_post = 0.0
        try:
            for image in todo:
                if self.stop_event.is_set():
                    break
                if lister.paced and last_post:
                    gap = s.delay * random.uniform(1, 2.5)
                    if random.random() < 0.15:
                        gap += random.uniform(30, 120)  # occasional longer break
                    wait = gap - (time.time() - last_post)
                    if wait > 0:
                        self.log(f"      (waiting {wait:.0f}s)")
                        if not self._sleep(wait):
                            break
                row = self._fresh_queued_row(image)
                if row is None:
                    self.log(f"  skipped {Path(image).name} (changed since Start)")
                    self._done += 1
                    continue
                self.current = image
                name = row["name"].strip()
                try:
                    lister.post(row)
                except platforms.MaybePosted as e:
                    # Never retried automatically: posting it again could make a duplicate live listing.
                    cards.mark_check(s.platform, image)
                    to_check += 1
                    self.log(f"  {name} ... MAYBE LISTED: {e}")
                    self.log(f"     check {s.platform} and confirm it on the card ('It's listed' / 'Not listed')")
                except (Exception, SystemExit) as e:
                    self.log(f"  {name} ... FAILED: {e}")
                    failed += 1
                    self.fails[image] = self.fails.get(image, 0) + 1
                    if self.fails[image] >= 2:
                        self.log(f"     giving up on {Path(image).name} (use Retry after fixing it)")
                else:
                    cards.mark_done(s.platform, image)
                    listed += 1
                    self.log(f"  {name} ... listed")
                finally:
                    self.current = None
                    self._done += 1
                last_post = time.time()
        finally:
            try:
                lister.close()
            except Exception:
                pass
        self.log(f"Done: {listed} listed, {failed} failed" + (f", {to_check} to check." if to_check else "."))


# -- names.csv helpers for the app --------------------------------------------
def update_row(image: str, **fields) -> None:
    with CSV_LOCK:
        rows = v.read_csv() if v.NAMES_CSV.exists() else []
        for r in rows:
            if r["image"] == image:
                r.update(fields)
        v.write_csv(rows)
