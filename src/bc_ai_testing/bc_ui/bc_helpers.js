/*
 * bc_helpers.js: read-only DOM helpers for the Business Central web client.
 *
 * One source for every tool:
 *   - Playwright (bc_ai_testing.bc_ui.client) injects it with add_init_script.
 *   - Browser-tool agents (Claude browser pane, Chrome MCP, Cursor browser) paste it
 *     into their "run JavaScript" tool once per page load, then call window.__bc.*.
 *
 * Everything returns small JSON-friendly values so agents spend few tokens.
 * Nothing here clicks or types: mutations go through real user input
 * (Playwright locators or the agent's click/type tools), so BC validation runs.
 * The only DOM write is markCell/markField adding a data-bc-target attribute.
 *
 * Facts this relies on (verified on BC online, Dec 2026):
 *   - The client renders inside an <iframe>; work on iframe.contentDocument.
 *   - A field is `.ms-nav-edit-control-container[controlname="<AL field name>"]`
 *     holding a caption <a ...-caption> and a value element (span or input).
 *   - A grid is `[role=grid]` whose aria-labelledby points at its caption
 *     ("Lines", "Upcoming Payments"). Its header row and data rows are separate
 *     <table>s with the same column count; header cells are th[role=columnheader]
 *     whose `abbr` is the column caption.
 *   - Dialogs are [role=dialog] / [role=alertdialog].
 */
(function () {
  if (window.__bc && window.__bc.version >= 2) return;

  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();

  function doc() {
    const f = document.querySelector("iframe");
    try {
      return (f && f.contentDocument) || document;
    } catch (e) {
      return document;
    }
  }

  function visible(el) {
    return !!el && el.getClientRects().length > 0;
  }

  // Value of a cell or field container: input value, checkbox state, else first text line.
  function valueOf(el) {
    if (!el) return "";
    const input = el.matches && el.matches("input,textarea,select")
      ? el
      : el.querySelector && el.querySelector("input,textarea,select");
    if (input) {
      if (input.type === "checkbox") return input.checked ? "Yes" : "No";
      return clean(input.value);
    }
    const box = el.querySelector && el.querySelector("[role=checkbox]");
    if (box) return box.getAttribute("aria-checked") === "true" ? "Yes" : "No";
    const t = el.innerText != null ? el.innerText : el.textContent;
    return clean((t || "").split("\n")[0]);
  }

  function captionOf(grid) {
    const id = grid.getAttribute("aria-labelledby");
    const c = id && doc().getElementById(id);
    return c ? clean(c.textContent) : "";
  }

  function allGrids() {
    return [...doc().querySelectorAll("[role=grid]")].filter(
      (g) => g.querySelector("th[role=columnheader]")
    );
  }

  // Pick a grid by caption (exact, then contains). No caption: first visible grid.
  function findGrid(caption) {
    const grids = allGrids();
    if (!caption) return grids.find(visible) || grids[0] || null;
    const want = clean(caption).toLowerCase();
    return (
      grids.find((g) => captionOf(g).toLowerCase() === want) ||
      grids.find((g) => captionOf(g).toLowerCase().includes(want)) ||
      null
    );
  }

  function headerRow(grid) {
    const th = grid.querySelector("th[role=columnheader]");
    return th ? th.closest("tr") : null;
  }

  function columnsOf(grid) {
    const hr = headerRow(grid);
    if (!hr) return [];
    return [...hr.children].map((c) => clean(c.getAttribute("abbr") || c.textContent));
  }

  function dataRows(grid) {
    const hr = headerRow(grid);
    if (!hr) return [];
    const n = hr.children.length;
    return [...grid.querySelectorAll("tr")].filter(
      (r) => r !== hr && r.children.length === n && r.querySelector("td")
    );
  }

  function colIndex(columns, name) {
    const want = clean(name).toLowerCase();
    let i = columns.findIndex((c) => c.toLowerCase() === want);
    if (i < 0) i = columns.findIndex((c) => c.toLowerCase().startsWith(want));
    return i;
  }

  /*
   * grid(caption?, opts?) -> {caption, columns, rows}
   *   opts.cols  : column captions to return (default: columns with any value)
   *   opts.where : {column: value} exact-match filter
   *   opts.limit : max rows (default 50)
   */
  function grid(caption, opts) {
    opts = opts || {};
    const g = findGrid(caption);
    if (!g) return { error: "grid not found: " + (caption || "(any)"), grids: grids() };
    const columns = columnsOf(g);
    const rows = dataRows(g).map((r) => [...r.children].map(valueOf));
    const nonEmpty = rows.filter((r) => r.some((v) => v !== ""));
    let pick = opts.cols
      ? opts.cols.map((c) => colIndex(columns, c))
      : columns.map((c, i) => i).filter((i) => columns[i] && nonEmpty.some((r) => r[i] !== ""));
    const missing = opts.cols ? opts.cols.filter((c, k) => pick[k] < 0) : [];
    pick = pick.filter((i) => i >= 0);
    let out = nonEmpty.map((r) => {
      const o = {};
      pick.forEach((i) => (o[columns[i]] = r[i]));
      return o;
    });
    if (opts.where) {
      out = out.filter((o) =>
        Object.entries(opts.where).every(([k, v]) => {
          const i = colIndex(columns, k);
          return i >= 0 && String(rowsValue(o, columns[i])) === String(v);
        })
      );
    }
    const res = { caption: captionOf(g), columns: pick.map((i) => columns[i]), rows: out.slice(0, opts.limit || 50) };
    if (missing.length) res.missingColumns = missing;
    return res;
  }

  function rowsValue(o, col) {
    return o[col] != null ? o[col] : "";
  }

  function grids() {
    return allGrids().map((g) => ({
      caption: captionOf(g),
      rows: dataRows(g).length,
      visible: visible(g),
    }));
  }

  /*
   * cell(caption, keyColumn, keyValue, column) -> locator info for one grid cell:
   *   {gridIndex, rowIndex, colIndex, value}
   * gridIndex counts [role=grid] elements that have a header; rowIndex counts data rows.
   * Playwright turns these indexes into a locator; it never uses coordinates.
   */
  function cell(caption, keyColumn, keyValue, column) {
    const g = findGrid(caption);
    if (!g) return { error: "grid not found: " + caption };
    const columns = columnsOf(g);
    const ki = colIndex(columns, keyColumn);
    const ci = colIndex(columns, column);
    if (ki < 0) return { error: "key column not found: " + keyColumn };
    if (ci < 0) return { error: "column not found: " + column };
    const rows = dataRows(g);
    const ri = rows.findIndex((r) => valueOf(r.children[ki]) === String(keyValue));
    if (ri < 0) return { error: "row not found: " + keyColumn + "=" + keyValue };
    return {
      gridIndex: allGrids().indexOf(g),
      rowIndex: ri,
      colIndex: ci,
      value: valueOf(rows[ri].children[ci]),
    };
  }

  // For screenshot-driven agents only: centre of a cell or field in screenshot pixels.
  // shotWidth = width of the screenshot image the agent sees (e.g. 800).
  // onScreen=false means the element is clipped by the grid's own scroll area (BC grids
  // do not always follow scrollIntoView): drag the grid's horizontal scrollbar, re-call.
  function point(el, shotWidth) {
    el.scrollIntoView({ block: "center", inline: "center" });
    const f = document.querySelector("iframe");
    const fb = f ? f.getBoundingClientRect() : { left: 0, top: 0 };
    const b = el.getBoundingClientRect();
    const k = shotWidth ? shotWidth / window.innerWidth : 1;
    let clip = { left: 0, top: 0, right: f ? f.clientWidth : innerWidth, bottom: f ? f.clientHeight : innerHeight };
    // Nearest ancestor that really clips sideways (its content is wider than its box).
    for (let p = el.parentElement; p && p !== el.ownerDocument.body; p = p.parentElement) {
      const ox = el.ownerDocument.defaultView.getComputedStyle(p).overflowX;
      if (ox !== "visible" && p.scrollWidth > p.clientWidth + 1) {
        clip = p.getBoundingClientRect();
        break;
      }
    }
    return {
      x: Math.round((fb.left + b.left + b.width / 2) * k),
      y: Math.round((fb.top + b.top + b.height / 2) * k),
      onScreen: b.left >= clip.left && b.right <= clip.right && b.top >= clip.top && b.bottom <= clip.bottom,
    };
  }

  function cellPoint(caption, keyColumn, keyValue, column, shotWidth) {
    const c = cell(caption, keyColumn, keyValue, column);
    if (c.error) return c;
    const g = allGrids()[c.gridIndex];
    const td = dataRows(g)[c.rowIndex].children[c.colIndex];
    return Object.assign(c, point(td, shotWidth));
  }

  function fieldContainer(name) {
    const d = doc();
    const want = clean(name).toLowerCase();
    const all = [...d.querySelectorAll(".ms-nav-edit-control-container")];
    const byControl = all.filter((e) => clean(e.getAttribute("controlname")).toLowerCase() === want);
    const byCaption = all.filter((e) => {
      const cap = e.querySelector("[class*=edit-control-caption]");
      return cap && clean(cap.textContent).toLowerCase() === want;
    });
    const list = byControl.length ? byControl : byCaption;
    // Main page before FactBoxes (a FactBox "Vendor No." also has controlname "No."),
    // then visible before collapsed. Hidden main-page fields still hold their value.
    const inFactBox = (e) => !!e.closest(".ms-nav-layout-factbox-details-pane, [class*=factbox]");
    const main = list.filter((e) => !inFactBox(e));
    const pool = main.length ? main : list;
    return pool.find(visible) || pool[0] || null;
  }

  // field(name): value of a card field by AL control name or caption. null if absent.
  function field(name) {
    const c = fieldContainer(name);
    if (!c) return null;
    const v = c.querySelector("[aria-labelledby], input, textarea, select, .value");
    return valueOf(v || c);
  }

  function fields(names) {
    const o = {};
    (names || []).forEach((n) => (o[n] = field(n)));
    return o;
  }

  // fieldsShown(names): {name: true | false | null}. false = the field is in the page data
  // but not displayed (a group with Visible = false still renders its fields hidden, with
  // their values). null = no such field.
  function fieldsShown(names) {
    const o = {};
    (names || []).forEach((n) => {
      const c = fieldContainer(n);
      o[n] = c ? visible(c) : null;
    });
    return o;
  }

  // allFields(all?, factBox?): {caption: value} of visible card fields.
  // Skips empty values unless all=true; skips FactBox fields unless factBox=true.
  function allFields(all, factBox) {
    const o = {};
    doc()
      .querySelectorAll(".ms-nav-edit-control-container")
      .forEach((c) => {
        if (!visible(c) || c.closest("[role=grid]")) return;
        if (!factBox && c.closest(".ms-nav-layout-factbox-details-pane, [class*=factbox]")) return;
        const cap = c.querySelector("[class*=edit-control-caption]");
        const key = clean(cap ? cap.textContent : c.getAttribute("controlname"));
        if (!key) return;
        const v = c.querySelector("[aria-labelledby], input, textarea, select, .value");
        const val = valueOf(v || c);
        if (val !== "" || all) o[key] = val;
      });
    return o;
  }

  function fieldPoint(name, shotWidth) {
    const c = fieldContainer(name);
    if (!c) return { error: "field not found: " + name };
    const v = c.querySelector("[aria-labelledby], input, textarea, select, .value") || c;
    return Object.assign({ value: valueOf(v) }, point(v, shotWidth));
  }

  /*
   * mark*: tag one element with data-bc-target="1" so Playwright can locate it as
   * `[data-bc-target]` inside the iframe. Only that attribute is added; BC data is untouched.
   */
  function clearMarks() {
    doc()
      .querySelectorAll("[data-bc-target]")
      .forEach((e) => e.removeAttribute("data-bc-target"));
  }

  function markCell(caption, keyColumn, keyValue, column) {
    const c = cell(caption, keyColumn, keyValue, column);
    if (c.error) return c;
    clearMarks();
    const g = allGrids()[c.gridIndex];
    dataRows(g)[c.rowIndex].children[c.colIndex].setAttribute("data-bc-target", "1");
    return c;
  }

  function markField(name) {
    const c = fieldContainer(name);
    if (!c) return { error: "field not found: " + name };
    clearMarks();
    c.setAttribute("data-bc-target", "1");
    const v = c.querySelector("[aria-labelledby], input, textarea, select, .value");
    return { value: valueOf(v || c), visible: visible(c) };
  }

  // Open dialogs (confirm, message, error) with their text and button names.
  function dialogs() {
    return [...doc().querySelectorAll("[role=dialog], [role=alertdialog]")]
      .filter(visible)
      .map((d) => ({
        title: clean((d.querySelector("[role=heading], h1, h2, .ms-nav-content-box-title") || {}).textContent),
        text: clean(d.innerText).slice(0, 600),
        // Only the dialog's own buttons: error dialogs also show "Share details" and a
        // "Was this information helpful? Yes / No" pair that must never be taken as answers.
        buttons: [...(d.querySelector(".dialog-action-bar") || d).querySelectorAll("button")]
          .filter(visible)
          .filter((b) => !b.closest("[class*=RateHelpfulness], [class*=fui-FluentProvider]"))
          .map((b) => clean(b.getAttribute("aria-label") || b.textContent))
          .filter(Boolean),
      }));
  }

  // Inline validation errors and the red error bar ("The page has an error...").
  function errors() {
    const d = doc();
    const out = [];
    // .ms-cui-validationerror-tooltip: the callout under a field that refused a value;
    // .ms-nav-validationmessage-error: the red "The page has an error" bar above it.
    d.querySelectorAll(
      "[role=alert], .validation-error, [class*=errorText], [class*=notification-error], " +
        ".ms-cui-validationerror-tooltip, .ms-nav-validationmessage-error"
    ).forEach(
      (e) => {
        if (visible(e)) {
          const t = clean(e.innerText);
          if (t && !out.includes(t)) out.push(t.slice(0, 400));
        }
      }
    );
    return out;
  }

  // Action buttons visible on the page (names to pass to a click tool).
  function actions(filter) {
    const f = (filter || "").toLowerCase();
    const seen = new Set();
    return [...doc().querySelectorAll("button, [role=menuitem], [role=button]")]
      .filter(visible)
      .map((b) => clean(b.getAttribute("aria-label") || b.getAttribute("title") || b.textContent))
      .filter((n) => n && n.length < 60 && (!f || n.toLowerCase().includes(f)) && !seen.has(n) && seen.add(n));
  }

  // Page summary: cheap first call after every navigation.
  function page() {
    const d = doc();
    // .ghosted = BC's grey loading placeholders: layout drawn, record values not there yet.
    const ghosted = [...d.querySelectorAll(".ghosted")].some(visible);
    const busy =
      ghosted || !!d.querySelector(".spinner:not([style*='none']), [class*=progress-indicator]:not([style*='none'])");
    // The pencil is a <button title="Make changes on the page" aria-pressed=...>.
    const editBtn = [...d.querySelectorAll("button")].find(
      (b) => clean(b.getAttribute("title") || b.getAttribute("aria-label")) === "Make changes on the page"
    );
    return {
      title: clean(document.title),
      url: location.href.replace(/&bookmark=[^&]*/, ""),
      ready: d.readyState === "complete" && !!(d.querySelector("[role=grid], .ms-nav-edit-control-container")),
      busy,
      editMode: editBtn ? editBtn.getAttribute("aria-pressed") === "true" : null,
      grids: grids().filter((g) => g.visible).map((g) => g.caption + " (" + g.rows + ")"),
      dialogs: dialogs(),
      errors: errors(),
    };
  }

  window.__bc = {
    version: 2,
    doc,
    page,
    grids,
    grid,
    cell,
    cellPoint,
    field,
    fields,
    fieldsShown,
    allFields,
    fieldPoint,
    markCell,
    markField,
    clearMarks,
    dialogs,
    errors,
    actions,
  };
})();
