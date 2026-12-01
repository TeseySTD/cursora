// Shared shop logic for the demo store: product list, cart in localStorage, demo panel.
// Plain script, no build step. localStorage can be blocked (private mode, strict settings), so
// every access is wrapped; the cart then only lives until the page changes.
(function () {
  "use strict";

  var CART_KEY = "demo-shop-cart";
  var ORDER_KEY = "demo-shop-last-order";
  var MAX_QTY = 99;
  var fallback = {};

  // Prices are in cents. `art` is the inner markup of a 120x120 illustration.
  var PRODUCTS = [
    {
      id: "mug",
      name: "Ceramic mug",
      price: 1400,
      description: "A sturdy 350 ml stoneware mug with a glossy blue glaze. Dishwasher safe.",
      bg: "#e8f0f7",
      art:
        '<path d="M46 26c-5 6 5 9 0 15M58 26c-5 6 5 9 0 15" fill="none" stroke="#8aa4bd" stroke-width="3" stroke-linecap="round"/>' +
        '<rect x="34" y="46" width="44" height="46" rx="8" fill="#3b6ea5"/>' +
        '<path d="M78 56h6a9 9 0 0 1 0 22h-6" fill="none" stroke="#3b6ea5" stroke-width="7"/>' +
        '<rect x="34" y="46" width="44" height="8" rx="4" fill="#5d8fc4"/>',
    },
    {
      id: "tote",
      name: "Canvas tote bag",
      price: 1800,
      description:
        "Heavyweight cotton canvas with reinforced handles. Fits a laptop and groceries.",
      bg: "#f7efe6",
      art:
        '<path d="M44 52c0-30 32-30 32 0" fill="none" stroke="#8a6a35" stroke-width="5" stroke-linecap="round"/>' +
        '<path d="M30 50h60l5 52H25z" fill="#c9a66b"/>' +
        '<rect x="50" y="68" width="20" height="14" rx="2" fill="#e6d3a8"/>',
    },
    {
      id: "notebook",
      name: "Dotted notebook",
      price: 1200,
      description: "A5 hardcover notebook, 160 pages of 100 gsm paper with a dotted grid.",
      bg: "#eef5ea",
      art:
        '<rect x="32" y="20" width="56" height="80" rx="5" fill="#4f8a5b"/>' +
        '<rect x="32" y="20" width="9" height="80" rx="3" fill="#3c6e47"/>' +
        '<rect x="52" y="38" width="26" height="4" rx="2" fill="#cfe5d3"/>' +
        '<rect x="52" y="48" width="18" height="4" rx="2" fill="#cfe5d3"/>' +
        '<rect x="76" y="20" width="6" height="30" fill="#e0b84f"/>',
    },
    {
      id: "plant",
      name: "Desk succulent",
      price: 2200,
      description: "A hardy succulent in a terracotta pot. Needs light and very little water.",
      bg: "#f4eef7",
      art:
        '<ellipse cx="48" cy="58" rx="9" ry="22" transform="rotate(-25 48 58)" fill="#5aa469"/>' +
        '<ellipse cx="72" cy="58" rx="9" ry="22" transform="rotate(25 72 58)" fill="#5aa469"/>' +
        '<ellipse cx="60" cy="52" rx="10" ry="26" fill="#74bd82"/>' +
        '<path d="M36 76h48l-6 28H42z" fill="#c8704a"/>' +
        '<rect x="33" y="72" width="54" height="8" rx="3" fill="#d98562"/>',
    },
    {
      id: "lamp",
      name: "Desk lamp",
      price: 3900,
      description: "A warm LED desk lamp with a dimmer and a weighted base that does not tip.",
      bg: "#fbf5df",
      art:
        '<path d="M42 22h36l10 30H32z" fill="#e0b84f"/>' +
        '<path d="M60 52v38" stroke="#555" stroke-width="5" stroke-linecap="round"/>' +
        '<ellipse cx="60" cy="98" rx="24" ry="6" fill="#555"/>' +
        '<path d="M40 58l-6 8M60 60v10M80 58l6 8" stroke="#e8cf8a" stroke-width="3" stroke-linecap="round"/>',
    },
    {
      id: "bottle",
      name: "Steel water bottle",
      price: 2600,
      description: "Insulated 600 ml bottle: cold for 24 hours, hot for 12. Leak-proof lid.",
      bg: "#e9f4f4",
      art:
        '<rect x="50" y="16" width="20" height="12" rx="3" fill="#2f6f73"/>' +
        '<path d="M52 28h16l6 12v54a8 8 0 0 1-8 8H54a8 8 0 0 1-8-8V40z" fill="#3f9aa0"/>' +
        '<rect x="52" y="58" width="16" height="22" rx="3" fill="#cfeaec"/>',
    },
  ];

  function findProduct(id) {
    for (var i = 0; i < PRODUCTS.length; i++) {
      if (PRODUCTS[i].id === id) return PRODUCTS[i];
    }
    return null;
  }

  function money(cents) {
    return "$" + (cents / 100).toFixed(2);
  }

  function read(key) {
    try {
      return window.localStorage.getItem(key);
    } catch (e) {
      return Object.prototype.hasOwnProperty.call(fallback, key) ? fallback[key] : null;
    }
  }

  function write(key, value) {
    try {
      window.localStorage.setItem(key, value);
    } catch (e) {
      fallback[key] = value;
    }
  }

  function remove(key) {
    try {
      window.localStorage.removeItem(key);
    } catch (e) {
      delete fallback[key];
    }
  }

  // Never trust stored data: keep only known product ids with a sane integer quantity.
  function sanitize(raw) {
    var clean = {};
    if (!raw || typeof raw !== "object") return clean;
    for (var i = 0; i < PRODUCTS.length; i++) {
      var qty = parseInt(raw[PRODUCTS[i].id], 10);
      if (qty > 0) clean[PRODUCTS[i].id] = Math.min(qty, MAX_QTY);
    }
    return clean;
  }

  function getCart() {
    try {
      return sanitize(JSON.parse(read(CART_KEY)));
    } catch (e) {
      return {};
    }
  }

  function addToCart(id, qty) {
    if (!findProduct(id)) return;
    var cart = getCart();
    cart[id] = Math.min((cart[id] || 0) + (parseInt(qty, 10) || 1), MAX_QTY);
    write(CART_KEY, JSON.stringify(cart));
    updateCount();
  }

  function clearCart() {
    remove(CART_KEY);
    updateCount();
  }

  // Cart as a list of lines with totals.
  function lines(cart) {
    var out = [];
    var total = 0;
    for (var i = 0; i < PRODUCTS.length; i++) {
      var qty = cart[PRODUCTS[i].id];
      if (!qty) continue;
      out.push({ product: PRODUCTS[i], qty: qty, subtotal: qty * PRODUCTS[i].price });
      total += qty * PRODUCTS[i].price;
    }
    return { lines: out, total: total };
  }

  function itemCount() {
    var cart = getCart();
    var n = 0;
    for (var id in cart) n += cart[id];
    return n;
  }

  function updateCount() {
    var nodes = document.querySelectorAll("[data-cart-count]");
    var n = itemCount();
    for (var i = 0; i < nodes.length; i++) {
      nodes[i].textContent = String(n);
      nodes[i].setAttribute("aria-label", n + (n === 1 ? " item" : " items") + " in cart");
    }
  }

  var SVG_NS = "http://www.w3.org/2000/svg";

  // The illustration as an <svg role="img">. Markup comes from the constants above only.
  function illustration(product) {
    var svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 120 120");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Illustration: " + product.name);
    svg.setAttribute("class", "art");
    svg.innerHTML = '<rect width="120" height="120" fill="' + product.bg + '"/>' + product.art;
    return svg;
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // The collapsible demo helper, bottom-right. No API calls, no scores.
  function demoPanel() {
    var details = el("details", "demo-panel");
    details.appendChild(el("summary", "", "Demo panel"));
    var body = el("div", "demo-panel-body");

    var protectedLink = el("a", "", "Open protected page");
    protectedLink.href = "/protected/";
    var adminLink = el("a", "", "Admin (sensitivity)");
    adminLink.href = "http://localhost:8080/";
    adminLink.target = "_blank";
    adminLink.rel = "noopener";

    var list = el("ul");
    var a = el("li");
    a.appendChild(protectedLink);
    var b = el("li");
    b.appendChild(adminLink);
    list.appendChild(a);
    list.appendChild(b);

    body.appendChild(list);
    body.appendChild(
      el("p", "hint", "Sensitivity 50: humans pass silently · 100: everyone is checked"),
    );
    details.appendChild(body);
    document.body.appendChild(details);
  }

  window.Shop = {
    products: PRODUCTS,
    find: findProduct,
    money: money,
    cart: { get: getCart, add: addToCart, clear: clearCart, lines: lines },
    illustration: illustration,
    el: el,
    saveOrder: function (summary) {
      write(ORDER_KEY, JSON.stringify(summary));
    },
    loadOrder: function () {
      try {
        var o = JSON.parse(read(ORDER_KEY));
        if (!o || typeof o !== "object") return null;
        return { cart: sanitize(o.cart), number: String(o.number || "").slice(0, 16) };
      } catch (e) {
        return null;
      }
    },
  };

  document.addEventListener("DOMContentLoaded", function () {
    updateCount();
    demoPanel();
  });
})();
