/* Management page: file list, document preview and optional annotations.
 * Uploads use the html-drop-client client; HTML deletion and annotation
 * writes require the browser to log in.
 */
(function () {
  "use strict";

  var $fileList = document.getElementById("file-list");
  var $version = document.getElementById("version");
  var $fileCount = document.getElementById("file-count");
  var $filesTitle = document.getElementById("files-title");
  var $filesSearch = document.getElementById("files-search");
  var $searchOpen = document.getElementById("file-search-open");
  var $searchInput = document.getElementById("file-search");
  var $searchClose = document.getElementById("file-search-close");
  var $searchCount = document.getElementById("file-search-count");
  var $searchEmpty = document.getElementById("search-empty");
  var $empty = document.getElementById("empty-state");
  var $loadError = document.getElementById("load-error");
  var $loadErrorText = document.getElementById("load-error-text");
  var $loadRetry = document.getElementById("load-retry");
  var $previewSection = document.getElementById("preview-section");
  var $previewEmpty = document.getElementById("preview-empty");
  var $previewName = document.getElementById("preview-name");
  var $filesCollapse = document.getElementById("files-collapse");
  var $filesExpand = document.getElementById("files-expand");
  var $previewCopy = document.getElementById("preview-copy");
  var $previewFrame = document.getElementById("preview-frame");
  var $previewBack = document.getElementById("preview-back");
  var $toast = document.getElementById("toast");

  // name -> {url, title, ...} from the last /api/files response. The
  // preview toolbar copies / opens the *server-reported* public URL, not
  // location.origin (they differ when the daemon is reached directly).
  var fileIndex = {};
  var searchQuery = "";

  // DOM-walking the iframe requires same-origin; enforce it if markup drifts.
  $previewFrame.setAttribute("sandbox", "allow-same-origin");

  function toast(msg, isError) {
    $toast.textContent = msg;
    $toast.style.borderColor = isError ? "var(--danger)" : "var(--border)";
    $toast.hidden = false;
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { $toast.hidden = true; }, 2500);
  }

  function api(method, path) {
    // A 401 means the annotation session is no longer valid; do not prompt here.
    var headers = { "Content-Type": "application/json" };
    return fetch(path, { method: method, headers: headers })
      .then(function (r) {
        if (r.status === 401) {
          toast("daemon 版本不匹配，请升级 html-drop-server", true);
          throw new Error("unauthorized");
        }
        if (!r.ok) {
          return r.json().then(function (j) {
            toast(j.message || (method + " " + path + " 失败"), true);
            throw new Error(j.error || "http_" + r.status);
          });
        }
        return r.json();
      });
  }

  function fmtTimeAbs(unix) {
    var d = new Date(unix * 1000);
    var pad = function (n) { return n < 10 ? "0" + n : n; };
    return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate())
      + " " + pad(d.getHours()) + ":" + pad(d.getMinutes());
  }

  function makeFileItem(file) {
    var item = document.createElement("div");
    item.className = "file-item";
    item.setAttribute("data-name", file.name);
    item.setAttribute("tabindex", "0");
    item.setAttribute("role", "button");
    item.setAttribute("aria-label", "预览 " + file.name);

    var copy = document.createElement("div");
    copy.className = "file-copy";
    var name = document.createElement("span");
    name.className = "file-name";
    name.textContent = file.name;
    copy.appendChild(name);
    var meta = document.createElement("span");
    meta.className = "file-meta";
    if (file.title) {
      var title = document.createElement("span");
      title.className = "file-title";
      title.textContent = file.title;
      meta.appendChild(title);
    }
    var time = document.createElement("span");
    time.className = "file-time";
    time.textContent = fmtTimeAbs(file.mtime);
    meta.appendChild(time);
    copy.appendChild(meta);
    item.appendChild(copy);
    item.title = "最后更新 " + fmtTimeAbs(file.mtime);

    if (file.annotation_count > 0) {
      var count = document.createElement("span");
      count.className = "anno-count";
      count.textContent = file.annotation_count + " 条批注";
      item.appendChild(count);
    }

    var delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "btn btn-danger row-delete";
    delBtn.textContent = "删除";
    delBtn.setAttribute("aria-label", "删除 " + file.name);
    delBtn.onclick = function (ev) {
      ev.stopPropagation();
      deleteFile(file.name);
    };
    item.appendChild(delBtn);
    return item;
  }

  function applySearchFilter() {
    var items = $fileList.querySelectorAll(".file-item");
    var matches = 0;
    Array.prototype.forEach.call(items, function (item) {
      var name = item.getAttribute("data-name").toLowerCase();
      var visible = !searchQuery || name.indexOf(searchQuery) >= 0;
      item.hidden = !visible;
      if (visible) matches += 1;
    });
    $fileCount.textContent = items.length ? String(items.length) : "";
    $searchCount.textContent = searchQuery ? matches + " / " + items.length : "";
    $searchEmpty.hidden = !(searchQuery && !matches);
  }

  function openSearch() {
    if ($searchOpen.hidden) return;
    $filesTitle.hidden = true;
    $filesSearch.hidden = false;
    $searchInput.focus();
  }

  function closeSearch() {
    searchQuery = "";
    $searchInput.value = "";
    $filesSearch.hidden = true;
    $filesTitle.hidden = false;
    applySearchFilter();
  }

  $searchOpen.onclick = openSearch;
  $searchClose.onclick = closeSearch;
  $searchInput.oninput = function () {
    searchQuery = $searchInput.value.trim().toLowerCase();
    applySearchFilter();
  };

  function loadFiles() {
    $loadError.hidden = true;
    $fileCount.textContent = "加载中…";
    $fileList.setAttribute("aria-busy", "true");
    api("GET", "/api/files").then(function (data) {
      var files = data.files || [];
      fileIndex = {};
      files.forEach(function (f) { fileIndex[f.name] = f; });
      $fileList.innerHTML = "";
      $fileList.setAttribute("aria-busy", "false");
      if (!files.length) {
        $fileCount.textContent = "";
        $empty.hidden = false;
        $searchOpen.hidden = true;
        closeSearch();
        clearPreview();
        return;
      }
      $empty.hidden = true;
      $searchOpen.hidden = false;
      files.forEach(function (f) {
        $fileList.appendChild(makeFileItem(f));
      });
      applySearchFilter();
      var last = lsStr(LS_LAST_FILE, "");
      var hasLast = files.some(function (f) { return f.name === last; });
      preview(hasLast ? last : files[0].name);
    }).catch(function (err) {
      $fileList.innerHTML = "";
      $fileList.setAttribute("aria-busy", "false");
      $fileCount.textContent = "";
      $searchOpen.hidden = true;
      closeSearch();
      $empty.hidden = true;
      $loadErrorText.textContent =
        "加载文件列表失败：" + (err && err.message ? err.message : "网络错误");
      $loadError.hidden = false;
    });
  }

  $loadRetry.onclick = loadFiles;

  function preview(name) {
    var alreadyOpen = annoCurrentFile === name && !$previewSection.hidden;
    document.body.setAttribute("data-view", "preview");
    if (alreadyOpen) return;
    var file = fileIndex[name] || {};
    $previewEmpty.hidden = true;
    $previewSection.hidden = false;
    applyFilesCollapsed();
    $previewName.textContent = name;
    $previewCopy.dataset.url = file.url || "";
    $previewCopy.disabled = !file.url;

    Array.prototype.forEach.call($fileList.children, function (item) {
      item.classList.toggle("selected", item.getAttribute("data-name") === name);
    });

    var isNewFile = lsStr(LS_LAST_FILE, "") !== name;
    lsSetStr(LS_LAST_FILE, name);
    if (isNewFile) lsSetNumber(LS_LAST_SCROLL, 0);

    annoEntries = [];
    annoCurrentFile = name;
    renderAnnoList();
    hidePreviewPopover();
    $previewFrame.src = "/files/" + encodeURIComponent(name);
  }

  function clearPreview() {
    $previewSection.hidden = true;
    $previewEmpty.hidden = false;
    applyFilesCollapsed();
    document.body.setAttribute("data-view", "files");
    annoCurrentFile = null;
    annoEntries = [];
    $annoList.innerHTML = "";
    pendingQuote = null;
    hideAddFab();
    hidePreviewPopover();
    applyAnnoSidebarVisibility();
  }

  $previewBack.onclick = function () {
    document.body.setAttribute("data-view", "files");
    hidePreviewPopover();
  };

  $previewCopy.onclick = function () {
    if (this.dataset.url) copyUrl(this.dataset.url);
  };
  function copyUrl(url) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(
        function () { toast("已复制 URL 到剪贴板"); },
        function () { fallbackCopy(url); }
      );
    } else {
      fallbackCopy(url);
    }
  }

  function deleteFile(name) {
    if (!window.confirm("删除 " + name + "?\n此操作同时清除该文档的批注,不可恢复。")) return;
    fetch("/api/files/" + encodeURIComponent(name), {
      method: "DELETE",
      credentials: "include",
      headers: { "Origin": originFor() },
    }).then(function (r) {
      if (r.status === 200) {
        toast("已删除 " + name);
        if (annoCurrentFile === name) {
          lsSetStr(LS_LAST_FILE, "");
          clearPreview();
        }
        loadFiles();
      } else if (r.status === 401) {
        setLoggedIn(false);
        toast("登录已过期，请重新登录", true);
      } else {
        return r.json().catch(function () {
          return {};
        }).then(function (j) {
          toast(j.message || ("删除失败 " + r.status), true);
        });
      }
    }).catch(function () {
      toast("网络错误,稍后重试", true);
    });
  }

  function fallbackCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    var copied = false;
    try {
      copied = document.execCommand("copy");
    } catch (e) {
      copied = false;
    }
    document.body.removeChild(ta);
    if (!copied) window.prompt("复制失败，请手动复制", text);
    toast(copied ? "已复制 URL" : "复制失败", !copied);
  }

  function activateFile(target) {
    var item = target && target.closest && target.closest(".file-item[data-name]");
    if (item) preview(item.getAttribute("data-name"));
  }

  $fileList.onclick = function (e) {
    activateFile(e.target);
  };

  $fileList.onkeydown = function (e) {
    if (e.key !== "Enter" && e.key !== " ") return;
    var item = e.target.closest(".file-item[data-name]");
    if (!item || e.target !== item) return;
    e.preventDefault();
    activateFile(item);
  };

  document.addEventListener("keydown", function (e) {
    var isEditable = e.target.closest("input,textarea,[contenteditable]");
    if (e.key === "/" && !isEditable && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      openSearch();
      return;
    }
    if (e.key === "Escape" && !$filesSearch.hidden) {
      e.preventDefault();
      closeSearch();
    }
  });

  var loggedIn = false;
  var annoCurrentFile = null;
  var annoEntries = [];

  // Layout preferences only; credentials never reach storage.
  var LS_ANNO_COLLAPSED = "html-drop:annoCollapsed";
  var LS_FILES_COLLAPSED = "html-drop:filesCollapsed";
  var LS_LAST_FILE = "html-drop:lastFile";
  var LS_LAST_SCROLL = "html-drop:lastScroll";

  function lsBool(key, dflt) {
    try {
      var v = localStorage.getItem(key);
      return v === null ? dflt : v === "1";
    } catch (e) {
      return dflt;
    }
  }
  function lsSetBool(key, val) {
    try { localStorage.setItem(key, val ? "1" : "0"); } catch (e) {}
  }
  function lsStr(key, dflt) {
    try {
      var v = localStorage.getItem(key);
      return v === null ? dflt : v;
    } catch (e) {
      return dflt;
    }
  }
  function lsSetStr(key, val) {
    try { localStorage.setItem(key, String(val)); } catch (e) {}
  }
  function lsNumber(key, dflt) {
    try {
      var v = localStorage.getItem(key);
      var n = v === null ? NaN : parseInt(v, 10);
      return isNaN(n) ? dflt : n;
    } catch (e) {
      return dflt;
    }
  }
  function lsSetNumber(key, val) {
    try { localStorage.setItem(key, String(Math.floor(val))); } catch (e) {}
  }

  var filesCollapsed = lsBool(LS_FILES_COLLAPSED, false);

  function applyFilesCollapsed() {
    var collapsed = filesCollapsed && !$previewSection.hidden;
    document.body.classList.toggle("files-collapsed", collapsed);
    $filesExpand.hidden = !collapsed;
  }

  function setFilesCollapsed(collapsed) {
    filesCollapsed = collapsed;
    lsSetBool(LS_FILES_COLLAPSED, collapsed);
    applyFilesCollapsed();
    (collapsed ? $filesExpand : $filesCollapse).focus();
  }

  $filesCollapse.onclick = function () { setFilesCollapsed(true); };
  $filesExpand.onclick = function () { setFilesCollapsed(false); };

  // The canvas is painted inside the document; Chromium forces iframe canvases opaque.
  var LIGHT_CANVAS = "#ffffff";
  var DARK_CANVAS = "#1a1d24";

  function parsedAlpha(value) {
    var c = window.ahdColors && window.ahdColors.parseColor(value);
    return c ? c[3] : 0;
  }

  function detectDocScheme(doc) {
    var value = "";
    var meta = doc.querySelector('meta[name="color-scheme"]');
    if (meta) value += " " + (meta.getAttribute("content") || "");
    try {
      value += " " + (getComputedStyle(doc.documentElement).colorScheme || "");
    } catch (e) { /* browser without CSS color-scheme */ }
    value = value.toLowerCase();
    if (value.indexOf("dark") >= 0) return "dark";
    if (value.indexOf("light") >= 0) return "light";
    return null;
  }

  // Filter body, not html, so the painted canvas stays unchanged.
  var PREVIEW_STYLE_ID = "html-drop-preview-style";

  var BODY_FILTER = "body{filter:invert(1) hue-rotate(180deg);}";
  var HTML_FILTER = "html{filter:invert(1) hue-rotate(180deg);}";

  function buildPreviewCss(style, recolorTarget) {
    var parts = [];
    if (recolorTarget === "body" && style.backdrop) {
      parts.push(
        "html{background:" +
        (style.backdrop === "dark" ? DARK_CANVAS : LIGHT_CANVAS) + ";}"
      );
    }
    if (style.invert) {
      parts.push(recolorTarget === "body" ? BODY_FILTER : HTML_FILTER);
      parts.push("img,video,picture,canvas,iframe,svg image{filter:invert(1) hue-rotate(180deg);}");
      parts.push("mark[data-anno-id]{filter:invert(1) hue-rotate(180deg);}");
    }
    return parts.join("");
  }

  function setPreviewStyle(doc, style, recolorTarget) {
    var el = doc.getElementById(PREVIEW_STYLE_ID);
    var css = buildPreviewCss(style, recolorTarget);
    if (!css) {
      if (el) el.parentNode.removeChild(el);
      return;
    }
    if (!el) {
      el = doc.createElement("style");
      el.id = PREVIEW_STYLE_ID;
      (doc.head || doc.documentElement).appendChild(el);
    }
    el.textContent = css;
  }

  function applyPreviewStyle() {
    if (!window.ahdColors || $previewSection.hidden) return;
    var doc = $previewFrame.contentDocument;
    if (!doc || !doc.documentElement) return;
    var htmlStyle = getComputedStyle(doc.documentElement);
    var bodyStyle = doc.body ? getComputedStyle(doc.body) : null;
    var bodyBg = bodyStyle ? bodyStyle.backgroundColor : "";
    var docBg = parsedAlpha(bodyBg) > 0 ? bodyBg : htmlStyle.backgroundColor;
    var docColor = (bodyStyle && bodyStyle.color) || htmlStyle.color || "rgb(0, 0, 0)";
    var bg = window.ahdColors.parseColor(docBg);
    var style = window.ahdColors.choosePreviewStyle({
      docBg: docBg,
      docColor: docColor,
      docScheme: detectDocScheme(doc),
      theme: currentTheme(),
      lightCanvas: LIGHT_CANVAS,
      darkCanvas: DARK_CANVAS,
      minContrast: 4.5,
    });
    var recolorTarget = !bg || bg[3] < 0.5 ? "body" : "html";
    setPreviewStyle(doc, style, recolorTarget);
  }

  var LS_THEME = "html-drop:theme";
  var $themeToggle = document.getElementById("theme-toggle");

  function currentTheme() {
    return document.documentElement.getAttribute("data-theme") === "light"
      ? "light" : "dark";
  }

  function applyThemeLabel() {
    var label = currentTheme() === "dark" ? "切换到浅色" : "切换到深色";
    $themeToggle.textContent = label;
    $themeToggle.setAttribute("aria-label", label);
  }

  function setTheme(themeName, persist) {
    document.documentElement.setAttribute("data-theme", themeName);
    if (persist) lsSetStr(LS_THEME, themeName);
    applyThemeLabel();
    applyPreviewStyle();
  }

  (function initTheme() {
    var saved = lsStr(LS_THEME, "");
    var mode = saved === "light" || saved === "dark"
      ? saved
      : (window.matchMedia
          && window.matchMedia("(prefers-color-scheme: light)").matches
          ? "light" : "dark");
    setTheme(mode, false);
  })();

  $themeToggle.onclick = function () {
    setTheme(currentTheme() === "dark" ? "light" : "dark", true);
  };

  if (window.matchMedia) {
    var systemTheme = window.matchMedia("(prefers-color-scheme: light)");
    var onSystemTheme = function () {
      if (!lsStr(LS_THEME, "")) {
        setTheme(systemTheme.matches ? "light" : "dark", false);
      }
    };
    if (systemTheme.addEventListener) {
      systemTheme.addEventListener("change", onSystemTheme);
    } else if (systemTheme.addListener) {
      systemTheme.addListener(onSystemTheme);
    }
  }

  var annoCollapsed = lsBool(LS_ANNO_COLLAPSED, true);

  var $loginToggle = document.getElementById("login-toggle");
  var $loginTogglePreview = document.getElementById("login-toggle-preview");
  var $loginDialog = document.getElementById("login-dialog");
  var $loginForm = document.getElementById("login-form");
  var $loginInput = document.getElementById("login-password");
  var $loginCancel = document.getElementById("login-cancel");
  var $loginError = document.getElementById("login-error");
  var $annoSidebar = document.getElementById("anno-sidebar");
  var $annoList = document.getElementById("anno-list");
  var $annoEmpty = document.getElementById("anno-empty");
  var $annoSidebarRefresh = document.getElementById("anno-sidebar-refresh");
  var $annoCollapse = document.getElementById("anno-collapse");
  var $annoOpener = document.getElementById("anno-opener");


  function normalize(s) {
    return String(s).replace(/\s+/g, " ").trim();
  }

  function displayAuthor(author) {
    return author === "owner" ? "管理员" : author;
  }

  // Use the page origin so CSRF Origin matches behind a reverse proxy.
  function originFor() {
    return window.location.origin;
  }

  function csrfHeaders(extra) {
    var h = { "Content-Type": "application/json", "Origin": originFor() };
    if (extra) for (var k in extra) h[k] = extra[k];
    return h;
  }

  function setLoggedIn(value) {
    loggedIn = value;
    document.body.classList.toggle("logged-in", loggedIn);
    setLoginLabel();
    hidePreviewPopover();
    if (loggedIn) {
      setAnnoCollapsed(false);
      if (annoCurrentFile) refreshAnnoList();
    } else {
      pendingQuote = null;
      hideAddFab();
      renderAnnoList();
      highlightIframe();
    }
    applyAnnoSidebarVisibility();
  }

  // Show only for a preview with annotations, or while logged in.
  function applyAnnoSidebarVisibility() {
    var relevant = !!annoCurrentFile && (loggedIn || annoEntries.length > 0);
    // Open panel pushes the page left so right-edge controls stay clickable.
    var wantVisible = relevant && !annoCollapsed;
    var focusWasInside = $annoSidebar.contains(document.activeElement);
    $annoSidebar.classList.toggle("collapsed", !wantVisible);
    $annoSidebar.setAttribute("aria-hidden", wantVisible ? "false" : "true");
    if (wantVisible) {
      $annoSidebar.removeAttribute("inert");
    } else {
      $annoSidebar.setAttribute("inert", "");
    }
    $annoOpener.hidden = !(relevant && !wantVisible);
    $annoOpener.textContent = loggedIn
      ? "批注" : "批注 " + annoEntries.length;
    document.body.classList.toggle("anno-sidebar-open", wantVisible);
    if (!wantVisible && focusWasInside) {
      (relevant ? $annoOpener : $filesCollapse).focus();
    }
  }

  function setAnnoCollapsed(c) {
    annoCollapsed = c;
    lsSetBool(LS_ANNO_COLLAPSED, c);
    applyAnnoSidebarVisibility();
    if (!c) $annoSidebarRefresh.focus();
  }

  function showLoginError(msg) {
    $loginError.textContent = msg;
    $loginError.hidden = false;
  }
  function clearLoginError() {
    $loginError.textContent = "";
    $loginError.hidden = true;
  }
  function setLoginLabel() {
    var label = loggedIn ? "退出登录" : "登录";
    [$loginToggle, $loginTogglePreview].forEach(function (btn) {
      if (!btn) return;
      btn.textContent = label;
      btn.setAttribute("aria-pressed", loggedIn ? "true" : "false");
    });
  }


  // JS cannot read the HttpOnly cookie; ask the server before prompting.
  function probeSession(onValid, onInvalid) {
    fetch("/api/auth", { method: "GET", credentials: "include" })
      .then(function (r) { (r.status === 204 ? onValid : onInvalid)(); })
      .catch(function () { if (onInvalid) onInvalid(); });
  }

  function openLoginDialog() {
    clearLoginError();
    $loginInput.value = "";
    if (typeof $loginDialog.showModal === "function") {
      $loginDialog.showModal();
    } else {
      $loginDialog.setAttribute("open", "");
    }
    $loginInput.focus();
  }

  function logout() {
    fetch("/api/auth", { method: "DELETE", credentials: "include" })
      .then(function (r) {
        if (r.status === 204) {
          setLoggedIn(false);
          toast("已退出登录");
        } else {
          toast("退出登录失败 " + r.status, true);
        }
      }).catch(function () {
        toast("网络错误，退出登录失败", true);
      });
  }

  function onLoginToggle() {
    if (loggedIn) {
      logout();
      return;
    }
    openLoginDialog();
  }

  $loginToggle.onclick = onLoginToggle;
  if ($loginTogglePreview) $loginTogglePreview.onclick = onLoginToggle;

  $loginCancel.onclick = function () { $loginDialog.close(); };
  $loginDialog.addEventListener("close", function () { $loginInput.value = ""; });

  $loginForm.onsubmit = function (e) {
    e.preventDefault();
    clearLoginError();
    var password = $loginInput.value.trim();
    if (!password) {
      showLoginError("请输入管理密码");
      return;
    }
    fetch("/api/auth", {
      method: "POST",
      credentials: "include",
      headers: { "Authorization": "Bearer " + password },
    }).then(function (r) {
      if (r.status === 204) {
        $loginDialog.close();
        setLoggedIn(true);
      } else if (r.status === 401) {
        showLoginError("管理密码错误，请联系管理员");
      } else {
        showLoginError("server 错误 " + r.status);
      }
    }).catch(function () {
      showLoginError("网络错误,稍后重试");
    });
  };

  $annoSidebarRefresh.onclick = function () { refreshAnnoList(); };

  if ($annoCollapse) $annoCollapse.onclick = function () { setAnnoCollapsed(true); };
  if ($annoOpener) $annoOpener.onclick = function () { setAnnoCollapsed(false); };


  function updateFileAnnoCount(name, count) {
    var item = $fileList.querySelector('.file-item[data-name="' + cssEscape(name) + '"]');
    if (!item) return;
    var badge = item.querySelector(".anno-count");
    if (!count) {
      if (badge) badge.parentNode.removeChild(badge);
      return;
    }
    if (!badge) {
      badge = document.createElement("span");
      badge.className = "anno-count";
      item.insertBefore(badge, item.querySelector(".row-delete"));
    }
    badge.textContent = count + " 条批注";
  }

  function refreshAnnoList() {
    var file = annoCurrentFile;
    if (!file) return;
    fetch("/api/files/" + encodeURIComponent(file) + "/annotations", {
      credentials: "include",
    }).then(function (r) {
      if (!r.ok) throw new Error("http_" + r.status);
      return r.json();
    }).then(function (data) {
      if (file !== annoCurrentFile) return;
      annoEntries = (data && data.annotations) || [];
      updateFileAnnoCount(file, annoEntries.length);
      renderAnnoList();
      highlightIframe();
    }).catch(function () {
      if (file !== annoCurrentFile) return;
      toast("批注加载失败，稍后重试", true);
    });
  }

  function renderAnnoList() {
    $annoList.innerHTML = "";
    applyAnnoSidebarVisibility();
    if (!annoEntries.length) {
      $annoEmpty.hidden = false;
      return;
    }
    $annoEmpty.hidden = true;
    annoEntries.forEach(function (e) {
      var li = document.createElement("li");
      li.setAttribute("data-anno-id", e.id);
      var quote = document.createElement("div");
      quote.className = "quote";
      quote.textContent = '"' + e.quote + '"';
      li.appendChild(quote);
      var comment = document.createElement("div");
      comment.className = "comment";
      comment.textContent = e.comment;
      li.appendChild(comment);
      var meta = document.createElement("div");
      meta.className = "meta";
      meta.textContent = displayAuthor(e.author) + " · " + new Date(e.ts * 1000).toISOString().slice(0, 16).replace("T", " ");
      li.appendChild(meta);
      if (loggedIn) {
        var actions = document.createElement("div");
        actions.className = "actions";
        var delBtn = document.createElement("button");
        delBtn.className = "danger";
        delBtn.textContent = "删除";
        delBtn.onclick = function () { deleteAnno(e.id); };
        actions.appendChild(delBtn);
        li.appendChild(actions);
      }
      $annoList.appendChild(li);
    });
  }

  function deleteAnno(id) {
    if (!annoCurrentFile) return;
    if (!window.confirm("删除这条批注?")) return;
    fetch(
      "/api/files/" + encodeURIComponent(annoCurrentFile) + "/annotations/" + id,
      {
        method: "DELETE",
        credentials: "include",
        headers: { "Origin": originFor() },
      }
    ).then(function (r) {
      if (r.status === 200) refreshAnnoList();
      else if (r.status === 401) {
        setLoggedIn(false);
        toast("登录已过期，请重新登录", true);
      } else {
        toast("删除失败 " + r.status, true);
      }
    }).catch(function () {
      toast("网络错误，批注未删除", true);
    });
  }

  // Match quotes against a flattened document text map so highlights can
  // span element boundaries. Wrap right-to-left, unwrap old marks first.

  var BLOCK_RE = /^(P|DIV|H1|H2|H3|H4|H5|H6|LI|DT|DD|TD|TH|TR|TABLE|SECTION|ARTICLE|HEADER|FOOTER|BLOCKQUOTE|PRE|UL|OL|DL|FIGURE|FIGCAPTION|FORM|FIELDSET|NAV|ASIDE|MAIN|HR)$/;

  // The iframe cannot inherit page CSS; load the same mark stylesheet as the
  // public viewer so both surfaces stay in sync.
  var _markStyleText = null;
  function ensureMarkStyle(doc) {
    if (doc.getElementById("html-drop-anno-marks")) return;
    var head = doc.head || doc.documentElement;
    if (!head) return;
    if (_markStyleText === null) {
      // Inline fallback (yellow with alpha) so a fetch failure still
      // highlights something instead of leaving raw yellow. The fetch
      // will retry on every subsequent iframe load until it succeeds.
      _markStyleText = "mark[data-anno-id]{background:rgba(255,196,0,.45);border-radius:2px;padding:0 1px;cursor:pointer;}";
      fetch("/anno-marks.css").then(function (r) {
        return r.ok ? r.text() : null;
      }).then(function (txt) {
        if (txt) _markStyleText = txt;
      }).catch(function () {});
    }
    var s = doc.createElement("style");
    s.id = "html-drop-anno-marks";
    s.textContent = _markStyleText;
    head.appendChild(s);
  }

  function highlightIframe() {
    if (!$previewFrame || !$previewFrame.contentDocument) return;
    var doc = $previewFrame.contentDocument;
    if (!doc.body) return;
    ensureMarkStyle(doc);
    unwrapMarks(doc);
    annoEntries.forEach(function (e) {
      var found = highlightQuote(doc, e);
      if (!found) {
        var li = $annoList.querySelector('li[data-anno-id="' + cssEscape(e.id) + '"]');
        if (li) li.classList.add("invalid");
      }
    });
    wireIframeMarks(doc);
  }

  function unwrapMarks(doc) {
    // querySelectorAll is a STATIC list — safe to mutate while iterating.
    var marks = doc.querySelectorAll("mark[data-anno-id]");
    for (var i = 0; i < marks.length; i++) {
      var m = marks[i];
      var p = m.parentNode;
      if (!p) continue;
      while (m.firstChild) p.insertBefore(m.firstChild, m);
      p.removeChild(m);
      p.normalize(); // merge text nodes re-adjoined by the unwrap
    }
  }

  function highlightQuote(doc, entry) {
    var quote = normalize(entry.quote);
    if (!quote) return false;
    var map = buildTextMap(doc);
    var matches = [];
    var from = 0;
    while (matches.length < 500) { // 500: cap for pathological tiny quotes
      var idx = map.norm.indexOf(quote, from);
      if (idx < 0) break;
      matches.push(idx);
      from = idx + quote.length; // occurrences never overlap each other
    }
    for (var i = matches.length - 1; i >= 0; i--) {
      wrapRange(doc, map, matches[i], matches[i] + quote.length, entry.id);
    }
    return matches.length > 0;
  }

  // An HTML <mark> inside SVG or MathML does not render (annotated glyphs
  // vanish or reflow), and nav / aside hold chrome such as the TOC.
  var SVG_NS = "http://www.w3.org/2000/svg";
  var MATHML_NS = "http://www.w3.org/1998/Math/MathML";

  function skipTextNode(node) {
    var el = node.parentElement;
    if (!el || el.namespaceURI === SVG_NS || el.namespaceURI === MATHML_NS) {
      return true;
    }
    return !!(el.closest && el.closest("nav, aside"));
  }

  // Flatten text nodes into raw text plus a whitespace-normalized index map.
  function buildTextMap(doc) {
    var walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT, null, false);
    var nodes = [];
    var starts = []; // raw offset where each node's text begins
    var raw = "";
    var prevBlock = null;
    var node;
    while ((node = walker.nextNode())) {
      if (skipTextNode(node)) continue;
      var block = nearestBlock(node);
      if (prevBlock !== null && block !== prevBlock) {
        raw += " "; // synthetic block-boundary separator (see header note)
      }
      prevBlock = block;
      nodes.push(node);
      starts.push(raw.length);
      raw += node.nodeValue;
    }
    // Collapse \s+ runs to a single space, remembering for every
    // normalized char which raw char it came from. (No trim — offsets
    // must stay aligned; the quote itself is already trimmed.)
    var norm = "";
    var normToRaw = [];
    var inSpace = false;
    for (var i = 0; i < raw.length; i++) {
      if (/\s/.test(raw.charAt(i))) {
        if (!inSpace) {
          norm += " ";
          normToRaw.push(i);
          inSpace = true;
        }
      } else {
        norm += raw.charAt(i);
        normToRaw.push(i);
        inSpace = false;
      }
    }
    return { nodes: nodes, starts: starts, norm: norm, normToRaw: normToRaw };
  }

  function nearestBlock(node) {
    var el = node.parentElement;
    while (el) {
      if (BLOCK_RE.test(el.tagName)) return el;
      el = el.parentElement;
    }
    return null;
  }

  // Map normalized offsets back to raw text and wrap every intersected node.
  function wrapRange(doc, map, nStart, nEnd, annoId) {
    var rStart = map.normToRaw[nStart];
    var rEnd = map.normToRaw[nEnd - 1] + 1;
    for (var i = 0; i < map.nodes.length; i++) {
      var node = map.nodes[i];
      var s = map.starts[i];
      var len = node.nodeValue.length;
      if (s + len <= rStart) continue;
      if (s >= rEnd) break;
      var localStart = Math.max(0, rStart - s);
      var localEnd = Math.min(len, rEnd - s);
      if (localEnd <= localStart) continue;
      // splitText twice isolates [localStart, localEnd) as its own node.
      var middle = node.splitText(localStart);
      middle.splitText(localEnd - localStart);
      var mark = doc.createElement("mark");
      mark.setAttribute("data-anno-id", annoId);
      middle.parentNode.insertBefore(mark, middle);
      mark.appendChild(middle);
    }
  }

  function cssEscape(s) {
    return String(s).replace(/(["\\])/g, "\\$1");
  }

  // The popover lives in the parent and is positioned using iframe + mark rects.
  var $annoPopover = document.getElementById("anno-popover");
  var $popQuote = document.getElementById("anno-popover-quote");
  var $popComment = document.getElementById("anno-popover-comment");
  var $popMeta = document.getElementById("anno-popover-meta");
  var popoverCurrent = null;
  var popoverOrderedMarks = [];   // marks in document order, recomputed on highlight

  function entryById(id) {
    for (var i = 0; i < annoEntries.length; i++) {
      if (annoEntries[i].id === id) return annoEntries[i];
    }
    return null;
  }

  function hidePreviewPopover() {
    if ($annoPopover) $annoPopover.hidden = true;
    popoverCurrent = null;
  }

  function showPreviewPopover(entry, left, bottomY, topY, mark) {
    if (!$annoPopover) return;
    if (popoverCurrent === mark) { hidePreviewPopover(); return; }   // toggle
    popoverCurrent = mark;
    $popQuote.textContent = "“" + entry.quote + "”";
    $popComment.textContent = entry.comment;
    $popMeta.textContent = displayAuthor(entry.author) + " · "
      + new Date(entry.ts * 1000).toISOString().slice(0, 16).replace("T", " ");
    $annoPopover.hidden = false;
    updatePopoverCounter();
    var pw = $annoPopover.offsetWidth, ph = $annoPopover.offsetHeight;
    if (left + pw > window.innerWidth - 8) left = window.innerWidth - pw - 8;
    if (left < 8) left = 8;
    var top = bottomY + 6;
    if (top + ph > window.innerHeight - 8) top = topY - ph - 6;   // flip above
    if (top < 8) top = 8;
    $annoPopover.style.left = left + "px";
    $annoPopover.style.top = top + "px";
  }

  function showPopoverForMark(mark) {
    if (!mark) return;
    var entry = entryById(mark.getAttribute("data-anno-id"));
    if (!entry) return;
    var mr = mark.getBoundingClientRect();
    var fr = $previewFrame.getBoundingClientRect();
    showPreviewPopover(
      entry,
      fr.left + mr.left,
      fr.top + mr.bottom,
      fr.top + mr.top,
      mark,
    );
  }

  function updatePopoverCounter() {
    var $counter = document.getElementById("anno-popover-counter");
    if (!$counter) return;
    var total = popoverOrderedMarks.length;
    var idx = popoverOrderedMarks.indexOf(popoverCurrent);
    $counter.textContent = total > 0
      ? (idx + 1) + " / " + total
      : "—";
  }

  function navPopover(dir) {
    if (!popoverOrderedMarks.length) return;
    var idx = popoverOrderedMarks.indexOf(popoverCurrent);
    // -1 means popoverCurrent is null or stale; default to first.
    var next = ((idx < 0 ? -1 : idx) + dir + popoverOrderedMarks.length)
      % popoverOrderedMarks.length;
    var target = popoverOrderedMarks[next];
    if (!target) return;
    // Place the popover after scrolling the target mark into view.
    target.scrollIntoView({ block: "center", behavior: "smooth" });
    // Smooth scrolling finishes on the iframe's timeline; measure later.
    setTimeout(function () { showPopoverForMark(target); }, 250);
  }

  function onIframeMarkClick(ev) {
    ev.stopPropagation();   // keep the iframe-doc click-dismiss from firing
    ev.preventDefault();
    var mark = ev.currentTarget;
    var entry = entryById(mark.getAttribute("data-anno-id"));
    if (!entry) return;
    var mr = mark.getBoundingClientRect();
    var fr = $previewFrame.getBoundingClientRect();
    showPreviewPopover(entry, fr.left + mr.left, fr.top + mr.bottom, fr.top + mr.top, mark);
  }

  function wireIframeMarks(doc) {
    var marks = doc.querySelectorAll("mark[data-anno-id]");
    // Snapshot in document order for prev/next navigation.
    popoverOrderedMarks = Array.prototype.slice.call(marks);
    for (var i = 0; i < marks.length; i++) {
      marks[i].addEventListener("click", onIframeMarkClick);
    }
  }

  if ($annoPopover) {
    // clicks inside the popover (select text, close) must not dismiss it
    $annoPopover.onclick = function (ev) { ev.stopPropagation(); };
    var $popCloseBtn = document.getElementById("anno-popover-close");
    if ($popCloseBtn) $popCloseBtn.onclick = hidePreviewPopover;
    var $popPrev = document.getElementById("anno-popover-prev");
    var $popNext = document.getElementById("anno-popover-next");
    if ($popPrev) $popPrev.onclick = function () { navPopover(-1); };
    if ($popNext) $popNext.onclick = function () { navPopover(1); };
    document.addEventListener("click", function (ev) {
      if (!$annoPopover.hidden && !$annoPopover.contains(ev.target)) hidePreviewPopover();
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") {
        hidePreviewPopover();
      }
      // Alt+Left / Alt+Right → prev/next annotation without leaving
      // keyboard for users reading long docs.
      if (ev.altKey && ev.key === "ArrowLeft") { ev.preventDefault(); navPopover(-1); }
      if (ev.altKey && ev.key === "ArrowRight") { ev.preventDefault(); navPopover(1); }
      // Page Up/Down, Home/End, Space → forward to the preview iframe.
      // Without this, keyboard users have to click into the iframe before
      // any of these keys work — the iframe is its own scroll context.
      // A focused file item keeps its own Enter/Space activation.
      if (!$previewSection.hidden && $previewFrame.contentWindow
          && !ev.target.closest("input,textarea,button,.file-item[data-name]")
          && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
        var keys = { "PageDown": 1, "PageUp": -1, "Space": 1 };
        var dir = keys[ev.key];
        if (dir) {
          var w = $previewFrame.contentWindow;
          var h = w.innerHeight || 600;
          w.scrollBy({ top: dir * (h * 0.9), behavior: "auto" });
          ev.preventDefault();
        } else if (ev.key === "Home") {
          $previewFrame.contentWindow.scrollTo(0, 0);
          ev.preventDefault();
        } else if (ev.key === "End") {
          var d = $previewFrame.contentDocument;
          if (d) {
            var h = d.documentElement.scrollHeight;
            $previewFrame.contentWindow.scrollTo(0, h);
            ev.preventDefault();
          }
        }
      }
    });
    window.addEventListener("scroll", hidePreviewPopover, true);
  }

  // The FAB lives in the parent; iframe and selection rects are both viewport-relative.

  var MAX_QUOTE_LEN = 200; // mirrors storage/annotations.py _MAX_QUOTE_LEN

  var $annoAddFab = document.getElementById("anno-add-fab");
  var $annoAddDialog = document.getElementById("anno-add-dialog");
  var $annoAddForm = document.getElementById("anno-add-form");
  var $annoAddQuote = document.getElementById("anno-add-quote");
  var $annoAddTruncated = document.getElementById("anno-add-truncated");
  var $annoAddComment = document.getElementById("anno-add-comment");
  var $annoAddCancel = document.getElementById("anno-add-cancel");
  var $annoAddSubmit = document.getElementById("anno-add-submit");
  var $annoAddError = document.getElementById("anno-add-error");
  var annoSubmitting = false;

  // The selection may collapse when the FAB is clicked; capture it first.
  var pendingQuote = null;
  var pendingTruncated = false;

  function iframeSelection() {
    var w = $previewFrame.contentWindow;
    if (!w || !w.getSelection) return null;
    return w.getSelection();
  }

  function hideAddFab() {
    $annoAddFab.hidden = true;
  }

  function showAddFab(rangeRect) {
    var fr = $previewFrame.getBoundingClientRect();
    $annoAddFab.hidden = false;
    var width = $annoAddFab.offsetWidth;
    var height = $annoAddFab.offsetHeight;
    var left = fr.left + rangeRect.left;
    var top = fr.top + rangeRect.bottom + 6;
    if (left + width > window.innerWidth - 8) {
      left = window.innerWidth - width - 8;
    }
    if (left < 8) left = 8;
    if (top + height > window.innerHeight - 8) {
      top = fr.top + rangeRect.top - height - 6;
    }
    if (top < 8) top = 8;
    $annoAddFab.style.left = left + "px";
    $annoAddFab.style.top = top + "px";
  }

  function onIframeSelectionChange() {
    if (!loggedIn || !annoCurrentFile) {
      pendingQuote = null;
      hideAddFab();
      return;
    }
    var sel = iframeSelection();
    var text = sel && !sel.isCollapsed ? normalize(sel.toString()) : "";
    if (!text || !sel.rangeCount) {
      pendingQuote = null;
      hideAddFab();
      return;
    }
    pendingQuote = text.slice(0, MAX_QUOTE_LEN);
    pendingTruncated = text.length > MAX_QUOTE_LEN;
    showAddFab(sel.getRangeAt(0).getBoundingClientRect());
  }

  // Iframe navigation discards its listeners; re-attach on every load.
  function attachSelectionListener() {
    var doc = $previewFrame.contentDocument;
    if (!doc) return;
    doc.addEventListener("selectionchange", onIframeSelectionChange);
    // A fixed-position FAB cannot follow iframe scroll.
    doc.addEventListener("scroll", hideAddFab, true);
    // A click that isn't on a mark (marks stopPropagation) dismisses the popover.
    doc.addEventListener("click", hidePreviewPopover);
  }

  function clearIframeSelection() {
    var sel = iframeSelection();
    if (sel) sel.removeAllRanges();
  }

  // Keep the iframe selection visible until the dialog opens.
  $annoAddFab.addEventListener("mousedown", function (e) {
    e.preventDefault();
  });

  $annoAddFab.addEventListener("click", function () {
    if (!pendingQuote) return;
    clearAddError();
    $annoAddQuote.textContent = '"' + pendingQuote + '"';
    $annoAddTruncated.hidden = !pendingTruncated;
    $annoAddComment.value = "";
    hideAddFab();
    if (typeof $annoAddDialog.showModal === "function") {
      $annoAddDialog.showModal();
    } else {
      $annoAddDialog.setAttribute("open", "");
    }
    $annoAddComment.focus();
  });

  function showAddError(msg) {
    $annoAddError.textContent = msg;
    $annoAddError.hidden = false;
  }
  function clearAddError() {
    $annoAddError.textContent = "";
    $annoAddError.hidden = true;
  }

  function setAnnoSubmitting(submitting) {
    annoSubmitting = submitting;
    $annoAddSubmit.disabled = submitting;
    $annoAddCancel.disabled = submitting;
    $annoAddSubmit.textContent = submitting ? "提交中…" : "提交";
  }

  $annoAddCancel.onclick = function () {
    if (annoSubmitting) return;
    $annoAddDialog.close();
    clearIframeSelection();
    pendingQuote = null;
  };

  $annoAddDialog.addEventListener("cancel", function (e) {
    if (annoSubmitting) e.preventDefault();
  });

  $annoAddForm.onsubmit = function (e) {
    e.preventDefault();
    if (annoSubmitting) return;
    clearAddError();
    var comment = $annoAddComment.value.trim();
    if (!comment) {
      showAddError("批注内容不能为空");
      return;
    }
    if (!pendingQuote || !annoCurrentFile) {
      showAddError("选区已失效,请重新选择文本");
      return;
    }
    setAnnoSubmitting(true);
    fetch("/api/files/" + encodeURIComponent(annoCurrentFile) + "/annotations", {
      method: "POST",
      credentials: "include",
      headers: csrfHeaders(),
      body: JSON.stringify({ quote: pendingQuote, comment: comment }),
    }).then(function (r) {
      if (r.status === 201) {
        $annoAddDialog.close();
        clearIframeSelection();
        pendingQuote = null;
        toast("批注已添加");
        refreshAnnoList();
      } else if (r.status === 401) {
        setLoggedIn(false);
        showAddError("登录已过期，请重新登录");
      } else {
        return r.json().then(function (j) {
          showAddError(j.message || ("提交失败 " + r.status));
        });
      }
    }).catch(function () {
      showAddError("网络错误,稍后重试");
    }).then(function () {
      setAnnoSubmitting(false);
    });
  };

  $previewFrame.addEventListener("load", function () {
    var loadedName = decodeURIComponent(
      $previewFrame.contentWindow.location.pathname.split("/").pop()
    );
    if (loadedName !== annoCurrentFile) return;

    pendingQuote = null;
    hideAddFab();
    hidePreviewPopover();
    attachSelectionListener();
    applyPreviewStyle();
    refreshAnnoList();

    var targetY = lsNumber(LS_LAST_SCROLL, 0);
    var win = $previewFrame.contentWindow;
    var doc = $previewFrame.contentDocument;
    if (targetY > 0 && win && doc) {
      var maxY = Math.max(0,
        (doc.documentElement.scrollHeight || 0) - (win.innerHeight || 0));
      win.scrollTo(0, Math.min(targetY, maxY));
    }

    var scrollSaveTimer = null;
    win.addEventListener("scroll", function () {
      if (scrollSaveTimer) return;
      scrollSaveTimer = setTimeout(function () {
        scrollSaveTimer = null;
        lsSetNumber(LS_LAST_SCROLL, win.scrollY || 0);
      }, 500);
    });
  });

  function loadVersion() {
    fetch("/api/health").then(function (r) {
      return r.ok ? r.json() : null;
    }).then(function (data) {
      if (data && data.version) $version.textContent = "v" + data.version;
    }).catch(function () {});
  }

  applyAnnoSidebarVisibility();
  loadVersion();
  loadFiles();
  probeSession(function () { setLoggedIn(true); }, null);
})();
