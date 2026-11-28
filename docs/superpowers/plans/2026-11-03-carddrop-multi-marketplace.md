# CardDrop (multi-marketplace) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the Vinted-only draft app into **CardDrop**. It prices every card from Cardmarket's daily price guide, lets the user review and edit each card, and on **Start listing** posts live listings to Vinted, Cardmarket or CardTrader.

**Architecture:**
- **New `pricing.py`:** owns the daily Cardmarket download and the card → Cardmarket product match.
- **New `platforms/` package:** one module per site, sharing one small interface. Vinted is moved out of `vinted_lister.py`; Cardmarket drives the user's Chrome; CardTrader uses the official REST API.
- **`engine.py`:** changes from an always-on watch loop to a one-shot run over the queued cards when the user presses Start. The scanner thread in `app.py` keeps doing OCR and now also prices.
- **`names.csv`:** stays the single card store, with new columns.

**Tech Stack:** Python 3.13, Playwright (CDP), pywebview, requests, rapidfuzz, PyInstaller, Inno Setup, pytest (new, dev-only).

**Spec:** `docs/superpowers/specs/2026-11-03-carddrop-multi-marketplace-design.md`

## Global Constraints
- **Name:** user-visible name is **CardDrop**.
  - exe `CardDrop.exe`, installer `CardDrop-Setup.exe`
  - data dir `%APPDATA%\CardDrop`
  - repo `AngeloMalada/card-drop`
- **Release:** version **2.0.0**.
- **Installer:** keep Inno `AppId={{6C1E3B8E-6A3F-4D7B-9B57-0F1D7E2A9C41}`.
- **Price sources**, in this order: `avg1` → `avg7` → `avg30` → `low`. Labels: `1-day avg`, `7-day avg`, `30-day avg`, `lowest listing`. A value of `null` or `<= 0` counts as missing.
- **Price data:**
  - URLs (game id 3):
    - `https://downloads.s3.cardmarket.com/productCatalog/priceGuide/price_guide_3.json`
    - `.../productList/products_singles_3.json`
    - `.../productList/products_nonsingles_3.json`
  - Re-download when the local download date ≠ today's local date.
  - Swap in only on success; on failure keep the old files and expose their date.
- **Per-card defaults:**
  - language `English`
  - condition `Near Mint`
  - first edition = "1st Edition" read on the photo
  - A hand-typed price (`price_manual=1`) is never overwritten.
- **Vinted:**
  - Effective price = `max(price, 1.00)`.
  - Sites: `hr de fr it es nl be at pt lt lu sk fi ie gr si ee lv` only. A saved non-euro site resets to `https://www.vinted.hr` and logs a notice.
- **Cardmarket and CardTrader:** price posted as-is, EUR.
- **Vinted condition map:**
  - Mint, Near Mint → `New without tags`
  - Excellent, Good → `Very good`
  - Light Played → `Good`
  - Played, Poor → `Satisfactory`
- **Card conditions** (Cardmarket's list): `Mint, Near Mint, Excellent, Good, Light Played, Played, Poor`.
- **Posting rules:**
  - Nothing posts except on **Start listing**.
  - A run posts the cards queued at the moment Start was pressed, then stops.
  - Human pacing stays for browser platforms: gaps of `delay × U(1, 2.5)`, plus a 30–120 s break with probability 0.15.
- **Credentials:** the CardTrader token is stored only in local `settings.json` and never logged.
- **Commits:** no attribution lines.

## Review Focus
1. **Upgrading user with 40 unposted cards in names.csv.** None of them goes live on first launch. All show as queued with suggested prices and wait for Start. *(Task 5 test `test_engine_idle_until_start`.)*
2. **Card names with quotes/punctuation that differ between YGOPRODeck and Cardmarket.** Examples: `"A" Cell Breeding Device` is stored as `""A"" Cell…`; also `Hidden Arsenal 7: Knight of Stars` style colons. Matching must normalise quotes, dashes and case, and still match. *(Task 2 test `test_match_normalises_quotes`.)*
3. **Price download fails offline or mid-download.** No half-written file is ever read. Yesterday's prices stay in use and the UI shows "prices from <date>". If no file has ever been downloaded, cards are held as `no price`, never posted at 0. *(Task 1 tests `test_failed_download_keeps_old`, `test_no_data_means_no_price`.)*
4. **User edits a card's set while a run is in progress.** The engine re-reads the row before posting it. If the row is no longer postable (`pick version` / `no price`), it skips it. *(Task 5 test `test_engine_rereads_row`.)*
5. **The same photo is listed on Vinted, then later the platform is switched to CardTrader.** The photo shows as queued again for CardTrader and as listed for Vinted. Old `done.json` (a flat list) counts as Vinted. *(Task 3 test `test_done_migrates_flat_list`.)*

---

### Task 1: Daily Cardmarket price data (`pricing.py`, part 1)

**Files:**
- Create: `pricing.py`, `tests/conftest.py`, `tests/test_pricing_download.py`, `requirements-dev.txt` (`pytest`)
- Modify: `paths.py` (add `PRICE_DIR = DATA_DIR / "cardmarket"`)

**Interfaces:**
- Produces:
  - `ensure_fresh(now: datetime | None = None, fetch=requests.get) -> date | None`: returns the date of the data in use, or `None` if there is none.
  - `price_for(id_product: int) -> tuple[float, str] | None`: returns `(eur, label)`.
  - `DATA_DATE: date | None`.
- Files are stored as `PRICE_DIR/price_guide.json`, `singles.json`, `nonsingles.json`, plus `PRICE_DIR/downloaded.txt` containing the ISO date.

- [ ] **Step 1: Write the failing tests.**
  - Use `tmp_path` monkeypatched into `pricing.PRICE_DIR` and a fake `fetch` returning small JSON fixtures.
  - `test_fresh_today_skips_download`: `downloaded.txt` = today → `fetch` is not called.
  - `test_stale_redownloads_and_deletes_old`: `downloaded.txt` = yesterday → `fetch` is called 3×, the files are replaced and `downloaded.txt` = today.
  - `test_failed_download_keeps_old`: `fetch` raises on the 2nd file → the old 3 files are byte-identical and `ensure_fresh` returns yesterday.
  - `test_no_data_means_no_price`: empty dir and `fetch` raises → returns `None`, and `price_for(1)` is `None`.
  - `test_price_fallback_order`: entries `{avg1:0.15}` → `(0.15,"1-day avg")`; `{avg1:null, avg7:0.2}` → `"7-day avg"`; `{avg1:0, avg7:null, avg30:0.3}` → `"30-day avg"`; only `low:0.02` → `"lowest listing"`; all null → `None`.
- [ ] **Step 2:** Run `.venv\Scripts\python -m pytest tests/test_pricing_download.py -v`. Expect FAIL (no module).
- [ ] **Step 3: Implement.**
  - Download each file to `<name>.part`.
  - After all 3 succeed, `os.replace` each and write `downloaded.txt`.
  - Load `price_guide` into `{idProduct: entry}` lazily, once per data date.
- [ ] **Step 4:** Run the tests again. Expect PASS.
- [ ] **Step 5:** Commit: `feat: daily Cardmarket price guide download`.

### Task 2: Match a card to Cardmarket products (`pricing.py`, part 2)

**Files:**
- Modify: `pricing.py`
- Test: `tests/test_pricing_match.py`

**Interfaces:**
- Consumes: Task 1's loaded files.
- Produces:
  - `@dataclass Candidate(id_product: int, expansion: str, price: float | None, source: str)`.
  - `match(name: str, set_name: str) -> tuple[str, list[Candidate]]`. The status is one of:
    - `"ok"`: exactly 1 candidate.
    - `"pick"`: several candidates in the matched expansion.
    - `"none"`: the expansion is not found. The candidates are then every product with that card name, sorted by expansion name, which serves as the searchable fallback list.
  - `expansion_names() -> dict[int, str]`.

- [ ] **Step 1: Write the failing tests.** Use fixtures modelled on the real files.
  - Fixture contents:
    - Expansion 6159 has nonsingles `2025 Mega Pack Booster` and `2025 Mega-Pack Bundle`.
    - Expansion 1371 has `Battle Pack: Epic Dawn Booster` and `BP01: Sealed Play Battle Kit`, plus two `Pot of Greed` singles.
  - `test_expansion_name_strips_product_suffix`: 6159 → `"2025 Mega Pack"`. Strip the suffixes ` Booster Box`, ` Booster`, ` Card Pack`, ` Bundle`, ` Display`, ` (non-sealed)`, and prefer the shortest remaining name.
  - `test_match_single_product`: `match("Pot of Greed", "2025 Mega-Pack Tin")` → `("ok", [one])`. This uses fuzzy expansion matching with `token_set_ratio ≥ 85`.
  - `test_match_two_rarities_is_pick`: Battle Pack: Epic Dawn → `("pick", 2 candidates)`, each with its own price.
  - `test_match_unknown_set_lists_all_printings`: `("none", [all Pot of Greed products])`.
  - `test_match_normalises_quotes`: `'"A" Cell Breeding Device'` matches the product named `'""A"" Cell Breeding Device'`. Normalise by casefolding, collapsing `""`→`"`, unifying `‐–—`→`-` and collapsing whitespace.
- [ ] **Step 2:** Run the tests. Expect FAIL.
- [ ] **Step 3:** Implement `match`. Build the indexes once per data date: `(norm_name) → [products]` and `idExpansion → name`.
- [ ] **Step 4:** Run the tests. Expect PASS.
- [ ] **Step 5:** Commit: `feat: match cards to Cardmarket products`.

### Task 3: Card record, price rules, rename paths and data migration

**Files:**
- Modify:
  - `paths.py`: `APP_NAME="CardDrop"`, plus a one-time move of `%APPDATA%\YugiohVintedLister` → `%APPDATA%\CardDrop` when the new dir doesn't exist yet.
  - `vinted_lister.py`: `CSV_FIELDS`, `needs_review`, `extract_all`.
- Create: `cards.py`
- Test: `tests/test_cards.py`

**Interfaces:**
- Produces:
  - **New `CSV_FIELDS` columns**, appended to the existing ones: `language, condition, first_edition, price, price_source, price_manual, id_product, match`.
    - `match` is one of `ok`, `pick`, `none`.
    - `first_edition` is `"1"` or `""`.
  - **`cards.apply_price(row: dict) -> dict`**:
    - Fills `id_product`, `price`, `price_source` and `match` via `pricing.match` + `pricing.price_for`.
    - Leaves `price` alone when `price_manual == "1"`.
    - On `pick`/`none` it keeps the current `id_product` if the user already chose one.
  - **`cards.state(row, platform: str, done: dict) -> str`**: returns one of `review | pick version | no price | queued | listed | skipped`.
    - Order: skipped → listed (on this platform) → review (`needs_review`) → pick version (`match=="pick"` and no `id_product`) → no price (empty/zero `price`) → queued.
  - **`cards.effective_price(row, platform) -> float`**: Vinted gives `max(p, 1.0)`; the others give `p`.
  - **`cards.VINTED_CONDITION: dict[str, str]`**, as in Global Constraints.
  - **`cards.load_done() -> dict[str, list[str]]`**, keyed `vinted|cardmarket|cardtrader`. A flat list is read as `{"vinted": list}`. `cards.mark_done(platform, image)`.
  - **`extract_all`** fills the defaults for new rows (language/condition from settings; `first_edition="1"` if any OCR line matches `1st Edition`, case-insensitive) and calls `apply_price`. Existing rows missing the new columns get the defaults on read.
  - **`card_names.extract_card`** also returns `first_edition: bool`.

- [ ] **Step 1: Write the failing tests.**
  - `test_state_order`: one row per state above.
  - `test_manual_price_kept`.
  - `test_vinted_floor`: 0.12 → 1.0 on vinted, 0.12 on cardmarket.
  - `test_done_migrates_flat_list`.
  - `test_old_csv_rows_get_defaults`: a 6-column CSV is read back with `language=="English"` and `condition=="Near Mint"`.
  - `test_migrates_old_appdata`: monkeypatch `APPDATA` to `tmp_path`, create `YugiohVintedLister/names.csv`, call `paths._migrate()`, and check the file is in `CardDrop/`.
- [ ] **Step 2:** Run the tests. Expect FAIL.
- [ ] **Step 3:** Implement as specified in Interfaces.
- [ ] **Step 4:** Run the tests. Expect PASS.
- [ ] **Step 5:** Commit: `feat: card pricing fields, per-platform history, CardDrop data dir`.

### Task 4: Platform listers (`platforms/`)

**Files:**
- Create:
  - `platforms/__init__.py`: `get(name) -> Lister`, plus `PLATFORMS = ["vinted","cardmarket","cardtrader"]`.
  - `platforms/vinted.py`
  - `platforms/cardmarket.py`
  - `platforms/cardtrader.py`
- Modify: `vinted_lister.py`. Move `make_draft`, `ensure_category`, `ensure_brand`, `set_condition`, `SEL`, `connect`, `first`, `pause` and `human_type` to `platforms/vinted.py` and `platforms/browser.py`. Keep the CLI working by importing them back.
- Test: `tests/test_cardtrader.py`, `tests/test_platforms.py`

**Interfaces:**
- **Produces the `Lister` protocol:**
  - `open(settings) -> None`, `post(row: dict) -> None` (raises `RuntimeError` with a user-readable message on failure), `close() -> None`.
  - `paced: bool`: True means the browser platforms get the human pacing.
- **Vinted:**
  - Behaviour as today, but the final click is the **Upload/publish** button instead of Save draft. Discover its `data-testid` live, the same way as before.
  - Price is `effective_price` and condition is `VINTED_CONDITION[row.condition]`.
  - Success = navigated away from `/items/new`.
- **Cardmarket:**
  - Opens `https://www.cardmarket.com/en/YuGiOh/Products?idProduct=<id>`. If that redirect doesn't resolve, use the product search.
  - Fills the sell form: language, condition, first edition, price, amount 1. Submits, then confirms the success message.
  - Selectors are discovered live in the user's Chrome. Record them in a `SEL` dict at the top of the module.
  - Shows a one-time ToS notice. A `settings.cardmarket_ack` flag is set from the UI in Task 6.
- **CardTrader:**
  - Uses `requests` against `https://api.cardtrader.com/api/v2` with `Authorization: Bearer <token>`.
  - `open()` calls `GET /info` to validate the token and read the account currency. If the currency isn't EUR, it raises `"CardTrader account currency is X; CardDrop prices are EUR"`.
  - The blueprint comes from `GET /expansions` (Yu-Gi-Oh game id from `GET /games`) + `GET /blueprints/export?expansion_id=`, cached per run, then matched on name + set code where the blueprint exposes one.
  - `POST /products` with `blueprint_id`, `price`, `quantity: 1`, `properties`. Property keys and allowed values come from the blueprint's `editable_properties`: map `condition`, language and first edition onto them, and raise if a value isn't allowed.
  - Check live whether price is EUR float or cents, and pin that in a test.

- [ ] **Step 1: Write the failing tests.**
  - `test_cardtrader_payload` (mock `requests.Session`): with `editable_properties` containing condition and language keys, `post()` sends the expected JSON.
  - `test_cardtrader_rejects_non_eur`.
  - `test_cardtrader_unknown_condition_raises`.
  - `test_get_returns_each_platform`.
- [ ] **Step 2:** Run the tests. Expect FAIL.
- [ ] **Step 3:** Implement CardTrader. Move the Vinted code and switch it to publish.
- [ ] **Step 4: Live discovery (needs the user).**
  - Ask the user to have Cardmarket open and signed in, then click Allow.
  - Probe one product page's sell form and the Vinted Upload button. Write the selectors.
  - Get a CardTrader token from the user and read one Yu-Gi-Oh blueprint's `editable_properties`. Adjust the mapping and pin it in `test_cardtrader_payload`.
- [ ] **Step 5:** Run all tests. Expect PASS. Commit: `feat: Vinted/Cardmarket/CardTrader listers`.

### Task 5: Engine runs once on Start

**Files:**
- Modify: `engine.py`, `vinted_lister.py` (`watch`/`post_all` call the engine; `post_one` uses the lister)
- Test: `tests/test_engine.py`

**Interfaces:**
- **Consumes:** `cards.state`, `cards.load_done`, `cards.mark_done` (Task 3) and `platforms.get` (Task 4).
- **Produces:**
  - `Settings` gains `platform="vinted"`, `language="English"`, `condition="Near Mint"` and `cardtrader_token=""`. `price` is removed.
  - `Engine.start()` snapshots the queued images (`state == "queued"` on the current platform), opens the lister, and posts each one. Before posting, it re-reads the row and posts only if it is still `queued`. Pacing applies only if `lister.paced`. The engine then closes the lister and ends with status `stopped` and log `Done: N listed, M failed.`
  - `Engine.progress -> tuple[int, int]` (done, total).
  - The 2-fails give-up rule and Stop behaviour stay as they are.

- [ ] **Step 1: Write the failing tests.** Use a fake lister with `paced=False` and a temp `names.csv`.
  - `test_engine_idle_until_start`: constructing the Engine and letting the scanner run posts nothing.
  - `test_engine_posts_snapshot_only`: a card added during the run is not posted.
  - `test_engine_rereads_row`: a row flipped to `match="pick"`, `id_product=""` mid-run is skipped.
  - `test_engine_marks_done_per_platform`.
- [ ] **Step 2:** Run the tests. Expect FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the tests. Expect PASS.
- [ ] **Step 5:** Commit: `feat: post queued cards once per Start`.

### Task 6: UI and app wiring

**Files:**
- Modify: `app.py`, `ui/index.html`

**Interfaces:**
- **Consumes:** Tasks 1–5.
- **`Api` changes:**
  - `get_options` returns `platforms`, euro-only `sites`, `conditions` (Cardmarket list) and `languages` (`English, French, German, Italian, Spanish, Portuguese, Japanese, Korean`).
  - `get_state` returns, for each card: `state`, `price`, `effective_price`, `price_source`, `language`, `condition`, `first_edition`, `match` and `candidates` (pick/none only). It also returns `prices_date` and a `queued_total` EUR value.
  - **New methods:**
    - `set_price(image, price)`: sets `price_manual=1`; an empty value clears it and re-suggests.
    - `set_details(image, language, condition, first_edition)`.
    - `pick_product(image, id_product)`: sets the price from that product unless the price is manual.
    - `save_card` (existing): now re-runs `apply_price`.
- **`load_settings`:** if the saved `site` is not one of the euro sites, it resets it to `https://www.vinted.hr` and logs `Vinted <site> doesn't use euros - switched to vinted.hr`. Old settings containing `price` are ignored.
- **Scanner:** calls `pricing.ensure_fresh()` at start and on each new day, and logs `Prices from <date>` or `Price download failed - using <date>`.
- **UI:**
  - The site select becomes **Platform** (Vinted / Cardmarket / CardTrader). Vinted shows a euro-site select. CardTrader shows a token field (password input). Global language and condition replace the fixed price field.
  - Each tile shows an inline-editable price with its source chip (e.g. `€1.00 · Vinted min · market €0.12`), plus language and condition.
  - **Pick version** tiles show the candidates (expansion + price) to click. **No price** tiles show the price field highlighted.
  - The Edit dialog gains language, condition, first edition and price.
  - The filter tabs gain `Pick version` and `No price`. The header shows `Queued: N cards · €X`.
  - The Start button reads `Start listing (N)` and is disabled at 0.
  - The first time Cardmarket is chosen, a modal shows the ToS notice and **I understand** sets `cardmarket_ack`.
  - The title and branding say CardDrop.
- **Rename:** the window title, `README.md` (rewritten for CardDrop: platforms, pricing, Start flow) and `updater.py` User-Agent.

- [ ] **Step 1:** Implement. Run the app from source (`.venv\Scripts\python app.py`) with 3 sample photos in the cards folder and check:
  - prices and sources appear;
  - editing a price sticks after a rescan;
  - a pick-version card resolves by clicking a candidate;
  - switching platform changes the Vinted-floor display;
  - Start is disabled with 0 queued.
- [ ] **Step 2:** Run all tests. Expect PASS.
- [ ] **Step 3:** Commit: `feat: CardDrop UI - platforms, prices, review before Start`.

### Task 7: Build, installer, legacy relaunch

**Files:**
- Modify: `build.ps1` (`--name CardDrop`), `installer.iss`, `.github/workflows/release.yml` (asset `installer\CardDrop-Setup.exe`), `release.ps1` (repo URL), `updater.py` (asset match stays `*setup.exe`; temp names → `CardDrop-*`), `version.py` (`REPO = "AngeloMalada/card-drop"`)

**installer.iss decisions:**
- `AppName "CardDrop"`, `AppExe "CardDrop.exe"`, `DefaultDirName={localappdata}\Programs\CardDrop`, `OutputBaseFilename=CardDrop-Setup`, and the same AppId.
- The previous install dir is reused on upgrade. That is fine.
- **Legacy relaunch:** 1.2.0's updater runs `<old dir>\YugiohVintedLister.exe` after installing.
  - Add a `[Files]` entry: `Source: "dist\CardDrop\CardDrop.exe"; DestDir: "{app}"; DestName: "YugiohVintedLister.exe"; Check: LegacyExeExists`, where `LegacyExeExists` checks `FileExists(ExpandConstant('{app}\YugiohVintedLister.exe'))` before install.
  - A PyInstaller onedir bootloader under another name loads the same `_internal`.
  - Also delete the old `{autoprograms}\Yu-Gi-Oh! Vinted Lister.lnk` and the matching desktop shortcut via `[InstallDelete]`.

- [ ] **Step 1:** Build with `powershell -File build.ps1`. Expect `installer\CardDrop-Setup.exe`.
- [ ] **Step 2: Upgrade test.**
  - Install the **v1.2.0** release installer.
  - Launch it, add one card and close it.
  - Run the new `CardDrop-Setup.exe /VERYSILENT`, then start `…\YugiohVintedLister.exe`.
  - Expect the CardDrop window, the card still present, data in `%APPDATA%\CardDrop`, a Start-menu entry "CardDrop" and no old shortcut.
  - Uninstall, then do a clean install and check it too.
- [ ] **Step 3:** Commit: `build: CardDrop installer with 1.x upgrade path`.

### Task 8: Live end-to-end and release 2.0.0 (with the user)

- [ ] **Step 1: Live test of each platform with one cheap card** in the user's Chrome / CardTrader account.
  - Check that the listing is live with the right price, language and condition. The user deletes the test listings afterwards.
  - Fix any selector drift.
- [ ] **Step 2: Rename the repo and push.** **Confirm with the user first**, because this is outward-facing.
  - Run `gh repo rename card-drop`.
  - Update the remote URL and push `main`.
  - Check that `https://api.github.com/repos/AngeloMalada/yugioh-vinted-lister/releases/latest` still answers via redirect, so 1.x apps find updates.
- [ ] **Step 3: Release.** Run `powershell -File release.ps1 2.0.0`. Wait for the Actions build, then confirm the release has `CardDrop-Setup.exe`.
- [ ] **Step 4: Real in-app update from installed 1.2.0.**
  - The banner appears.
  - **Update & restart** relaunches as CardDrop 2.0.0 with the data intact.
