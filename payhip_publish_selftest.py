"""Offline checks for the Payhip publisher.

No login, no Cloudflare, no purchase: these tests use a fake page and a fake
installer. They hold the integration to the promises that matter before a real
seller session is ever used:

* only published $1-$5 apps with a real itch.io page are eligible
* an installer is zipped under its own product name, with a README
* the documented public URL forms give exactly one product key
* the fake Payhip form is filled in full, including the ZIP upload
* only public keys reach payhip.json; an API key in an old config is dropped

    python payhip_publish_selftest.py
"""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import zipfile
from pathlib import Path

import payhip_publish as pp

fails = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL "), label, ("  " + detail) if detail else "")
    if not ok:
        fails.append(label)


def app(slug: str, price: float, **extra) -> dict:
    out = {
        "slug": slug, "title": slug.replace("-", " ").title(),
        "tier": "full", "published": True, "free": False, "price": price,
        "itch_url": f"https://slingshot-tools.itch.io/{slug}",
        "blurb": f"{slug} is an offline Windows tool.",
        "tags": ["unit", "converter"],
    }
    out.update(extra)
    return out


print("ONLY THE RIGHT PRODUCTS ARE ELIGIBLE\n")
apps = [app("unit-converter", 3.0), app("over-price", 10.0),
        app("cheap", 0.99), app("unpublished", 3.0, published=False),
        app("free-tool", 3.0, free=True),
        app("no-page", 3.0, itch_url=""), app("nope", 3.0,
                                              itch_url="javascript:alert(1)")]
eligible = pp.eligible(apps)
check("published apps in the $1-$5 band pass",
      [a["slug"] for a in eligible] == ["unit-converter"],
      ", ".join(str(a["slug"]) for a in eligible))
check("the exact $3 launch price is allowed",
      any(float(a["price"]) == 3.0 for a in eligible))
check("a price above $5 is refused",
      not any(a["slug"] == "over-price" for a in eligible))
check("bad itch URLs cannot become a checkout link",
      not any(a["slug"] in ("no-page", "nope") for a in eligible))

print("\nA PASTED COOKIE HEADER IS NORMALISED\n")
plain = pp.cookie_specs("session-value==")
check("a bare value is used as it is",
      len(plain) == len(pp.COOKIE_NAMES)
      and all(c["value"] == "session-value==" for c in plain))
named = pp.cookie_specs("cisession=session-value")
check("a name=value copy is accepted",
      all(c["value"] == "session-value" for c in named))
header = pp.cookie_specs("foo=bar; cisession=session-value; Path=/")
check("a whole Cookie header is accepted",
      all(c["value"] == "session-value" for c in header))
check("no usable cookie makes no cookies", pp.cookie_specs("") == [])

print("\nA CLOUDFLARE EDGE BLOCK IS NAMED, NOT SOLVED\n")
class RefusedPage:
    url = "https://payhip.com/products"

    def goto(self, *a, **k):
        return type("Response", (), {"status": 403})()

    def wait_for_timeout(self, *a, **k) -> None:
        pass

    def content(self) -> str:
        return "<title>Attention Required! | Cloudflare</title>"

    def title(self) -> str:
        return "Attention Required! | Cloudflare"


buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    refused = pp.session_works(RefusedPage())
message = buf.getvalue()
check("an edge block is not treated as a good session", refused is False)
check("the log names Cloudflare and attempts no bypass",
      "Cloudflare refused the Payhip browser" in message
      and "no captcha or bot check was attempted" in message)

print("\nTHE PAYHIP FORM AND ZIP\n")
class FakeEl:
    def __init__(self, kind: str, log: list):
        self.kind, self.log = kind, log

    def is_visible(self) -> bool:
        return True

    def fill(self, value: str) -> None:
        self.log.append((self.kind, value))

    def set_input_files(self, value: str) -> None:
        self.log.append((self.kind, value))

    def click(self) -> None:
        self.log.append((self.kind, "clicked"))


class FakePage:
    def __init__(self):
        self.log: list = []

    def query_selector(self, selector: str):
        for kinds, selectors in (
                ("title", pp.TITLE_SELS), ("price", pp.PRICE_SELS),
                ("description", pp.DESC_SELS), ("file", pp.FILE_SELS),
                ("save", pp.SAVE_SELS)):
            if selector in selectors:
                return FakeEl(kinds, self.log)
        return None

    def get_by_label(self, label: str, exact: bool = False):
        return self

    def wait_for_load_state(self, *a, **k) -> None:
        pass

    def wait_for_timeout(self, *a, **k) -> None:
        pass


with tempfile.TemporaryDirectory(prefix="payhip-selftest-") as tmp:
    folder = Path(tmp)
    exe = folder / "unit-converter-Setup.exe"
    exe.write_bytes(b"not a real installer")
    archive = pp.zip_installer(exe, "unit-converter", folder / "zip")
    check("the ZIP is named after the product",
          archive.name == "unit-converter-Setup.zip")
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        check("the ZIP holds the installer and a README",
              "unit-converter-Setup.exe" in names and "README.txt" in names,
              ", ".join(names))

    page = FakePage()
    ok = pp.fill_form(page, "Unit converter", 3.0, "A description", archive)
    values = dict(page.log)
    check("the fake form was filled completely", ok and len(page.log) == 4,
          str(page.log))
    check("the price keeps two decimals", values.get("price") == "3.00")
    check("the installer ZIP, not the bare EXE, is uploaded",
          values.get("file", "").endswith("unit-converter-Setup.zip"))

print("\nA PUBLIC KEY IS ONLY A PUBLIC KEY\n")
check("a single documented product URL gives its key",
      pp.key_from_text("https://payhip.com/b/ean3D") == "ean3D")
check("an edit URL gives the same key",
      pp.key_from_text("https://payhip.com/product/edit/Ab12Cd") == "Ab12Cd")
check("ambiguous text is refused, never guessed",
      pp.key_from_text("https://payhip.com/b/ean3D and /b/Ab12Cd") == "")
check("an unrelated checkout URL is not guessed from",
      pp.key_from_text("https://payhip.com/buy?link=ean3D") == "")

old = {"enabled": False, "store": "https://payhip.com", "products": {},
       "api_key": "MUST-NOT-SHIP"}
new = pp.updated_config(old, {"unit-converter": "ean3D"})
check("verified keys are recorded", new["products"] == {"unit-converter": "ean3D"})
check("Payhip turns on only with at least one key", new["enabled"] is True)
check("an API key in an old config is dropped", "api_key" not in new)
check("invalid keys are refused",
      pp.updated_config({}, {"bad": "javascript:alert(1)"})["products"] == {})
desc = pp.description_for(apps[0])
check("the description is written for this product, not a template",
      "Unit Converter" in desc and "offline Windows tool" in desc
      and "one-time purchase" in desc)

print(f"\n{len(fails)} failure(s): " + (", ".join(fails) if fails else "none"))
raise SystemExit(1 if fails else 0)
