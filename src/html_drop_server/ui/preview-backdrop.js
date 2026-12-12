/* Preview canvas and recolor decision. Pure color math, no DOM access;
 * loaded by the management page and by node tests.
 */
(function (root) {
  "use strict";

  function parseColor(value) {
    if (!value) return null;
    var v = String(value).trim().toLowerCase();
    if (v === "transparent") return [0, 0, 0, 0];
    var m = v.match(
      /^rgba?\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)\s*(?:,\s*([0-9.]+)\s*)?\)$/
    );
    if (m) {
      return [
        parseFloat(m[1]),
        parseFloat(m[2]),
        parseFloat(m[3]),
        m[4] === undefined ? 1 : parseFloat(m[4]),
      ];
    }
    m = v.match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/);
    if (m) {
      var h = m[1];
      if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
      return [
        parseInt(h.slice(0, 2), 16),
        parseInt(h.slice(2, 4), 16),
        parseInt(h.slice(4, 6), 16),
        1,
      ];
    }
    return null;
  }

  function linear(channel) {
    var c = channel / 255;
    return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  }

  function luminance(rgb) {
    return 0.2126 * linear(rgb[0]) + 0.7152 * linear(rgb[1]) + 0.0722 * linear(rgb[2]);
  }

  function contrastRatio(a, b) {
    var la = luminance(a);
    var lb = luminance(b);
    var hi = Math.max(la, lb);
    var lo = Math.min(la, lb);
    return (hi + 0.05) / (lo + 0.05);
  }

  function chooseBackdrop(opts) {
    var o = opts || {};
    var bg = parseColor(o.docBg);
    if (bg && bg[3] >= 0.5) return null;
    if (o.docScheme === "light" || o.docScheme === "dark") return o.docScheme;
    var theme = o.theme === "light" ? "light" : "dark";
    var light = parseColor(o.lightCanvas) || [255, 255, 255, 1];
    var dark = parseColor(o.darkCanvas) || [26, 29, 36, 1];
    var fg = parseColor(o.docColor) || [0, 0, 0, 1];
    var min = typeof o.minContrast === "number" ? o.minContrast : 4.5;
    if (contrastRatio(fg, theme === "light" ? light : dark) >= min) return theme;
    return theme === "light" ? "dark" : "light";
  }

  // Avoid a white sheet in dark mode by recoloring light documents.
  function choosePreviewStyle(opts) {
    var o = opts || {};
    var theme = o.theme === "light" ? "light" : "dark";
    var backdrop = chooseBackdrop(o);
    if (theme !== "dark") return { backdrop: backdrop, invert: false };
    if (o.docScheme === "dark") return { backdrop: backdrop, invert: false };
    var bg = parseColor(o.docBg);
    if (bg && bg[3] >= 0.5) {
      if (luminance(bg) < 0.3) return { backdrop: null, invert: false };
      return { backdrop: "dark", invert: true };
    }
    var fg = parseColor(o.docColor) || [0, 0, 0, 1];
    if (luminance(fg) > 0.5) return { backdrop: "dark", invert: false };
    return { backdrop: "dark", invert: true };
  }

  var api = {
    parseColor: parseColor,
    contrastRatio: contrastRatio,
    chooseBackdrop: chooseBackdrop,
    choosePreviewStyle: choosePreviewStyle,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.ahdColors = api;
})(typeof window !== "undefined" ? window : this);