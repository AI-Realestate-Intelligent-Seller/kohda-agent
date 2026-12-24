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
 * data-color      optional: the launcher's colour.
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
  var color = script.dataset.color || "#111827";
  if (!publicId) return console.warn("Kohda panel: data-panel is missing.");

  var api = (window.KohdaPanel = window.KohdaPanel || {});
  api.loaded = true;
  var frame = null, box = null, button = null, open = false;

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

  window.addEventListener("message", function (event) {
    if (!frame || event.origin !== kohda || event.source !== frame.contentWindow) return;
    var msg = event.data || {};
    if (msg.type === "kohda:ready") {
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
    box = el("div", "position:fixed;right:20px;bottom:88px;width:400px;height:640px;max-width:calc(100vw - 24px);" +
      "max-height:calc(100vh - 110px);border-radius:16px;overflow:hidden;box-shadow:0 12px 40px rgba(0,0,0,.25);" +
      "z-index:2147483646;display:none;background:#fff");
    frame = el("iframe", "width:100%;height:100%;border:0");
    frame.title = "Assistant";
    frame.allow = "microphone; clipboard-write";
    frame.src = kohda + "/panel/" + encodeURIComponent(publicId);
    box.appendChild(frame);
    document.body.appendChild(box);
  }

  function toggle(want) {
    open = want === undefined ? !open : want;
    if (open && !frame) build();
    if (box) box.style.display = open ? "block" : "none";
    button.setAttribute("aria-expanded", String(open));
    button.innerHTML = open ? "&#x2715;" : "&#x1F4AC;";
  }

  function start() {
    button = el("button", "position:fixed;right:20px;bottom:20px;width:56px;height:56px;border-radius:50%;border:0;" +
      "cursor:pointer;z-index:2147483647;color:#fff;font-size:24px;box-shadow:0 6px 20px rgba(0,0,0,.25);background:" + color);
    button.type = "button";
    button.setAttribute("aria-label", "Open the assistant");
    button.onclick = function () { toggle(); };
    document.body.appendChild(button);
    toggle(false);
  }

  api.open = function () { toggle(true); };
  api.close = function () { toggle(false); };
  if (document.body) start();
  else document.addEventListener("DOMContentLoaded", start);
})();
