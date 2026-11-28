"""
Yu-Gi-Oh! card photos -> LIVE Vinted listings, priced from Cardmarket (command-line version of CardDrop).

1. Downloads today's Cardmarket price guide (at most once a day).
2. Reads card photos from a folder and works out each card's name (OCR + official card list),
   then writes them to names.csv with a suggested Cardmarket price so you can check/fix them.
3. Shows every queued card with the price it will be listed at and asks you to confirm.
4. Drives YOUR visible Chrome (via remote debugging) to publish one LIVE Vinted listing per queued card:
     title "yugioh-<name>", description "<name>\n<set name> (<set code>)", the card's price
     (at least 1 EUR, Vinted's minimum), photo attached -> Upload.

Usage:
    python vinted_lister.py                 # prices + names, review, confirm, then post live listings
    python vinted_lister.py --extract-only  # just build names.csv
    python vinted_lister.py --post-only     # skip extraction, post the queued cards from names.csv
    python vinted_lister.py --yes           # no pauses: post the queued cards without asking
    python vinted_lister.py --inspect       # open the Vinted form and dump its fields (debugging)
"""
from __future__ import annotations

import argparse
import csv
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
    """Images already listed on Vinted."""
    return set(cards.load_done()["vinted"])


def show_queue() -> int:
    """Print each card that would be posted now, with the price it gets on Vinted. Returns how many."""
    rows = read_csv()
    done = cards.load_done()
    queued = [r for r in rows if cards.state(r, "vinted", done) == "queued"]
    held = len([r for r in rows if cards.state(r, "vinted", done) not in ("queued", "listed", "skipped")])
    print(f"\n{len(queued)} card(s) queued for LIVE listing on Vinted:")
    for r in queued:
        print(f"  EUR {cards.effective_price(r, 'vinted'):6.2f}  {r['name'].strip()}"
              f"{' | ' + r['set_name'] if r.get('set_name') else ''}  ({Path(r['image']).name})")
    if queued:
        print(f"  total EUR {sum(cards.effective_price(r, 'vinted') for r in queued):.2f}")
    if held:
        print(f"  ({held} more held back: review, version pick, price or 'check listing' - fix them first)")
    return len(queued)


def post_all(args) -> None:
    """Run the engine once for Vinted: post every card that is queued now, then stop."""
    from engine import Engine, Settings
    eng = Engine(Settings(folder=args.folder, platform="vinted", site=args.site,
                          delay=args.delay, cdp=args.cdp))
    eng.start()
    try:
        while eng.running():
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("Stopping...")
        eng.stop()
        eng.thread.join()
    if eng.status == "error":
        sys.exit(1)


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
    ap = argparse.ArgumentParser(description="Turn Yu-Gi-Oh! card photos into LIVE Vinted listings priced "
                                             "from Cardmarket (asks before posting unless --yes).")
    ap.add_argument("--folder", default=str(DEFAULT_CARDS), help="folder with card photos (default: ./cards)")
    ap.add_argument("--site", default="https://www.vinted.hr", help="your Vinted site, e.g. https://www.vinted.de")
    ap.add_argument("--cdp", default=None, help="override Chrome address (default: auto-detect your running Chrome)")
    ap.add_argument("--delay", type=float, default=15.0, help="min seconds between listings (random up to 2.5x, plus occasional longer breaks)")
    ap.add_argument("--yes", action="store_true", help="don't pause to review names.csv or to confirm posting")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--extract-only", action="store_true")
    g.add_argument("--post-only", action="store_true")
    g.add_argument("--inspect", action="store_true", help="dump the Vinted form fields (for fixing selectors)")
    g.add_argument("--watch", action="store_true", help="same as --yes: extract, then post what is queued once")
    args = ap.parse_args()
    args.site = args.site.rstrip("/")

    if args.inspect:
        return inspect(args)
    ask = not args.yes and not args.watch
    if not args.post_only:
        import pricing
        got = pricing.ensure_fresh()  # new cards are priced while they are read
        print(f"Cardmarket prices from {got.isoformat()}" if got else
              "Couldn't download Cardmarket prices - new cards get no price (type one in names.csv, with 1 in price_manual).")
        folder = Path(args.folder)
        folder.mkdir(exist_ok=True)
        extract_all(folder)
        if args.extract_only:
            return
        if ask:
            input("\nCheck/edit names.csv now (fix names; to set your own price also put 1 in price_manual;\n"
                  "set check to 'skipped' to skip a card).\n"
                  "Save it, then press Enter to see what will be listed... ")
    if not NAMES_CSV.exists():
        sys.exit("names.csv not found - run without --post-only first.")
    if not show_queue():
        print("Nothing to post.")
        return
    if ask and input("\nPost these as LIVE Vinted listings now? Type yes to start: ").strip().lower() not in ("y", "yes"):
        print("Nothing posted.")
        return
    post_all(args)


if __name__ == "__main__":
    main()
