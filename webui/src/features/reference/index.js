// Text page behavior contract (webui/README.md links here; evidence limits
// are in memory/webui/text.md).
//   * Search plus filter sections basic, group and source. Known row shapes
//     render as rows; every row keeps its raw JSON beside the rendered view,
//     so an unsupported shape stays searchable instead of being dropped.
//   * A row may carry `fields`, rendered above its localized text as
//     Structured fields: maintained label, verbatim exported value, and the
//     owning `table / row` when the builder resolved an exact lookup. A
//     resolved reference whose table is in the index is a button that selects
//     that table and scrolls to the row inside Text; an unresolved one shows
//     `unresolved` and is never linked. Field values join the row search, a
//     table covered by a maintained renderer carries renderer: "structured" in
//     the Text index, and a table with structured fields but no localized text
//     is still listed.
//   * Authored activity/achievement guides use `guide.sections`, with exact
//     references rendered by the same field/link controls. Every guide value
//     is searchable; the shared row pager does not truncate loaded data.
//   * Raw JSON is a bounded streaming preview with original-file download.
//     A partial preview stays verbatim; only complete small files are localized
//     and formatted. Oversized rendered shards fail visibly before JSON.parse.
//   * Version changes show per-status counts on table rows/headers, inline
//     token/character diffs on modified text and structured fields (pairing
//     handle-ID swaps), compact field-change lists, and sidecar deleted rows.
(() => {
  const REF_TEXTS = {
    zh: {
      tab: "\u6587\u672c",
      title: "\u6587\u672c\u8868\u683c",
      countLabel: "\u5f20\u8868",
      search: "\u641c\u7d22\u8868 / ID / \u6587\u672c",
      showFilters: "\u663e\u793a\u7b5b\u9009",
      hideFilters: "\u9690\u85cf\u7b5b\u9009",
      reset: "\u91cd\u7f6e\u7b5b\u9009",
      basicFilters: "\u57fa\u7840\u7b5b\u9009",
      source: "\u6765\u6e90",
      group: "\u5206\u7ec4",
      empty: "\u4ece\u5de6\u4fa7\u9009\u62e9\u4e00\u5f20\u8868",
      loading: "\u52a0\u8f7d\u4e2d...",
      loadError: "\u52a0\u8f7d\u5931\u8d25: ",
      tables: "\u5f20\u8868",
      rows: "\u884c",
      texts: "\u6587\u672c",
      noRows: "\u6ca1\u6709\u5339\u914d\u6587\u672c",
      showingFirst: "\u663e\u793a\u524d",
      contentMatch: "\u5185\u5bb9\u5339\u914d",
      rendered: "\u6e32\u67d3\u6587\u672c",
      rawJson: "\u539f\u59cb JSON",
      rawLoading: "\u52a0\u8f7d\u539f\u59cb\u6587\u4ef6\u4e2d...",
      rawUnavailable: "\u6ca1\u6709\u539f\u59cb\u6587\u4ef6",
      sourceFile: "\u6e90\u6587\u4ef6",
      hash: "\u54c8\u5e0c",
      sameHashFiles: "\u76f8\u540c\u54c8\u5e0c\u6587\u4ef6",
      fields: "\u7ed3\u6784\u5b57\u6bb5",
      fieldUnresolved: "\u672a\u89e3\u6790",
      fieldOpenRow: "\u5728\u6587\u672c\u8868\u4e2d\u6253\u5f00",
      fieldRefMissing: "\u672a\u5bfc\u51fa\u6b64\u8868",
      guideAchievement: "成就指南",
      guideActivity: "活动指南",
      guideReward: "奖励明细",
      guideBoundary: "这里展示已配置的目标和奖励；不判断当前开放状态或玩家进度。",
      guideCodes: "条件配置字段",
      guideTexts: "其他本地化文本",
      showingRows: "当前显示",
      rawPreview: "文件较大，仅显示开头部分。下载完整 JSON 可查看全部内容。",
      rawVerbatim: "预览保留源文件格式。",
      downloadJson: "下载完整 JSON",
      tableTooLarge: "此表超过 32 MiB 渲染上限。请查看原始预览或下载完整 JSON。",
      loadPreview: "加载预览",
      diffBefore: "旧版",
      diffAfter: "新版",
      diffAbsent: "无此项",
      fieldChanges: "字段变更",
      addedSourceFields: "新增源字段",
      removedText: "已移除文本",
      deletedRows: "已删除行",
    },
    en: {
      tab: "Text",
      title: "Text Tables",
      countLabel: "tables",
      search: "Search table / ID / text",
      showFilters: "Show filters",
      hideFilters: "Hide filters",
      reset: "Reset filters",
      basicFilters: "Basic filters",
      source: "Source",
      group: "Group",
      empty: "Select a table",
      loading: "Loading...",
      loadError: "Load failed: ",
      tables: "tables",
      rows: "rows",
      texts: "texts",
      noRows: "No matching text",
      showingFirst: "Showing first",
      contentMatch: "content match",
      rendered: "Rendered text",
      rawJson: "Raw JSON",
      rawLoading: "Loading raw file...",
      rawUnavailable: "No raw file",
      sourceFile: "Source file",
      hash: "Hash",
      sameHashFiles: "Same-hash files",
      fields: "Structured fields",
      fieldUnresolved: "unresolved",
      fieldOpenRow: "Open in Text Tables",
      fieldRefMissing: "table not exported",
      guideAchievement: "Achievement guide",
      guideActivity: "Activity guide",
      guideReward: "Reward breakdown",
      guideBoundary: "Configured targets and rewards; current availability and player progress are not evaluated.",
      guideCodes: "Stored condition fields",
      guideTexts: "Additional localized text",
      showingRows: "Showing",
      rawPreview: "Showing the beginning of this large file. Download the full JSON to inspect all content.",
      rawVerbatim: "Preview uses the original file formatting.",
      downloadJson: "Download full JSON",
      tableTooLarge: "This table exceeds the 32 MiB rendered-view limit. Use the raw preview or download the full JSON.",
      loadPreview: "Load preview",
      diffBefore: "Previous",
      diffAfter: "Current",
      diffAbsent: "Absent",
      fieldChanges: "Field changes",
      addedSourceFields: "Added source fields",
      removedText: "Removed text",
      deletedRows: "Deleted rows",
    },
  };
  const FILTER_PANEL_STORAGE_KEY = "reference_browser_filters_collapsed";
  const MOBILE_LAYOUT_QUERY = "(max-width: 760px)";
  const {
    $,
    escapeHtml,
    storageGet,
    storageSet,
  } = window.WebUI;
  const { readText, createCache, MAX_PREVIEW_BYTES, MAX_PREVIEW_CHARS } = window.WebUI.referenceFiles;
  const REF_STATE = {
    language: "",
    dataGeneration: 0,
    index: null,
    tables: [],
    selectedTable: null,
    selectedPayload: null,
    tableCache: createCache(24 * 1024 * 1024, 8),
    tableLoads: new Map(),
    tableController: null,
    rawController: null,
    rawRenderToken: 0,
    i18nCache: new Map(),
    i18nLoads: new Map(),
    // Search results are small, but retaining every query is still unbounded.
    contentMatches: createCache(Infinity, 8),
    contentScanTimer: 0,
    contentScanKey: "",
    contentScanToken: 0,
    loadingIndex: null,
    facets: null,
    collapsedTablePrefixes: new Set(),
    rowPager: null,
    rowPagerKey: "",
    // Row id a maintained structured-field reference asked to focus after the
    // next row render. Cleared once the row is scrolled into view.
    focusRowId: "",
  };

  const ref$ = $;

  function isReferenceMobileLayout() {
    return !!(window.matchMedia && window.matchMedia(MOBILE_LAYOUT_QUERY).matches);
  }

  let referencePanel = null;

  function ensureReferencePanelToggle() {
    if (referencePanel) return referencePanel;
    referencePanel = window.WebUI.filters.createPanelToggle({
      panel: "#reference-filter-panel",
      toggle: "#reference-filter-toggle",
      left: "#reference-left",
      storageKey: FILTER_PANEL_STORAGE_KEY,
      isMobile: isReferenceMobileLayout,
      labels: (collapsed) => refText(collapsed ? "showFilters" : "hideFilters"),
    });
    return referencePanel;
  }

  function syncReferenceFilterPanel() {
    referencePanel?.sync();
  }

  function refLocale() {
    const raw = String(window.WEBUI_UI_LOCALE || "zh").toLowerCase();
    return raw === "en" ? "en" : "zh";
  }

  function refText(key) {
    return (REF_TEXTS[refLocale()] || REF_TEXTS.en)[key] || key;
  }

  function currentLanguage() {
    const select = ref$("#language");
    return String((select && select.value) || "CN").toUpperCase();
  }

  function referenceDataPath(relativePath, language = REF_STATE.language || currentLanguage()) {
    return dataPath(`reference/${relativePath}`, language);
  }

  function exportTablePath(tableName) {
    return `/export_full/game/Table/${encodeURIComponent(tableName)}`;
  }

  function rawDisplayPath(path) {
    return String(path || "").replace(/^\/+/, "");
  }

  function referenceTableKey(table) {
    return [table.source, table.table, table.file].join("\u0000");
  }

  function referenceSameHashFiles(table) {
    return table.sameHashFiles || [table];
  }

  function aggregateReferenceTables(tables) {
    const byHash = new Map();
    for (const table of tables) {
      if (!byHash.has(table.hash)) {
        byHash.set(table.hash, { ...table, sameHashFiles: [], fileCount: 0 });
      }
      const group = byHash.get(table.hash);
      const key = referenceTableKey(table);
      if (!group.sameHashFiles.some((file) => referenceTableKey(file) === key)) {
        group.sameHashFiles.push(table);
        group.fileCount++;
      }
    }
    return [...byHash.values()];
  }

  function tableSourceKeys(table) {
    return [...new Set(referenceSameHashFiles(table).map((file) => file.source).filter(Boolean))];
  }

  function sameHashFileCount(table) {
    return referenceSameHashFiles(table).length;
  }

  function sameHashFileSummary(table, limit = 20) {
    const files = referenceSameHashFiles(table).map((file) => `${file.source || "?"}/${file.file || file.table}`).filter(Boolean);
    if (files.length <= limit) return files.join(", ");
    return `${files.slice(0, limit).join(", ")} ... +${files.length - limit}`;
  }

  function referenceSearchKey(q, source) {
    return `${source || ""}\u0000${q || ""}`;
  }

  async function fetchReferenceJson(relativePath, language = REF_STATE.language || currentLanguage(), signal) {
    const res = await fetch(referenceDataPath(relativePath, language), { signal });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const result = await readText(res, { signal });
    return { payload: JSON.parse(result.text), bytes: result.bytes };
  }


  // I18nTextTable_<lang>.json maps are lookup data, not rendered tables: the
  // largest is already close to MAX_TABLE_BYTES, so they are read unbounded
  // rather than silently dropping localization.
  async function fetchAbsoluteJson(path) {
    const res = await fetch(path);
    if (!res.ok) throw new Error(`${path} HTTP ${res.status}`);
    return res.json();
  }

  function parseRawReferenceJson(text) {
    return JSON.parse(String(text || "").replace(/("id"\s*:\s*)(-?\d{15,})(?=\s*[,}])/g, "$1\"$2\""));
  }

  async function fetchRawReferencePreview(path, signal) {
    // One extra byte distinguishes an exact-size file from a partial response.
    // Hosts that ignore Range are still bounded by the streaming reader.
    const res = await fetch(path, { signal, headers: { Range: `bytes=0-${MAX_PREVIEW_BYTES}` } });
    if (!res.ok) throw new Error(`${path} HTTP ${res.status}`);
    return readText(res, { preview: true, maxBytes: MAX_PREVIEW_BYTES, signal });
  }

  function applyReferenceTableMetadata(payload, table) {
    return {
      ...(payload || {}),
      source: table.sourceLabel || table.source || (payload && payload.source) || "",
      sourceKey: table.source || "",
      table: table.table || (payload && payload.table) || "",
      label: table.label || (payload && payload.label) || "",
    };
  }

  function tableMetadataMatches(table, q) {
    return window.WebUI.queryMatches([
      window.WebUI.linkedFileSearchText(table, referenceSameHashFiles(table)),
      table.label,
      table.table,
      table.source,
      table.sourceLabel,
      tablePrefix(table),
    ], window.WebUI.parseQuery(q));
  }

  function tableContentMatches(table, q, source) {
    const matches = REF_STATE.contentMatches.get(referenceSearchKey(q, source));
    return !!(matches && matches.has(referenceTableKey(table)));
  }

  // Completion lives on the cached match set, so evicting a query drops both.
  function contentScanDone(key) {
    return !!REF_STATE.contentMatches.get(key)?.done;
  }

  async function loadReferencePayload(table, signal) {
    const generation = REF_STATE.dataGeneration;
    const language = REF_STATE.language || currentLanguage();
    const cacheKey = referenceTableKey(table);
    const cached = REF_STATE.tableCache.get(cacheKey);
    if (cached) return cached;

    // Selection reads have their own abort signal. Background scans share only
    // their own pending reads, so switching tables cannot cancel a search row;
    // a selection still joins a pending scan read instead of downloading again.
    const pending = REF_STATE.tableLoads.get(cacheKey);
    if (pending) {
      if (!signal) return pending;
      const payload = await pending;
      if (signal.aborted) throw new DOMException("Aborted", "AbortError");
      return payload;
    }

    const promise = fetchReferenceJson(table.file, language, signal)
      .then(({ payload, bytes }) => {
        const normalized = applyReferenceTableMetadata(payload, table);
        if (generation === REF_STATE.dataGeneration) {
          REF_STATE.tableCache.set(cacheKey, normalized, bytes);
          if (!signal) REF_STATE.tableLoads.delete(cacheKey);
        }
        return normalized;
      })
      .catch((error) => {
        if (!signal && generation === REF_STATE.dataGeneration) REF_STATE.tableLoads.delete(cacheKey);
        throw error;
      });

    if (!signal) REF_STATE.tableLoads.set(cacheKey, promise);
    return promise;
  }

  async function loadReferenceI18nMap(language) {
    const generation = REF_STATE.dataGeneration;
    const cacheKey = language;
    const cached = REF_STATE.i18nCache.get(cacheKey);
    if (cached) return cached;

    const pending = REF_STATE.i18nLoads.get(cacheKey);
    if (pending) return pending;

    const path = exportTablePath(`I18nTextTable_${language}.json`);
    const promise = fetchAbsoluteJson(path)
      .catch(() => ({}))
      .then((payload) => {
        const map = payload && typeof payload === "object" && !Array.isArray(payload) ? payload : {};
        if (generation === REF_STATE.dataGeneration) {
          REF_STATE.i18nCache.set(cacheKey, map);
          REF_STATE.i18nLoads.delete(cacheKey);
        }
        return map;
      });
    REF_STATE.i18nLoads.set(cacheKey, promise);
    return promise;
  }

  function formatRawReferencePayload(payload, maps) {
    const depths = new WeakMap();
    let remaining = MAX_PREVIEW_CHARS;
    return JSON.stringify(payload == null ? null : payload, function (key, value) {
      // Bound indentation growth as well as recursion. Deep documents retain
      // their source preview instead of expanding into a huge string.
      const depth = (depths.get(this) || 0) + 1;
      if (depth > 32) throw new RangeError("JSON is too deep to format");
      // Reserve each member's quoted key, indentation and separators plus its
      // string length before stringify allocates output, including localized
      // strings repeated by many IDs. Escapes may exceed this estimate; the
      // caller still slices the result to MAX_PREVIEW_CHARS.
      remaining -= key.length + depth * 2 + 8
        + (typeof value === "string" ? value.length + 2 : 0);
      if (remaining < 0) throw new RangeError("JSON is too large to format");
      if (!value || typeof value !== "object") return value;
      depths.set(value, depth);
      if (maps && Object.prototype.hasOwnProperty.call(value, "id")
        && Object.prototype.hasOwnProperty.call(value, "text")) {
        const text = maps?.[String(value.id)];
        if (text) {
          const localized = { ...value, text };
          depths.set(localized, depth);
          return localized;
        }
      }
      return value;
    }, 2);
  }

  async function loadReferenceRawDisplay(file, language, signal) {
    const paths = [
      file.exportPath && { href: file.exportPath, displayPath: rawDisplayPath(file.exportPath), exported: true },
      file.fallbackPath && { href: referenceDataPath(file.fallbackPath, language), displayPath: file.fallbackPath },
    ].filter(Boolean);
    let sourceError = null;
    for (const path of paths) {
      try {
        const preview = await fetchRawReferencePreview(path.href, signal);
        let text = preview.text;
        let verbatim = true;
        if (!preview.truncated) {
          try {
            const payload = parseRawReferenceJson(text);
            const maps = path.exported ? await loadReferenceI18nMap(language) : null;
            if (signal.aborted) throw new DOMException("Aborted", "AbortError");
            text = formatRawReferencePayload(path.exported ? payload : payload.rawRows, maps);
            verbatim = false;
          } catch (error) {
            if (error.name === "AbortError") throw error;
            // Keep malformed/deep source JSON inspectable in its original form.
          }
        }
        return {
          text: text.slice(0, MAX_PREVIEW_CHARS),
          truncated: preview.truncated || text.length > MAX_PREVIEW_CHARS,
          verbatim,
          displayPath: path.displayPath,
          href: path.href,
        };
      } catch (error) {
        if (error.name === "AbortError") throw error;
        sourceError = error;
      }
    }
    throw sourceError || new Error(refText("rawUnavailable"));
  }

  function applyReferenceStrings() {
    // #reference-tab is owned by the shared data-i18n loop in app.js
    // (referenceTab in app_labels.js) — not repeated here.
    const labels = [
      ["#reference-title", "title"],
      ["#reference-count-label", "countLabel"],
      ["#reference-basic-filter-label", "basicFilters"],
      ["#reference-group-label", "group"],
      ["#reference-source-label", "source"],
      ["#reference-empty", "empty"],
      ["#reference-list-unit", "tables"],
      ["#reference-rendered-title", "rendered"],
      ["#reference-raw-title", "rawJson"],
    ];
    for (const [sel, key] of labels) {
      const node = ref$(sel);
      if (node) node.textContent = refText(key);
    }
    const q = ref$("#reference-q");
    if (q) q.placeholder = refText("search");
    const reset = ref$("#reference-reset");
    if (reset) reset.textContent = refText("reset");
    syncReferenceFilterPanel();
  }

  async function ensureReferenceIndex(language = currentLanguage()) {
    // app.js announces a language only after its Story load completes. Text
    // may already be in use, so the event must not erase the same publication.
    if (language !== REF_STATE.language) resetReferenceData(language);
    if (REF_STATE.index) return REF_STATE.index;
    if (REF_STATE.loadingIndex) return REF_STATE.loadingIndex;

    const generation = REF_STATE.dataGeneration;
    window.WebUI.showLoader("reference");
    REF_STATE.loadingIndex = window.WebUI.fetchWithProgress(referenceDataPath("index.json", language), {
      onProgress: window.WebUI.loaderProgress("reference", () => generation === REF_STATE.dataGeneration),
    })
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
      })
      .then(async (payload) => {
        if (generation !== REF_STATE.dataGeneration) return null;
        window.WebUI.updateLoaderPhase("reference", "rendering");
        await window.WebUI.nextPaint();
        if (generation !== REF_STATE.dataGeneration) return null;
        await Promise.all([window.WebUI.updateBadges.load("reference"), window.WebUI.updateBadges.loadFiles()]);
        if (generation !== REF_STATE.dataGeneration) return null;
        REF_STATE.index = payload || {};
        REF_STATE.tables = aggregateReferenceTables(Array.isArray(payload && payload.tables) ? payload.tables : []);
        renderReferenceFacets();
        renderReferenceList();
        await window.WebUI.nextPaint();
        if (generation !== REF_STATE.dataGeneration) return null;
        REF_STATE.loadingIndex = null;
        window.WebUI.hideLoader("reference");
        return REF_STATE.index;
      })
      .catch((error) => {
        if (generation !== REF_STATE.dataGeneration) return null;
        REF_STATE.loadingIndex = null;
        window.WebUI.hideLoader("reference");
        showReferenceError(error);
        return null;
      });
    return REF_STATE.loadingIndex;
  }

  function resetReferenceData(language = currentLanguage()) {
    REF_STATE.language = language;
    REF_STATE.dataGeneration += 1;
    REF_STATE.index = null;
    REF_STATE.tables = [];
    REF_STATE.selectedTable = null;
    REF_STATE.selectedPayload = null;
    referenceFacets().reset({ silent: true, only: ["group"] });
    REF_STATE.tableCache.clear();
    REF_STATE.tableLoads.clear();
    REF_STATE.tableController?.abort();
    REF_STATE.tableController = null;
    REF_STATE.rawController?.abort();
    REF_STATE.rawController = null;
    REF_STATE.rawRenderToken += 1;
    REF_STATE.i18nCache.clear();
    REF_STATE.i18nLoads.clear();
    REF_STATE.contentMatches.clear();
    REF_STATE.collapsedTablePrefixes.clear();
    REF_STATE.focusRowId = "";
    REF_STATE.rowPagerKey = "";
    REF_STATE.rowPager?.setTotal(0, { reset: true });
    clearTimeout(REF_STATE.contentScanTimer);
    REF_STATE.contentScanTimer = 0;
    REF_STATE.contentScanKey = "";
    REF_STATE.contentScanToken += 1;
    REF_STATE.loadingIndex = null;
    const list = ref$("#reference-list");
    if (list) list.replaceChildren();
    const rows = ref$("#reference-rows");
    if (rows) rows.replaceChildren();
    const raw = ref$("#reference-raw");
    if (raw) raw.replaceChildren();
    const detail = ref$("#reference-detail");
    const empty = ref$("#reference-empty");
    if (detail) detail.hidden = true;
    if (empty) empty.hidden = false;
  }

  function showReferenceError(error) {
    const detail = ref$("#reference-detail");
    const empty = ref$("#reference-empty");
    if (detail) detail.hidden = true;
    if (empty) {
      empty.hidden = false;
      empty.textContent = refText("loadError") + (error && error.message ? error.message : String(error));
    }
  }

  // Table-name prefix (single) and export source (multi) chips over the tables.
  function referenceFacets() {
    if (REF_STATE.facets) return REF_STATE.facets;
    REF_STATE.facets = window.WebUI.facets.create({
      countMode: "total", // chip counts are dataset totals, as on every other page
      groups: [
        window.WebUI.updateBadges.filterGroup("reference", (table) => window.WebUI.updateBadges.sourceTableStatuses(table.table)),
        { id: "group", container: "#reference-group-filter", section: "reference-group",
          values: tablePrefix, title: (prefix) => prefix, single: true,
          className: "reference-group-chip" },
        { id: "source", container: "#reference-source-filter", section: "reference-source",
          values: tableSourceKeys, label: sourceLabel },
      ],
      chipClassName: "reference-filter-chip",
      onChange: () => {
        REF_STATE.focusRowId = "";
        REF_STATE.rowPagerKey = "";
        window.WebUI.continuousList.reset(ref$("#reference-list"));
        renderReferenceList();
        renderReferenceRows();
      },
    });
    return REF_STATE.facets;
  }

  function sourceLabel(source) {
    const table = REF_STATE.tables.find((entry) => entry.source === source);
    return (table && table.sourceLabel) || source;
  }

  function renderReferenceFacets() {
    window.WebUI.updateBadges.syncFilter("reference", "reference", referenceFacets());
    referenceFacets().render(REF_STATE.tables);
  }

  function resetReferenceFilters() {
    const sort = ref$("#reference-sort");
    if (sort) sort.value = "default";
    const q = ref$("#reference-q");
    if (q) q.value = "";
    clearTimeout(REF_STATE.contentScanTimer);
    REF_STATE.contentScanTimer = 0;
    REF_STATE.contentScanKey = "";
    REF_STATE.contentScanToken += 1;
    referenceFacets().reset();
  }

  function referenceQuery() {
    const q = ref$("#reference-q");
    return String(q && q.value || "").trim().toLowerCase();
  }

  function sourceFilters() {
    return referenceFacets().active("source");
  }

  function sourceFilterKey(sources = sourceFilters()) {
    return [...sources].sort().join(",");
  }

  function tableNameStem(table) {
    return String(table && (table.table || table.label) || "")
      .replace(/\.json$/i, "")
      .replace(/Table$/i, "")
      .trim();
  }

  function splitTableNameParts(value) {
    return String(value || "").match(/[A-Z]+(?=[A-Z][a-z]|[0-9]|$)|[A-Z]?[a-z]+|[0-9]+/g) || [];
  }

  function tablePrefix(table) {
    const stem = tableNameStem(table);
    const parts = splitTableNameParts(stem);
    return parts[0] || stem || "[root]";
  }

  function tablePrefixCollapseKey(prefix) {
    return `${sourceFilterKey()}::${prefix}`;
  }

  function tablePrefixIsCollapsed(prefix) {
    return !referenceQuery() && REF_STATE.collapsedTablePrefixes.has(tablePrefixCollapseKey(prefix));
  }

  function toggleTablePrefix(prefix) {
    const key = tablePrefixCollapseKey(prefix);
    if (REF_STATE.collapsedTablePrefixes.has(key)) REF_STATE.collapsedTablePrefixes.delete(key);
    else REF_STATE.collapsedTablePrefixes.add(key);
    renderReferenceList();
  }

  function compareReferenceTablesForList(a, b) {
    const key = ref$("#reference-sort")?.value || "default";
    if (key === "rows") return Number(b.rows || b.rowCount || 0) - Number(a.rows || a.rowCount || 0);
    if (key === "name") return String(a.label || a.table || "").localeCompare(String(b.label || b.table || ""), undefined, { numeric: true });
    const prefixDiff = tablePrefix(a).localeCompare(tablePrefix(b));
    if (prefixDiff) return prefixDiff;
    const nameDiff = String(a.label || a.table || "").localeCompare(String(b.label || b.table || ""));
    if (nameDiff) return nameDiff;
    return String(a.source || "").localeCompare(String(b.source || ""));
  }

  function renderReferencePrefixHeading(prefix, count, collapsed) {
    const heading = document.createElement("button");
    heading.type = "button";
    heading.className = "reference-table-prefix-heading group" + (collapsed ? "" : " expanded");
    heading.dataset.prefix = prefix;
    heading.setAttribute("aria-expanded", String(!collapsed));
    heading.innerHTML =
      `<span class="twisty">${collapsed ? "&gt;" : "v"}</span>` +
      `<span class="group-main">` +
        `<span class="label" title="${escapeHtml(prefix)}">${escapeHtml(prefix)}</span>` +
      `</span>` +
      `<span class="group-count">${count}</span>`;
    heading.addEventListener("click", () => toggleTablePrefix(prefix));
    return heading;
  }

  function renderReferenceTableRow(table, q, sourceKey) {
    const contentOnlyMatch = q
      && !tableMetadataMatches(table, q)
      && tableContentMatches(table, q, sourceKey);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "reference-table-row";
    button.classList.toggle(
      "is-selected",
      !!(REF_STATE.selectedTable && referenceTableKey(REF_STATE.selectedTable) === referenceTableKey(table)),
    );
    const tableBadges = window.WebUI.updateBadges.sourceTableBadgesHtml(table.table);
    button.innerHTML =
      `<div class="reference-table-name">` +
        `<span class="reference-table-label">${escapeHtml(table.label || table.table)}</span>` +
        tableBadges +
        `<span class="reference-table-source">${escapeHtml(table.source || "")}</span>` +
      `</div>` +
      `<div class="reference-table-meta">${escapeHtml([
        table.table,
        `${table.rows || 0} ${refText("rows")}`,
        `${table.texts || 0} ${refText("texts")}`,
        contentOnlyMatch ? refText("contentMatch") : "",
      ].filter(Boolean).join(" | "))}</div>`;
    button.addEventListener("click", () => selectReferenceTable(table));
    return button;
  }

  function tableMatches(table, q, sources, sourceKey) {
    if (!referenceFacets().matches(table)) return false;
    if (!q) return true;
    return tableMetadataMatches(table, q) || tableContentMatches(table, q, sourceKey);
  }

  function scheduleReferenceContentScan(q, sources, sourceKey) {
    if (!q || !REF_STATE.tables.length) return;

    const key = referenceSearchKey(q, sourceKey);
    if (contentScanDone(key) || REF_STATE.contentScanKey === key) return;
    const scanSources = new Set(sources);

    clearTimeout(REF_STATE.contentScanTimer);
    REF_STATE.contentScanTimer = setTimeout(() => {
      scanReferenceContent(q, scanSources, key);
    }, 180);
  }

  async function scanReferenceContent(q, sources, key) {
    const token = REF_STATE.contentScanToken + 1;
    REF_STATE.contentScanToken = token;
    REF_STATE.contentScanKey = key;

    const matches = REF_STATE.contentMatches.get(key) || new Set();
    REF_STATE.contentMatches.set(key, matches);
    const tokens = window.WebUI.parseQuery(q);

    const tables = REF_STATE.tables.filter((table) => !sources.size || sources.has(table.source));
    let cursor = 0;
    let renderQueued = false;

    const queueRender = () => {
      if (renderQueued) return;
      renderQueued = true;
      setTimeout(() => {
        renderQueued = false;
        if (REF_STATE.contentScanToken === token && REF_STATE.contentScanKey === key && referenceSearchKey(referenceQuery(), sourceFilterKey()) === key) {
          renderReferenceList();
        }
      }, 0);
    };

    const worker = async () => {
      while (cursor < tables.length && REF_STATE.contentScanToken === token) {
        const table = tables[cursor++];
        if (tableMetadataMatches(table, q)) continue;
        try {
          const payload = await loadReferencePayload(table);
          if (REF_STATE.contentScanToken !== token) return;
          if ((payload.rows || []).some((row) => rowMatches(row, q, tokens))) {
            matches.add(referenceTableKey(table));
            queueRender();
          }
        } catch (_error) {
          // Individual table load errors are shown when that table is selected.
        }
      }
    };

    await Promise.all(Array.from({ length: Math.min(2, tables.length) }, worker));

    if (REF_STATE.contentScanToken === token && REF_STATE.contentScanKey === key) {
      matches.done = true;
      REF_STATE.contentScanKey = "";
      renderReferenceList();
    }
  }

  function filteredTables() {
    const q = referenceQuery();
    const sources = sourceFilters();
    const sourceKey = sourceFilterKey(sources);
    scheduleReferenceContentScan(q, sources, sourceKey);
    return REF_STATE.tables.filter((table) => tableMatches(table, q, sources, sourceKey));
  }

  function syncReferenceFilterSectionActiveCounts() {
    window.WebUI.setFilterSectionActiveCounts?.({
      "reference-basic": referenceQuery() ? 1 : 0,
    });
  }

  function renderReferenceList() {
    const list = ref$("#reference-list");
    if (!list) return;
    const q = referenceQuery();
    syncReferenceFilterSectionActiveCounts();
    const sourceKey = sourceFilterKey();
    const rows = filteredTables().slice().sort(window.WebUI.sorting.comparator("reference-sort", compareReferenceTablesForList));
    ref$("#reference-count").textContent = String(REF_STATE.tables.length || 0);
    ref$("#reference-shown").textContent = String(rows.length);
    ref$("#reference-total").textContent = String(REF_STATE.tables.length || 0);

    const sections = [];
    let current = null;
    for (const table of rows) {
      const prefix = tablePrefix(table);
      if (!current || current.prefix !== prefix) {
        current = { prefix, tables: [] };
        sections.push(current);
      }
      current.tables.push(table);
    }

    const visible = [];
    for (const section of sections) {
      visible.push(section);
      if (!tablePrefixIsCollapsed(section.prefix)) visible.push(...section.tables);
    }
    window.WebUI.continuousList.render(list, visible, (row) => row.tables
      ? renderReferencePrefixHeading(row.prefix, row.tables.length, tablePrefixIsCollapsed(row.prefix))
      : renderReferenceTableRow(row, q, sourceKey), {
      estimateHeight: (row) => row.tables ? 32 : 80,
      keyOf: (row) => row.tables ? `prefix:${row.prefix}` : referenceTableKey(row),
    });
    window.WebUI.locateCurrent?.sync(ref$("#reference-locate-current"), Boolean(REF_STATE.selectedTable));
  }

  async function selectReferenceTable(table) {
    const generation = REF_STATE.dataGeneration;
    REF_STATE.tableController?.abort();
    const controller = new AbortController();
    REF_STATE.tableController = controller;
    REF_STATE.selectedTable = table;
    REF_STATE.selectedPayload = null;
    renderReferenceList();
    const detail = ref$("#reference-detail");
    const empty = ref$("#reference-empty");
    if (empty) empty.hidden = true;
    if (detail) detail.hidden = false;
    const titleNode = ref$("#reference-detail-title");
    titleNode.textContent = table.label || table.table;
    titleNode.insertAdjacentHTML("beforeend", window.WebUI.updateBadges.sourceTableBadgesHtml(table.table));
    ref$("#reference-detail-meta").textContent = refText("loading");
    ref$("#reference-rows").replaceChildren();
    renderReferenceRaw(table);

    try {
      const payload = await loadReferencePayload(table, controller.signal);
      if (controller.signal.aborted || generation !== REF_STATE.dataGeneration || REF_STATE.selectedTable !== table) return;
      REF_STATE.selectedPayload = payload;
      renderReferenceRows();
    } catch (error) {
      if (controller.signal.aborted || generation !== REF_STATE.dataGeneration || REF_STATE.selectedTable !== table) return;
      ref$("#reference-detail-meta").textContent = error.code === "REFERENCE_FILE_TOO_LARGE"
        ? refText("tableTooLarge")
        : refText("loadError") + (error && error.message ? error.message : String(error));
    }
  }

  // --- Maintained structured-field renderer --------------------------------
  // A row payload may carry `fields`, produced by
  // scripts/webui/story/reference_structured_fields.py. Each entry names the
  // raw exported field, its maintained label, the verbatim exported value and,
  // when the builder proved an exact row lookup, a `ref` naming the owning
  // table and row. Nothing here matches by name; an entry with
  // `resolved === false` is shown as unresolved rather than linked.

  function referenceTableByStem(stem) {
    const wanted = `${String(stem || "")}.json`.toLowerCase();
    return REF_STATE.tables.find((table) => String(table.table || "").toLowerCase() === wanted) || null;
  }

  function focusReferenceRow(table, rowId) {
    REF_STATE.focusRowId = String(rowId || "");
    selectReferenceTable(table);
  }

  function applyReferenceRowFocus(wrap) {
    const rowId = REF_STATE.focusRowId;
    if (!rowId || !wrap) return;
    const target = wrap.querySelector(`.reference-row[data-row-id="${CSS.escape(rowId)}"]`);
    REF_STATE.focusRowId = "";
    if (!target) return;
    target.classList.add("is-focused");
    target.scrollIntoView({ block: "center" });
  }

  function renderReferenceFieldValue(field, options = {}) {
    const node = document.createElement("div");
    node.className = "reference-field-value";
    const ref = field && field.ref;
    const value = String(field?.value ?? "");
    const display = field && field.name ? String(field.name) : value;
    const quantity = field && field.quantity !== undefined ? ` × ${field.quantity}` : "";
    if (ref?.table === 'ItemTable') {
      const link = document.createElement('a'); link.className = 'reference-field-link';
      link.href = window.WebUI.gameplayTabs.pageUrl('item', String(ref.row));
      link.textContent = display + quantity;
      link.addEventListener('click', (event) => {
        if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault(); window.WebUI.gameplayTabs.open('item', String(ref.row));
      });
      node.appendChild(link);
      return node;
    }
    if (!ref) {
      node.innerHTML = window.renderDisplayedTextHtml(value + quantity, "");
      return node;
    }
    const external = field.resolved === true && options.resolveReference?.(field);
    if (external?.href) {
      const link = document.createElement('a'); link.className = 'reference-field-link';
      link.href = external.href; link.textContent = external.label || display;
      node.appendChild(link);
      return node;
    }
    const target = referenceTableByStem(ref.table);
    const resolved = field.resolved === true;
    if (resolved && target) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "reference-field-link";
      button.title = `${refText("fieldOpenRow")}: ${ref.table} / ${ref.row}`;
      button.textContent = display + quantity;
      button.addEventListener("click", () => {
        window.WebUI.setActiveView?.("reference");
        focusReferenceRow(target, ref.row);
      });
      node.appendChild(button);
    } else {
      const text = document.createElement("span");
      text.textContent = display + quantity;
      node.appendChild(text);
    }
    const note = document.createElement("span");
    note.className = "reference-field-ref";
    const parts = [`${ref.table} / ${ref.row}`];
    if (value !== String(ref.row || "")) parts.push(value);
    if (!resolved) parts.push(refText("fieldUnresolved"));
    else if (!target) parts.push(refText("fieldRefMissing"));
    note.textContent = parts.join(" | ");
    if (!resolved) note.classList.add("is-unresolved");
    if (!options.compact) node.appendChild(note);
    return node;
  }

  function renderReferenceFields(item, row, options = {}) {
    const fields = Array.isArray(row && row.fields) ? row.fields : [];
    if (!fields.length) return;
    const section = document.createElement("div");
    section.className = "reference-fields";

    const heading = document.createElement("div");
    heading.className = "reference-fields-title";
    heading.textContent = refText("fields");
    section.appendChild(heading);

    for (const field of fields) {
      const line = document.createElement("div");
      line.className = "reference-field";
      const label = document.createElement("div");
      label.className = "reference-field-label";
      label.textContent = referenceFieldLabel(field);
      label.title = String(field && field.field || "");
      const fc = options.fieldChanges?.get(field);
      if (fc) {
        line.classList.add("version-update-content");
        line.dataset.versionUpdate = fc.status === "added" ? "added" : "modified";
        label.insertAdjacentHTML("beforeend", window.WebUI.updateBadges.badge(fc.status === "modified" ? "modified_current_lang" : fc.status));
      }
      line.appendChild(label);
      const valueNode = renderReferenceFieldValue(field);
      if (fc && fc.status === "modified" && Object.hasOwn(fc, "before")) {
        valueNode.insertAdjacentHTML(
          "afterbegin",
          `<span class="reference-field-diff"><span class="reference-field-before">${escapeHtml(formatScalarUpdateValue(fc.before))}</span><span class="reference-field-arrow">→</span></span>`,
        );
      }
      line.appendChild(valueNode);
      options.decorateField?.(line, field);
      section.appendChild(line);
    }
    item.appendChild(section);
  }

  function referenceFieldLabel(field) {
    return String((refLocale() === "zh" && field?.labelZh) || field?.label || field?.field || "");
  }

  function renderReferenceGuide(item, row, options = {}) {
    const guide = row && row.guide;
    if (!Array.isArray(guide?.sections) || !guide.sections.length) return false;
    const block = document.createElement("div");
    block.className = "reference-guide";
    const heading = document.createElement("div");
    heading.className = "reference-fields-title";
    heading.textContent = refText(guide.kind === "achievement" ? "guideAchievement" : guide.kind === "reward" ? "guideReward" : "guideActivity");
    if (!options.compact) block.appendChild(heading);
    const note = document.createElement("p");
    note.className = "reference-field-ref";
    note.textContent = refText("guideBoundary");
    if (!options.compact) block.appendChild(note);
    for (const group of guide.sections) {
      const section = document.createElement("section");
      section.className = "reference-fields reference-guide-section";
      section.dataset.guideLabel = group.label || "";
      const title = document.createElement("div");
      title.className = "reference-fields-title";
      title.textContent = referenceFieldLabel(group);
      title.title = String(group.path || "");
      if (!(options.hideConfigurationHeading && group.label === 'Activity configuration')) section.appendChild(title);
      if (group.title) {
        const description = document.createElement("p");
        description.innerHTML = window.renderDisplayedTextHtml(group.title, "");
        section.appendChild(description);
      }
      let technical = null;
      let rewardTags = null;
      for (const field of group.fields || []) {
        if (options.compact && field.technical) continue;
        if (options.renderRewardTag && field.ref?.table === 'ItemTable' && field.quantity !== undefined) {
          if (!rewardTags) {
            rewardTags = document.createElement('div'); rewardTags.className = 'item-reward-tags';
          }
          rewardTags.appendChild(options.renderRewardTag(field));
          continue;
        }
        const line = document.createElement("div");
        line.className = "reference-field";
        const label = document.createElement("div");
        label.className = "reference-field-label";
        label.textContent = referenceFieldLabel(field);
        label.title = String(field.field || "");
        line.append(label, renderReferenceFieldValue(field, options));
        options.decorateField?.(line, field);
        if (field.technical) {
          if (!technical) {
            technical = document.createElement("details");
            const summary = document.createElement("summary");
            summary.textContent = refText("guideCodes");
            technical.appendChild(summary);
            section.appendChild(technical);
          }
          technical.appendChild(line);
        } else {
          section.appendChild(line);
        }
      }
      if (rewardTags) section.appendChild(rewardTags);
      block.appendChild(section);
    }
    item.appendChild(block);
    return true;
  }

  function ensureReferenceRowPager(wrap) {
    if (REF_STATE.rowPager) return REF_STATE.rowPager;
    const host = document.createElement("div");
    host.id = "reference-row-pager";
    wrap.before(host);
    REF_STATE.rowPager = window.WebUI.pagination.createPager({
      container: host,
      storageKey: "reference_rows_page_size",
      defaultPageSize: 100,
      maxPageSize: 100,
      onChange: renderReferenceRows,
    });
    return REF_STATE.rowPager;
  }

  function referenceRowFieldHaystack(row) {
    const out = [];
    for (const field of (row && row.fields) || []) {
      out.push(field.field, field.label, field.value, field.name);
      if (field.ref) out.push(field.ref.table, field.ref.row);
    }
    for (const section of row?.guide?.sections || []) {
      out.push(section.label, section.labelZh, section.title, section.path);
      for (const field of section.fields || []) {
        out.push(field.field, field.label, field.labelZh, field.value, field.name, field.quantity);
        if (field.ref) out.push(field.ref.table, field.ref.row);
      }
    }
    return out;
  }

  function rowMatches(row, q, tokens = window.WebUI.parseQuery(q)) {
    if (!tokens.length) return true;
    const haystack = [row.id, row.title, row.bucket];
    haystack.push(window.WebUI.linkedFileSearchText(row));
    for (const item of row.texts || []) {
      haystack.push(item.field, item.hint, item.path, item.i18nId, item.text);
    }
    haystack.push(...referenceRowFieldHaystack(row));
    return window.WebUI.queryMatches(haystack, tokens);
  }

  const TEXTS_PAGE_SIZE = 100;

  function formatScalarUpdateValue(value) {
    if (value === null) return "null";
    if (value === undefined) return refText("diffAbsent");
    if (typeof value === "string") return value;
    return JSON.stringify(value);
  }

  function isShortScalarUpdateValue(value) {
    if (value === null || value === undefined || typeof value === "number" || typeof value === "boolean") return true;
    if (typeof value === "string") return value.length <= 48 && !/[\r\n]/.test(value);
    return false;
  }

  function tokenizeDiffText(str) {
    return String(str || "").match(/<[^>]+>|[A-Za-z0-9_]+|\r?\n|[ \t]+|./gu) || [];
  }

  function mergeDiffOps(ops) {
    const merged = [];
    for (const op of ops) {
      if (!op.text) continue;
      const last = merged[merged.length - 1];
      if (last && last.type === op.type) last.text += op.text;
      else merged.push({ type: op.type, text: op.text });
    }
    return merged;
  }

  function computeDiffOps(beforeStr, afterStr) {
    const a = tokenizeDiffText(beforeStr);
    const b = tokenizeDiffText(afterStr);
    let prefix = 0;
    const minLen = Math.min(a.length, b.length);
    while (prefix < minLen && a[prefix] === b[prefix]) prefix += 1;
    let suffix = 0;
    while (suffix < minLen - prefix && a[a.length - 1 - suffix] === b[b.length - 1 - suffix]) suffix += 1;

    const ops = [];
    if (prefix > 0) ops.push({ type: "equal", text: a.slice(0, prefix).join("") });
    const ma = a.slice(prefix, a.length - suffix);
    const mb = b.slice(prefix, b.length - suffix);
    const m = ma.length;
    const n = mb.length;

    if (m === 0 && n > 0) {
      ops.push({ type: "insert", text: mb.join("") });
    } else if (n === 0 && m > 0) {
      ops.push({ type: "delete", text: ma.join("") });
    } else if (m > 0 && n > 0) {
      if (m * n <= 120000) {
        const cols = n + 1;
        const dp = new Uint32Array((m + 1) * cols);
        for (let i = m - 1; i >= 0; i -= 1) {
          const rowOffset = i * cols;
          const nextRowOffset = (i + 1) * cols;
          const tokA = ma[i];
          for (let j = n - 1; j >= 0; j -= 1) {
            dp[rowOffset + j] = tokA === mb[j]
              ? dp[nextRowOffset + j + 1] + 1
              : Math.max(dp[nextRowOffset + j], dp[rowOffset + j + 1]);
          }
        }
        let i = 0;
        let j = 0;
        while (i < m && j < n) {
          if (ma[i] === mb[j]) {
            ops.push({ type: "equal", text: ma[i] });
            i += 1;
            j += 1;
          } else if (dp[(i + 1) * cols + j] >= dp[i * cols + j + 1]) {
            ops.push({ type: "delete", text: ma[i] });
            i += 1;
          } else {
            ops.push({ type: "insert", text: mb[j] });
            j += 1;
          }
        }
        if (i < m) ops.push({ type: "delete", text: ma.slice(i).join("") });
        if (j < n) ops.push({ type: "insert", text: mb.slice(j).join("") });
      } else {
        ops.push({ type: "delete", text: ma.join("") });
        ops.push({ type: "insert", text: mb.join("") });
      }
    }
    if (suffix > 0) ops.push({ type: "equal", text: a.slice(a.length - suffix).join("") });
    return mergeDiffOps(ops);
  }

  function renderInlineTextDiffHtml(beforeStr, afterStr) {
    const ops = computeDiffOps(beforeStr, afterStr);
    const beforeHtml = ops
      .filter((op) => op.type !== "insert")
      .map((op) => op.type === "delete" ? `<del class="reference-diff-del">${escapeHtml(op.text)}</del>` : escapeHtml(op.text))
      .join("");
    const afterHtml = ops
      .filter((op) => op.type !== "delete")
      .map((op) => op.type === "insert" ? `<ins class="reference-diff-ins">${escapeHtml(op.text)}</ins>` : escapeHtml(op.text))
      .join("");
    return (
      `<div class="reference-text-diff">` +
        `<div class="reference-diff-line is-before"><span class="reference-diff-tag">${escapeHtml(refText("diffBefore"))}</span><span class="reference-diff-body">${beforeHtml || `<span class="version-update-absent">${escapeHtml(refText("diffAbsent"))}</span>`}</span></div>` +
        `<div class="reference-diff-line is-after"><span class="reference-diff-tag">${escapeHtml(refText("diffAfter"))}</span><span class="reference-diff-body">${afterHtml || `<span class="version-update-absent">${escapeHtml(refText("diffAbsent"))}</span>`}</span></div>` +
      `</div>`
    );
  }

  function recordFieldRelPath(field) {
    const parts = [...(field?.path || [])];
    if (parts[0] === "record") parts.shift();
    return parts.map((p) => String(p));
  }

  function partitionReferenceRowChanges(row, updateId) {
    const badgeStatus = window.WebUI.updateBadges.badgeStatus("reference", updateId);
    const textChanges = new Map();
    const structuredFieldChanges = new Map();
    const removedTexts = [];
    const otherRecordFields = [];
    if (!badgeStatus || badgeStatus === "modified_other_lang") {
      return { badgeStatus, textChanges, structuredFieldChanges, removedTexts, otherRecordFields };
    }
    const changeRows = window.WebUI.updateBadges.changes("reference", updateId);
    const allFields = changeRows.flatMap((change) => change.fields || []);
    if (badgeStatus === "added") {
      for (const field of allFields) {
        if ((field.path || [])[0] !== "text") otherRecordFields.push(field);
      }
      return { badgeStatus, textChanges, structuredFieldChanges, removedTexts, otherRecordFields };
    }

    const byHandle = new Map();
    const recordFields = [];
    for (const field of allFields) {
      const path = field.path || [];
      if (path[0] === "text" && path.length >= 3) byHandle.set(String(path[2]), field);
      else recordFields.push(field);
    }
    const consumedHandles = new Set();
    const consumedRecords = new Set();
    const rowTexts = Array.isArray(row?.texts) ? row.texts : [];

    // Pair text-handle ID swaps (record.<field>.id: oldId -> newId) directly
    // onto the corresponding localized text entry.
    for (const rec of recordFields) {
      const rel = recordFieldRelPath(rec);
      if (rel.length < 1 || rel[rel.length - 1] !== "id" || rec.status !== "modified") continue;
      const beforeId = String(rec.before ?? "");
      const afterId = String(rec.after ?? "");
      if (!beforeId || !afterId || (!byHandle.has(beforeId) && !byHandle.has(afterId))) continue;
      const prefix = rel.slice(0, -1).join(".");
      const matchedText = rowTexts.find((t) => String(t.i18nId || "") === afterId)
        || (prefix ? rowTexts.find((t) => String(t.path || "").replace(/\.text$/, "") === prefix) : null);
      if (!matchedText || textChanges.has(matchedText)) continue;
      const oldField = byHandle.get(beforeId);
      const newField = byHandle.get(afterId);
      const beforeVal = oldField && Object.hasOwn(oldField, "before") ? oldField.before : undefined;
      const afterVal = newField && Object.hasOwn(newField, "after") ? newField.after : matchedText.text;
      textChanges.set(matchedText, {
        status: beforeVal !== undefined ? "modified" : "added",
        before: beforeVal,
        after: afterVal,
      });
      consumedHandles.add(beforeId);
      consumedHandles.add(afterId);
      consumedRecords.add(rec);
    }

    for (const t of rowTexts) {
      if (textChanges.has(t)) continue;
      const handle = String(t.i18nId || "");
      if (handle && byHandle.has(handle)) {
        textChanges.set(t, byHandle.get(handle));
        consumedHandles.add(handle);
        continue;
      }
      if (!handle) {
        const wantedPath = String(t.path || t.field || "");
        const direct = wantedPath && recordFields.find((rec) => !consumedRecords.has(rec)
          && recordFieldRelPath(rec).join(".") === wantedPath
          && (typeof rec.before === "string" || typeof rec.after === "string"));
        if (direct) {
          textChanges.set(t, direct);
          consumedRecords.add(direct);
        }
      }
    }

    for (const sf of Array.isArray(row?.fields) ? row.fields : []) {
      const wanted = String(sf?.field || "");
      if (!wanted) continue;
      const matched = recordFields.find((rec) => !consumedRecords.has(rec)
        && recordFieldRelPath(rec).length === 1
        && recordFieldRelPath(rec)[0] === wanted
        && (rec.before == null || typeof rec.before !== "object")
        && (rec.after == null || typeof rec.after !== "object"));
      if (matched) {
        structuredFieldChanges.set(sf, matched);
        consumedRecords.add(matched);
      }
    }

    for (const [handle, field] of byHandle) {
      if (!consumedHandles.has(handle)) removedTexts.push({ handle, field });
    }
    for (const rec of recordFields) {
      if (!consumedRecords.has(rec)) otherRecordFields.push(rec);
    }
    return { badgeStatus, textChanges, structuredFieldChanges, removedTexts, otherRecordFields };
  }

  function renderCompactFieldChangeHtml(field) {
    const label = recordFieldRelPath(field).join(" . ") || "value";
    const statusBadge = window.WebUI.updateBadges.badge(field.status === "modified" ? "modified_current_lang" : field.status);
    const hasBefore = Object.hasOwn(field, "before");
    const hasAfter = Object.hasOwn(field, "after");
    if (hasBefore && hasAfter && typeof field.before === "string" && typeof field.after === "string"
        && (!isShortScalarUpdateValue(field.before) || !isShortScalarUpdateValue(field.after))) {
      return (
        `<div class="reference-change-item is-block" data-update-status="${escapeHtml(field.status)}">` +
          `<div class="reference-change-head"><code>${escapeHtml(label)}</code>${statusBadge}</div>` +
          renderInlineTextDiffHtml(field.before, field.after) +
        `</div>`
      );
    }
    if ((!hasBefore || isShortScalarUpdateValue(field.before)) && (!hasAfter || isShortScalarUpdateValue(field.after))) {
      const beforeHtml = hasBefore
        ? `<span class="reference-scalar-before">${escapeHtml(formatScalarUpdateValue(field.before))}</span>`
        : `<span class="version-update-absent">${escapeHtml(refText("diffAbsent"))}</span>`;
      const afterHtml = hasAfter
        ? `<span class="reference-scalar-after">${escapeHtml(formatScalarUpdateValue(field.after))}</span>`
        : `<span class="version-update-absent">${escapeHtml(refText("diffAbsent"))}</span>`;
      const valueSummary = field.status === "added"
        ? afterHtml
        : field.status === "deleted"
          ? beforeHtml
          : `${beforeHtml}<span class="reference-field-arrow">→</span>${afterHtml}`;
      return (
        `<div class="reference-change-item is-inline" data-update-status="${escapeHtml(field.status)}">` +
          `<code class="reference-change-key">${escapeHtml(label)}</code>${statusBadge}` +
          `<span class="reference-change-scalars">${valueSummary}</span>` +
        `</div>`
      );
    }
    const formatBlock = (val) => typeof val === "string" ? val : JSON.stringify(val, null, 2);
    return (
      `<div class="reference-change-item is-block" data-update-status="${escapeHtml(field.status)}">` +
        `<div class="reference-change-head"><code>${escapeHtml(label)}</code>${statusBadge}</div>` +
        `<div class="reference-text-diff">` +
          (hasBefore ? `<div class="reference-diff-line is-before"><span class="reference-diff-tag">${escapeHtml(refText("diffBefore"))}</span><pre class="reference-diff-json">${escapeHtml(formatBlock(field.before))}</pre></div>` : "") +
          (hasAfter ? `<div class="reference-diff-line is-after"><span class="reference-diff-tag">${escapeHtml(refText("diffAfter"))}</span><pre class="reference-diff-json">${escapeHtml(formatBlock(field.after))}</pre></div>` : "") +
        `</div>` +
      `</div>`
    );
  }

  function renderReferenceRowExtraChangesHtml(partitioned) {
    const { badgeStatus, removedTexts, otherRecordFields } = partitioned;
    const total = removedTexts.length + otherRecordFields.length;
    if (!total) return "";
    const isAddedRow = badgeStatus === "added";
    const summaryLabel = isAddedRow ? refText("addedSourceFields") : refText("fieldChanges");
    const removedHtml = removedTexts.map(({ handle, field }) => {
      const badge = window.WebUI.updateBadges.badge(field.status === "modified" ? "modified_current_lang" : field.status);
      const body = field.status === "modified" && typeof field.before === "string" && typeof field.after === "string"
        ? renderInlineTextDiffHtml(field.before, field.after)
        : `<div class="reference-text-diff">` +
            (Object.hasOwn(field, "before") ? `<div class="reference-diff-line is-before"><span class="reference-diff-tag">${escapeHtml(refText("diffBefore"))}</span><span class="reference-diff-body">${escapeHtml(String(field.before ?? ""))}</span></div>` : "") +
            (Object.hasOwn(field, "after") ? `<div class="reference-diff-line is-after"><span class="reference-diff-tag">${escapeHtml(refText("diffAfter"))}</span><span class="reference-diff-body">${escapeHtml(String(field.after ?? ""))}</span></div>` : "") +
          `</div>`;
      return (
        `<div class="reference-change-item is-block" data-update-status="${escapeHtml(field.status)}">` +
          `<div class="reference-change-head"><span>${escapeHtml(refText("removedText"))}</span><code>${escapeHtml(handle)}</code>${badge}</div>` +
          body +
        `</div>`
      );
    }).join("");
    const fieldsHtml = otherRecordFields.map(renderCompactFieldChangeHtml).join("");
    return (
      `<details class="version-update-details reference-row-changes"${isAddedRow ? "" : " open"}>` +
        `<summary>${escapeHtml(summaryLabel)} <span class="version-update-count">${total}</span></summary>` +
        `<div class="reference-change-list">${removedHtml}${fieldsHtml}</div>` +
      `</details>`
    );
  }

  function deletedEntryMatches(entry, tokens) {
    if (!tokens.length) return true;
    const rowId = String(entry.id || "").split("/").slice(1).join("/");
    const haystack = [rowId, entry.id];
    const visible = window.WebUI.updateBadges.changes("reference", entry.id);
    for (const change of visible) {
      for (const field of change.fields || []) {
        if (field.before !== undefined) haystack.push(typeof field.before === "string" ? field.before : JSON.stringify(field.before));
      }
    }
    return window.WebUI.queryMatches(haystack, tokens);
  }

  function renderReferenceDeletedRowsSection(table, tokens, openByDefault) {
    const entries = window.WebUI.updateBadges.deletedTableEntries(table.table)
      .filter((entry) => deletedEntryMatches(entry, tokens));
    if (!entries.length) return null;
    const details = document.createElement("details");
    details.className = "version-update-details reference-deleted-rows";
    if (openByDefault) {
      details.open = true;
      details.dataset.forcedOpen = "1";
    }
    const summary = document.createElement("summary");
    summary.innerHTML = `${escapeHtml(refText("deletedRows"))} <span class="version-update-count">${entries.length}</span>`;
    details.appendChild(summary);

    const list = document.createElement("div");
    list.className = "reference-deleted-list";
    for (const entry of entries.slice(0, 100)) {
      const rowId = String(entry.id || "").split("/").slice(1).join("/");
      const visible = window.WebUI.updateBadges.changes("reference", entry.id);
      const allFields = visible.flatMap((c) => c.fields || []);
      const textFields = allFields.filter((f) => (f.path || [])[0] === "text" && typeof f.before === "string");
      const recFields = allFields.filter((f) => (f.path || [])[0] !== "text");
      const card = document.createElement("div");
      card.className = "reference-row is-deleted-row";
      card.dataset.versionUpdate = "deleted";
      card.innerHTML =
        `<div class="reference-row-head">` +
          `<span class="reference-row-title">${escapeHtml(rowId)}${window.WebUI.updateBadges.badge("deleted")}</span>` +
        `</div>` +
        textFields.map((tf) => (
          `<div class="reference-text">` +
            `<div class="reference-text-path">${escapeHtml(String((tf.path || [])[2] || ""))}</div>` +
            `<div class="reference-text-body">${window.renderDisplayedTextHtml(tf.before || "", "")}</div>` +
          `</div>`
        )).join("") +
        (recFields.length
          ? `<details class="reference-deleted-raw"><summary>${escapeHtml(refText("fieldChanges"))} <span class="version-update-count">${recFields.length}</span></summary><div class="reference-change-list">${recFields.map(renderCompactFieldChangeHtml).join("")}</div></details>`
          : "");
      list.appendChild(card);
    }
    details.appendChild(list);
    return details;
  }

  function renderReferenceTexts(host, texts, tokens, textChanges = null) {
    if (!texts.length) return;
    const firstMatch = tokens.length ? texts.findIndex((text) => window.WebUI.queryMatches(
      [text.field, text.hint, text.path, text.i18nId, text.text], tokens,
    )) : 0;
    const body = document.createElement("div");
    host.appendChild(body);
    let pager = null;
    const render = () => {
      body.replaceChildren();
      for (const text of pager ? pager.slice(texts) : texts) {
        const textNode = document.createElement("div");
        textNode.className = "reference-text";
        const tc = textChanges?.get(text);
        if (tc) {
          textNode.classList.add("version-update-content", "reference-text-changed");
          textNode.dataset.versionUpdate = tc.status === "added" ? "added" : "modified";
        }
        const label = text.hint || text.field || "text";
        const badgeHtml = tc
          ? window.WebUI.updateBadges.badge(tc.status === "modified" ? "modified_current_lang" : tc.status)
          : "";
        const diffHtml = tc && tc.status === "modified" && typeof tc.before === "string"
          ? renderInlineTextDiffHtml(tc.before, typeof tc.after === "string" ? tc.after : String(text.text || ""))
          : "";
        textNode.innerHTML =
          `<div class="reference-text-head">` +
            `<span class="reference-text-field">${escapeHtml(label)}</span>${badgeHtml}` +
            `<span class="reference-text-path">${escapeHtml(text.path || "")}${text.i18nId ? " | " + escapeHtml(text.i18nId) : ""}</span>` +
          `</div>` +
          `<div class="reference-text-body">${window.renderDisplayedTextHtml(text.text || "", "")}</div>` +
          diffHtml;
        body.appendChild(textNode);
      }
    };
    if (texts.length > TEXTS_PAGE_SIZE) {
      const controls = document.createElement("div");
      host.appendChild(controls);
      pager = window.WebUI.pagination.createPager({
        container: controls,
        storageKey: "reference_texts_page_size",
        defaultPageSize: TEXTS_PAGE_SIZE,
        maxPageSize: TEXTS_PAGE_SIZE,
        onChange: render,
      });
      pager.setTotal(texts.length);
      pager.showIndex(Math.max(0, firstMatch));
    }
    render();
  }

  function renderReferenceRows() {
    const payload = REF_STATE.selectedPayload;
    const table = REF_STATE.selectedTable;
    if (!payload || !table) return;

    const titleNode = ref$("#reference-detail-title");
    if (titleNode) {
      titleNode.textContent = table.label || table.table;
      titleNode.insertAdjacentHTML("beforeend", window.WebUI.updateBadges.sourceTableBadgesHtml(table.table));
    }

    const q = referenceQuery();
    const tokens = window.WebUI.parseQuery(q);
    // A row a maintained reference asked to focus stays visible even when the
    // active search would hide it. Explicit version-change filters still apply.
    const focusRowId = REF_STATE.focusRowId;
    const updates = referenceFacets().active("update");
    const tableStem = String(table.table || "").replace(/\.json$/, "");
    const rows = (payload.rows || []).filter((row) => {
      const rowStatuses = window.WebUI.updateBadges.statuses("reference", `${tableStem}/${row.id}`);
      const statusMatches = !updates.size || rowStatuses.some((s) => updates.has(s));
      return statusMatches
        && (rowMatches(row, q, tokens) || (focusRowId && String(row.id || "") === focusRowId));
    });
    const includeDeleted = !updates.size || updates.has("deleted");
    const deletedSection = includeDeleted ? renderReferenceDeletedRowsSection(table, tokens, updates.has("deleted")) : null;

    const wrap = ref$("#reference-rows");
    const pager = ensureReferenceRowPager(wrap);
    const pagerKey = `${table.file}\u0000${q}\u0000${[...updates].sort().join(",")}`;
    pager.setTotal(rows.length, { reset: REF_STATE.rowPagerKey !== pagerKey });
    REF_STATE.rowPagerKey = pagerKey;
    if (focusRowId) pager.showIndex(rows.findIndex((row) => String(row.id || "") === focusRowId));
    const shownRows = pager.slice(rows);
    const metaParts = [
      payload.table || table.table,
      table.sourceLabel || table.source,
      `${rows.length} ${refText("rows")}`,
      `${table.texts || 0} ${refText("texts")}`,
    ];
    if (rows.length > shownRows.length) {
      const start = pager.page * pager.pageSize + 1;
      metaParts.push(`${refText("showingRows")} ${start}–${start + shownRows.length - 1}`);
    }
    ref$("#reference-detail-meta").textContent = metaParts.filter(Boolean).join(" | ");

    wrap.replaceChildren();
    if (deletedSection && updates.has("deleted")) {
      wrap.appendChild(deletedSection);
    }
    if (!shownRows.length) {
      if (!deletedSection || !updates.has("deleted")) {
        const empty = document.createElement("div");
        empty.className = "reference-row";
        empty.textContent = refText("noRows");
        wrap.appendChild(empty);
      }
      return;
    }

    for (const row of shownRows) {
      const item = document.createElement("div");
      item.className = "reference-row";
      item.dataset.rowId = String(row.id || "");
      const updateId = `${tableStem}/${row.id}`;
      const partitioned = partitionReferenceRowChanges(row, updateId);
      if (partitioned.badgeStatus === "added" || partitioned.badgeStatus === "modified_current_lang" || partitioned.badgeStatus === "modified") {
        item.dataset.versionUpdate = partitioned.badgeStatus === "added" ? "added" : "modified";
      }
      const title = row.title && row.title !== row.id ? row.title : row.id;
      item.innerHTML =
        `<div class="reference-row-head">` +
          `<span class="reference-row-title">${escapeHtml(title)}${window.WebUI.updateBadges.sourceHtml(updateId)}</span>` +
          (title !== row.id ? `<span class="reference-row-id">${escapeHtml(row.id || "")}</span>` : "") +
        `</div>`;
      const hasGuide = renderReferenceGuide(item, row);
      renderReferenceFields(item, row, { fieldChanges: partitioned.structuredFieldChanges });
      let textsHost = item;
      if (hasGuide && (row.texts || []).length) {
        textsHost = document.createElement("details");
        if (partitioned.textChanges.size > 0) textsHost.open = true;
        const summary = document.createElement("summary");
        summary.textContent = refText("guideTexts");
        textsHost.appendChild(summary);
        item.appendChild(textsHost);
      }
      renderReferenceTexts(textsHost, row.texts || [], tokens, partitioned.textChanges);
      const extraChangesHtml = renderReferenceRowExtraChangesHtml(partitioned);
      if (extraChangesHtml) item.insertAdjacentHTML("beforeend", extraChangesHtml);
      window.WebUI.updateBadges.decorateFiles(item);
      wrap.appendChild(item);
    }
    if (deletedSection && !updates.has("deleted")) {
      wrap.appendChild(deletedSection);
    }
    applyReferenceRowFocus(wrap);
  }

  function referenceRawFiles(table) {
    return referenceSameHashFiles(table).map((file) => ({
      tableName: file.table,
      exportPath: exportTablePath(file.table),
      fallbackPath: file.file,
      labelKey: file.file === table.file ? "sourceFile" : "sameHashFiles",
    }));
  }
  async function renderReferenceRaw(table) {
    const generation = REF_STATE.dataGeneration;
    REF_STATE.rawController?.abort();
    const controller = new AbortController();
    REF_STATE.rawController = controller;
    const token = ++REF_STATE.rawRenderToken;
    const language = REF_STATE.language || currentLanguage();
    const wrap = ref$("#reference-raw");
    if (!wrap) return;
    wrap.replaceChildren();
    if (!table) return;

    const selectedKey = referenceTableKey(table);
    const files = referenceRawFiles(table);
    if (!files.length) {
      const empty = document.createElement("div");
      empty.className = "reference-raw-message";
      empty.textContent = refText("rawUnavailable");
      wrap.appendChild(empty);
      return;
    }

    const current = () => !controller.signal.aborted && generation === REF_STATE.dataGeneration
      && token === REF_STATE.rawRenderToken && REF_STATE.selectedTable
      && referenceTableKey(REF_STATE.selectedTable) === selectedKey;
    for (const [index, file] of files.entries()) {
      if (!current()) return;
      const section = document.createElement("section");
      section.className = "reference-raw-file";

      const head = document.createElement("div");
      head.className = "reference-raw-head";

      const label = document.createElement("span");
      label.className = "reference-raw-label";
      label.textContent = refText(file.labelKey);
      head.appendChild(label);

      const link = document.createElement("a");
      link.className = "reference-raw-path";
      link.href = file.exportPath || referenceDataPath(file.fallbackPath, language);
      link.target = "_blank";
      link.rel = "noopener";
      link.textContent = file.exportPath ? rawDisplayPath(file.exportPath) : file.fallbackPath || "";
      head.appendChild(link);
      const download = document.createElement("a");
      download.href = link.href;
      download.download = file.tableName || "table.json";
      download.textContent = refText("downloadJson");
      head.appendChild(download);
      section.appendChild(head);

      const body = document.createElement("pre");
      body.className = "reference-raw-body";
      body.hidden = true;
      const note = document.createElement("div");
      note.className = "reference-raw-message";
      section.appendChild(note);
      section.appendChild(body);
      const load = async () => {
        note.textContent = refText("rawLoading");
        try {
          const result = await loadReferenceRawDisplay(file, language, controller.signal);
          if (!current()) return;
          link.href = download.href = result.href;
          link.textContent = result.displayPath;
          body.textContent = result.text;
          body.hidden = false;
          note.textContent = [result.truncated ? refText("rawPreview") : "", result.verbatim ? refText("rawVerbatim") : ""].filter(Boolean).join(" ");
        } catch (error) {
          if (!current() || error.name === "AbortError") return;
          note.textContent = `${refText("loadError")}${error.message || error}`;
        }
      };
      wrap.appendChild(section);
      if (index === 0) await load();
      else {
        // Identical-file aliases load only on demand.
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = refText("loadPreview");
        button.addEventListener("click", () => { button.remove(); load(); }, { once: true });
        note.appendChild(button);
      }
    }
  }

  function refreshReference() {
    applyReferenceStrings();
    renderReferenceFacets();
    renderReferenceList();
    renderReferenceRows();
    renderReferenceRaw(REF_STATE.selectedTable);
  }

  function maybeLoadReference(language = currentLanguage()) {
    if (document.body.dataset.activeView === "reference" || window.location.hash === "#reference") {
      ensureReferenceIndex(language);
    }
  }

  function bindReferenceEvents() {
    const reset = ref$("#reference-reset");
    if (reset) reset.addEventListener("click", resetReferenceFilters);
    const q = ref$("#reference-q");
    if (q) q.addEventListener("input", () => {
      window.WebUI.continuousList.reset(ref$("#reference-list"));
      renderReferenceList();
      renderReferenceRows();
    });
    window.addEventListener("webui:view-changed", (event) => {
      if (event.detail?.view === "reference") maybeLoadReference();
    });
    window.addEventListener("webui:ui-locale-changed", refreshReference);
    window.addEventListener("webui:language-changed", (event) => {
      const language = String(event.detail?.language || currentLanguage()).toUpperCase();
      if (language !== REF_STATE.language) resetReferenceData(language);
      applyReferenceStrings();
      setTimeout(() => {
        if (language === REF_STATE.language) maybeLoadReference(language);
      }, 0);
    });
  }

  function locateReferenceTable() {
    const selected = REF_STATE.selectedTable;
    if (!selected) return null;
    const key = referenceTableKey(selected);
    const rows = filteredTables().slice().sort(window.WebUI.sorting.comparator("reference-sort", compareReferenceTablesForList));
    const index = rows.findIndex((table) => referenceTableKey(table) === key);
    if (index < 0) return null;
    REF_STATE.collapsedTablePrefixes.delete(tablePrefixCollapseKey(tablePrefix(selected)));
    renderReferenceList();
    window.WebUI.continuousList.reveal(ref$("#reference-list"), selected);
    return ref$("#reference-list .reference-table-row.is-selected");
  }

  function initReference() {
    const sort = ref$("#reference-sort");
    const refreshSortLabels = () => {
      const en = window.WEBUI_UI_LOCALE === "en";
      ref$("#reference-sort-label").textContent = en ? "Sort" : "排序";
      sort.replaceChildren(new Option(en ? "Type and name" : "类型和名称", "default"), new Option(en ? "Name" : "名称", "name"));
    };
    refreshSortLabels();
    sort.addEventListener("change", () => { window.WebUI.continuousList.reset(ref$("#reference-list")); renderReferenceList(); });
    window.addEventListener("webui:ui-locale-changed", () => { const value = sort.value; refreshSortLabels(); sort.value = value; });
    ensureReferencePanelToggle();
    applyReferenceStrings();
    bindReferenceEvents();
    window.WebUI.locateCurrent?.bind(ref$("#reference-locate-current"), locateReferenceTable, () => ref$("#reference-left"));
    maybeLoadReference();
  }

  // Activities consumes the same maintained guides and exact reference links.
  window.WebUI.referenceRows = {
    prepare(language) { return ensureReferenceIndex(language); },
    // The published index's own table list (not the same-hash aggregate).
    tables() { return Array.isArray(REF_STATE.index?.tables) ? REF_STATE.index.tables : []; },
    async load(file, signal) {
      const table = REF_STATE.tables.find((table) => table.file === file);
      if (!table) throw new Error(`Reference table unavailable: ${file}`);
      return loadReferencePayload(table, signal);
    },
    render(item, row, options = {}) {
      const hasGuide = renderReferenceGuide(item, row, options);
      // A compact guide can intentionally become empty after its useful text
      // moves to the page header. Do not fall back to duplicate raw fields.
      if (options.compact && Array.isArray(row.guide?.sections)) return;
      renderReferenceFields(item, row, options);
      let host = item;
      if (hasGuide && row.texts?.length) {
        host = document.createElement("details");
        const summary = document.createElement("summary");
        summary.textContent = refText("guideTexts");
        host.appendChild(summary);
        item.appendChild(host);
      }
      renderReferenceTexts(host, row.texts || [], []);
    },
  };
  initReference();
})();
