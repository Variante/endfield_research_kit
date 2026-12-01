// Optional export-source changes. Pages keep their current datasets and IDs;
// missing/invalid sidecars remove badges and their filters. Deleted IDs remain in the
// comparison and never create recovered page content.
(() => {
  const HIGHLIGHT_STORAGE_KEY = "webui.showUpdateHighlight";
  const rawStatuses = new Set(["added", "modified", "deleted"]);
  const filterStatuses = ["added", "modified", "modified_current_lang", "deleted"];
  const badgeStatuses = new Set(["added", "modified", "modified_current_lang", "modified_other_lang", "deleted"]);
  const KNOWN_LANGUAGE_CODES = new Set([
    "CN", "EN", "JP", "KR", "TC", "MX", "BR", "FR", "DE", "RU", "IT", "ID", "TH", "VN", "CHT", "ES", "PT", "VI",
  ]);
  const FOLDER_LANGUAGE_MAP = { chinese: "CN", english: "EN", japanese: "JP", korean: "KR" };
  const pages = new Map();
  const available = new Set();
  const referenceByTable = new Map();
  const sourceTables = new Map();
  let sourceTablesLang = "";
  const pending = new Map();
  const files = new Map();
  const localeZh = () => String(window.WEBUI_UI_LOCALE || document.documentElement.lang || "zh").toLowerCase().startsWith("zh");
  const ui = (en, zh) => localeZh() ? zh : en;
  const esc = (value) => window.WebUI.escapeHtml(value);
  const language = () => String(document.querySelector("#language")?.value || "CN").toUpperCase();
  const label = (status) => (localeZh()
    ? {
      added: "新增",
      modified: "修改",
      modified_current_lang: "修改（当前语言）",
      modified_other_lang: "修改（其他语言）",
      deleted: "删除",
    }
    : {
      added: "Added",
      modified: "Modified",
      modified_current_lang: "Modified (current lang)",
      modified_other_lang: "Modified (other lang)",
      deleted: "Deleted",
    })[status] || "";
  const filterTitle = (status) => (localeZh()
    ? {
      added: "相较上次导出新增",
      modified: "相较上次导出修改（包含全部对比语言）",
      modified_current_lang: "仅包含在当前所选语言（及通用数据）下发生修改的项",
      deleted: "相较上次导出删除",
    }
    : {
      added: "Added since the previous export",
      modified: "Modified since the previous export (all compared languages)",
      modified_current_lang: "Modified under the currently selected language (or shared data)",
      deleted: "Deleted since the previous export",
    })[status] || "";
  const badgeTitle = (status) => (localeZh()
    ? {
      modified_current_lang: "相较上次导出，关联的游戏源数据在当前语言下发生变化",
      modified_other_lang: "相较上次导出，关联的游戏源数据仅在其他语言下发生变化",
    }
    : {
      modified_current_lang: "Linked game source data changed under the current language",
      modified_other_lang: "Linked game source data changed only in other languages",
    })[status] || ui("Linked game source data changed since the previous export", "相较上次导出，关联的游戏源数据发生变化");

  let highlightEnabled = window.WebUI.storageGet?.(HIGHLIGHT_STORAGE_KEY) !== "0";
  function syncHighlightDom() {
    document.body?.classList.toggle("hide-update-highlights", !highlightEnabled);
    const button = document.querySelector("#show-update-highlight");
    if (button) {
      const stateStr = highlightEnabled ? "true" : "false";
      button.setAttribute("aria-pressed", stateStr);
      button.setAttribute("aria-checked", stateStr);
    }
    const buttonLabel = document.querySelector("#show-update-highlight-label");
    if (buttonLabel) buttonLabel.textContent = ui("Update highlights", "更新高亮");
  }
  function setHighlightEnabled(next, { persist = true } = {}) {
    const enabled = Boolean(next);
    if (highlightEnabled === enabled) {
      syncHighlightDom();
      return;
    }
    highlightEnabled = enabled;
    if (persist) window.WebUI.storageSet?.(HIGHLIGHT_STORAGE_KEY, enabled ? "1" : "0");
    syncHighlightDom();
    window.dispatchEvent(new CustomEvent("webui:update-highlight-changed", { detail: { enabled } }));
  }
  function bindHighlightToggle() {
    syncHighlightDom();
    const button = document.querySelector("#show-update-highlight");
    if (button && !button.dataset.updateHighlightBound) {
      button.dataset.updateHighlightBound = "1";
      button.addEventListener("click", () => setHighlightEnabled(!highlightEnabled));
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bindHighlightToggle, { once: true });
  else bindHighlightToggle();
  window.addEventListener("webui:ui-locale-changed", syncHighlightDom);

  function fileLanguage(rawPath) {
    const clean = String(rawPath || "").replace(/\\/g, "/").split(/[?#]/)[0];
    if (!clean) return "";
    const i18nMatch = clean.match(/(?:^|\/)I18nTextTable_([A-Za-z0-9]+)(?:\.json)?(?:\/|$)/i);
    if (i18nMatch) return i18nMatch[1].toUpperCase();
    const audioMatch = clean.match(/(?:^|\/)Audio\/([A-Za-z0-9_]+)\//i);
    if (audioMatch) {
      const seg = audioMatch[1];
      const mapped = FOLDER_LANGUAGE_MAP[seg.toLowerCase()];
      if (mapped) return mapped;
      const upper = seg.toUpperCase();
      if (KNOWN_LANGUAGE_CODES.has(upper)) return upper;
    }
    const lipSyncMatch = clean.match(/(?:^|\/)LipSync\/([A-Za-z0-9_]+)\//i);
    if (lipSyncMatch) {
      const seg = lipSyncMatch[1];
      const mapped = FOLDER_LANGUAGE_MAP[seg.toLowerCase()];
      if (mapped) return mapped;
      const upper = seg.toUpperCase();
      if (KNOWN_LANGUAGE_CODES.has(upper)) return upper;
    }
    return "";
  }
  function fileMatchesCurrentLanguage(entryOrPath, lang = language()) {
    const target = typeof entryOrPath === "string"
      ? entryOrPath
      : (entryOrPath?.new_asset_export_rel || entryOrPath?.new_asset_rel || entryOrPath?.path
        || entryOrPath?.old_asset_export_rel || entryOrPath?.old_asset_rel || "");
    const fl = fileLanguage(target);
    return !fl || fl === lang;
  }

  async function load(page) {
    if (pending.has(page)) return pending.get(page);
    const promise = fetchPage(page);
    pending.set(page, promise);
    await promise;
    pending.delete(page);
  }
  // Feeds are revalidated on every page entry (serve.py answers 304), but an
  // unchanged Last-Modified skips re-parsing: reference.json alone is ~90 MB.
  const versions = new Map();
  async function fetchFeed(key, url) {
    const response = await fetch(url);
    if (!response.ok) { versions.delete(key); return null; }
    const version = response.headers.get("Last-Modified") || "";
    if (version && versions.get(key) === version) {
      response.body?.cancel();
      return undefined;
    }
    const payload = await response.json();
    versions.set(key, version);
    return payload;
  }
  async function fetchPage(page) {
    try {
      const payload = await fetchFeed(page, `data/updates/${encodeURIComponent(page)}.json`);
      if (payload !== undefined) register(page, payload);
    } catch (_) { versions.delete(page); register(page, null); }
  }
  function register(page, payload) {
    const versions = page === "characters" ? [3, 4, 5] : [1, 2, 3];
    const valid = payload?.available === true && versions.includes(payload.schemaVersion)
      && (page === "characters" || payload.page === page) && Array.isArray(payload.entries);
    if (valid) available.add(page);
    else available.delete(page);
    pages.set(page, new Map(valid ? payload.entries.filter((entry) => rawStatuses.has(entry?.status))
      .map((entry) => [String(entry.id || entry.characterKey || entry.characterId || ""), entry]).filter(([id]) => id) : []));
    if (page === "reference") {
      referenceByTable.clear();
      sourceTables.clear();
      sourceTablesLang = "";
      for (const [id, entry] of pages.get(page)) {
        const table = id.split("/")[0].replace(/\.json$/, "");
        if (!referenceByTable.has(table)) referenceByTable.set(table, []);
        referenceByTable.get(table).push(entry);
      }
    }
  }
  function visibleFields(change, lang = language()) {
    const srcLang = fileLanguage(change?.source || "");
    if (srcLang && srcLang !== lang) return [];
    return (change?.fields || []).filter((field) => {
      const path = field.path || [];
      if (path[0] === "text" && path.length > 1) return String(path[1]).toUpperCase() === lang;
      if (path[0] === "languages" && path.length > 1) return String(path[1]).toUpperCase() === lang;
      return true;
    });
  }
  function entryModifiedScope(entry, lang = language()) {
    if (Array.isArray(entry?.changes)) {
      return entry.changes.some((change) => visibleFields(change, lang).length > 0) ? "current" : "other";
    }
    if (entry?.oldNames || entry?.newNames) {
      if (Object.hasOwn(entry.oldNames || {}, lang) || Object.hasOwn(entry.newNames || {}, lang)) {
        return String(entry.oldNames?.[lang] ?? "") !== String(entry.newNames?.[lang] ?? "") ? "current" : "other";
      }
    }
    return "unknown";
  }
  function entryAffectsCurrentLanguage(entry, lang = language()) {
    if (!entry) return false;
    if (entry.status === "modified") return entryModifiedScope(entry, lang) === "current";
    if (Array.isArray(entry.changes)) {
      return entry.changes.length === 0 || entry.changes.some((change) => visibleFields(change, lang).length > 0);
    }
    return true;
  }
  function ensureSourceTables() {
    const lang = language();
    if (sourceTablesLang === lang) return sourceTables;
    sourceTables.clear();
    sourceTablesLang = lang;
    for (const [table, rows] of referenceByTable) {
      const statusSet = new Set();
      let added = 0;
      let modified = 0;
      let modifiedCurrentLang = 0;
      let modifiedOtherLang = 0;
      let modifiedUnknown = 0;
      let deleted = 0;
      for (const entry of rows) {
        if (entry.status === "added") {
          added += 1;
          statusSet.add("added");
        } else if (entry.status === "deleted") {
          deleted += 1;
          statusSet.add("deleted");
        } else if (entry.status === "modified") {
          modified += 1;
          statusSet.add("modified");
          const scope = entryModifiedScope(entry, lang);
          if (scope === "current") {
            modifiedCurrentLang += 1;
            statusSet.add("modified_current_lang");
          } else if (scope === "other") {
            modifiedOtherLang += 1;
          } else {
            modifiedUnknown += 1;
          }
        }
      }
      const badges = [];
      if (added) badges.push({ status: "added", count: added });
      if (modifiedCurrentLang) badges.push({ status: "modified_current_lang", count: modifiedCurrentLang });
      if (modifiedOtherLang) badges.push({ status: "modified_other_lang", count: modifiedOtherLang });
      if (modifiedUnknown) badges.push({ status: "modified", count: modifiedUnknown });
      if (deleted) badges.push({ status: "deleted", count: deleted });
      sourceTables.set(table, {
        statuses: [...statusSet],
        badges,
        added,
        modified,
        modifiedCurrentLang,
        modifiedOtherLang,
        deleted,
        total: rows.length,
      });
    }
    return sourceTables;
  }
  // Table facets use the sidecar index without fetching every Text payload.
  function sourceTableSummary(table) {
    return ensureSourceTables().get(String(table || "").replace(/\.json$/, "")) || null;
  }
  function sourceTableStatuses(table) {
    return sourceTableSummary(table)?.statuses || [];
  }
  function sourceTableBadgesHtml(table, { showCounts = true } = {}) {
    const summary = sourceTableSummary(table);
    if (!summary?.badges?.length) return "";
    return summary.badges.map((item) => badge(item.status, badgeTitle(item.status), showCounts ? item.count : null)).join("");
  }
  function deletedTableEntries(table) {
    const stem = String(table || "").replace(/\.json$/, "");
    return (referenceByTable.get(stem) || []).filter((entry) => entry.status === "deleted");
  }
  function filterGroup(prefix, values, options = {}) {
    return {
      id: "update",
      container: `#${prefix}-update-filter`,
      section: `${prefix}-updates`,
      values,
      items: [...filterStatuses],
      label,
      title: filterTitle,
      ...options,
    };
  }
  function filterSection(prefix) {
    return window.WebUI.filters.sectionMarkup({
      key: `${prefix}-updates`, label: ui("Version changes", "版本变化"),
      container: `${prefix}-update-filter`, body: `${prefix}-update-filter-body`,
      labelId: `${prefix}-update-filter-label`, hidden: true,
    });
  }
  function syncFilter(prefix, page = prefix, facets = null) {
    const cleared = !available.has(page) && !!facets?.active("update").size;
    if (cleared) facets.reset({ silent: true, only: ["update"] });
    const title = document.querySelector(`#${prefix}-update-filter-label`);
    if (title) {
      title.textContent = ui("Version changes", "版本变化");
      title.closest(".filter-section").hidden = !available.has(page);
    }
    return cleared;
  }
  // Dynamically rendered pages without their own section binding use this.
  function bindFilter(prefix) {
    const body = document.querySelector(`#${prefix}-update-filter-body`);
    const button = body?.previousElementSibling;
    if (!button) return;
    button.addEventListener("click", () => {
      body.hidden = !body.hidden;
      button.setAttribute("aria-expanded", String(!body.hidden));
      body.parentElement.classList.toggle("is-collapsed", body.hidden);
    });
  }
  function entries(page, id) {
    return [...new Set(Array.isArray(id) ? id : [id])].map((key) => pages.get(page)?.get(String(key || ""))).filter(Boolean);
  }
  function status(page, id) {
    if (Array.isArray(id)) {
      const changes = entries(page, id).map((entry) => entry.status);
      if (!changes.length) return "";
      return changes.every((change) => change === changes[0]) ? changes[0] : "modified";
    }
    return pages.get(page)?.get(String(id || ""))?.status || "";
  }
  function badgeStatus(page, id) {
    const list = entries(page, id);
    if (!list.length) return "";
    if (list.every((entry) => entry.status === "added")) return "added";
    if (list.every((entry) => entry.status === "deleted")) return "deleted";
    const lang = language();
    if (list.some((entry) => entryAffectsCurrentLanguage(entry, lang))) return "modified_current_lang";
    if (list.some((entry) => entry.status === "modified" && entryModifiedScope(entry, lang) === "unknown")) return "modified";
    return "modified_other_lang";
  }
  function statuses(page, id) {
    const currentBadge = badgeStatus(page, id);
    if (!currentBadge) return [];
    if (currentBadge === "added" || currentBadge === "deleted") return [currentBadge];
    return currentBadge === "modified_current_lang" ? ["modified", "modified_current_lang"] : ["modified"];
  }
  function html(page, id) {
    const change = badgeStatus(page, id);
    if (!change) return "";
    return badge(change, badgeTitle(change));
  }
  function badge(change, title = "", count = null) {
    if (!badgeStatuses.has(change)) return "";
    const countHtml = count != null ? ` <span class="version-update-badge-count">${esc(String(count))}</span>` : "";
    return `<span class="version-update-badge" data-update-status="${change}" title="${esc(title || badgeTitle(change))}">${label(change)}${countHtml}</span>`;
  }
  function changes(page, id) {
    const result = new Map();
    for (const entry of entries(page, id)) for (const change of entry.changes || []) {
      const fields = visibleFields(change);
      if (fields.length) {
        const key = JSON.stringify([change.source, fields]);
        const previous = result.get(key);
        const owner = String(entry.id || entry.characterKey || entry.characterId || "");
        result.set(key, { ...change, fields,
          owners: [...new Set([...(previous?.owners || []), owner])] });
      }
    }
    return [...result.values()];
  }
  const sourceKey = (source) => String(source || "").replace(/\.json\//, "/");
  const sourceChanges = (source) => changes("reference", sourceKey(source));
  const sourceHtml = (source) => html("reference", sourceKey(source));
  function valueHtml(field, key) {
    if (!Object.hasOwn(field, key)) return `<span class="version-update-absent">${ui("Absent", "无此项")}</span>`;
    const value = field[key];
    return `<span class="version-update-value">${esc(typeof value === "string" ? value : JSON.stringify(value, null, 2))}</span>`;
  }
  function pathLabel(path) {
    const parts = [...path];
    if (parts[0] === "record") parts.shift();
    if (parts[0] === "text") return `${ui("Text", "文本")} · ${parts.slice(1).join(" / ")}`;
    return parts.join(" / ") || ui("Content", "内容");
  }
  function changeTable(change) {
    // File hashes prove a byte change. The linked feed supplies the decoded
    // comparison where its reader has coverage; hashes alone are not content.
    if (fileKey(change.source)) {
      const rows = change.file ? [change.file] : fileEntries(change.source);
      return fileDetails(change.source, { rows: rows.length ? rows : [{ path: change.source, status: change.status }], open: true });
    }
    return `<div class="version-update-source"><div class="version-update-source-title">${badge(change.status)}<code>${esc(change.source)}</code></div>${change.owners?.length ? `<p class="version-update-note">${esc(change.owners.join(" · "))}</p>` : ""}
      <div class="version-update-table-wrap"><table class="version-update-table"><thead><tr><th>${ui("Field", "字段")}</th><th>${ui("Previous", "旧版")}</th><th>${ui("Current", "新版")}</th></tr></thead>
      <tbody>${change.fields.map((field) => `<tr data-update-status="${field.status}"><th scope="row">${esc(pathLabel(field.path || []))}${badge(field.status)}</th><td class="version-update-before">${valueHtml(field, "before")}</td><td class="version-update-after">${valueHtml(field, "after")}</td></tr>`).join("")}</tbody></table></div></div>`;
  }
  function detailsHtml(changeRows, { inline = false } = {}) {
    if (!changeRows.length) return "";
    const count = changeRows.reduce((sum, change) => sum + change.fields.length, 0);
    return `<details class="version-update-details${inline ? " is-inline" : ""}"${inline ? "" : " open"}><summary>${ui("What changed", "具体更新")} <span class="version-update-count">${count}</span></summary><div class="version-update-detail-content">${changeRows.map(changeTable).join("")}</div></details>`;
  }
  function panel(page, id) {
    const content = detailsHtml(changes(page, id));
    if (content || !entries(page, id).length) return content;
    const detailed = entries(page, id).every((entry) => Array.isArray(entry.changes));
    return `<details class="version-update-details" open><summary>${ui("What changed", "具体更新")}</summary><p class="version-update-note">${detailed
      ? ui("Changes are recorded in other languages. Select a compared language to view them.", "更新记录位于其他语言，切换到参与对比的语言即可查看。")
      : ui("This comparison contains a change label but no detailed content.", "此次对比记录了更新标签，尚未包含详细内容。")}</p></details>`;
  }
  function mark(node, change) {
    node.classList.add("version-update-content");
    node.dataset.versionUpdate = change;
  }
  function decorate(root, page, id) {
    if (!root) return;
    const rows = changes(page, id);
    const byId = new Map();
    for (const change of rows) {
      const key = change.source.slice(change.source.indexOf("/") + 1);
      if (!byId.has(key)) byId.set(key, []);
      byId.get(key).push(change);
    }
    root.querySelectorAll("[data-line-id], [data-update-source]").forEach((node) => {
      const matched = node.dataset.updateSource ? rows.filter((row) => row.source === node.dataset.updateSource)
        : byId.get(node.dataset.lineId) || [];
      if (!matched.length || node.querySelector(":scope > .version-update-details")) return;
      mark(node, matched.every((row) => row.status === "added") ? "added" : "modified");
      node.insertAdjacentHTML("beforeend", detailsHtml(matched, { inline: true }));
    });
    // Match complete displayed strings within this owner. Bare numbers are
    // excluded because identical stats need not share a source field.
    const textChanges = new Map();
    for (const row of rows) for (const field of row.fields) {
      if (typeof field.after === "string" && field.after.trim().length >= 3) textChanges.set(field.after.trim(), field.status);
    }
    root.querySelectorAll(".text, .reference-text-body, .reference-field-value, .characters-name strong, .gameplay-description, td, dd").forEach((node) => {
      if (node.closest(".version-update-details")) return;
      const change = textChanges.get(node.textContent.trim());
      if (change) mark(node, change);
    });
    decorateFiles(root);
  }
  function mount(root, page, id, { owners = null } = {}) {
    if (!root) return;
    root.querySelectorAll(":scope > .version-update-details, :scope > .version-update-owner").forEach((node) => node.remove());
    const content = owners ? owners.filter((owner) => status(page, owner.id)).map((owner) =>
      `<section class="version-update-owner"><h3>${esc(owner.label)} ${html(page, owner.id)}</h3><code>${esc(owner.code ?? owner.id.replace(/^enemy:/, ""))}</code>${panel(page, owner.id)}</section>`).join("") : panel(page, id);
    const header = root.firstElementChild?.tagName === "HEADER" ? root.firstElementChild : null;
    if (content) (header || root).insertAdjacentHTML(header ? "afterend" : "afterbegin", content);
    const reportedFiles = new Set(changes(page, id).map((row) => files.get(fileKey(row.source))).filter(Boolean));
    const extraFiles = fileEntries(linkedFiles(root)).filter((entry) => !reportedFiles.has(entry));
    const resources = fileDetails(extraFiles.map((entry) => entry.path));
    if (resources) {
      const preceding = root.querySelector(":scope > .version-update-details") || header;
      (preceding || root).insertAdjacentHTML(preceding ? "afterend" : "afterbegin", resources);
    }
    decorate(root, page, id);
  }
  function linkedFiles(root) {
    return [...root.querySelectorAll("img[src], video[src], audio[src], source[src], a[href], [data-map-file-path]")]
      .filter((node) => !node.closest(".version-update-details, [data-update-files-exclude]"))
      .map((node) => node.getAttribute("src") || node.getAttribute("href") || node.dataset.mapFilePath);
  }
  function mountFiles(root) {
    if (!root) return;
    root.querySelectorAll(":scope > .version-update-files").forEach((node) => node.remove());
    const content = fileDetails(linkedFiles(root));
    if (content) root.insertAdjacentHTML("beforeend", content);
    decorateFiles(root);
  }
  function fileKey(value) {
    let path = String(value || "").replace(/\\/g, "/");
    try { path = decodeURIComponent(path); } catch (_) { /* Preserve malformed spelling. */ }
    if (/^https?:/i.test(path)) {
      try { const url = new URL(path); if (url.origin !== window.location.origin) return ""; path = url.pathname; } catch (_) { return ""; }
    }
    if (/\/export_previous\//i.test(path)) return "";
    path = path.replace(/^.*?\/export_full\//i, "").replace(/^export_full\//i, "");
    path = path.split(/[?#]/)[0].replace(/^\/+/, "");
    if (path.startsWith("Data/")) path = "game/" + path.slice(5);
    else if (path.startsWith("Unity/")) path = "game/" + path;
    else if (path.startsWith("Game/")) path = "game/" + path.slice(5);
    else if (path.startsWith("Audio/")) path = "game/" + path;
    else if (/^(Texture2D|Mesh|Sprite|VideoClip|AnimationClip|Material)\//.test(path)) path = "game/Unity/" + path;
    return /^(game|raw)\//.test(path) && !path.split("/").some((part) => part === "." || part === "..") ? path : "";
  }
  async function loadFiles() {
    if (pending.has("files")) return pending.get("files");
    const promise = fetchFiles();
    pending.set("files", promise);
    await promise;
    pending.delete("files");
  }
  async function fetchFiles() {
    try {
      const payload = await fetchFeed("files", "data/updates/latest.json");
      if (payload === undefined) return;
      files.clear();
      available.delete("files");
      if (!payload || !Array.isArray(payload.entries) || ![1, 2, 3, 4].includes(payload.schemaVersion)) return;
      available.add("files");
      for (const entry of payload.entries) {
      if (!rawStatuses.has(entry.status)) continue;
        for (const path of [entry.path, entry.asset_rel, entry.new_asset_rel, entry.new_asset_export_rel]) {
          const key = fileKey(path);
          if (key) files.set(key, entry);
        }
      }
    } catch (_) {
      // The comparison is optional.
      versions.delete("files");
      files.clear();
      available.delete("files");
    }
  }
  // fileKey depends only on the string (and page origin). Facet rendering
  // walks every field of every row, so memoize it; the bound keeps memory flat.
  const fileKeyCache = new Map();
  function cachedFileKey(value) {
    let key = fileKeyCache.get(value);
    if (key === undefined) {
      key = fileKey(value);
      if (fileKeyCache.size >= 200000) fileKeyCache.clear();
      fileKeyCache.set(value, key);
    }
    return key;
  }
  function fileEntries(values) {
    if (!files.size) return [];
    const found = new Set();
    const seen = new Set();
    const visit = (value) => {
      if (typeof value === "string") {
        const key = cachedFileKey(value);
        const entry = key && files.get(key);
        if (entry) found.add(entry);
      } else if (value && typeof value === "object" && !seen.has(value)) {
        seen.add(value);
        (Array.isArray(value) ? value : Object.values(value)).forEach(visit);
      }
    };
    visit(values);
    return [...found];
  }
  function fileEntryBadgeStatus(entry) {
    if (!entry || !rawStatuses.has(entry.status)) return "";
    if (entry.status !== "modified") return entry.status;
    return fileMatchesCurrentLanguage(entry) ? "modified_current_lang" : "modified_other_lang";
  }
  function fileStatus(values) {
    const rows = fileEntries(values);
    return rows.length ? rows.every((row) => row.status === rows[0].status) ? rows[0].status : "modified" : "";
  }
  function fileBadgeStatus(values) {
    const rows = fileEntries(values);
    if (!rows.length) return "";
    if (rows.every((row) => row.status === "added")) return "added";
    if (rows.every((row) => row.status === "deleted")) return "deleted";
    return rows.some((row) => fileMatchesCurrentLanguage(row)) ? "modified_current_lang" : "modified_other_lang";
  }
  function fileStatuses(values) {
    const currentBadge = fileBadgeStatus(values);
    if (!currentBadge) return [];
    if (currentBadge === "added" || currentBadge === "deleted") return [currentBadge];
    return currentBadge === "modified_current_lang" ? ["modified", "modified_current_lang"] : ["modified"];
  }
  function fileHtml(values) {
    return badge(fileBadgeStatus(values));
  }
  function isExporterAudioCategoryMove(oldPath, newPath, entry) {
    if (entry?.relocation_match === "wwise_media_id") return true;
    const matchWwise = (p) => /^game\/Audio\/([^/]+)\/wwise\/[^/]+\/(\d+\.[^/]+)$/i.exec(String(p || ""));
    const oldMatch = matchWwise(oldPath);
    const newMatch = matchWwise(newPath);
    return Boolean(
      oldMatch && newMatch
      && oldMatch[1].toLowerCase() === newMatch[1].toLowerCase()
      && oldMatch[2].toLowerCase() === newMatch[2].toLowerCase()
    );
  }
  function fileDetails(values, { rows = fileEntries(values), open = false } = {}) {
    if (!rows.length) return "";
    return `<details class="version-update-details version-update-files"${open ? " open" : ""}><summary>${ui("Changed files", "具体资源更新")} <span class="version-update-count">${rows.length}</span></summary>${rows.map((entry) => {
      const oldPath = entry.old_asset_export_rel || fileKey(entry.old_asset_rel) || fileKey(entry.path);
      const newPath = entry.new_asset_export_rel || fileKey(entry.new_asset_rel) || fileKey(entry.path);
      const link = (root, path, title) => `<a href="/${root}/${path.split("/").map(encodeURIComponent).join("/")}" target="_blank" rel="noopener">${title}</a>`;
      const links = [entry.status !== "added" && oldPath ? link("export_previous", oldPath, ui("Previous file", "旧版文件")) : "", entry.status !== "deleted" && newPath ? link("export_full", newPath, ui("Current file", "新版文件")) : ""].filter(Boolean).join(" · ");
      const diff = Array.isArray(entry.text_diff) && entry.text_diff.length ? `<pre class="version-update-file-diff">${entry.text_diff.map((line) => `<span class="${line.startsWith("+") ? "is-added" : line.startsWith("-") ? "is-deleted" : ""}">${esc(line)}</span>`).join("\n")}</pre>` : `<p class="version-update-note">${fileNote(entry)}</p>`;
      const note = entry.text_diff_truncated ? `<p>${ui("Preview truncated; open the files for the full content.", "差异预览已截断，可打开文件查看完整内容。")}</p>` : "";
      const size = [ui("Previous", "旧版"), entry.old_size == null ? "—" : `${entry.old_size.toLocaleString()} B`, ui("Current", "新版"), entry.new_size == null ? "—" : `${entry.new_size.toLocaleString()} B`].join(" · ");
      const relocated = oldPath && newPath && oldPath !== newPath && !isExporterAudioCategoryMove(oldPath, newPath, entry)
        ? `<p class="version-update-note"><code>${esc(oldPath)}</code> → <code>${esc(newPath)}</code></p>` : "";
      const coverage = entry.text_kind === "decoded_partial" ? `<p class="version-update-note">${ui("This comparison covers only the fields exposed by the current reader.", "此对比仅覆盖当前读取器已解析的字段。")}</p>` : "";
      return `<div class="version-update-source"><div class="version-update-source-title">${badge(fileEntryBadgeStatus(entry))}<code>${esc(newPath || oldPath)}</code></div>${relocated}<div class="version-update-file-links">${links}</div><p class="version-update-note">${esc(size)}</p>${coverage}${diff}${note}</div>`;
    }).join("")}</details>`;
  }
  function fileNote(entry) {
    if (entry.text_diff_note === "decoded_identical") return ui("The file changed, but the decoded view is identical. Its reader does not expose the changed content.", "文件发生变化，但已解码的内容相同；当前读取器尚未展示变化部分。");
    if (entry.text_diff_note === "binary_too_large") return ui("This file exceeds the comparison preview limit. Open the previous and current files to inspect the full content.", "此文件超出差异预览大小限制，可打开旧版和新版文件查看完整内容。");
    if (entry.domain === "asset") return ui("This media file changed. Open the previous and current files to compare their content.", "此媒体资源发生变化，可打开旧版和新版文件对比具体内容。");
    return ui("The file changed; a text comparison is unavailable. Open the files to inspect their content.", "文件发生变化，暂无文本对比，可打开文件查看具体内容。");
  }
  // Detail views reuse their nodes across selections, so earlier marks are
  // cleared first. `exclude` names the owner's own file, whose status the
  // owner title already shows; its preview and action links stay unmarked.
  function decorateFiles(root, { exclude = null } = {}) {
    if (!root) return;
    root.querySelectorAll(".version-update-file-marker").forEach((node) => {
      if (!node.closest(".version-update-details")) node.remove();
    });
    root.querySelectorAll(".version-update-content[data-version-update-file]").forEach((node) => {
      node.classList.remove("version-update-content");
      delete node.dataset.versionUpdate;
      delete node.dataset.versionUpdateFile;
    });
    const own = new Set(fileEntries(exclude ?? []));
    const seen = new Set();
    root.querySelectorAll("img[src], video[src], audio[src], source[src], a[href], [data-map-file-path]").forEach((node) => {
      if (node.closest(".version-update-details, [data-update-files-exclude]")) return;
      const value = node.getAttribute("src") || node.getAttribute("href") || node.dataset.mapFilePath;
      const entry = files.get(fileKey(value));
      if (!entry || own.has(entry) || node.dataset.versionUpdate) return;
      mark(node, entry.status);
      node.dataset.versionUpdateFile = "1";
      // One badge per file: a preview and its open/download links share it.
      if (seen.has(entry)) return;
      seen.add(entry);
      const marker = document.createElement("span");
      marker.className = "version-update-file-marker";
      marker.innerHTML = badge(fileEntryBadgeStatus(entry));
      node.insertAdjacentElement("afterend", marker);
    });
  }
  window.WebUI.updateBadges = {
    load, register, entries, status, badgeStatus, statuses, html, label, changes, sourceChanges, sourceHtml,
    sourceTableSummary, sourceTableStatuses, sourceTableBadgesHtml, deletedTableEntries,
    filterGroup, filterSection, syncFilter, bindFilter,
    fileLanguage, fileMatchesCurrentLanguage, fileStatus, fileBadgeStatus, fileStatuses,
    panel, detailsHtml, decorate, mount, mountFiles, loadFiles, fileKey, fileEntries, fileHtml, fileDetails, decorateFiles, badge,
    isHighlightEnabled: () => highlightEnabled, setHighlightEnabled, bindHighlightToggle,
  };
})();
