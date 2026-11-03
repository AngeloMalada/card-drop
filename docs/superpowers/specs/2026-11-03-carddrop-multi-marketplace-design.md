# CardDrop: list Yu-Gi-Oh! cards on Vinted, Cardmarket or CardTrader

Status: draft for approval · 2026-11-03

## Why
Today the app ("Yugioh Vinted Lister", v1.2.0) turns card photos into **Vinted drafts** at a fixed 1 EUR. The owner wants the same photo → OCR → listing flow to work on **Cardmarket** and **CardTrader** too, with realistic prices taken from Cardmarket. Since the user reviews every card in the app (name, set, price…), listings no longer need to stop at a draft. They go **live** on every platform.

The app runs locally on each user's Windows PC (installer + GitHub self-update stay as they are).

## Goals
1. **Rename** the app to **CardDrop** (window title, exe, installer, Start-menu entry, README, GitHub repo).
2. **Platform choice.** In Listing settings, the field that today holds `https://www.vinted.hr` becomes a platform choice: **Vinted**, **Cardmarket** or **CardTrader**. The Vinted country site stays selectable when Vinted is chosen.
3. **Suggested price per card from Cardmarket**, whatever the platform. The source is the first of these that exists for the matched product:
   1. 1-day average (`avg1`)
   2. 7-day average (`avg7`)
   3. 30-day average (`avg30`)
   4. Lowest current listing (`low`). *My reading of "from current listings". The owner may correct it.*

   Each card shows its price and the source, e.g. "€0.42 · 7-day avg".
4. **The user can override, per card:** name, set, language (default **English**), condition (default **Near Mint**) and price. Changing the name or set re-matches the card and re-suggests the price, unless the user has typed a price for that card by hand. A hand-typed price is never overwritten.
5. **Global defaults** in settings: language and condition. New cards get these defaults.
6. **Listings go live** on all three platforms. There is no draft step any more.
7. **Nothing posts until the user presses Start listing** (owner's decision). This replaces today's auto-posting watch loop:
   - Photos are still OCR'd and priced in the background as they arrive.
   - Every card shows its suggested price, pre-filled and editable. The user goes through the cards and sets or accepts a price for each.
   - Start posts all queued cards that have a price, at the human pace.
   - Photos dropped in while a run is in progress wait for the next Start.
   - On first launch after upgrading from 1.2.0, any not-yet-posted cards also wait. Nothing goes live on its own.
8. **Platform price rules** (owner's decision):
   - **Vinted:** if the price is below €1, it is posted at **€1**.
   - **Cardmarket and CardTrader:** the price is posted as-is.
   - The tile shows the effective price, e.g. "€1.00 (Vinted minimum; market €0.12)".
9. **Vinted: euro sites only** (owner's decision). The site list keeps only euro countries (hr, de, fr, it, es, nl, be, at, pt, lt, lu, sk, fi, ie, gr, si, ee, lv). A saved non-euro site is reset to vinted.hr with a notice.
10. **Daily price data.** On each machine the app downloads Cardmarket's public files at most once per day:
   - Files (game id 3 = Yu-Gi-Oh, no login needed):
     - `https://downloads.s3.cardmarket.com/productCatalog/priceGuide/price_guide_3.json` (~17 MB: idProduct, avg1/avg7/avg30/low/trend…)
     - `https://downloads.s3.cardmarket.com/productCatalog/productList/products_singles_3.json` (~15 MB: idProduct, name, idExpansion)
     - `https://downloads.s3.cardmarket.com/productCatalog/productList/products_nonsingles_3.json` (~0.5 MB: boosters/decks; the only source of **expansion names**, see Matching)
   - Freshness rule: if the files on disk were downloaded **today** (local date), use them. Otherwise delete them and download new ones.
   - *My call:* download into a temp name and swap in only on success. If the download fails, keep yesterday's files and show "prices from <date>" rather than having no prices at all.

## Non-goals
- No price tracking, repricing, or editing/removing listings after they are posted.
- No selling across several platforms at once (one platform per run). No cross-platform stock sync.
- No Mac/Linux build.
- No change to OCR / card identification beyond what matching needs.

## Anti-goals (failure even if it "works")
- **A card listed at the wrong printing's price.** For example, a common priced as the Starlight Rare from the same set. When the product match is ambiguous, the app must ask, not guess silently.
- **A listing posted without the user having had the chance to see its price.** Cards whose price could not be determined are held for review, never posted at €0 or at a stale default.
- **Losing what users already have.** In-app update from 1.2.0 must land on CardDrop, keep their settings, history and card list, and relaunch.
- **Bot-like behaviour.** The human pacing (typing, random pauses, 15–37 s gaps, occasional breaks) stays on for browser-driven platforms.

## Constraints and facts already established
- Browser platforms use the user's **already-open, signed-in Chrome** through `chrome://inspect/#remote-debugging` + `DevToolsActivePort` (Playwright `connect_over_cdp`). There is one "Allow" per session. No new Chrome window or profile.
- **Cardmarket has no API for ordinary sellers.** Listing goes through the website in the user's Chrome: open the matched product page (`idProduct`), fill the sell form (language, condition, first edition, price, amount 1) and submit. **Risk to tell users:** Cardmarket's terms forbid automated tools. Pacing reduces but does not remove the chance of an account warning. Show a one-time notice in the app the first time Cardmarket is chosen.
- **CardTrader has an official API** (`https://api.cardtrader.com/api/v2`, bearer token from the user's CardTrader settings). *My call:* use the API, not browser clicks: create a product with `blueprint_id`, `price`, `quantity: 1` and `properties` (condition, language, first edition…). The exact Yu-Gi-Oh property names and allowed values must be read from the blueprint's `editable_properties`; don't hard-code them from MTG examples. Blueprints are found per expansion. Match on set code / collector number where CardTrader exposes it, else on name. The user pastes the token in settings. It is stored only in the local settings file.
- **Vinted** keeps the existing flow, but clicks **Upload** instead of "Save draft". Price = the card's price. Condition is translated from the card grade *(my call)*:
  - Mint / Near Mint → "New without tags"
  - Excellent / Good → "Very good"
  - Light Played → "Good"
  - Played / Poor → "Satisfactory"

  Title and description stay as today.
- **Price is in EUR** (Cardmarket's currency). Vinted is limited to euro sites (see Goal 9). If a CardTrader account uses another currency, the builder must check how the API expects prices (units/currency) and convert or refuse clearly.

## Matching a card to a Cardmarket product (the hard part)
OCR already gives name, set code (e.g. `MP25-EN050`) and the YGOPRODeck set name and rarity list for that code.
- Cardmarket singles have `name` + `idExpansion` but **no set code and no expansion name**. Expansion names can be recovered from the non-singles file: boosters/decks with the same `idExpansion`, such as "2025 Mega Pack Booster" for expansion 6159. In a check on 2026-11-03, 1034 of 1181 expansions could be named this way.
- One expansion can hold several products with the same card name, one per rarity. About 12k of 67k name+expansion pairs are like this. Example: Battle Pack: Epic Dawn has two "Pot of Greed" products (Rare / Starfoil Rare).
- Required behaviour:
  1. Match name + expansion. Exactly one product → use it.
  2. Several products (rarities) → hold the card as **"Pick version"** and show each candidate with its price and, where known, its rarity from YGOPRODeck. The user picks one.
  3. No match (unknown expansion, name differs between databases, new set not yet named) → hold for review. The user can pick the set/product by hand from a searchable list.
- A cheaper or extra lookup source (e.g. Cardmarket product pages, a community mapping) is the builder's call, as long as the behaviour above holds.

## Card states in the UI (extends today's)
| State | Meaning |
|---|---|
| queued | identified and priced; will be posted at the next **Start** |
| review | OCR doubt (as today) |
| pick version | several Cardmarket products match |
| no price | no product or no price source found; user must set a price |
| posting / listed / failed / skipped | as today; "drafted" → "listed" |

The card tile shows the price (editable inline), its source, language and condition. The Edit dialog gains language, condition, first edition and price fields. The overview shows the total value of the queued cards.

## Rename and migration
- Name **CardDrop** everywhere user-visible. The repo is renamed on GitHub to `card-drop` (GitHub redirects the old URL and API), and `version.py` `REPO` is updated.
- Keep the Inno Setup `AppId` so the install upgrades in place.
- Data moves from `%APPDATA%\YugiohVintedLister` to `%APPDATA%\CardDrop` on first run (move once, then use the new folder).
- **The in-app update from 1.2.0 must work.** The 1.2.0 updater restarts the *old* exe path after a silent install. The builder must make sure that path still launches CardDrop (e.g. keep the old exe name, or install a tiny launcher under the old name, or have the installer remove the old exe and create the new one, then verify the relaunch).
- `done.json` history tracks a card as listed **per platform**, so the same photo can later be listed on a different platform. *(My call.)*
- Release as **2.0.0** through the existing release-branch workflow.

## What's left to the builder
- Exact selectors and steps of the Cardmarket sell form. Discover these live in the user's Chrome, as was done for Vinted.
- CardTrader blueprint lookup strategy and caching. Rate limits.
- Where Cardmarket/CardTrader-specific settings live in the sidebar.
- Detecting "1st Edition" from the photo (OCR text) as the default for the first-edition flag, editable per card.
- Tests and verification. Verify each platform live, end to end, with one cheap card before release.
