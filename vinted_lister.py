"""
Yu-Gi-Oh! -> Vinted draft lister.

1. Reads card photos from a folder and works out each card's name (OCR + official card list).
2. Writes them to names.csv so you can check/fix names.
3. Drives YOUR visible Chrome (via remote debugging) to create one Vinted listing per card:
     title "yugioh-<name>", description "<name>
<set name> (<set code>)", price 1 EUR, photo attached -> Save as draft.

Usage:
    python vinted_lister.py                 # extract names, review, then post drafts
    python vinted_lister.py --extract-only  # just build names.csv
    python vinted_lister.py --post-only     # skip extraction, post from existing names.csv
    python vinted_lister.py --watch         # stay connected (one Chrome 'Allow'), draft photos as they arrive
    python vinted_lister.py --inspect       # open the Vinted form and dump its fields (debugging)
"""
from __future__ import annotations

import argparse
import csv
import random
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".bmp"}
import cards
from cards import needs_review  # noqa: F401  (re-exported for app/engine)
from paths import NAMES_CSV, DONE_FILE, DEFAULT_CARDS

# ----------------------------------------------------------------------------- extraction
def find_images(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGE_EXTS)


CSV_FIELDS = ["image", "name", "set_name", "set_code", "check", "confidence",
              "language", "condition", "first_edition", "price", "price_source", "price_manual",
              "id_product", "match"]


def extract_all(folder: Path, watch: bool = False, language: str = "English",
                condition: str = "Near Mint") -> list[dict]:
    """OCR any photos not yet in names.csv, rewrite names.csv, return its rows.

    watch=True: quiet about already-known cards, skip photos still being copied in.
    """
    from card_names import extract_card

    images = find_images(folder)
    if watch:  # a photo modified in the last few seconds may still be copying
        images = [p for p in images if time.time() - p.stat().st_mtime > 3]
    if not images and not watch:
        sys.exit(f"No images found in {folder}")

    existing = {r["image"]: r for r in read_csv()} if NAMES_CSV.exists() else {}
    if watch and all(str(p.resolve()) in existing for p in images):
        return list(existing.values())  # nothing new - don't touch names.csv (you may be editing it)
    rows = []
    if not watch:
        print(f"Reading {len(images)} card photo(s)...")
    for i, img in enumerate(images, 1):
        key = str(img.resolve())
        old = existing.get(key)
        if old and old.get("name") and "check" in old:
            if not old.get("match"):  # row from before pricing existed: price it now
                cards.apply_price(old)
            rows.append(old)  # keep earlier (possibly hand-edited) result
            if not watch:
                print(f"  [{i}/{len(images)}] {img.name}: {old['name']} | {old['set_name'] or '(no set)'}  (from names.csv)")
            continue
        if watch and old and "check" in old:
            rows.append(old)  # known card with a blank name (= you chose to skip it)
            continue
        card = extract_card(img)
        if old and old.get("name") and old["name"] != card["name"]:
            # names.csv from an older version: keep the hand-checked name, just look up its set.
            from card_names import _ocr_lines, find_set
            card["name"], card["confidence"] = old["name"], float(old.get("confidence") or 100)
            card["set_name"], card["set_code"] = find_set(card["name"], _ocr_lines(img))
            card["check"] = "hand-edited name"
        flags = []
        if card["check"].startswith("MISMATCH"):
            flags.append(card["check"])
        elif card["check"].endswith("CHECK"):
            flags.append(f"CHECK NAME - photo title looks like {card['raw']!r}" if card["raw"] else "CHECK NAME - title unreadable")
        elif card["confidence"] < 80 and card["check"] != "verified":
            flags.append("CHECK NAME")
        if not card["set_name"]:
            flags.append("NO SET FOUND")
        print(f"  {'new photo' if watch else f'[{i}/{len(images)}]'} {img.name}: {card['name'] or '???'} | "
              f"{card['set_name'] or '?'} {('(' + card['set_code'] + ')') if card['set_code'] else ''}  "
              f"[{card['check']}]" + (f"  <-- {', '.join(flags)}" if flags else ""))
        new = cards.with_defaults(
            {"image": key, "name": card["name"], "set_name": card["set_name"],
             "set_code": card["set_code"], "check": card["check"], "confidence": f"{card['confidence']:.0f}",
             "first_edition": "1" if card.get("first_edition") else ""},
            language, condition)
        rows.append(cards.apply_price(new))

    write_csv(rows)
    if not watch:
        print(f"\nSaved {len(rows)} card(s) to {NAMES_CSV}")
    return rows


def write_csv(rows: list[dict]) -> None:
    for attempt in range(10):
        try:
            with NAMES_CSV.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
                w.writeheader()
                w.writerows(rows)
            return
        except PermissionError:  # names.csv open in Excel - wait and retry
            if attempt == 0:
                print("  (names.csv is locked - close it in Excel so I can save new cards)")
            time.sleep(3)
    raise RuntimeError("names.csv is locked by another program")


def read_csv() -> list[dict]:
    with NAMES_CSV.open(newline="", encoding="utf-8") as f:
        return [cards.with_defaults(r) for r in csv.DictReader(f)]


# ----------------------------------------------------------------------------- browser (moved to platforms/)
from platforms.browser import (CHROME_PORT_FILE, ENABLE_HELP, chrome_endpoint, connect,  # noqa: E402,F401
                               pause, human_type)
from platforms.vinted import (SEL, DRAFT_TEXT, CATEGORY, BRAND, first, draft_button, ensure_category,  # noqa: E402,F401
                              ensure_brand, set_condition, make_draft, description_for)


def load_done() -> set[str]:
    """Images already drafted on Vinted."""
    return set(cards.load_done()["vinted"])


def post_one(page, r: dict, args, done: set[str], label: str) -> bool:
    """Create one draft; record it in done.json. Returns True on success."""
    name, image = r["name"].strip(), r["image"]
    print(f"  {label} yugioh-{name} ... ", end="", flush=True)
    if not Path(image).exists():
        print("SKIP (image missing)")
        return False
    try:
        make_draft(page, args.site, image, name, description_for(r), args.price, args.condition)
    except Exception as e:
        print(f"FAILED: {e}")
        return False
    done.add(image)
    cards.mark_done("vinted", image)
    print("saved as draft")
    return True


def human_wait(args) -> None:
    wait = random.uniform(args.delay, args.delay * 2.5)
    if random.random() < 0.15:  # now and then take a longer "coffee" break
        wait += random.uniform(30, 120)
    print(f"      (waiting {wait:.0f}s)")
    time.sleep(wait)


def post_all(args) -> None:
    rows = [r for r in read_csv() if r.get("name", "").strip()]
    done = load_done()
    todo = [r for r in rows if r["image"] not in done]
    if not todo:
        print("Nothing to post (all cards in names.csv are already done - delete done.json to redo).")
        return
    print(f"\nPosting {len(todo)} draft(s) to {args.site} ({len(rows) - len(todo)} already done).")

    pw, browser, ctx = connect(args.cdp)
    page = ctx.new_page()
    page.bring_to_front()
    failed = []
    try:
        for i, r in enumerate(todo, 1):
            if not post_one(page, r, args, done, f"[{i}/{len(todo)}]"):
                failed.append(r["name"].strip())
                if args.stop_on_error:
                    break
            if i < len(todo):
                human_wait(args)
    finally:
        page.close()
        pw.stop()  # disconnects only - your Chrome stays open

    print(f"\nDone. {len(todo) - len(failed)} saved, {len(failed)} failed.")
    if failed:
        print("Failed: " + ", ".join(failed) + "\nRerun the same command to retry only these.")


def watch(args) -> None:
    """Connect to Chrome ONCE, then keep drafting new photos as they land in the folder."""
    from engine import Engine, Settings
    eng = Engine(Settings(folder=args.folder, site=args.site, price=args.price,
                          condition=args.condition, delay=args.delay, cdp=args.cdp))
    print("Cards that need a check are held: fix them in names.csv and set check to 'ok'. Ctrl+C to stop.")
    eng.start()
    try:
        while eng.running():
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("Stopping...")
        eng.stop()
        eng.thread.join()


def inspect(args) -> None:
    pw, browser, ctx = connect(args.cdp)
    page = ctx.new_page()
    page.goto(f"{args.site}/items/new", wait_until="domcontentloaded")
    page.wait_for_timeout(4000)
    fields = page.evaluate(
        """() => [...document.querySelectorAll('input,textarea,button,select')].map(e => ({
            tag: e.tagName, type: e.type, id: e.id, name: e.name, testid: e.dataset.testid,
            text: (e.innerText || e.placeholder || '').trim().slice(0, 60)}))"""
    )
    for f in fields:
        print(f)
    print(f"\nURL: {page.url}")
    page.close()
    pw.stop()


# ----------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description="Turn Yu-Gi-Oh! card photos into Vinted drafts.")
    ap.add_argument("--folder", default=str(DEFAULT_CARDS), help="folder with card photos (default: ./cards)")
    ap.add_argument("--site", default="https://www.vinted.hr", help="your Vinted site, e.g. https://www.vinted.de")
    ap.add_argument("--price", default="1", help="price in EUR (default 1)")
    ap.add_argument("--condition", default="New without tags", help="condition label exactly as Vinted shows it")
    ap.add_argument("--cdp", default=None, help="override Chrome address (default: auto-detect your running Chrome)")
    ap.add_argument("--delay", type=float, default=15.0, help="min seconds between listings (random up to 2.5x, plus occasional longer breaks)")
    ap.add_argument("--yes", action="store_true", help="don't pause to review names.csv")
    ap.add_argument("--stop-on-error", action="store_true")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--extract-only", action="store_true")
    g.add_argument("--post-only", action="store_true")
    g.add_argument("--inspect", action="store_true", help="dump the Vinted form fields (for fixing selectors)")
    g.add_argument("--watch", action="store_true", help="stay connected and draft new photos as they appear (one 'Allow')")
    args = ap.parse_args()
    args.site = args.site.rstrip("/")

    if args.inspect:
        return inspect(args)
    if args.watch:
        return watch(args)
    if not args.post_only:
        folder = Path(args.folder)
        folder.mkdir(exist_ok=True)
        extract_all(folder)
        if args.extract_only:
            return
        if not args.yes:
            input("\nCheck/edit names.csv now (fix any wrong names, clear a name to skip that card).\n"
                  "Save it, then press Enter to start creating drafts... ")
    if not NAMES_CSV.exists():
        sys.exit("names.csv not found - run without --post-only first.")
    post_all(args)


if __name__ == "__main__":
    main()
