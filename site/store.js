/* Shared storefront behaviour: cart, previews and safe links.
 *
 * Payment is never taken here. When Payhip is configured the cart opens a
 * documented multi-product Payhip checkout, where Payhip calculates the
 * total. Until then (and always as a fallback) each product keeps its own
 * itch.io link. A new app in apps.json appears in the store without anybody
 * editing these files.
 */
(function () {
  "use strict";

  var KEY = "slingshot-cart-v1";
  var CATALOG = [];
  /* Public Payhip configuration. Keys are product keys, never API secrets.
   * An empty config keeps the old itch.io flow working while products are
   * still being added to Payhip. */
  var PAYHIP = {enabled: false, store: "https://payhip.com", products: {}};

  /* Country detection and local currency. Prices stay in USD in the catalog
   * and in Payhip/itch.io; this layer only changes what the visitor sees. A
   * country selector lets anybody override a VPN or a wrong geolocation. */
  var MONEY_KEY = "slingshot-country-v1";
  var ERROR_KEY = "slingshot-client-errors-v1";
  var MONEY = {countries: {}, rates: {USD: 1}, estimated: [],
               code: "US", currency: "USD"};

  function reportFailure(where, problem) {
    var line = where + ": " + String(problem && problem.message || problem);
    try { console.warn("[store] " + line); } catch (e) {}
    /* A static site cannot write to errors/, but a local browser check reads
     * this queue and appends it there. It is still a durable record on the
     * machine that ran the check. */
    try {
      var arr = JSON.parse(localStorage.getItem(ERROR_KEY) || "[]");
      if (!Array.isArray(arr)) arr = [];
      arr.push({at: new Date().toISOString(), text: line.slice(0, 400)});
      localStorage.setItem(ERROR_KEY, JSON.stringify(arr.slice(-50)));
    } catch (e) {}
  }

  function storedCountry() {
    try {
      var raw = JSON.parse(localStorage.getItem(MONEY_KEY) || "null");
      if (raw && /^[A-Z]{2}$/.test(raw.code || "") &&
          Date.now() - Number(raw.at || 0) < 86400000) return raw.code;
    } catch (e) {}
    return "";
  }

  function rememberCountry(code) {
    try {
      localStorage.setItem(MONEY_KEY, JSON.stringify(
        {code: code, at: Date.now()}));
    } catch (e) {}
  }

  function setCountry(code) {
    var c = String(code || "").toUpperCase();
    if (!/^[A-Z]{2}$/.test(c)) return;
    if (MONEY.countries[c]) {
      MONEY.code = c;
      MONEY.currency = MONEY.countries[c].currency || "USD";
    } else {
      MONEY.code = c;
      MONEY.currency = "USD";
    }
    rememberCountry(MONEY.code);
    paintCountry();
    document.dispatchEvent(new CustomEvent("slingshot-currency"));
  }

  function paintCountry() {
    var sel = document.querySelector("[data-country]");
    if (!sel) return;
    if (!sel.options.length) {
      var frag = document.createDocumentFragment();
      Object.keys(MONEY.countries).sort(function (a, b) {
        return String(MONEY.countries[a].name).localeCompare(
          String(MONEY.countries[b].name));
      }).forEach(function (code) {
        var o = document.createElement("option");
        o.value = code;
        o.textContent = MONEY.countries[code].name + " (" +
          MONEY.countries[code].currency + ")";
        frag.appendChild(o);
      });
      sel.appendChild(frag);
    }
    sel.value = MONEY.code;
    var note = document.querySelector("[data-currency-note]");
    if (note) {
      note.textContent = MONEY.currency +
        (MONEY.estimated.indexOf(MONEY.currency) >= 0 ? " (estimated)" : "");
    }
  }

  function setCurrency(data) {
    var countries = (data && data.countries && typeof data.countries === "object")
      ? data.countries : {};
    var rawRates = (data && data.rates && typeof data.rates === "object")
      ? data.rates : {};
    var rates = {USD: 1};
    Object.keys(rawRates).forEach(function (code) {
      var n = Number(rawRates[code]);
      if (/^[A-Z]{3}$/.test(code) && isFinite(n) && n > 0) rates[code] = n;
    });
    MONEY.countries = countries;
    MONEY.rates = rates;
    MONEY.estimated = Array.isArray(data.estimated_currencies)
      ? data.estimated_currencies : [];
    setCountry(storedCountry() || MONEY.code);
  }

  function formatPrice(usd) {
    var amount = Number(usd) || 0;
    var code = MONEY.currency || "USD";
    /* A country with no usable rate keeps USD. Without this, Intl prints a
     * made-up currency symbol (or "XXX 3.00") and looks like a real quote. */
    if (!Object.prototype.hasOwnProperty.call(MONEY.rates, code)) code = "USD";
    var rate = Number(MONEY.rates[code] || 1);
    var value = code === "USD" ? amount : amount * rate;
    var digits = (code === "KPW" || code === "JPY" || code === "KRW") ? 0 : 2;
    var lang = (typeof navigator !== "undefined" && navigator.language) ||
      "en-US";
    try {
      var text = new Intl.NumberFormat(lang, {
        style: "currency", currency: code, maximumFractionDigits: digits,
        minimumFractionDigits: digits
      }).format(value);
      return (MONEY.estimated.indexOf(code) >= 0 ? "\u2248 " : "") + text;
    } catch (e) {
      return "$" + amount.toFixed(2);
    }
  }

  function countryFromLookup(url, field) {
    var ctrl = (typeof AbortController === "function")
      ? new AbortController() : null;
    var timer = null;
    if (ctrl) timer = setTimeout(function () { ctrl.abort(); }, 5000);
    return fetch(url, ctrl ? {signal: ctrl.signal} : {})
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        var code = d && d[field];
        return (typeof code === "string" && /^[A-Za-z]{2}$/.test(code))
          ? code.toUpperCase() : "";
      })
      .catch(function () { return ""; })
      .then(function (code) { if (timer) clearTimeout(timer); return code; });
  }

  function detectCountry() {
    var known = storedCountry();
    if (known) { setCountry(known); return; }
    if (typeof fetch !== "function") return;
    countryFromLookup("https://ipwho.is/", "country_code")
      .then(function (code) {
        return code || countryFromLookup("https://ipinfo.io/json", "country");
      })
      .then(function (code) {
        if (code) setCountry(code);
        else reportFailure("country detection", new Error("no country returned"));
      });
  }

  function initCurrency() {
    /* file:// (used by the offline selftests) blocks fetch, and a page opened
     * from disk has no trustworthy public IP anyway. */
    if (typeof location !== "undefined" && location.protocol === "file:") {
      return;
    }
    detectCountry();
    if (typeof fetch !== "function") return;
    fetch("currency.json", {cache: "no-store"})
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) { if (data) setCurrency(data); })
      .catch(function (e) { reportFailure("currency data", e); });
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
               "'": "&#39;" }[c];
    });
  }

  /* Only a published paid edition with its own store page belongs on the
   * site. This mirrors groupProducts() on the homepage and is the rule that
   * stopped a free fallback from being sold beside the paid app. */
  function onSale(a) {
    return !!a && a.tier !== "basic" && a.published !== false && !!a.itch_url;
  }

  function onSaleFree(a) {
    return !!a && a.tier === "basic" && a.published !== false && !!a.url;
  }

  function family(list) {
    var by = {};
    (Array.isArray(list) ? list : []).forEach(function (a) {
      var k = a.base_slug || a.slug;
      (by[k] = by[k] || []).push(a);
    });
    return Object.keys(by).map(function (k) {
      var paid = by[k].filter(onSale);
      if (paid.length) {
        var full = paid[0];
        return { key: k, lead: full, full: full,
                 diffs: full.differences || [], onSale: true };
      }
      var free = by[k].filter(onSaleFree);
      if (free.length) {
        var basic = free[0];
        return { key: k, lead: basic, basic: basic, full: null,
                 diffs: [], onSale: true, free: true };
      }
      return null;
    }).filter(Boolean);
  }

  function slugOf(item) {
    return (item && (item.key || (item.lead && (item.lead.base_slug ||
             item.lead.slug)))) || "";
  }

  function titleOf(item) {
    return String((item && item.lead && item.lead.title) || "")
      .replace(/\s*\(basic\)\s*$/i, "");
  }

  function priceOf(item) {
    return Number((item && item.lead && item.lead.price) || 0);
  }

  function productUrl(item) {
    return "product.html?slug=" + encodeURIComponent(slugOf(item));
  }

  /* Payhip's documented checkout URL accepts several product keys in one
   * order: /buy?cart_links[]=KEY1&cart_links[]=KEY2. It computes the total.
   * Only keys from payhip.json may go into that URL, so a bad catalog value
   * can never turn a checkout link into something else. */
  function setPayhip(cfg) {
    var products = {};
    var raw = (cfg && cfg.products && typeof cfg.products === "object")
      ? cfg.products : {};
    Object.keys(raw).forEach(function (slug) {
      var key = String(raw[slug] || "");
      if (/^[a-z0-9-]{1,80}$/.test(slug) && /^[A-Za-z0-9]{3,20}$/.test(key)) {
        products[slug] = key;
      }
    });
    var store = String((cfg && cfg.store) || "https://payhip.com");
    if (!/^https:\/\/[a-z0-9.-]+\.payhip\.com\/?$/i.test(store)) {
      store = "https://payhip.com";
    }
    PAYHIP = {enabled: cfg && cfg.enabled === true && Object.keys(products).length > 0,
              store: store.replace(/\/$/, ""), products: products};
    renderDrawer(CATALOG);
    document.dispatchEvent(new CustomEvent("slingshot-payhip"));
  }

  function payhipKey(item) {
    return PAYHIP.products[slugOf(item)] || "";
  }

  /* Accepts either product families or slugs, so the drawer, the cart page
   * and the buy button all build the same URL from the same rules. */
  function payhipUrl(items) {
    if (!PAYHIP.enabled || !Array.isArray(items) || !items.length) return "";
    var keys = [];
    for (var i = 0; i < items.length; i++) {
      var item = items[i];
      var key = payhipKey(typeof item === "string" ? {key: item} : item);
      if (!key || keys.indexOf(key) !== -1) return "";
      keys.push(key);
    }
    return PAYHIP.store + "/buy?" +
      keys.map(function (k) { return "cart_links[]=" + encodeURIComponent(k); })
          .join("&");
  }

  function checkoutUrl(items) {
    return payhipUrl(items) || "";
  }

  /* The itch URL comes from the catalogue, and is validated before it is
   * used as an href. A bad value must never become a javascript: link. */
  function buyUrl(item) {
    var a = item && item.lead;
    if (!a || !/^https:\/\/[^/\s]+\.itch\.io\/[^\s"'<>]+$/.test(a.itch_url || "")) {
      return "";
    }
    return "checkout.html?slug=" + encodeURIComponent(item.key || a.slug) +
      "&price=" + Number(a.price || 0).toFixed(2) +
      "&title=" + encodeURIComponent(titleOf(item)) +
      "&itch=" + encodeURIComponent(a.itch_url);
  }

  function load() {
    try {
      var raw = localStorage.getItem(KEY);
      var arr = raw ? JSON.parse(raw) : [];
      return Array.isArray(arr) ? arr.filter(function (s) {
        return typeof s === "string" && /^[a-z0-9-]{1,80}$/.test(s);
      }) : [];
    } catch (e) { return []; }
  }

  function save(items) {
    try { localStorage.setItem(KEY, JSON.stringify(items)); } catch (e) {}
    document.dispatchEvent(new CustomEvent("slingshot-cart"));
  }

  function cart() { return load(); }

  function add(slug) {
    var clean = String(slug || "");
    if (!/^[a-z0-9-]{1,80}$/.test(clean)) return false;
    var items = load();
    if (items.indexOf(clean) === -1) items.push(clean);
    save(items);
    return true;
  }

  function remove(slug) {
    save(load().filter(function (s) { return s !== slug; }));
  }

  function clear() { save([]); }

  /* A screenshot-style preview drawn from the product's own details. No
   * binary has to be shipped for every new app: the pipeline adds one entry
   * to apps.json and the product immediately has a preview and a page.
   * The three modes are the gallery views on the product page. */
  function shot(item, mode) {
    var a = (item && item.lead) || item || {};
    var title = esc(titleOf(item) || a.title || "Slingshot app");
    var tag = esc((a.tag || "tool").toUpperCase());
    var light = mode === "light";
    var detail = mode === "detail";
    var bg = light ? "#f4f2f1" : "#0d0d0d";
    var frame = light ? "#ffffff" : "#171717";
    var bar = light ? "#ece9e7" : "#101010";
    var lane = light ? "#f7f5f4" : "#131313";
    var line = light ? "#ded8d5" : "#2b2b2b";
    var ink = light ? "#1b1716" : "#ededed";
    var dim = light ? "#7d7370" : "#9a9a9a";
    var accent = "#c1272d";

    /* shot_app.py saves a real PNG for each app. Prefer it: the inline SVG
     * stays as the fallback for a new app whose screenshot has not been
     * rendered yet, so a build can never ship a broken image. */
    var shots = (a.shots && typeof a.shots === "object") ? a.shots : {};
    var src = shots[mode || "dark"];
    if (typeof src === "string" &&
        /^shots\/[a-z0-9-]+\.(png|jpe?g|webp)$/.test(src)) {
      return '<img src="' + esc(src) + '" alt="Preview of ' + title +
        '" loading="lazy">';
    }

    var isFree = !!(a.free || a.tier === "basic");
    var nav = ["Overview", "Library", "Settings", "Help"];
    var sidebar = nav.map(function (n, i) {
      var active = i === 0;
      return '<rect x="112" y="' + (214 + i * 62) + '" width="164" height="42" rx="9" fill="' +
        (active ? (light ? "#f0e7e6" : "#222020") : "none") + '"/>' +
        (active ? '<rect x="112" y="' + (214 + i * 62) + '" width="3" height="42" rx="2" fill="' + accent + '"/>' : '') +
        '<circle cx="134" cy="' + (235 + i * 62) + '" r="5" fill="' + (active ? accent : dim) + '"/>' +
        '<text x="150" y="' + (240 + i * 62) + '" fill="' +
        (active ? ink : dim) + '" font-size="15">' + esc(n) + '</text>';
    }).join("");

    var rows = ["Ready to use", "Saved locally", "No account needed"];
    var list = rows.map(function (r, i) {
      var y = 486 + i * 62;
      return '<rect x="330" y="' + y + '" width="710" height="48" rx="10" fill="' + lane + '" stroke="' + line + '"/>' +
        '<circle cx="360" cy="' + (y + 24) + '" r="8" fill="none" stroke="' + dim + '" stroke-width="2"/>' +
        '<text x="384" y="' + (y + 30) + '" fill="' + ink + '" font-size="16">' + esc(r) + '</text>' +
        '<rect x="958" y="' + (y + 16) + '" width="56" height="16" rx="8" fill="' +
        (i === 2 ? line : (light ? "#f0e7e6" : "#282222")) + '"/>';
    }).join("");

    var panel = detail
      ? '<rect x="330" y="294" width="710" height="160" rx="14" fill="' + lane + '" stroke="' + line + '"/>' +
        '<text x="362" y="344" fill="' + dim + '" font-size="15">WORKSPACE</text>' +
        '<text x="362" y="392" fill="' + ink + '" font-size="34" font-weight="600">' + title + '</text>' +
        '<rect x="362" y="412" width="150" height="8" rx="4" fill="' + accent + '"/>' +
        '<rect x="524" y="412" width="96" height="8" rx="4" fill="' + line + '"/>'
      : '<rect x="330" y="294" width="344" height="160" rx="14" fill="' + lane + '" stroke="' + line + '"/>' +
        '<text x="360" y="334" fill="' + dim + '" font-size="14">BUILT FOR</text>' +
        '<text x="360" y="382" fill="' + ink + '" font-size="28" font-weight="600">' + tag + '</text>' +
        '<text x="360" y="418" fill="' + dim + '" font-size="15">' + (isFree ? 'Browser · Offline' : 'Offline · Windows') + '</text>' +
        '<rect x="694" y="294" width="346" height="160" rx="14" fill="' + lane + '" stroke="' + line + '"/>' +
        '<text x="724" y="334" fill="' + dim + '" font-size="14">LICENSE</text>' +
        '<text x="724" y="382" fill="' + ink + '" font-size="28" font-weight="600">' + (isFree ? 'Free' : 'One-time') + '</text>' +
        '<text x="724" y="418" fill="' + dim + '" font-size="15">' + (isFree ? 'Open in browser' : 'Yours forever') + '</text>';

    return '<svg viewBox="0 0 1200 820" xmlns="http://www.w3.org/2000/svg" role="img" ' +
      'aria-label="Preview of ' + title + '" preserveAspectRatio="xMidYMid meet">' +
      '<rect width="1200" height="820" fill="' + bg + '"/>' +
      '<rect x="80" y="64" width="1040" height="692" rx="16" fill="' + frame + '" stroke="' + line + '"/>' +
      '<path d="M80 80a16 16 0 0 1 16-16h1008a16 16 0 0 1 16 16v40H80z" fill="' + bar + '"/>' +
      '<circle cx="112" cy="88" r="5" fill="' + accent + '"/>' +
      '<circle cx="132" cy="88" r="5" fill="' + dim + '"/>' +
      '<circle cx="152" cy="88" r="5" fill="' + dim + '"/>' +
      '<text x="182" y="94" fill="' + dim + '" font-size="14">' + title + ' — ' + tag + '</text>' +
      '<text x="1080" y="94" text-anchor="end" fill="' + dim + '" font-size="14">LOCAL</text>' +
      '<path d="M292 120v636" stroke="' + line + '"/>' + sidebar + panel + list +
      '<text x="112" y="724" fill="' + dim + '" font-size="13">Slingshot Tools · no account · no subscription</text>' +
      '</svg>';
  }

  function lineFor(item) {
    var a = item.lead;
    var buy = buyUrl(item);
    return '<div class="cart-line" data-slug="' + esc(slugOf(item)) + '">' +
      '<div class="cart-thumb">' + shot(item, "dark") + '</div>' +
      '<div class="cart-line-body"><div class="cart-line-title">' + esc(titleOf(item)) + '</div>' +
      '<div class="cart-line-sub">' + esc((a.tag || "tool")) + ' · Windows · one-time</div>' +
      '<button class="cart-remove" type="button" data-remove="' + esc(slugOf(item)) + '">Remove</button></div>' +
      '<div class="cart-line-price">' + formatPrice(priceOf(item)) + '</div>' +
      (buy ? '<a class="cart-buy" href="' + esc(buy) + '">Buy on itch.io</a>' : '') +
      '</div>';
  }

  function renderDrawer(catalog) {
    var holder = document.getElementById("cartBody");
    var countEl = document.getElementById("cartCount");
    var totalEl = document.getElementById("cartTotal");
    var ids = cart();
    var all = family(catalog);
    var chosen = ids.map(function (id) {
      return all.filter(function (p) { return slugOf(p) === id; })[0];
    }).filter(Boolean);
    if (countEl) countEl.textContent = String(ids.length);
    document.querySelectorAll("[data-cart-count]").forEach(function (el) {
      el.textContent = String(ids.length);
    });
    if (holder) {
      holder.innerHTML = chosen.length
        ? chosen.map(lineFor).join("")
        : '<div class="cart-empty">Your cart is empty.<br><a href="./">Browse the tools</a></div>';
    }
    if (totalEl) {
      totalEl.textContent = formatPrice(chosen.reduce(function (s, p) {
        return s + priceOf(p);
      }, 0));
    }
    var go = document.getElementById("cartGo");
    var pay = checkoutUrl(chosen);
    if (go) {
      go.href = pay || "cart.html";
      go.textContent = pay ? "Go to Checkout" : "Review cart";
    }
    var note = document.getElementById("cartNote");
    if (note) {
      note.textContent = pay
        ? "Payhip calculates tax and the final total. The itch.io links stay in the cart."
        : "Payment is taken on each product's own itch.io page. This site never sees your card.";
    }
  }

  function openDrawer() {
    var d = document.getElementById("cartDrawer");
    if (!d) return;
    d.classList.add("open");
    d.setAttribute("aria-hidden", "false");
    var b = d.querySelector("button");
    if (b) b.focus();
  }

  function closeDrawer() {
    var d = document.getElementById("cartDrawer");
    if (!d) return;
    d.classList.remove("open");
    d.setAttribute("aria-hidden", "true");
  }

  /* The drawer is the same on every page, so it is built here once instead of
   * being pasted into three HTML files where the copies would drift apart. */
  function injectDrawer() {
    if (document.getElementById("cartDrawer")) return;
    var d = document.createElement("div");
    d.className = "cart-overlay";
    d.id = "cartDrawer";
    d.setAttribute("role", "dialog");
    d.setAttribute("aria-modal", "true");
    d.setAttribute("aria-label", "Your cart");
    d.setAttribute("aria-hidden", "true");
    d.innerHTML = '<div class="cart-panel">' +
      '<div class="cart-head"><h2>Your cart <span data-cart-count>0</span></h2>' +
      '<button type="button" data-cart-close aria-label="Close cart">&times;</button></div>' +
      '<div id="cartBody"></div>' +
      '<div class="cart-foot"><div class="cart-total-row"><span>Total</span>' +
      '<strong id="cartTotal">$0.00</strong></div>' +
      '<a id="cartGo" class="cart-go" href="cart.html">Review cart</a>' +
      '<a id="cartReview" class="cart-review" href="cart.html">Review cart &amp; pay options</a>' +
      '<p id="cartNote">Payment is taken on each product&rsquo;s own itch.io page. ' +
      'This site never sees your card.</p></div></div>';
    document.body.appendChild(d);
  }

  /* Pages load the catalogue with fetch(), after this script has run. Keeping
   * one copy here means the cart can be drawn before and after that fetch
   * without registering its listeners twice. */
  function setCatalog(list) {
    CATALOG = Array.isArray(list) ? list : [];
    renderDrawer(CATALOG);
  }

  function init() {
    injectDrawer();
    document.addEventListener("click", function (e) {
      var t = e.target.closest ? e.target : null;
      if (!t) return;
      if (t.closest("[data-cart-open]")) { e.preventDefault(); openDrawer(); }
      if (t.closest("[data-cart-close]")) { e.preventDefault(); closeDrawer(); }
      var addBtn = t.closest("[data-add]");
      if (addBtn) {
        add(addBtn.getAttribute("data-add"));
        openDrawer();
      }
      var rm = t.closest("[data-remove]");
      if (rm) { remove(rm.getAttribute("data-remove")); renderDrawer(CATALOG); }
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") closeDrawer();
    });
    document.addEventListener("slingshot-cart", function () {
      renderDrawer(CATALOG);
    });
    document.addEventListener("slingshot-currency", function () {
      renderDrawer(CATALOG);
    });
    document.addEventListener("change", function (e) {
      if (e.target && e.target.matches && e.target.matches("[data-country]")) {
        setCountry(e.target.value);
      }
    });
    window.addEventListener("storage", function () {
      renderDrawer(CATALOG);
    });
    renderDrawer(CATALOG);
    initCurrency();
    /* file:// blocks fetch, and a missing config simply means "still on
     * itch.io". Nothing here can break the page if Payhip is not set up. */
    fetch("payhip.json", {cache: "no-store"})
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (cfg) { if (cfg) setPayhip(cfg); })
      .catch(function () {});
  }

  window.SlingshotStore = {
    esc: esc, onSale: onSale, family: family, slugOf: slugOf,
    titleOf: titleOf, priceOf: priceOf, productUrl: productUrl,
    buyUrl: buyUrl, shot: shot, cart: cart, add: add, remove: remove,
    setPayhip: setPayhip, payhipKey: payhipKey, payhipUrl: payhipUrl,
    checkoutUrl: checkoutUrl,
    formatPrice: formatPrice, setCurrency: setCurrency, setCountry: setCountry,
    detectCountry: detectCountry, reportFailure: reportFailure,
    clear: clear, init: init, setCatalog: setCatalog,
    openDrawer: openDrawer,
    closeDrawer: closeDrawer, renderDrawer: renderDrawer
  };
})();
