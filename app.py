"""CardDrop - desktop app (pywebview UI over the same engine as the CLI)."""
from __future__ import annotations

import base64
import collections
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import date
from pathlib import Path

import webview
from webview.dom import DOMEventHandler

import card_names
import cards
import paths
import pricing
import vinted_lister as v
import updater
from engine import CSV_LOCK, Engine, Settings, update_row
from version import __version__


def _send_to_recycle_bin(path: str) -> None:
    """Move a file to the Windows Recycle Bin (undoable). Raises OSError on failure."""
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
    op = SHFILEOPSTRUCTW(wFunc=FO_DELETE, pFrom=str(Path(path).resolve()) + "\0",  # double-NUL terminated list
                         fFlags=FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc or op.fAnyOperationsAborted or Path(path).exists():
        raise OSError(f"Windows error {rc:#x}" if rc else "the move was cancelled")

APP_TITLE = "CardDrop"
RES_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
CHROME = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"

# Vinted country sites that sell in euros (prices come from Cardmarket in EUR).
SITES = ["hr", "de", "fr", "it", "es", "nl", "be", "at", "pt", "lt", "lu", "sk", "fi", "ie", "gr", "si", "ee", "lv"]
SITE_URLS = [f"https://www.vinted.{s}" for s in SITES]
DEFAULT_SITE = "https://www.vinted.hr"
PLATFORMS = [["vinted", "Vinted"], ["cardmarket", "Cardmarket"], ["cardtrader", "CardTrader"]]
LANGUAGES = ["English", "French", "German", "Italian", "Spanish", "Portuguese", "Japanese", "Korean"]
CONDITIONS = cards.CONDITIONS


class Log:
    """Collects log lines (from the engine and from print()) for the UI."""
    def __init__(self):
        self.lines: collections.deque[tuple[int, str, str]] = collections.deque(maxlen=500)
        self.n = 0
        self._buf = ""
        self.lock = threading.Lock()

    def add(self, text: str) -> None:
        for line in str(text).splitlines():
            if line.strip():
                with self.lock:
                    self.n += 1
                    self.lines.append((self.n, time.strftime("%H:%M:%S"), line.rstrip()))

    # file-like, so print() from vinted_lister ends up here too
    def write(self, s: str) -> None:
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self.add(line)

    def flush(self) -> None:
        pass

    def since(self, n: int) -> list:
        with self.lock:
            return [l for l in self.lines if l[0] > n]


def _read_settings_file() -> dict:
    if paths.SETTINGS.exists():
        try:
            data = json.loads(paths.SETTINGS.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            pass
    return {}


def load_settings(log=print) -> Settings:
    """settings.json -> Settings. Unknown keys (e.g. 1.2.0's fixed `price`) are ignored; values that are
    no longer valid (a non-euro Vinted site, a Vinted condition) are replaced by the defaults."""
    data = _read_settings_file()
    s = Settings(folder=str(paths.DEFAULT_CARDS))
    for k, val in data.items():
        if hasattr(s, k):
            setattr(s, k, val)
    s.site = str(s.site or "").rstrip("/")
    if s.site not in SITE_URLS:
        old = s.site.replace("https://", "").replace("http://", "").replace("www.", "") or "(none)"
        log(f"Vinted {old} doesn't use euros - switched to vinted.hr")
        s.site = DEFAULT_SITE
    if s.condition not in CONDITIONS:
        s.condition = cards.DEFAULT_CONDITION
    if s.language not in LANGUAGES:
        s.language = cards.DEFAULT_LANGUAGE
    if s.platform not in {p for p, _ in PLATFORMS}:
        s.platform = "vinted"
    return s


def _parse_price(text) -> float:
    """'1,50' / '€1.50' / 1.5 -> 1.5. Raises ValueError for anything that isn't a price >= 0."""
    value = float(str(text).replace("€", "").replace(",", ".").strip())
    if not 0 <= value < float("inf"):
        raise ValueError(text)
    return value


class Api:
    """Methods callable from the page as window.pywebview.api.<name>()."""

    def __init__(self, log: Log, background: bool = True):
        self._log = log
        if paths.MIGRATION_NOTICE:
            log.add(paths.MIGRATION_NOTICE)
        raw = _read_settings_file()
        self._settings = load_settings(log.add)
        self._cardmarket_ack = bool(raw.get("cardmarket_ack"))
        if raw and (raw.get("site") != self._settings.site or raw.get("condition") != self._settings.condition):
            self._write_settings()  # persist the reset so the notice shows only once
        Path(self._settings.folder).mkdir(parents=True, exist_ok=True)
        self._engine = Engine(self._settings, log=log.add)
        self._window: webview.Window | None = None
        self._thumbs: dict[str, str] = {}
        self._candidates: dict[tuple, list[dict]] = {}
        self._prices_date: date | None = None   # date of the price data the cards were last priced with
        self._prices_checked: float = 0.0       # time.time() of the last ensure_fresh
        self._prices_checked_day: date | None = None
        self._update: dict = {"available": False, "current": __version__}
        self._update_progress: float | None = None
        if background:
            threading.Thread(target=self._scanner, daemon=True).start()
            threading.Thread(target=self._update_checker, daemon=True).start()

    # -- background OCR + pricing (nothing is posted from here) -----------------------
    def _scanner(self) -> None:
        from card_names import _load_db
        try:
            _load_db()
        except Exception as e:
            self._log.add(f"Could not load the card database: {e}")
        while True:
            try:
                self._maybe_refresh_prices()
            except Exception as e:
                self._log.add(f"Price update failed: {e}")
            try:
                folder = Path(self._settings.folder)
                if folder.exists():
                    with CSV_LOCK:
                        v.extract_all(folder, watch=True, language=self._settings.language,
                                      condition=self._settings.condition)
            except Exception as e:
                self._log.add(f"Reading photos failed: {e}")
            time.sleep(2)

    def _maybe_refresh_prices(self) -> None:
        """Check Cardmarket's price files at start and on each new day (and hourly after a failure)."""
        today = date.today()
        retry = self._prices_date != today and time.time() - self._prices_checked > 3600
        if self._prices_checked_day != today or retry:
            self._refresh_prices()

    def _refresh_prices(self, now=None) -> date | None:
        """Download today's price data if needed, log its date, and re-price the cards when it changed."""
        self._prices_checked = time.time()
        self._prices_checked_day = now.date() if now else date.today()
        got = pricing.ensure_fresh(now)
        if got == self._prices_checked_day:
            self._log.add(f"Prices from {got.isoformat()}")
        elif got:
            self._log.add(f"Price download failed - using {got.isoformat()}")
        else:
            self._log.add("Price download failed - no prices yet")
        if got and got != self._prices_date:
            self._candidates.clear()
            self._reprice_all()
            self._prices_date = got  # only once re-priced, so a failure is retried by the next refresh
        return got

    def _reprice_all(self) -> None:
        """New price data: suggest prices again (apply_price keeps hand-typed prices)."""
        with CSV_LOCK:
            if not v.NAMES_CSV.exists():
                return
            rows = v.read_csv()
            for r in rows:
                if r.get("name", "").strip():
                    cards.apply_price(r)
            v.write_csv(rows)

    def _edit_row(self, image: str, change) -> dict | None:
        """Apply change(row) to the names.csv row for `image` and save. Returns the row (None if unknown)."""
        with CSV_LOCK:
            rows = v.read_csv() if v.NAMES_CSV.exists() else []
            row = next((r for r in rows if r["image"] == image), None)
            if row is None:
                return None
            change(row)
            v.write_csv(rows)
            return row

    def _candidates_for(self, row: dict) -> list[dict]:
        key = (row.get("name", ""), row.get("set_name", ""), pricing.DATA_DATE)
        if key not in self._candidates:
            _, found = pricing.match(row.get("name", ""), row.get("set_name", ""))
            self._candidates[key] = [{"id_product": c.id_product, "expansion": c.expansion,
                                      "price": c.price, "source": c.source} for c in found]
        return self._candidates[key]

    # -- state for the UI -----------------------------------------------------------
    def _public_settings(self) -> dict:
        """Settings for the page. The CardTrader token is write-only: the page only learns whether it is set."""
        out = {k: val for k, val in vars(self._settings).items() if k != "cardtrader_token"}
        out["cardtrader_token_set"] = bool((self._settings.cardtrader_token or "").strip())
        out["cardmarket_ack"] = self._cardmarket_ack
        return out

    def get_state(self, log_since: int = 0) -> dict:
        folder = Path(self._settings.folder)
        platform = self._settings.platform
        # pricing keeps its data in unlocked module globals: every app-side pricing call runs under CSV_LOCK
        with CSV_LOCK:
            rows = v.read_csv() if v.NAMES_CSV.exists() else []
            candidates = {r["image"]: self._candidates_for(r) for r in rows if r.get("match") in ("pick", "none")}
        try:
            done, history_error = cards.load_done(), ""
        except cards.DoneFileError as e:  # Start refuses to run; the page shows the message
            done, history_error = {}, str(e)
        known = {r["image"] for r in rows}
        out = []
        queued_count, queued_total = 0, 0.0
        for r in rows:
            img = r["image"]
            if not Path(img).exists() or Path(img).parent.resolve() != folder.resolve():
                continue
            st = cards.state(r, platform, done)
            if img == self._engine.current:
                st = "posting"
            elif st not in ("listed", "skipped", "check listing") and self._engine.fails.get(img, 0) >= 2:
                st = "failed"
            eff = cards.effective_price(r, platform)
            if st == "queued":
                queued_count += 1
                queued_total += eff
            match = r.get("match", "")
            out.append({"id": img, "file": Path(img).name, "name": r.get("name", ""),
                        "set_name": r.get("set_name", ""), "set_code": r.get("set_code", ""),
                        "check": r.get("check", ""), "state": st,
                        "price": r.get("price", ""), "effective_price": round(eff, 2),
                        "price_source": r.get("price_source", ""), "price_manual": r.get("price_manual") == "1",
                        "language": r.get("language", ""), "condition": r.get("condition", ""),
                        "first_edition": r.get("first_edition") == "1", "match": match,
                        "id_product": r.get("id_product", ""),
                        "candidates": candidates.get(img, []),
                        # rarities only once the scanner has loaded the card database (never downloads here)
                        "rarities": card_names.rarities_for(r.get("name", ""), r.get("set_code", ""))
                        if match == "pick" else [],
                        "mtime": Path(img).stat().st_mtime})
        pending = [{"id": str(p.resolve()), "file": p.name} for p in v.find_images(folder)
                   if str(p.resolve()) not in known] if folder.exists() else []
        out.sort(key=lambda c: c["mtime"], reverse=True)
        return {
            "engine": self._engine.status if self._engine.running() or self._engine.status == "error" else "stopped",
            "cards": out,
            "pending": pending,
            "queued_count": queued_count,
            "queued_total": round(queued_total, 2),
            "prices_date": pricing.DATA_DATE.isoformat() if pricing.DATA_DATE else None,
            "history_error": history_error,
            "log": self._log.since(log_since),
            "settings": self._public_settings(),
            "update": {**self._update, "progress": self._update_progress,
                       "can_install": updater.can_self_update()},
        }

    # -- updates ------------------------------------------------------------------
    def _update_checker(self) -> None:
        time.sleep(3)
        while True:
            info = updater.check()
            if info.get("available") and not self._update.get("available"):
                self._log.add(f"Update available: v{info['latest']} (you have v{__version__}).")
            self._update = info
            time.sleep(6 * 3600)

    def check_update(self) -> dict:
        """Manual 'Check for updates' button."""
        info = updater.check()
        if not info.get("error") or not self._update.get("available"):
            self._update = info  # don't hide a known update just because this check failed
        if info.get("available"):
            self._log.add(f"Update available: v{info['latest']} (you have v{__version__}).")
        elif not info.get("error"):
            self._log.add(f"Checked for updates: v{__version__} is the latest.")
        return info

    def install_update(self) -> str:
        info = self._update
        if not info.get("available") or not info.get("asset"):
            return "No update available."
        if not updater.can_self_update():
            return "Running from source - pull the latest code with git instead."
        if self._update_progress is not None:
            return "Already downloading."
        def work():
            try:
                self._engine.stop()
                self._update_progress = 0.0
                self._log.add(f"Downloading v{info['latest']}...")
                setup = updater.download(info["asset"], lambda f: setattr(self, "_update_progress", f))
                if self._engine.thread:
                    self._engine.thread.join(timeout=120)  # let the current card finish
                self._log.add("Installing update - the app will restart.")
                updater.install_and_restart(setup)
                time.sleep(0.5)
                self._window.destroy()
            except Exception as e:
                self._update_progress = None
                self._log.add(f"Update failed: {e}")
        threading.Thread(target=work, daemon=True).start()
        return "ok"

    def get_options(self) -> dict:
        return {"platforms": PLATFORMS, "sites": SITES, "conditions": CONDITIONS, "languages": LANGUAGES,
                "data_dir": str(paths.DATA_DIR), "version": __version__}

    def thumb(self, image: str) -> str:
        if image in self._thumbs:
            return self._thumbs[image]
        from PIL import Image, ImageOps
        try:
            with Image.open(image) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((420, 560))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=82)
            uri = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        except Exception:
            uri = ""
        self._thumbs[image] = uri
        return uri

    # -- adding photos -------------------------------------------------------------
    def add_paths(self, items: list[str]) -> int:
        folder = Path(self._settings.folder)
        folder.mkdir(parents=True, exist_ok=True)
        files: list[Path] = []
        for it in items:
            p = Path(it)
            if p.is_dir():
                files += [f for f in sorted(p.iterdir()) if f.suffix.lower() in v.IMAGE_EXTS]
            elif p.suffix.lower() in v.IMAGE_EXTS:
                files.append(p)
        added = 0
        for f in files:
            if f.parent.resolve() == folder.resolve():
                continue  # already in the cards folder
            dest = folder / f.name
            i = 1
            while dest.exists():
                dest = folder / f"{f.stem}_{i}{f.suffix}"
                i += 1
            shutil.copy2(f, dest)
            os.utime(dest)  # mark as new so it's picked up (and sorted to the top)
            added += 1
        if added:
            self._log.add(f"Added {added} photo(s).")
        return added

    def browse(self) -> int:
        types = ("Images (*.jpg;*.jpeg;*.png;*.webp;*.heic;*.bmp)", "All files (*.*)")
        picked = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True, file_types=types)
        return self.add_paths(list(picked or []))

    def choose_folder(self) -> str:
        picked = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=self._settings.folder)
        if picked:
            self.save_settings({"folder": picked[0] if isinstance(picked, (list, tuple)) else picked})
        return self._settings.folder

    def open_url(self, url: str) -> None:
        if url.startswith("https://github.com/"):
            os.startfile(url)

    def open_folder(self) -> None:
        os.startfile(self._settings.folder)

    # -- settings / control -----------------------------------------------------
    def _write_settings(self) -> None:
        data = {**vars(self._settings), "cardmarket_ack": self._cardmarket_ack}
        paths.SETTINGS.write_text(json.dumps(data, indent=1), encoding="utf-8")

    def save_settings(self, data: dict) -> dict:
        """Save the settings form. While a run is going its platform can't change (the reply's "message" says so)."""
        message = ""
        if self._engine.running() and data.get("platform") not in (None, "", self._settings.platform):
            data = {k: val for k, val in data.items() if k != "platform"}
            message = "Stop listing before changing the platform."
        allowed = {"site": SITE_URLS, "platform": {p for p, _ in PLATFORMS},
                   "language": LANGUAGES, "condition": CONDITIONS}
        for k in ("folder", "platform", "site", "language", "condition", "delay", "cardtrader_token"):
            val = data.get(k)
            if val in (None, ""):
                continue  # the token is write-only: an empty field means "keep the saved one"
            if k == "delay":
                val = float(val)
            else:
                val = str(val).strip()
                if k in allowed and val not in allowed[k]:
                    continue
            setattr(self._settings, k, val)
        if data.get("cardmarket_ack"):
            self._cardmarket_ack = True
        Path(self._settings.folder).mkdir(parents=True, exist_ok=True)
        self._write_settings()
        out = self._public_settings()
        if message:
            out["message"] = message
        return out

    def start(self) -> str:
        """Returns "" or why listing can't start (e.g. a damaged history file)."""
        return self._engine.start()

    def stop(self) -> None:
        self._engine.stop()

    def open_chrome_setup(self) -> None:
        exe = CHROME if CHROME.exists() else Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe"
        if exe.exists():
            subprocess.Popen([str(exe), "chrome://inspect/#remote-debugging"])

    # -- card actions -----------------------------------------------------------
    def save_card(self, image: str, name: str, set_name: str = "", set_code: str = "") -> None:
        """Save the name/set and look the card up again (a hand-typed price is kept)."""
        name, set_name, set_code = name.strip(), set_name.strip(), set_code.strip()

        def change(row):
            if (row.get("name"), row.get("set_name")) != (name, set_name):
                row["id_product"] = ""  # another card or set: the product picked before no longer applies
            row.update(name=name, set_name=set_name, set_code=set_code, check="ok")
            cards.apply_price(row)
        self._edit_row(image, change)
        self._engine.fails.pop(image, None)

    def set_price(self, image: str, price) -> str:
        """Hand-typed price (never overwritten by suggestions); empty clears it and re-suggests.
        Returns "" on success, else a message for the user."""
        text = str(price if price is not None else "").strip()
        if text:
            try:
                value = _parse_price(text)
            except ValueError:
                return f"\"{text}\" isn't a price"

            def change(row):
                row.update(price=f"{value:.2f}", price_source="manual", price_manual="1")
        else:
            def change(row):
                row["price_manual"] = ""
                cards.apply_price(row)
        if self._edit_row(image, change) is None:
            return "Card not found"
        self._engine.fails.pop(image, None)
        return ""

    def set_details(self, image: str, language: str, condition: str, first_edition) -> str:
        if language not in LANGUAGES or condition not in CONDITIONS:
            return "Unknown language or condition"

        def change(row):
            row.update(language=language, condition=condition, first_edition="1" if first_edition else "")
        return "" if self._edit_row(image, change) is not None else "Card not found"

    def pick_product(self, image: str, id_product) -> str:
        """Use this Cardmarket product for the card; its price replaces the suggestion (never a hand-typed one)."""
        try:
            pid = int(id_product)
        except (TypeError, ValueError):
            return "Unknown product"

        def change(row):
            row["id_product"] = str(pid)
            if row.get("price_manual") != "1":
                priced = pricing.price_for(pid)
                row["price"], row["price_source"] = (f"{priced[0]:.2f}", priced[1]) if priced else ("", "")
        if self._edit_row(image, change) is None:
            return "Card not found"
        self._engine.fails.pop(image, None)
        return ""

    def approve(self, image: str) -> None:
        update_row(image, check="ok")
        self._engine.fails.pop(image, None)

    def skip(self, image: str) -> None:
        update_row(image, check="skipped")

    def unskip(self, image: str) -> None:
        update_row(image, check="ok")

    def confirm_listed(self, image: str) -> None:
        """'It's listed': a card whose post may have gone through is live - record it as listed."""
        cards.mark_done(self._settings.platform, image)
        self._engine.fails.pop(image, None)

    def not_listed(self, image: str) -> None:
        """'Not listed - retry': it didn't go through, so queue it again."""
        cards.unmark_check(self._settings.platform, image)
        self._engine.fails.pop(image, None)

    def delete_card(self, image: str) -> str:
        """Remove a card: its photo goes to the Recycle Bin and its row leaves names.csv.

        Returns "" on success, else a message for the user. The photo is binned first - if
        that fails the row is kept, otherwise the scanner would just add the photo back.
        """
        if self._engine.current == image:
            return "This card is being listed right now - wait for it to finish."
        with CSV_LOCK:
            if Path(image).exists():
                try:
                    _send_to_recycle_bin(image)
                except OSError as e:
                    return f"Couldn't move the photo to the Recycle Bin: {e}"
            rows = v.read_csv() if v.NAMES_CSV.exists() else []
            v.write_csv([r for r in rows if r["image"] != image])
        self._thumbs.pop(image, None)
        self._engine.fails.pop(image, None)
        self._log.add(f"Deleted {Path(image).name} (photo moved to the Recycle Bin).")
        return ""

    def retry(self, image: str) -> None:
        self._engine.fails.pop(image, None)
        cards.unmark_done(self._settings.platform, image)  # "list again"

    def suggest(self, query: str) -> list[str]:
        """Card-name autocomplete for the edit box."""
        from rapidfuzz import fuzz, process
        import card_names as c
        c._load_db()
        q = query.strip()
        if len(q) < 2:
            return []
        hits = process.extract(q.upper(), c._upper, scorer=fuzz.WRatio, limit=8)
        return [c._names[i] for _, _, i in hits]

    def sets_for(self, name: str) -> list[list[str]]:
        import card_names as c
        c._load_db()
        seen, out = set(), []
        for code, set_name, *_ in c._db.get(name, []):
            if code not in seen:
                seen.add(code)
                out.append([code, set_name])
        return out


def main() -> None:
    log = Log()
    sys.stdout = log if sys.stdout is None or getattr(sys, "frozen", False) else _Tee(sys.stdout, log)
    api = Api(log)
    window = webview.create_window(
        APP_TITLE, url=str(RES_DIR / "ui" / "index.html"), js_api=api,
        width=1320, height=880, min_size=(980, 640), background_color="#0f1117",
    )
    api._window = window

    def on_drop(event):
        files = event.get("dataTransfer", {}).get("files", [])
        full = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
        if full:
            api.add_paths(full)

    def on_loaded():
        window.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True, stop_propagation=True)

    window.events.loaded += on_loaded
    window.events.closing += lambda: api._engine.stop()
    webview.start(debug=os.environ.get("LISTER_DEBUG") == "1")


class _Tee:
    def __init__(self, a, b):
        self.a, self.b = a, b

    def write(self, s):
        self.a.write(s)
        self.b.write(s)

    def flush(self):
        self.a.flush()


if __name__ == "__main__":
    main()
