# CardDrop

CardDrop turns photos of Yu-Gi-Oh! cards into **live listings** on **Vinted**, **Cardmarket** or **CardTrader**, priced from Cardmarket. Nothing is posted until you press **Start listing**.

## Install
Run `CardDrop-Setup.exe`. It needs no admin rights and adds a Start-menu entry. Installing over Yu-Gi-Oh! Vinted Lister 1.2.0 upgrades it in place and keeps your settings, history and cards.

The app keeps its data in `%APPDATA%\CardDrop`. By default photos are copied into `Pictures\Yugioh cards`; change this under **Photos folder**.

## How it works
1. **Add photos.** Drag card photos onto the window, or click **Add photos**. One card per photo. Each photo is read in the background: card name, set and set code, and whether "1st Edition" is printed on it.
2. **Check prices.** Every card gets a suggested price from Cardmarket and shows where it came from, e.g. `€0.42 · 7-day avg`. Click the price on a tile to type your own. A typed price is never replaced by a suggestion; clear it to go back to the Cardmarket price.
3. **Fix what needs you.** The filter tabs show the cards that are held back:
   - **Needs review**: the card name is uncertain. Click **Edit**, fix the name (it autocompletes from the official card list), pick the set, then **Save & approve**.
   - **Pick version**: several Cardmarket products match, usually one per rarity. Click the right one on the tile.
   - **No price**: Cardmarket has no match or no price. Pick a product from the list or type a price.
   - **No product** (Cardmarket only): Cardmarket listings are made on a product page, so a typed price isn't enough. Pick the product.
   - **Check listing**: posting went wrong after the listing was sent, so it may already be live. Look on the site, then click **It's listed** or **Not listed — retry**. CardDrop never posts these again by itself.
4. **Start listing.** The header shows `Queued: N cards · €X`. **Start listing (N)** posts exactly the cards that are queued at that moment, one by one, then stops. Photos added during a run wait for the next Start.

What has been listed where is kept in `done.json` (with a `done.json.bak` of the previous version). If that file is ever damaged, CardDrop shows the error and won't start listing until it is fixed, so nothing gets posted twice.

**Edit** a card to change its name, set, language, condition, first edition and price. The **Language** and **Condition** in the sidebar are the defaults for new cards (English, Near Mint).

## Prices
Prices come from Cardmarket's public price guide for Yu-Gi-Oh!, downloaded at most once a day. For each card the first available of these is used:
1. 1-day average
2. 7-day average
3. 30-day average
4. lowest current listing

If the download fails, the previous day's prices are kept and the Activity log says `Price download failed - using <date>`. All prices are in euros.

## Platforms
Choose the platform under **Listing > Platform**. A card listed on one platform can still be listed on another.

| Platform | How it posts | Price rule |
|---|---|---|
| **Vinted** | Fills the sell form in your own Chrome and clicks **Upload**. Choose your Vinted site; only euro sites are offered. | Posted at €1.00 when the price is below that, e.g. `€1.00 · Vinted min · market €0.12`. |
| **Cardmarket** | Fills the sell form on the card's product page in your own Chrome. | As shown. |
| **CardTrader** | Uses CardTrader's API. Paste your API token from your CardTrader settings; it is stored only in `settings.json` on this PC. | As shown. |

The card condition is mapped to Vinted's conditions: Mint and Near Mint → New without tags, Excellent and Good → Very good, Light Played → Good, Played and Poor → Satisfactory.

**Cardmarket's terms forbid automated tools.** The app shows this notice the first time you choose Cardmarket. Pacing lowers the risk of an account warning but doesn't remove it.

### Connecting Chrome (Vinted and Cardmarket)
CardDrop uses your normal, already-open Chrome, where you're already signed in.
1. In Chrome, open `chrome://inspect/#remote-debugging`.
2. Turn on **Allow remote debugging for this browser instance** (one time only).
3. Press **Start listing**, then click **Allow** in Chrome.

Listings in Chrome are posted at a human pace: the gap between cards is the **Pace** setting times 1 to 2.5, plus an occasional longer break.

## Publishing an update
```
powershell -File release.ps1 2.0.0
```
This creates and pushes the branch `release/2.0.0` from your current commit. You can also create that branch yourself on GitHub. Creating a `release/<version>` branch is the only thing that triggers a build. GitHub Actions builds the installer and publishes release `v2.0.0`, which takes about 3 minutes. Pushing to `main` or other branches never builds. Later pushes to an existing release branch don't rebuild either: release the fix as the next version.
Installed apps check GitHub at startup and every 6 hours. They show an **Update available** banner, and **Update & restart** installs the new version silently and reopens the app. Your data in `%APPDATA%` is kept.

To rebuild locally after code changes, run `powershell -File build.ps1`.

## Running from source
```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```
Run the tests with `.venv\Scripts\python -m pytest`.

### Command line (Vinted only)
```
.venv\Scripts\python vinted_lister.py
```
Downloads today's Cardmarket prices, reads the photos in `cards\` into `names.csv` with a suggested price each, and pauses so you can check it. It then prints every queued card with the price it will be listed at (at least €1.00, Vinted's minimum) and asks you to type `yes` before it publishes them as **live** Vinted listings, once, at the same human pace. To set your own price in `names.csv`, also put `1` in its `price_manual` column. Options:

| flag | meaning |
|---|---|
| `--site https://www.vinted.de` | your Vinted site (default vinted.hr) |
| `--extract-only` / `--post-only` | run just one half |
| `--yes` | skip the review pause and the confirmation: post the queued cards right away |
| `--inspect` | print the Vinted form's fields (use if Vinted changes its page and a field isn't found) |
