/*
 * Kohda's chat panel for an onboarded app. Paste on the app's pages (Kohda › Projects › the project › Chat panel):
 *
 *   <script src="https://<kohda>/kohda-panel.js" data-panel="pnl_…" data-token-url="/api/kohda-token" defer></script>
 *
 * data-token-url  the app's own endpoint that returns {"token": "<JWT>"} for the signed-in person (see the snippets
 *                 in the panel settings); called with the page's cookies. Or set window.KohdaPanel.token = async () => jwt
 *                 (or {token, name, email}): apps on Clerk, Auth0, Supabase or Firebase hand over the person's own
 *                 session token from the service's SDK, and Kohda checks it with the service's public keys.
 * data-visitors   instead of data-panel, on a public website: the chat for people who aren't signed in (Kohda ›
 *                 Projects › the project › Chat for your website). It needs no token and never calls the app.
 * data-pass       only on Kohda's own preview pages: opens the visitor chat before it is on the website.
 * data-welcome    optional: "off" when the chat shouldn't open by itself to greet someone new (once in each browser).
 * data-api-base   optional: where the app's API is ("" = this site; "/api"; or https://api.example.com). Defaults to
 *                 what the panel settings say.
 * data-color      optional: the chat button's colour. Without it, the button takes the app's own (Kohda reads the
 *                 colours from the app's code).
 * window.KohdaPanel.headers = () => ({ "X-CSRF-Token": … })   optional: extra headers for the app's API calls.
 *
 * For a single-page app, all optional, on window.KohdaPanel:
 *   navigate(path)            opens one of the app's pages in place (else a normal page load)
 *   changed()                 called after Kohda changed something, so the page can load its data again
 *   pick = {label, choose}    one more way to attach files: choose() → [{id, name, mimeType, size}] already in the app
 *   open({welcome: true, seen, failed})   opens the chat with the app's welcome for someone new (AGENT.md 'welcome:').
 *                             seen() once it's on the screen: don't open it like that again. failed() when it can't be
 *                             shown. window.KohdaPanel.welcomes says this script can do it.
 *   page = () => path         the page the person is on, when it isn't the address bar's
 *   offset(px)                how far the button sits above the bottom edge
 *   open() · close() · remove()
 *
 * When the owner keeps Kohda for their own team, the button shows only for the team (Kohda says who, from the token).
 *
 * The panel itself runs in an iframe on Kohda. It never sees the app's cookies: when it needs the app, it asks this
 * script, which calls the app's API from this page with the person's own session and hands back the answer.
 */
(function () {
  "use strict";
  var script = document.currentScript;
  if (!script || window.KohdaPanel && window.KohdaPanel.loaded) return;
  var kohda = new URL(script.src).origin;
  var visitors = !script.dataset.panel && !!script.dataset.visitors;
  var publicId = script.dataset.panel || script.dataset.visitors;
  var tokenUrl = script.dataset.tokenUrl || "";
  var fixedBase = script.dataset.apiBase;
  var pass = visitors && script.dataset.pass ? "?pass=" + encodeURIComponent(script.dataset.pass) : "";
  if (!publicId) return console.warn("Kohda panel: data-panel is missing.");

  var api = (window.KohdaPanel = window.KohdaPanel || {});
  api.loaded = true;
  var frame = null, box = null, button = null, paper = null, open = false;
  var low = 20;        // the button's distance from the bottom edge
  var sending = {};    // files on their way to the app: message id → stop()
  var welcome = null; // {seen, failed}: the page opened the chat for someone new, and they haven't seen it yet
  var ready = false;  // the panel's own bar (minimize, maximize) is up
  var maximized = recall("kohda-panel-size") === "max";
  var CLOSED = "kohda-panel-closed:" + publicId;  // what Kohda said last time: "1" only the team, "0" everyone
  var hidden = !visitors && recall(CLOSED) !== "0";  // no button until this person may use it
  var denied = false;  // Kohda said no
  var wanted = null;   // open(how) was called before Kohda answered
  var GREETED = "kohda-panel-greeted:" + publicId;  // "1", or when it didn't work: the time
  var BACK = "kohda-panel-back:" + publicId;  // the chat sent them to another page: open it there again
  var due = false;     // someone new: the chat greets them by itself
  var quiet = false;   // it is getting ready for that, not on the screen yet
  var byHand = false;  // they opened it themselves
  var half = false;    // on a phone, a website's chat that opened by itself takes only the lower part
  var soon = 0;        // the timer for it
  var again = 0;       // the timer that asks once more
  var colours = null;  // {light, dark}: the app's own, from Kohda
  try { colours = JSON.parse(recall("kohda-panel-colours:" + publicId)); } catch (e) { /* asked again below */ }

  /* Kohda's bot, as in the chat (web/src/components/kohda). One drawing, so it needs no styles on the app's page. */
  var BOT = '<svg viewBox="-2 -5 34 36" width="38" height="40" aria-hidden="true">' +
    '<defs><linearGradient id="kohda-bot" x1=".2" y1="0" x2=".8" y2="1"><stop stop-color="#ffedcd"/><stop offset="1" stop-c' +
    'olor="#d9a965"/></linearGradient></defs><g><animateTransform attributeName="transform" type="translate" values="0 0;0 ' +
    '-3;0 0;0 0" keyTimes="0;.12;.24;1" dur="8s" repeatCount="indefinite"/><rect x="14" y="4" width="2" height="5" fill="#f' +
    '0cf98"/><rect x="13.1" y="-.3" width="3.8" height="6.2" rx="1.9" fill="#ffe1ae" stroke="#79501f" stroke-opacity=".35"/><rect y="8" width="30" height="20" rx' +
    '="7.2" fill="url(#kohda-bot)" stroke="#79501f" stroke-opacity=".35"/><rect x="3.2" y="11.1" width="23.6" height="13.8"' +
    ' rx="5" fill="#271f18"/><g fill="#ffe1ae"><ellipse cx="9.5" cy="16" rx="1.5" ry="2.1"><animate attributeName="ry" valu' +
    'es="2.1;2.1;.3;2.1;2.1" keyTimes="0;.3;.32;.34;1" dur="8s" repeatCount="indefinite"/></ellipse><ellipse cx="20.5" cy="' +
    '16" rx="1.5" ry="2.1"><animate attributeName="ry" values="2.1;2.1;.3;2.1;2.1" keyTimes="0;.3;.32;.34;1" dur="8s" repea' +
    'tCount="indefinite"/></ellipse></g><path d="M12.7 19.6q2.3 2.6 4.6 0" fill="none" stroke="#ffe1ae" stroke-width="1.5" ' +
    'stroke-linecap="round"/></g>' + "</svg>";
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) BOT = BOT.replace(/<animate[^>]*>/g, "");
  var DOWN = '<svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="2"' +
    ' stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';

  function recall(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
  function remember(key, value) { try { localStorage.setItem(key, value); } catch (e) { /* only for next time */ } }

  function el(tag, css) {
    var e = document.createElement(tag);
    e.style.cssText = css;
    return e;
  }

  /* Someone new here (as far as this browser remembers; one that remembers nothing would greet on every page). */
  function isNew() {
    if (script.dataset.welcome === "off") return false;
    if (pass) return true;  // a preview shows it each time
    var was = recall(GREETED);
    if (was && (was === "1" || Date.now() - Number(was) < 120000)) return false;
    remember(GREETED, "0");
    return recall(GREETED) === "0";
  }

  function greeting() {
    due = false;
    return {
      seen: function () { if (!pass) remember(GREETED, "1"); },
      failed: function () { if (!pass) remember(GREETED, String(Date.now())); }
    };
  }

  /* The chat gets ready out of sight, and comes up when the greeting is there: nobody sees it load, or fail. */
  function greet(wait) {
    if (!due || open || frame || !button || hidden) return;
    if (visitors) return comeUp();
    getToken()
      .then(function (got) {
        if (!(got && typeof got === "object" ? got.token : got)) throw new Error("not signed in");
        comeUp();
      })
      .catch(function () {  // not signed in yet: a page may sign them in without loading again
        if (due && api.loaded) soon = setTimeout(function () { greet(Math.min(wait * 2, 60000)); }, wait);
      });
  }

  function comeUp() {
    if (!due || open || frame || !button || hidden) return;
    welcome = greeting();
    quiet = true;
    half = visitors;
    build();
    place();
  }

  /* The chat couldn't open. One that opened by itself goes away again. */
  function gaveUp() {
    var mine = welcome && !byHand;
    if (quiet) {  // a fresh start when they open it themselves
      box.remove();
      box = frame = null;
      ready = false;
    }
    quiet = false;
    if (mine) toggle(false);
    welcomed("failed");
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
    if (frame) frame.contentWindow.postMessage(Object.assign({ type: "kohda:result", id: id }, result), kohda);
  }

  /* The app's own address for a path, or null when it isn't one. */
  function addressOf(given, path) {
    var base = baseFor(given);
    return base === null || path.charAt(0) !== "/" || path.slice(0, 2) === "//" || path.indexOf("..") >= 0 ? null : base + path;
  }

  function ownHeaders(accept) {
    return Object.assign({ Accept: accept }, typeof api.headers === "function" ? api.headers() : {});
  }

  function run(msg) {
    var call = msg.call || {};
    var url = addressOf(msg.apiBase, String(call.path || ""));
    if (url === null) return reply(msg.id, { status: 0, error: "The panel asked for a call outside this app." });
    var method = String(call.method || "GET").toUpperCase();
    var headers = ownHeaders("application/json");
    var init = { method: method, credentials: "include", headers: headers };
    if (method !== "GET" && call.body !== undefined) {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(call.body);
    }
    fetch(url, init)
      .then(function (r) {
        return r.text().then(function (t) {
          reply(msg.id, { status: r.status, body: t.slice(0, 400000) });
          if (r.ok && method !== "GET" && typeof api.changed === "function") api.changed();
        });
      })
      .catch(function (e) { reply(msg.id, { status: 0, error: String(e && e.message || e) }); });
  }

  // ---- files: from the chat into the app, and the app's own files into the chat (AGENT.md 'api: uploads:')

  function ask(url, body) {
    var init = { method: "POST", credentials: "include", headers: ownHeaders("application/json") };
    if (body) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body);
    }
    return fetch(url, init).then(function (r) {
      return r.json().catch(function () { return null; }).then(function (j) {
        if (!r.ok) throw new Error(j && j.error && j.error.message || "The app didn't take the file (" + r.status + ").");
        return j;
      });
    });
  }

  function put(url, blob, job, moved) {
    return new Promise(function (done, failed) {
      var x = new XMLHttpRequest();
      x.open("PUT", url);
      x.setRequestHeader("Content-Type", "application/octet-stream");
      x.upload.onprogress = function (e) { moved(e.loaded); };
      x.onload = function () { if (x.status >= 200 && x.status < 300) done(); else failed(new Error("Upload failed (" + x.status + ").")); };
      x.onerror = function () { failed(new Error("The upload was interrupted. Check your connection and try again.")); };
      x.onabort = function () { failed(new Error("Upload cancelled.")); };
      job.live.push(x);
      x.send(blob);
    });
  }

  /* POST {uploads} {name, size, mimeType} → {id, urls, chunkSize}; PUT each part to its address; POST {uploads}/{id}/complete. */
  function upload(msg) {
    var file = msg.file;
    var url = addressOf(msg.apiBase, String(msg.uploads || ""));
    if (url === null || !(file instanceof Blob)) return reply(msg.id, { status: 0, error: "This app doesn't take files." });
    var job = { live: [], stopped: false };
    sending[msg.id] = function () { job.stopped = true; job.live.forEach(function (x) { x.abort(); }); };
    var type = /^[\w.+-]+\/[\w.+-]+$/.test(file.type) ? file.type : "application/octet-stream";
    ask(url, { name: String(msg.name || file.name || "file").slice(0, 180), size: file.size, mimeType: type })
      .then(function (begun) {
        var next = 0, sent = begun.urls.map(function () { return 0; });
        function part(i, tries) {
          var blob = file.slice(i * begun.chunkSize, (i + 1) * begun.chunkSize);
          return put(begun.urls[i], blob, job, function (n) {
            sent[i] = n;
            var all = sent.reduce(function (a, b) { return a + b; }, 0);
            if (frame) frame.contentWindow.postMessage({ type: "kohda:progress", id: msg.id, loaded: Math.min(1, all / file.size) }, kohda);
          }).catch(function (e) {
            if (job.stopped || tries >= 3) throw e;
            return new Promise(function (go) { setTimeout(go, 1000 * tries); }).then(function () { return part(i, tries + 1); });
          });
        }
        function worker() {
          if (job.stopped) return Promise.reject(new Error("Upload cancelled."));
          if (next >= begun.urls.length) return Promise.resolve();
          return part(next++, 1).then(worker);
        }
        return Promise.all([worker(), worker(), worker()])
          .then(function () { return ask(url + "/" + encodeURIComponent(begun.id) + "/complete"); });
      })
      .then(function (kept) { reply(msg.id, { status: 200, item: { id: kept.id, name: kept.name, mimeType: kept.mimeType, size: kept.size } }); })
      .catch(function (e) { reply(msg.id, { status: 0, error: String(e && e.message || e) }); })
      .then(function () { delete sending[msg.id]; });
  }

  /* GET {uploads}/{id}/download: one of the person's files in the app, for the chat to show or save. */
  function file(msg) {
    var id = String(msg.file || "").replace(/^up:/, "");
    var url = /^[\w-]{1,80}$/.test(id) ? addressOf(msg.apiBase, String(msg.uploads || "") + "/" + id + "/download") : null;
    if (url === null) return reply(msg.id, { status: 0, error: "Not a file of this app." });
    fetch(url, { credentials: "include", headers: ownHeaders("*/*") })
      .then(function (r) {
        return r.blob().then(function (b) {
          reply(msg.id, r.ok ? { status: r.status, blob: new Blob([b], { type: r.headers.get("X-File-Type") || b.type }) } : { status: r.status });
        });
      })
      .catch(function (e) { reply(msg.id, { status: 0, error: String(e && e.message || e) }); });
  }

  /* POST {speak} {text}: the app reads it out in its own voice (AGENT.md 'api: speak:'). */
  function speak(msg) {
    var url = addressOf(msg.apiBase, String(msg.speak || ""));
    if (url === null || !msg.speak) return reply(msg.id, { status: 0, error: "This app has no voice." });
    var headers = ownHeaders("audio/mpeg");
    headers["Content-Type"] = "application/json";
    fetch(url, { method: "POST", credentials: "include", headers: headers, body: JSON.stringify({ text: String(msg.text || "").slice(0, 2500) }) })
      .then(function (r) {
        if (!r.ok || (r.headers.get("Content-Type") || "").indexOf("audio/") !== 0) return reply(msg.id, { status: r.status, error: "The app's voice answered " + r.status + "." });
        return r.blob().then(function (b) { reply(msg.id, { status: r.status, blob: b }); });
      })
      .catch(function (e) { reply(msg.id, { status: 0, error: String(e && e.message || e) }); });
  }

  /* The app's own file picker (window.KohdaPanel.pick). The chat steps aside while it's open. */
  function pick(msg) {
    if (!api.pick || typeof api.pick.choose !== "function") return reply(msg.id, { status: 0, error: "Not available here." });
    box.style.visibility = "hidden";
    Promise.resolve().then(function () { return api.pick.choose(); })
      .then(function (items) { reply(msg.id, { status: 200, items: items || [] }); })
      .catch(function (e) { reply(msg.id, { status: 0, error: String(e && e.message || e) }); })
      .then(function () { if (box) box.style.visibility = ""; });
  }

  /* One of the app's pages, asked for by a button in the chat. */
  function go(path) {
    if (path.charAt(0) !== "/" || /^\/[\/\\]/.test(path)) return;
    if (phone() || maximized) toggle(false);
    else if (open && typeof api.navigate !== "function") {
      try { sessionStorage.setItem(BACK, "1"); } catch (e) { /* it stays closed there */ }
    }
    if (typeof api.navigate === "function") api.navigate(path);
    else location.assign(path);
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
    frame.contentWindow.postMessage({ type: "kohda:view", dark: pageDark(), maximized: maximized, phone: phone(), welcome: !!welcome,
      pick: api.pick && api.pick.label ? String(api.pick.label) : "" }, kohda);
  }

  function lookAgain() { paint(); sayView(); }

  /* 480 x 720 above the button; maximized: nearly the whole window; phones: all of it. */
  function place() {
    var full = phone();
    if (box) {
      var s = box.style, gap = full ? "0" : "16px";
      if (full && half) {
        s.top = "auto";
        s.left = s.right = s.bottom = "0";
        s.width = "auto";
        s.height = "min(64vh, 520px)";
      } else if (full || maximized) {
        s.top = s.left = s.right = s.bottom = gap;
        s.width = s.height = "auto";
      } else {
        s.top = s.left = "auto";
        s.right = "32px";
        s.bottom = low + 68 + "px";
        s.width = "min(480px, calc(100vw - 52px))";
        s.height = "min(720px, calc(100vh - " + (low + 88) + "px))";
      }
      s.borderRadius = full ? (half ? "16px 16px 0 0" : "0") : "16px";
      s.display = open || quiet ? "block" : "none";
      s.visibility = open ? "" : "hidden";
    }
    // The button would cover the message box, so it steps aside once the panel can minimize itself.
    button.style.right = full ? "20px" : "32px";
    button.style.bottom = "calc(" + low + "px + env(safe-area-inset-bottom, 0px))";
    button.style.display = hidden || open && ready && (full || maximized) ? "none" : "flex";
  }

  function onMessage(event) {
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
    } else if (msg.type === "kohda:welcomed") {
      if (quiet) toggle(true);
      welcomed("seen");
    } else if (msg.type === "kohda:nowelcome" || msg.type === "kohda:failed") {
      gaveUp();
    } else if (msg.type === "kohda:engaged") {  // they use it: all the room there is
      if (half) { half = false; place(); }
    } else if (visitors) {
      // The visitor chat only needs to know which website this is (the browser says so with the message).
      if (msg.type === "kohda:ready") frame.contentWindow.postMessage({ type: "kohda:hello" }, kohda);
      else if (msg.type === "kohda:navigate") go(String(msg.path || ""));
      else if (msg.type === "kohda:where")
        frame.contentWindow.postMessage({ type: "kohda:here", page: String(typeof api.page === "function" ? api.page() : location.pathname) }, kohda);
    } else if (msg.type === "kohda:ready") {
      getToken()
        .then(function (got) {
          var msg = got && typeof got === "object" ? { token: got.token, name: got.name, email: got.email } : { token: got };
          if (!msg.token) throw new Error("not signed in");
          frame.contentWindow.postMessage(Object.assign({ type: "kohda:token" }, msg), kohda);
        })
        .catch(function (e) {
          console.warn("Kohda panel:", e);
          gaveUp();
        });
    } else if (msg.type === "kohda:call" && msg.id) {
      run(msg);
    } else if (msg.type === "kohda:upload" && msg.id) {
      upload(msg);
    } else if (msg.type === "kohda:stop" && sending[msg.id]) {
      sending[msg.id]();
    } else if (msg.type === "kohda:file" && msg.id) {
      file(msg);
    } else if (msg.type === "kohda:speak" && msg.id) {
      speak(msg);
    } else if (msg.type === "kohda:pick" && msg.id) {
      pick(msg);
    } else if (msg.type === "kohda:navigate") {
      go(String(msg.path || ""));
    }
  }

  // ---- a chat for the team only: who is this?

  function show() {
    hidden = denied = false;
    if (button) place();
    if (due) { clearTimeout(soon); soon = setTimeout(function () { greet(5000); }, 1500); }
    if (wanted) { var how = wanted; wanted = null; api.open(how); }
  }

  function askAccess(wait) {
    getToken()
      .then(function (got) {
        var who = got && typeof got === "object" ? got : { token: got };
        if (!who.token) throw new Error("not signed in");
        // plain text, so the browser sends it without asking first; no cookies
        return fetch(kohda + "/api/panel/" + encodeURIComponent(publicId) + "/access", { method: "POST", credentials: "omit",
          body: JSON.stringify({ token: who.token, origin: location.origin, name: who.name, email: who.email }) });
      })
      .then(function (r) {
        if (r.status === 401 || r.status >= 500) throw new Error("access " + r.status);
        return r.json();
      })
      .then(function (got) {
        if (!api.loaded) return;
        // an address the owner hasn't allowed yet is theirs to hear about in the chat, as before
        if (got.access === "no") {
          denied = true;
          if (wanted) { welcome = wanted; wanted = null; welcomed("failed"); }
        } else show();
      })
      .catch(function () {  // not signed in yet, or no connection: a page may sign them in without loading again
        if (api.loaded) again = setTimeout(function () { askAccess(Math.min(wait * 2, 60000)); }, wait);
      });
  }

  function welcomed(how) {
    var was = welcome;
    welcome = null;
    if (was && typeof was[how] === "function") was[how]();
  }

  function build() {
    box = el("div", "position:fixed;overflow:hidden;box-shadow:0 12px 40px rgba(0,0,0,.25);z-index:2147483646;display:none");
    frame = el("iframe", "display:block;width:100%;height:100%;border:0;color-scheme:normal");
    frame.title = "Assistant";
    frame.allow = "microphone; clipboard-write; autoplay";  // autoplay: Kohda says its welcome aloud
    frame.src = kohda + (visitors ? "/visit/" : "/panel/") + encodeURIComponent(publicId) + pass;
    box.appendChild(frame);
    box.setAttribute("data-kohda-panel", "");
    document.body.appendChild(box);
    paint();
  }

  function toggle(want) {
    open = want === undefined ? !open : want;
    quiet = false;
    if (!open) half = false;
    if (open && !frame) build();
    place();
    if (!open && frame) frame.contentWindow.postMessage({ type: "kohda:closed" }, kohda);  // it stops saying hello
    if (open) sayView();  // the page may have changed what it offers (api.pick)
    button.setAttribute("aria-expanded", String(open));
    button.setAttribute("aria-label", open ? "Minimize the assistant" : "Open the assistant");
    button.innerHTML = open ? DOWN : BOT;
  }

  function resized() { place(); sayView(); }
  var scheme = matchMedia("(prefers-color-scheme: dark)");
  var watch = new MutationObserver(lookAgain);  // the app's own light/dark switch

  function start() {
    if (!api.loaded) return;  // removed before the page was ready
    window.addEventListener("message", onMessage);
    button = el("button", "position:fixed;right:20px;bottom:20px;width:56px;height:56px;padding:0;border-radius:50%;border:0;" +
      "align-items:center;justify-content:center;cursor:pointer;z-index:2147483647;box-shadow:0 6px 20px rgba(0,0,0,.25)");
    button.type = "button";
    button.onclick = function () {
      if (!open) {
        byHand = true;
        half = false;
        if (due) welcome = greeting();  // they were faster
      }
      toggle();
    };
    button.setAttribute("data-kohda-panel", "");
    document.body.appendChild(button);
    paper = document.createElement("style");
    paper.textContent = "@media print{[data-kohda-panel]{display:none!important}}";
    document.head.appendChild(paper);
    toggle(false);
    paint();
    try {
      if (sessionStorage.getItem(BACK)) {
        sessionStorage.removeItem(BACK);
        if (!phone() && !hidden) toggle(true);
      }
    } catch (e) { /* no storage */ }

    fetch(kohda + "/api/panel/" + encodeURIComponent(publicId) + "/theme" + pass, { credentials: "omit" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (got) {
        if (!got || !got.light) return show();
        due = got.welcome === true && !open && isNew();
        if (visitors) show();
        else {
          remember(CLOSED, got.open === false ? "1" : "0");
          if (got.open !== false) show();
          else { hidden = true; place(); askAccess(5000); }
        }
        colours = got;
        remember("kohda-panel-colours:" + publicId, JSON.stringify(got));
        paint();
      })
      .catch(function () { if (recall(CLOSED) !== "1") show(); /* the button keeps the colour it has */ });

    window.addEventListener("resize", resized);
    scheme.addEventListener("change", lookAgain);
    [document.documentElement, document.body].forEach(function (part) {
      watch.observe(part, { attributes: true, attributeFilter: ["class", "data-theme", "data-mode"] });
    });
  }

  api.welcomes = true;
  api.open = function (how) {
    if (hidden) {
      wanted = how || {};
      if (denied) { welcome = wanted; wanted = null; welcomed("failed"); }
      return;
    }
    if (how && how.welcome) { welcome = how; due = byHand = false; }
    half = false;
    toggle(true);
  };
  api.close = function () { toggle(false); };
  api.offset = function (px) { low = Math.max(0, Number(px) || 0); if (button) place(); };
  /* Takes the chat off the page (signed out, or another person). The script can be added again afterwards. */
  api.remove = function () {
    window.removeEventListener("message", onMessage);
    window.removeEventListener("resize", resized);
    scheme.removeEventListener("change", lookAgain);
    watch.disconnect();
    clearTimeout(again);
    clearTimeout(soon);
    [box, button, paper].forEach(function (part) { if (part) part.remove(); });
    frame = box = button = paper = null;
    if (window.KohdaPanel === api) delete window.KohdaPanel;
    api.loaded = false;
  };
  if (document.body) start();
  else document.addEventListener("DOMContentLoaded", start);
})();
