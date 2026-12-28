/*
 * Kohda's chat panel for an onboarded app. Paste on the app's pages (Kohda › Projects › the project › Chat panel):
 *
 *   <script src="https://<kohda>/kohda-panel.js" data-panel="pnl_…" data-token-url="/api/kohda-token" defer></script>
 *
 * data-token-url  the app's own endpoint that returns {"token": "<JWT>"} for the signed-in person (see the snippets
 *                 in the panel settings); called with the page's cookies. Or set window.KohdaPanel.token = async () => jwt
 *                 (or {token, name, email}): apps on Clerk, Auth0, Supabase or Firebase hand over the person's own
 *                 session token from the service's SDK, and Kohda checks it with the service's public keys.
 * data-api-base   optional: where the app's API is ("" = this site; "/api"; or https://api.example.com). Defaults to
 *                 what the panel settings say.
 * data-color      optional: the chat button's colour. Without it, the button takes the app's own (Kohda reads the
 *                 colours from the app's code).
 * window.KohdaPanel.headers = () => ({ "X-CSRF-Token": … })   optional: extra headers for the app's API calls.
 *
 * The panel itself runs in an iframe on Kohda. It never sees the app's cookies: when it needs the app, it asks this
 * script, which calls the app's API from this page with the person's own session and hands back the answer.
 */
(function () {
  "use strict";
  var script = document.currentScript;
  if (!script || window.KohdaPanel && window.KohdaPanel.loaded) return;
  var kohda = new URL(script.src).origin;
  var publicId = script.dataset.panel;
  var tokenUrl = script.dataset.tokenUrl || "";
  var fixedBase = script.dataset.apiBase;
  if (!publicId) return console.warn("Kohda panel: data-panel is missing.");

  var api = (window.KohdaPanel = window.KohdaPanel || {});
  api.loaded = true;
  var frame = null, box = null, button = null, open = false;
  var ready = false;  // the panel's own bar (minimize, maximize) is up
  var maximized = recall("kohda-panel-size") === "max";
  var colours = null;  // {light, dark}: the app's own, from Kohda
  try { colours = JSON.parse(recall("kohda-panel-colours:" + publicId)); } catch (e) { /* asked again below */ }

  var ICONS = {
    chat: '<path d="M21 11.5a8.4 8.4 0 0 1-8.5 8.5 8.9 8.9 0 0 1-3.9-.9L3 21l1.9-5.6A8.4 8.4 0 1 1 21 11.5z"/>',
    down: '<path d="m6 9 6 6 6-6"/>'
  };

  function recall(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
  function remember(key, value) { try { localStorage.setItem(key, value); } catch (e) { /* only for next time */ } }

  function el(tag, css) {
    var e = document.createElement(tag);
    e.style.cssText = css;
    return e;
  }

  function getToken() {
    if (typeof api.token === "function") return Promise.resolve(api.token());  // a JWT, or {token, name, email}
    if (!tokenUrl) return Promise.reject(new Error("Kohda panel: set data-token-url or KohdaPanel.token."));
    return fetch(tokenUrl, { credentials: "include", headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error("token " + r.status); return r.json(); })
      .then(function (j) { return j.token; });
  }

  function baseFor(given) {
    var base = fixedBase !== undefined ? fixedBase : (given || "");
    if (/^https?:\/\//i.test(base)) {
      // another address only when the page itself said so (data-api-base)
      if (fixedBase === undefined && new URL(base).origin !== location.origin) return null;
    } else if (base && base.charAt(0) !== "/") return null;
    return base.replace(/\/$/, "");
  }

  function reply(id, result) {
    frame.contentWindow.postMessage(Object.assign({ type: "kohda:result", id: id }, result), kohda);
  }

  function run(msg) {
    var call = msg.call || {};
    var path = String(call.path || "");
    var base = baseFor(msg.apiBase);
    if (base === null || path.charAt(0) !== "/" || path.slice(0, 2) === "//" || path.indexOf("..") >= 0) {
      return reply(msg.id, { status: 0, error: "The panel asked for a call outside this app." });
    }
    var method = String(call.method || "GET").toUpperCase();
    var headers = Object.assign({ Accept: "application/json" }, typeof api.headers === "function" ? api.headers() : {});
    var init = { method: method, credentials: "include", headers: headers };
    if (method !== "GET" && call.body !== undefined) {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(call.body);
    }
    fetch(base + path, init)
      .then(function (r) {
        return r.text().then(function (t) { reply(msg.id, { status: r.status, body: t.slice(0, 100000) }); });
      })
      .catch(function (e) { reply(msg.id, { status: 0, error: String(e && e.message || e) }); });
  }

  // ---- looks: the app's colours, light or dark like this page

  var brush = null;
  /* Any CSS colour → [r, g, b, a] in 0-1 (browsers answer oklch() and friends as written, so a canvas reads it). */
  function rgba(css) {
    brush = brush || document.createElement("canvas").getContext("2d", { willReadFrequently: true });
    if (!brush) return [1, 1, 1, 0];
    brush.clearRect(0, 0, 1, 1);
    brush.fillStyle = "rgba(0,0,0,0)";
    brush.fillStyle = css;
    brush.fillRect(0, 0, 1, 1);
    var d = brush.getImageData(0, 0, 1, 1).data;
    return [d[0] / 255, d[1] / 255, d[2] / 255, d[3] / 255];
  }

  function luminance(css) {
    var c = rgba(css).slice(0, 3).map(function (v) {
      return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }

  function pageDark() {
    var parts = [document.documentElement, document.body];
    var i, said;
    for (i = 0; i < 2; i++) {
      said = " " + [parts[i].getAttribute("class"), parts[i].getAttribute("data-theme"), parts[i].getAttribute("data-mode")]
        .join(" ").toLowerCase() + " ";
      if (said.indexOf(" dark ") >= 0) return true;
      if (said.indexOf(" light ") >= 0) return false;
    }
    for (i = 1; i >= 0; i--) {
      var bg = getComputedStyle(parts[i]).backgroundColor;
      if (rgba(bg)[3] > 0.5) return luminance(bg) < 0.18;
    }
    var scheme = getComputedStyle(parts[0]).colorScheme || "";
    if (scheme.indexOf("dark") < 0) return false;
    return scheme.indexOf("light") < 0 || matchMedia("(prefers-color-scheme: dark)").matches;
  }

  function phone() { return window.innerWidth < 640; }

  function paint() {
    if (!button) return;
    var shades = colours && (pageDark() && colours.dark && colours.dark.accent ? colours.dark : colours.light) || {};
    var color = script.dataset.color || shades.accent || "#111827";
    button.style.background = color;
    button.style.color = script.dataset.color || !shades.on_accent ? (luminance(color) > 0.4 ? "#111827" : "#fff") : shades.on_accent;
    if (box) box.style.background = shades.background || (pageDark() ? "#16181d" : "#fff");
  }

  function sayView() {
    if (!frame || !ready) return;
    frame.contentWindow.postMessage({ type: "kohda:view", dark: pageDark(), maximized: maximized, phone: phone() }, kohda);
  }

  function lookAgain() { paint(); sayView(); }

  /* 480 x 720 above the button; maximized: nearly the whole window; phones: all of it. */
  function place() {
    var full = phone();
    if (box) {
      var s = box.style, gap = full ? "0" : "16px";
      if (full || maximized) {
        s.top = s.left = s.right = s.bottom = gap;
        s.width = s.height = "auto";
      } else {
        s.top = s.left = "auto";
        s.right = "20px";
        s.bottom = "88px";
        s.width = "min(480px, calc(100vw - 40px))";
        s.height = "min(720px, calc(100vh - 108px))";
      }
      s.borderRadius = full ? "0" : "16px";
      s.display = open ? "block" : "none";
    }
    // The button would cover the message box, so it steps aside once the panel can minimize itself.
    button.style.display = open && ready && (full || maximized) ? "none" : "flex";
  }

  window.addEventListener("message", function (event) {
    if (!frame || event.origin !== kohda || event.source !== frame.contentWindow) return;
    var msg = event.data || {};
    if (msg.type === "kohda:view") {
      ready = true;
      place();
      sayView();
    } else if (msg.type === "kohda:minimize") {
      toggle(false);
      button.focus();
    } else if (msg.type === "kohda:maximize") {
      maximized = msg.maximized === true;
      remember("kohda-panel-size", maximized ? "max" : "normal");
      place();
      sayView();
    } else if (msg.type === "kohda:ready") {
      getToken()
        .then(function (got) {
          var msg = got && typeof got === "object" ? { token: got.token, name: got.name, email: got.email } : { token: got };
          if (!msg.token) throw new Error("not signed in");
          frame.contentWindow.postMessage(Object.assign({ type: "kohda:token" }, msg), kohda);
        })
        .catch(function (e) { console.warn("Kohda panel:", e); });
    } else if (msg.type === "kohda:call" && msg.id) {
      run(msg);
    }
  });

  function build() {
    box = el("div", "position:fixed;overflow:hidden;box-shadow:0 12px 40px rgba(0,0,0,.25);z-index:2147483646;display:none");
    frame = el("iframe", "display:block;width:100%;height:100%;border:0;color-scheme:normal");
    frame.title = "Assistant";
    frame.allow = "microphone; clipboard-write";
    frame.src = kohda + "/panel/" + encodeURIComponent(publicId);
    box.appendChild(frame);
    document.body.appendChild(box);
    paint();
  }

  function toggle(want) {
    open = want === undefined ? !open : want;
    if (open && !frame) build();
    place();
    button.setAttribute("aria-expanded", String(open));
    button.setAttribute("aria-label", open ? "Minimize the assistant" : "Open the assistant");
    button.innerHTML = '<svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="2"' +
      ' stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (open ? ICONS.down : ICONS.chat) + "</svg>";
  }

  function start() {
    button = el("button", "position:fixed;right:20px;bottom:20px;width:56px;height:56px;padding:0;border-radius:50%;border:0;" +
      "align-items:center;justify-content:center;cursor:pointer;z-index:2147483647;box-shadow:0 6px 20px rgba(0,0,0,.25)");
    button.type = "button";
    button.onclick = function () { toggle(); };
    document.body.appendChild(button);
    toggle(false);
    paint();

    fetch(kohda + "/api/panel/" + encodeURIComponent(publicId) + "/theme", { credentials: "omit" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (got) {
        if (!got || !got.light) return;
        colours = got;
        remember("kohda-panel-colours:" + publicId, JSON.stringify(got));
        paint();
      })
      .catch(function () { /* the button keeps the colour it has */ });

    window.addEventListener("resize", function () { place(); sayView(); });
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", lookAgain);
    var watch = new MutationObserver(lookAgain);  // the app's own light/dark switch
    [document.documentElement, document.body].forEach(function (part) {
      watch.observe(part, { attributes: true, attributeFilter: ["class", "data-theme", "data-mode"] });
    });
  }

  api.open = function () { toggle(true); };
  api.close = function () { toggle(false); };
  if (document.body) start();
  else document.addEventListener("DOMContentLoaded", start);
})();
