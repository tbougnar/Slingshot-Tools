# Payhip checkout setup

Payhip checkout is live for all four published apps. Payhip is a **hosted
checkout**, so it calculates the total for two or more apps itself; this site
never handles card details and never fakes a total. The documented cart URL
built from `site/payhip.json` was checked in a real browser: four items,
`USD $12.00`, with the keys `V3t9C`, `Y5Eh4`, `PWpNt` and `TSef2`.

`payhip_publish.py` can do step 1 and step 2 for you on each release. Add one
repository secret, `PAYHIP_SESSION_COOKIE`, and the job creates or updates a
product for every published app, checks its public `/b/KEY` page and writes
only the verified public keys to `site/payhip.json`. No API key is used or
stored in the repository. This automation is optional now: the products and
their public keys already exist. If the cookie is missing or Payhip's bot
protection refuses a headless browser, the script logs the failure under
`errors/` and leaves the working checkout and the itch.io links untouched.
It never solves a captcha or a bot check.

To get the cookie, sign in to Payhip in the connected Chrome, press **F12**,
open **Application → Cookies → payhip.com** and copy the value of `cisession`.
If your account uses a differently named session cookie, set
`PAYHIP_COOKIE_NAME` as a repository variable. The script never solves a
captcha or a bot check; it reports it and stops. A headless runner may still be
refused by Payhip's bot protection; in that case create the products in the
connected real Chrome and put only the verified public `/b/KEY` values in
`site/payhip.json`, leaving the itch.io checkout as the fallback.

Dry run before adding the secret:

```sh
python payhip_publish.py --dry-run
python payhip_publish.py --check-session   # once the secret is set
python payhip_publish_selftest.py          # no network, no login
```

## 1. Create one digital product per app

In Payhip: **Products → Add new product → Digital Product**.

- Title: the exact title from `site/apps.json`.
- Price: the price from `site/apps.json` (the $1–$5 band).
- File: zip the installer first. Payhip rejects a bare `.exe`, `.iso`, `.dmg`
  or `.jar`, but accepts `Installer.zip`.
- Set up licence keys if you want them (**Products → Licence keys**).

Copy the product key from the edit-product URL:

```text
https://payhip.com/b/ean3D   →   key is ean3D
```

## 2. Fill `site/payhip.json`

Only public identifiers belong in this file. Do **not** put an API key here —
it ships to every browser.

```json
{
  "enabled": true,
  "store": "https://payhip.com",
  "products": {
    "unit-converter": "ean3D",
    "password-manager": "Ab12Cd"
  }
}
```

The left side is the `slug` from `site/apps.json`; the right side is the
Payhip product key. When every item in the cart has a key, the cart button
becomes **Go to Checkout** and opens Payhip with all of them:

```text
https://payhip.com/buy?cart_links[]=ean3D&cart_links[]=Ab12Cd
```

If even one product has no key, the site falls back to the per-product itch.io
links. The itch.io links are also kept in the cart and the footer either way —
Payhip replaces the checkout, it does not delete the old store.

## 3. Optional: receipts

Payhip's paid webhook posts to an endpoint you configure in
**Settings → Developer**. Verify `signature` against
`sha256(PAYHIP_API_KEY)` before trusting a payment, and only mark an order
paid on that webhook — a browser redirect is not proof of payment. Store the
API key as a server secret; the static site has no use for it.

## What is documented and what is not

Payhip documents the product URL `https://payhip.com/b/KEY`, single checkout
`https://payhip.com/buy?link=KEY`, multi-product checkout
`https://payhip.com/buy?cart_links[]=KEY1&cart_links[]=KEY2`, and webhooks.
It does **not** publish a raw add-to-cart URL, a standalone cart link, or a
price-override parameter. This integration deliberately uses only the
documented multi-item checkout URL and never invents prices in a link.
