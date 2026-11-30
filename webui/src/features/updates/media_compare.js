// Redesigned visual & video-frame comparison workbench for the Updates page.
//
// Owns:
//   * Lightweight ISO-BMFF (MP4) `moov/mdhd/stts` HTTP Range probing for exact
//     frame counts, frame rates, and per-frame midpoint seek timestamps, with
//     graceful fallback when Range or MP4 metadata is unavailable.
//   * Progressive two-pass offscreen timeline error scanning (Changed pixels %
//     and Mean pixel error %) cached per video pair, plus an interactive HiDPI
//     Error-vs-Timeline chart supporting hover inspection and drag scrubbing.
//   * Frame-accurate coalesced seeking synchronized between the video playback
//     pair, the timeline chart, the frame range/number controls, and the
//     comparison stage.
//   * Four-mode frame/image comparison stage replacing the old diff-only view:
//     Split wipe (with optional diff highlight + 3-card live strip), 3-up
//     Side-by-side (with synchronized 4x pixel magnifier), Thermal diff heatmap
//     (with 1x/4x/10x error gain and changed-region bounding box), and
//     A/B Blink & Onion-skin blend.
(() => {
  const {
    applyTemplate,
    escapeHtml,
    formatNumber,
    normalizeUiLocale,
  } = window.WebUI;

  const PIXEL_DIFF_THRESHOLD = 42; // RGBA Manhattan threshold matching historical diff metric
  const MAX_STAGE_EDGE = 1280;
  const THUMB_MAX_EDGE = 384;
  const TIMELINE_SCAN_WIDTH = 192;
  const MAX_TIMELINE_SAMPLES = 180;
  const COARSE_PASS_SAMPLES = 28;
  const TIMELINE_CACHE_LIMIT = 12;

  const COMPARE_TEXTS = {
    zh: {
      videoPlaybackTitle: "\u89c6\u9891\u64ad\u653e\u5bf9\u6bd4",
      videoWorkbenchTitle: "\u65b0\u65e7\u8bef\u5dee vs \u65f6\u95f4\u8f74 & \u5e27\u753b\u9762\u5bf9\u6bd4",
      imageWorkbenchTitle: "\u56fe\u50cf\u5dee\u5f02\u5bf9\u6bd4",
      previousAsset: "\u65e7\u7248\u672c",
      currentAsset: "\u65b0\u7248\u672c",
      diffAsset: "\u5dee\u5f02\u70ed\u529b\u56fe",
      openFile: "\u6253\u5f00\u6587\u4ef6",
      timelineTitle: "\u65b0\u65e7\u8bef\u5dee vs \u65f6\u95f4\u8f74",
      timelineLegendChanged: "\u50cf\u7d20\u53d8\u5316\u7387 (%)",
      timelineLegendMae: "\u5e73\u5747\u50cf\u7d20\u8bef\u5dee (%)",
      timelineLegendTail: "\u65f6\u957f\u5dee\u5f02\u533a",
      timelineScanning: "\u6b63\u5728\u5206\u6790\u65f6\u95f4\u8f74\u8bef\u5dee {done} / {total} ({percent}%)",
      timelineReady: "\u5df2\u91c7\u6837 {samples} \u5904 \u00b7 \u5e73\u5747\u53d8\u5316 {avgChanged}% \u00b7 \u5cf0\u503c #{peakFrame} ({peakChanged}%)",
      timelineIdentical: "\u5df2\u91c7\u6837 {samples} \u5904 \u00b7 \u672a\u68c0\u6d4b\u5230\u53ef\u89c1\u50cf\u7d20\u5dee\u5f02\uff08\u53ef\u80fd\u4e3a\u91cd\u7f16\u7801/\u5c01\u88c5/\u97f3\u8f68\u53d8\u5316\uff09",
      timelineHover: "\u60ac\u505c #\u200b{frame} ({time}) \u00b7 \u53d8\u5316 {changed}% \u00b7 \u5747\u503c\u8bef\u5dee {mae}%",
      timelineHoverTailOld: "\u60ac\u505c #\u200b{frame} ({time}) \u00b7 \u4ec5\u65e7\u7248\u672c\u5b58\u5728\uff08\u65b0\u7248\u672c\u5df2\u7ed3\u675f\uff09",
      timelineHoverTailNew: "\u60ac\u505c #\u200b{frame} ({time}) \u00b7 \u4ec5\u65b0\u7248\u672c\u5b58\u5728\uff08\u65e7\u7248\u672c\u5df2\u7ed3\u675f\uff09",
      timelineDragHint: "\u5728\u66f2\u7ebf\u56fe\u6216\u4e0b\u65b9\u8fdb\u5ea6\u6761\u62d6\u52a8\uff0c\u53ef\u5b9a\u4f4d\u5230\u5bf9\u5e94\u5e27\u5bf9\u6bd4\u753b\u9762",
      frameMetaSame: "{fps} fps \u00b7 \u5171 {frames} \u5e27 ({duration})",
      frameMetaDiff: "{fps} fps \u00b7 \u65e7 {oldFrames} \u5e27 ({oldDuration}) \u2192 \u65b0 {newFrames} \u5e27 ({newDuration})",
      frameLabel: "\u5e27",
      stepBack10: "-10\u5e27",
      stepBack1: "\u4e0a\u4e00\u5e27",
      stepFwd1: "\u4e0b\u4e00\u5e27",
      stepFwd10: "+10\u5e27",
      playSync: "\u540c\u6b65\u64ad\u653e",
      pauseSync: "\u6682\u505c",
      prevDiff: "\u4e0a\u4e00\u5dee\u5f02\u5904",
      peakDiff: "\u6700\u5927\u8bef\u5dee\u5e27",
      nextDiff: "\u4e0b\u4e00\u5dee\u5f02\u5904",
      modeSplit: "\u6ed1\u52a8\u5bf9\u6bd4",
      modeSide: "\u4e09\u56fe\u5e76\u6392",
      modeHeatmap: "\u5dee\u5f02\u70ed\u529b\u56fe",
      modeBlink: "\u95ea\u70c1 / \u53e0\u5316",
      overlayDiff: "\u53e0\u52a0\u5dee\u5f02\u9ad8\u4eae",
      showBounds: "\u6846\u9009\u53d8\u5316\u533a",
      gainLabel: "\u8bef\u5dee\u653e\u5927",
      splitAria: "\u62d6\u52a8\u5206\u5272\u7ebf\u5bf9\u6bd4\u65b0\u65e7\u753b\u9762",
      blinkFlip: "\u5207\u6362\u65e7 / \u65b0 (A/B)",
      blinkHoldOld: "\u6309\u4f4f\u770b\u65e7\u7248",
      blinkBlend: "\u53e0\u5316\u6bd4\u4f8b",
      blinkShowingOld: "\u5f53\u524d\uff1a\u65e7\u7248\u672c (0%)",
      blinkShowingNew: "\u5f53\u524d\uff1a\u65b0\u7248\u672c (100%)",
      blinkShowingBlend: "\u5f53\u524d\uff1a\u65e7 {oldPct}% / \u65b0 {newPct}%",
      stripOld: "\u65e7\u7248\u672c\u5e27\u56fe\u50cf",
      stripNew: "\u65b0\u7248\u672c\u5e27\u56fe\u50cf",
      stripDiff: "\u5dee\u5f02\u70ed\u529b\u56fe\uff08\u70b9\u51fb\u653e\u5927\uff09",
      stripOldImg: "\u65e7\u7248\u672c\u56fe\u50cf",
      stripNewImg: "\u65b0\u7248\u672c\u56fe\u50cf",
      loupeHint: "\u5728\u4efb\u610f\u753b\u9762\u4e0a\u79fb\u52a8\u9f20\u6807\uff0c\u540c\u6b65\u67e5\u770b 4\u00d7 \u50cf\u7d20\u7ec6\u8282",
      loupeCoord: "\u5750\u6807 ({x}, {y}) \u00b7 \u65e7 rgba({or},{og},{ob},{oa}) \u2192 \u65b0 rgba({nr},{ng},{nb},{na}) \u00b7 \u0394max {dmax}",
      heatLegendZero: "\u65e0\u53d8\u5316",
      heatLegendSubtle: "\u7ec6\u5fae\u8272\u5dee",
      heatLegendChanged: "\u663e\u8457\u53d8\u5316",
      heatLegendStrong: "\u5267\u70c8\u53d8\u5316",
      loadingDiff: "\u6b63\u5728\u89e3\u7801\u5bf9\u6bd4\u753b\u9762...",
      diffUnavailable: "\u65e0\u6cd5\u751f\u6210\u753b\u9762\u5bf9\u6bd4\u9884\u89c8\u3002",
      metricsSummary: "\u53d8\u5316\u50cf\u7d20 {changed}% ({changedCount} / {totalCount}) \u00b7 \u5e73\u5747\u8bef\u5dee {mae}% \u00b7 \u6700\u5927\u901a\u9053\u5dee \u0394{maxDelta} \u00b7 {resolution}",
      oldEndedAt: "\u65e7\u7248\u672c\u5df2\u4e8e #{endFrame} ({endTime}) \u7ed3\u675f",
      newEndedAt: "\u65b0\u7248\u672c\u5df2\u4e8e #{endFrame} ({endTime}) \u7ed3\u675f",
      endedBadge: "\u5df2\u7ed3\u675f ({time})",
    },
    en: {
      videoPlaybackTitle: "Video playback comparison",
      videoWorkbenchTitle: "Error vs timeline & frame comparison",
      imageWorkbenchTitle: "Visual diff comparison",
      previousAsset: "Old version",
      currentAsset: "New version",
      diffAsset: "Diff heatmap",
      openFile: "Open file",
      timelineTitle: "Old vs new error over timeline",
      timelineLegendChanged: "Changed pixels (%)",
      timelineLegendMae: "Mean pixel error (%)",
      timelineLegendTail: "Duration mismatch",
      timelineScanning: "Scanning timeline error {done} / {total} ({percent}%)",
      timelineReady: "{samples} samples \u00b7 avg changed {avgChanged}% \u00b7 peak #{peakFrame} ({peakChanged}%)",
      timelineIdentical: "{samples} samples \u00b7 no visible pixel change detected (re-encode / container / audio change)",
      timelineHover: "Hover #{frame} ({time}) \u00b7 changed {changed}% \u00b7 mean error {mae}%",
      timelineHoverTailOld: "Hover #{frame} ({time}) \u00b7 old version only (new ended)",
      timelineHoverTailNew: "Hover #{frame} ({time}) \u00b7 new version only (old ended)",
      timelineDragHint: "Click or drag on the chart or frame slider to inspect exact frames",
      frameMetaSame: "{fps} fps \u00b7 {frames} frames ({duration})",
      frameMetaDiff: "{fps} fps \u00b7 old {oldFrames}f ({oldDuration}) \u2192 new {newFrames}f ({newDuration})",
      frameLabel: "Frame",
      stepBack10: "-10f",
      stepBack1: "Prev frame",
      stepFwd1: "Next frame",
      stepFwd10: "+10f",
      playSync: "Play synced",
      pauseSync: "Pause",
      prevDiff: "Prev diff",
      peakDiff: "Peak error frame",
      nextDiff: "Next diff",
      modeSplit: "Split wipe",
      modeSide: "3-up view",
      modeHeatmap: "Diff heatmap",
      modeBlink: "Blink / Blend",
      overlayDiff: "Overlay diff",
      showBounds: "Diff bounds",
      gainLabel: "Amplify",
      splitAria: "Drag divider to compare old and new frames",
      blinkFlip: "Flip Old / New (A/B)",
      blinkHoldOld: "Hold for Old",
      blinkBlend: "Blend",
      blinkShowingOld: "Showing: Old version (0%)",
      blinkShowingNew: "Showing: New version (100%)",
      blinkShowingBlend: "Showing: Old {oldPct}% / New {newPct}%",
      stripOld: "Old frame image",
      stripNew: "New frame image",
      stripDiff: "Diff heatmap (click to enlarge)",
      stripOldImg: "Old image",
      stripNewImg: "New image",
      loupeHint: "Move pointer over any image to inspect synchronized 4\u00d7 pixels",
      loupeCoord: "({x}, {y}) \u00b7 old rgba({or},{og},{ob},{oa}) \u2192 new rgba({nr},{ng},{nb},{na}) \u00b7 \u0394max {dmax}",
      heatLegendZero: "Identical",
      heatLegendSubtle: "Subtle delta",
      heatLegendChanged: "Changed",
      heatLegendStrong: "Large delta",
      loadingDiff: "Decoding comparison frames...",
      diffUnavailable: "Unable to build visual comparison preview.",
      metricsSummary: "Changed {changed}% ({changedCount} / {totalCount}) \u00b7 mean error {mae}% \u00b7 max channel \u0394{maxDelta} \u00b7 {resolution}",
      oldEndedAt: "Old version ended at #{endFrame} ({endTime})",
      newEndedAt: "New version ended at #{endFrame} ({endTime})",
      endedBadge: "Ended ({time})",
    },
  };

  const mp4MetaCache = new Map();
  const timelineErrorCache = new Map();
  const activeCleanups = new Set();

  function activeLocale() {
    const fromWindow = normalizeUiLocale(window.WEBUI_UI_LOCALE);
    if (fromWindow) return fromWindow;
    return document.documentElement.lang.toLowerCase().startsWith("zh") ? "zh" : "en";
  }

  function compareText(key, replacements = {}) {
    const dict = COMPARE_TEXTS[activeLocale()] || COMPARE_TEXTS.en;
    const template = dict[key] || COMPARE_TEXTS.en[key] || key;
    return applyTemplate(template, replacements);
  }

  function formatPreciseTime(seconds, showMillis = true) {
    const value = Number(seconds);
    if (!Number.isFinite(value) || value < 0) return "--:--";
    const mins = Math.floor(value / 60);
    const secs = value - mins * 60;
    if (!showMillis) {
      return `${mins}:${String(Math.floor(secs)).padStart(2, "0")}`;
    }
    const whole = Math.floor(secs);
    const centis = Math.min(99, Math.round((secs - whole) * 100));
    return `${mins}:${String(whole).padStart(2, "0")}.${String(centis).padStart(2, "0")}`;
  }

  function formatFpsLabel(fps) {
    const value = Number(fps);
    if (!Number.isFinite(value) || value <= 0) return "30";
    const rounded = Math.round(value);
    return Math.abs(value - rounded) < 0.04 ? String(rounded) : value.toFixed(2);
  }

  function formatPct(value) {
    const num = Number(value) || 0;
    if (num <= 0) return "0.00";
    if (num >= 10) return num.toFixed(1);
    return num.toFixed(2);
  }

  function formatBytesCompact(bytes) {
    const number = Number(bytes);
    if (!Number.isFinite(number)) return "";
    const sign = number < 0 ? "-" : "";
    let value = Math.abs(number);
    const units = ["B", "KiB", "MiB", "GiB", "TiB"];
    let unit = 0;
    while (value >= 1024 && unit < units.length - 1) {
      value /= 1024;
      unit += 1;
    }
    const decimals = unit === 0 ? 0 : value >= 10 ? 1 : 2;
    return `${sign}${value.toFixed(decimals)} ${units[unit]}`;
  }

  // ---- Lightweight ISO-BMFF (MP4) moov/mdhd/stts probing via HTTP Range ----

  function asciiFourCC(bytes, offset) {
    return String.fromCharCode(
      bytes[offset] || 0,
      bytes[offset + 1] || 0,
      bytes[offset + 2] || 0,
      bytes[offset + 3] || 0,
    );
  }

  function parseMp4MoovBuffer(bytes) {
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const tracks = [];

    function walk(offset, end, track) {
      let pos = offset;
      while (pos + 8 <= end) {
        let size = view.getUint32(pos, false);
        const type = asciiFourCC(bytes, pos + 4);
        let hdr = 8;
        if (size === 1) {
          if (pos + 16 > end) break;
          size = Number(view.getBigUint64(pos + 8, false));
          hdr = 16;
        } else if (size === 0) {
          size = end - pos;
        }
        if (!Number.isFinite(size) || size < hdr || pos + size > end) break;
        const body = pos + hdr;
        const boxEnd = pos + size;

        if (type === "trak") {
          const nextTrack = { handler: "", timescale: 0, durationTicks: 0, runs: [], totalSamples: 0, totalTicks: 0 };
          tracks.push(nextTrack);
          walk(body, boxEnd, nextTrack);
        } else if (type === "mdia" || type === "minf" || type === "stbl") {
          walk(body, boxEnd, track);
        } else if (type === "hdlr" && track && body + 12 <= boxEnd) {
          track.handler = asciiFourCC(bytes, body + 8);
        } else if (type === "mdhd" && track && body + 20 <= boxEnd) {
          const version = bytes[body];
          if (version === 1 && body + 32 <= boxEnd) {
            track.timescale = view.getUint32(body + 20, false);
            track.durationTicks = Number(view.getBigUint64(body + 24, false));
          } else {
            track.timescale = view.getUint32(body + 12, false);
            track.durationTicks = view.getUint32(body + 16, false);
          }
        } else if (type === "stts" && track && body + 8 <= boxEnd) {
          const count = view.getUint32(body + 4, false);
          let sampleCursor = 0;
          let tickCursor = 0;
          const maxEntries = Math.min(count, Math.floor((boxEnd - (body + 8)) / 8));
          for (let i = 0; i < maxEntries; i += 1) {
            const sampleCount = view.getUint32(body + 8 + i * 8, false);
            const sampleDelta = view.getUint32(body + 12 + i * 8, false);
            if (sampleCount > 0 && sampleDelta > 0) {
              track.runs.push({
                startSample: sampleCursor,
                count: sampleCount,
                delta: sampleDelta,
                startTick: tickCursor,
              });
              sampleCursor += sampleCount;
              tickCursor += sampleCount * sampleDelta;
            }
          }
          track.totalSamples = sampleCursor;
          track.totalTicks = tickCursor;
        }
        pos = boxEnd;
      }
    }

    walk(0, bytes.byteLength, null);
    const videoTrack = tracks.find((item) => item.handler === "vide" && item.timescale > 0 && item.totalSamples > 0);
    if (!videoTrack) return null;

    const timescale = videoTrack.timescale;
    const durationTicks = videoTrack.durationTicks > 0 ? videoTrack.durationTicks : videoTrack.totalTicks;
    const duration = durationTicks / timescale;
    const frameCount = videoTrack.totalSamples;
    const fps = duration > 0 ? frameCount / duration : 30;
    const runs = videoTrack.runs;

    function frameMidTime(index) {
      const clamped = Math.max(0, Math.min(frameCount - 1, Math.floor(Number(index) || 0)));
      if (!runs.length) return (clamped + 0.5) / fps;
      let lo = 0;
      let hi = runs.length - 1;
      while (lo < hi) {
        const mid = (lo + hi + 1) >> 1;
        if (runs[mid].startSample <= clamped) lo = mid;
        else hi = mid - 1;
      }
      const run = runs[lo];
      const offsetInRun = clamped - run.startSample;
      const startTick = run.startTick + offsetInRun * run.delta;
      return (startTick + run.delta * 0.5) / timescale;
    }

    function frameAtTime(seconds) {
      const targetTick = Math.max(0, Number(seconds) || 0) * timescale;
      if (!runs.length) {
        return Math.max(0, Math.min(frameCount - 1, Math.floor((Number(seconds) || 0) * fps + 1e-4)));
      }
      let lo = 0;
      let hi = runs.length - 1;
      while (lo < hi) {
        const mid = (lo + hi + 1) >> 1;
        if (runs[mid].startTick <= targetTick) lo = mid;
        else hi = mid - 1;
      }
      const run = runs[lo];
      const index = run.startSample + Math.floor((targetTick - run.startTick + 1e-3) / run.delta);
      return Math.max(0, Math.min(frameCount - 1, index));
    }

    return {
      timescale,
      duration,
      frameCount,
      fps,
      frameMidTime,
      frameAtTime,
    };
  }

  async function fetchRangeSlice(src, start, end, outerSignal) {
    const controller = new AbortController();
    const onAbort = () => controller.abort();
    if (outerSignal) {
      if (outerSignal.aborted) throw new DOMException("Aborted", "AbortError");
      outerSignal.addEventListener("abort", onAbort, { once: true });
    }
    try {
      const rangeValue = `bytes=${start}-${end}`;
      const res = await fetch(src, {
        headers: { Range: rangeValue },
        signal: controller.signal,
      });
      if (res.status !== 206) {
        const len = Number(res.headers.get("Content-Length") || 0);
        if (!res.ok || !len || len > 512 * 1024 || start > 0) {
          controller.abort();
          return null;
        }
        const bytes = new Uint8Array(await res.arrayBuffer());
        return { bytes, start: 0, totalSize: bytes.byteLength };
      }
      const contentRange = String(res.headers.get("Content-Range") || "");
      const match = /bytes\s+(\d+)-(\d+)\/(\d+)/i.exec(contentRange);
      const bytes = new Uint8Array(await res.arrayBuffer());
      const actualStart = match ? Number(match[1]) : start;
      const totalSize = match ? Number(match[3]) : actualStart + bytes.byteLength;
      return { bytes, start: actualStart, totalSize };
    } catch (_error) {
      return null;
    } finally {
      if (outerSignal) outerSignal.removeEventListener("abort", onAbort);
    }
  }

  async function probeMp4VideoTrack(src, signal) {
    const cleanSrc = String(src || "");
    if (!cleanSrc || !/\.mp4(?:$|[?#])/i.test(cleanSrc)) return null;
    if (mp4MetaCache.has(cleanSrc)) return mp4MetaCache.get(cleanSrc);

    const promise = (async () => {
      const head = await fetchRangeSlice(cleanSrc, 0, 65535, signal);
      if (!head || head.bytes.byteLength < 16) return null;
      const totalSize = head.totalSize;
      let pos = 0;
      let current = head;

      for (let hop = 0; hop < 12 && pos + 8 <= totalSize; hop += 1) {
        if (pos < current.start || pos + 16 > current.start + current.bytes.byteLength) {
          const spanEnd = Math.min(totalSize - 1, totalSize - pos <= 131072 ? totalSize - 1 : pos + 65535);
          current = await fetchRangeSlice(cleanSrc, pos, spanEnd, signal);
          if (!current || pos < current.start || pos + 8 > current.start + current.bytes.byteLength) return null;
        }
        const local = pos - current.start;
        const view = new DataView(current.bytes.buffer, current.bytes.byteOffset, current.bytes.byteLength);
        let boxSize = view.getUint32(local, false);
        const boxType = asciiFourCC(current.bytes, local + 4);
        let hdr = 8;
        if (boxSize === 1) {
          if (local + 16 > current.bytes.byteLength) return null;
          boxSize = Number(view.getBigUint64(local + 8, false));
          hdr = 16;
        } else if (boxSize === 0) {
          boxSize = totalSize - pos;
        }
        if (!Number.isFinite(boxSize) || boxSize < hdr || pos + boxSize > totalSize) return null;

        if (boxType === "moov") {
          const bodyStart = pos + hdr;
          const bodyEnd = pos + boxSize - 1;
          const bodyLen = bodyEnd - bodyStart + 1;
          if (bodyLen <= 0 || bodyLen > 8 * 1024 * 1024) return null;
          if (bodyStart >= current.start && bodyEnd < current.start + current.bytes.byteLength) {
            const sub = current.bytes.subarray(bodyStart - current.start, bodyEnd - current.start + 1);
            return parseMp4MoovBuffer(sub);
          }
          const moovSlice = await fetchRangeSlice(cleanSrc, bodyStart, bodyEnd, signal);
          if (!moovSlice) return null;
          return parseMp4MoovBuffer(moovSlice.bytes);
        }
        pos += boxSize;
      }
      return null;
    })();

    mp4MetaCache.set(cleanSrc, promise);
    const resolved = await promise;
    if (!resolved) mp4MetaCache.delete(cleanSrc);
    return resolved;
  }

  // ---- Pixel Diff & Heatmap Computation ----

  function computeStageDimensions(oldWidth, oldHeight, newWidth, newHeight, maxEdge = MAX_STAGE_EDGE) {
    const sourceWidth = Math.max(Number(oldWidth) || 0, Number(newWidth) || 0, 1);
    const sourceHeight = Math.max(Number(oldHeight) || 0, Number(newHeight) || 0, 1);
    const scale = Math.min(1, maxEdge / Math.max(sourceWidth, sourceHeight));
    return {
      sourceWidth,
      sourceHeight,
      width: Math.max(1, Math.round(sourceWidth * scale)),
      height: Math.max(1, Math.round(sourceHeight * scale)),
    };
  }

  function extractSourceImageData(source, width, height, scratchCanvas) {
    if (!source) return null;
    const canvas = scratchCanvas || document.createElement("canvas");
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return null;
    ctx.clearRect(0, 0, width, height);
    ctx.drawImage(source, 0, 0, width, height);
    return ctx.getImageData(0, 0, width, height);
  }

  function measureFramePairMetrics(oldFrame, newFrame) {
    if (!oldFrame && !newFrame) return null;
    const width = (newFrame || oldFrame).width;
    const height = (newFrame || oldFrame).height;
    const totalPixels = Math.max(1, width * height);

    if (!oldFrame || !newFrame) {
      return {
        width,
        height,
        changed: totalPixels,
        total: totalPixels,
        changedPct: 100,
        maePct: 100,
        maxChannelDelta: 255,
        bbox: { minX: 0, minY: 0, maxX: width - 1, maxY: height - 1 },
        oneSided: !oldFrame ? "new-only" : "old-only",
      };
    }

    const oldData = oldFrame.data;
    const newData = newFrame.data;
    let changed = 0;
    let sumAbs = 0;
    let maxChannelDelta = 0;
    let minX = width;
    let minY = height;
    let maxX = -1;
    let maxY = -1;
    let subtleMinX = width;
    let subtleMinY = height;
    let subtleMaxX = -1;
    let subtleMaxY = -1;

    for (let y = 0, idx = 0; y < height; y += 1) {
      for (let x = 0; x < width; x += 1, idx += 4) {
        const dr = Math.abs(newData[idx] - oldData[idx]);
        const dg = Math.abs(newData[idx + 1] - oldData[idx + 1]);
        const db = Math.abs(newData[idx + 2] - oldData[idx + 2]);
        const da = Math.abs(newData[idx + 3] - oldData[idx + 3]);
        const delta = dr + dg + db + da;
        if (delta > 0) {
          sumAbs += delta;
          const localMax = Math.max(dr, dg, db, da);
          if (localMax > maxChannelDelta) maxChannelDelta = localMax;
          if (delta > PIXEL_DIFF_THRESHOLD) {
            changed += 1;
            if (x < minX) minX = x;
            if (x > maxX) maxX = x;
            if (y < minY) minY = y;
            if (y > maxY) maxY = y;
          } else {
            if (x < subtleMinX) subtleMinX = x;
            if (x > subtleMaxX) subtleMaxX = x;
            if (y < subtleMinY) subtleMinY = y;
            if (y > subtleMaxY) subtleMaxY = y;
          }
        }
      }
    }

    const bbox = maxX >= 0
      ? { minX, minY, maxX, maxY }
      : subtleMaxX >= 0
        ? { minX: subtleMinX, minY: subtleMinY, maxX: subtleMaxX, maxY: subtleMaxY }
        : null;

    return {
      width,
      height,
      changed,
      total: totalPixels,
      changedPct: (changed / totalPixels) * 100,
      maePct: (sumAbs / (totalPixels * 1020)) * 100,
      maxChannelDelta,
      bbox,
      oneSided: "",
    };
  }

  function buildHeatmapImageData(oldFrame, newFrame, gain = 1) {
    const ref = newFrame || oldFrame;
    if (!ref) return null;
    const width = ref.width;
    const height = ref.height;
    const out = new ImageData(width, height);
    const outData = out.data;

    if (!oldFrame || !newFrame) {
      const src = ref.data;
      for (let i = 0; i < src.length; i += 4) {
        const lum = src[i] * 0.2126 + src[i + 1] * 0.7152 + src[i + 2] * 0.0722;
        outData[i] = Math.min(255, Math.round(90 + lum * 0.65));
        outData[i + 1] = Math.round(lum * 0.28);
        outData[i + 2] = Math.round(lum * 0.22);
        outData[i + 3] = 255;
      }
      return out;
    }

    const oldData = oldFrame.data;
    const newData = newFrame.data;
    const amp = Math.max(1, Number(gain) || 1);

    for (let i = 0; i < newData.length; i += 4) {
      const dr = Math.abs(newData[i] - oldData[i]);
      const dg = Math.abs(newData[i + 1] - oldData[i + 1]);
      const db = Math.abs(newData[i + 2] - oldData[i + 2]);
      const da = Math.abs(newData[i + 3] - oldData[i + 3]);
      const rawDelta = dr + dg + db + da;
      const scaled = Math.min(1020, rawDelta * amp);
      const lum = Math.round((newData[i] * 0.2126 + newData[i + 1] * 0.7152 + newData[i + 2] * 0.0722) * 0.36 + 18);

      if (scaled > PIXEL_DIFF_THRESHOLD) {
        const t = Math.min(1, (scaled - PIXEL_DIFF_THRESHOLD) / 380);
        if (t < 0.55) {
          const k = t / 0.55;
          outData[i] = Math.round(235 + 20 * k);
          outData[i + 1] = Math.round(138 - 84 * k);
          outData[i + 2] = Math.round(32 + 30 * k);
        } else {
          const k = (t - 0.55) / 0.45;
          outData[i] = 255;
          outData[i + 1] = Math.round(54 + 186 * k);
          outData[i + 2] = Math.round(62 + 36 * k);
        }
        outData[i + 3] = 255;
      } else if (rawDelta > 0 && scaled > 6) {
        const k = (scaled - 6) / (PIXEL_DIFF_THRESHOLD - 6);
        outData[i] = Math.round(lum * (1 - k * 0.55) + 46 * k);
        outData[i + 1] = Math.round(lum * (1 - k * 0.35) + 196 * k);
        outData[i + 2] = Math.round(lum * (1 - k * 0.25) + 226 * k);
        outData[i + 3] = 255;
      } else {
        outData[i] = lum;
        outData[i + 1] = lum;
        outData[i + 2] = lum + 3;
        outData[i + 3] = Math.max(newData[i + 3], oldData[i + 3], 228);
      }
    }
    return out;
  }

  function drawEndedPlaceholder(ctx, width, height, labelText) {
    ctx.save();
    ctx.fillStyle = "#14181d";
    ctx.fillRect(0, 0, width, height);
    ctx.strokeStyle = "rgba(255, 225, 0, 0.14)";
    ctx.lineWidth = 1;
    const step = 24;
    for (let x = -height; x < width + height; x += step) {
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x + height, height);
      ctx.stroke();
    }
    ctx.fillStyle = "rgba(228, 231, 234, 0.82)";
    ctx.font = "600 14px system-ui, -apple-system, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(labelText, width * 0.5, height * 0.5);
    ctx.restore();
  }

  function drawBoundingBoxOverlay(ctx, bbox, srcWidth, srcHeight, dstWidth, dstHeight) {
    if (!bbox || !srcWidth || !srcHeight) return;
    const sx = dstWidth / srcWidth;
    const sy = dstHeight / srcHeight;
    const pad = 3;
    const x = Math.max(1, Math.floor(bbox.minX * sx) - pad);
    const y = Math.max(1, Math.floor(bbox.minY * sy) - pad);
    const w = Math.min(dstWidth - x - 1, Math.ceil((bbox.maxX - bbox.minX + 1) * sx) + pad * 2);
    const h = Math.min(dstHeight - y - 1, Math.ceil((bbox.maxY - bbox.minY + 1) * sy) + pad * 2);
    ctx.save();
    ctx.strokeStyle = "rgba(0, 0, 0, 0.72)";
    ctx.lineWidth = 3;
    ctx.strokeRect(x + 0.5, y + 0.5, Math.max(2, w), Math.max(2, h));
    ctx.strokeStyle = "#ffe100";
    ctx.lineWidth = 1.5;
    ctx.setLineDash([6, 4]);
    ctx.strokeRect(x + 0.5, y + 0.5, Math.max(2, w), Math.max(2, h));
    ctx.restore();
  }

  // ---- HTML Markup Builders ----

  function visualStageHtml(kind) {
    const isVideo = kind === "video";
    return (
      `<div class="updates-vcomp-toolbar">` +
        `<div class="updates-vcomp-modes" role="tablist" aria-label="Comparison mode">` +
          `<button type="button" class="updates-vcomp-mode is-active" data-vcomp-mode="split" role="tab" aria-selected="true">${escapeHtml(compareText("modeSplit"))}</button>` +
          `<button type="button" class="updates-vcomp-mode" data-vcomp-mode="side" role="tab" aria-selected="false">${escapeHtml(compareText("modeSide"))}</button>` +
          `<button type="button" class="updates-vcomp-mode" data-vcomp-mode="heatmap" role="tab" aria-selected="false">${escapeHtml(compareText("modeHeatmap"))}</button>` +
          `<button type="button" class="updates-vcomp-mode" data-vcomp-mode="blink" role="tab" aria-selected="false">${escapeHtml(compareText("modeBlink"))}</button>` +
        `</div>` +
        `<div class="updates-vcomp-options">` +
          `<label class="updates-vcomp-check" data-vcomp-opt="overlay">` +
            `<input type="checkbox" data-vcomp-overlay-diff>` +
            `<span>${escapeHtml(compareText("overlayDiff"))}</span>` +
          `</label>` +
          `<label class="updates-vcomp-check" data-vcomp-opt="bounds">` +
            `<input type="checkbox" data-vcomp-bounds checked>` +
            `<span>${escapeHtml(compareText("showBounds"))}</span>` +
          `</label>` +
          `<div class="updates-vcomp-gain-group" data-vcomp-opt="gain">` +
            `<span class="updates-vcomp-gain-label">${escapeHtml(compareText("gainLabel"))}</span>` +
            `<button type="button" class="updates-vcomp-gain is-active" data-vcomp-gain="1">1\u00d7</button>` +
            `<button type="button" class="updates-vcomp-gain" data-vcomp-gain="4">4\u00d7</button>` +
            `<button type="button" class="updates-vcomp-gain" data-vcomp-gain="10">10\u00d7</button>` +
          `</div>` +
        `</div>` +
      `</div>` +

      // Mode 1: Split wipe + 3-thumbnail strip
      `<div class="updates-vcomp-pane" data-vcomp-pane="split">` +
        `<div class="updates-vcomp-split-stage">` +
          `<canvas class="updates-vcomp-main-canvas" data-vcomp-canvas="split"></canvas>` +
          `<span class="updates-vcomp-corner updates-vcomp-corner-old" data-vcomp-badge-old>${escapeHtml(compareText("previousAsset"))}</span>` +
          `<span class="updates-vcomp-corner updates-vcomp-corner-new" data-vcomp-badge-new>${escapeHtml(compareText("currentAsset"))}</span>` +
          `<div class="updates-vcomp-split-divider" data-vcomp-divider style="left:50%">` +
            `<div class="updates-vcomp-split-grip" aria-hidden="true">\u2194</div>` +
          `</div>` +
          `<input type="range" class="updates-vcomp-split-range" data-vcomp-split-range min="0" max="1000" value="500" aria-label="${escapeHtml(compareText("splitAria"))}">` +
        `</div>` +
        `<div class="updates-vcomp-strip">` +
          `<button type="button" class="updates-vcomp-strip-card" data-vcomp-strip-action="old">` +
            `<span class="updates-vcomp-strip-label">${escapeHtml(compareText(isVideo ? "stripOld" : "stripOldImg"))}</span>` +
            `<canvas class="updates-vcomp-strip-canvas" data-vcomp-canvas="thumb-old"></canvas>` +
          `</button>` +
          `<button type="button" class="updates-vcomp-strip-card" data-vcomp-strip-action="new">` +
            `<span class="updates-vcomp-strip-label">${escapeHtml(compareText(isVideo ? "stripNew" : "stripNewImg"))}</span>` +
            `<canvas class="updates-vcomp-strip-canvas" data-vcomp-canvas="thumb-new"></canvas>` +
          `</button>` +
          `<button type="button" class="updates-vcomp-strip-card is-diff-card" data-vcomp-strip-action="heatmap">` +
            `<span class="updates-vcomp-strip-label">${escapeHtml(compareText("stripDiff"))}</span>` +
            `<canvas class="updates-vcomp-strip-canvas" data-vcomp-canvas="thumb-diff"></canvas>` +
          `</button>` +
        `</div>` +
      `</div>` +

      // Mode 2: 3-up Side-by-side + Synchronized 4x Pixel Magnifier
      `<div class="updates-vcomp-pane" data-vcomp-pane="side" hidden>` +
        `<div class="updates-vcomp-triptych">` +
          `<div class="updates-vcomp-tile">` +
            `<div class="updates-vcomp-tile-head">${escapeHtml(compareText("previousAsset"))}</div>` +
            `<div class="updates-vcomp-tile-stage" data-vcomp-loupe-surface>` +
              `<canvas class="updates-vcomp-tile-canvas" data-vcomp-canvas="side-old"></canvas>` +
              `<div class="updates-vcomp-reticle" data-vcomp-reticle hidden></div>` +
            `</div>` +
          `</div>` +
          `<div class="updates-vcomp-tile">` +
            `<div class="updates-vcomp-tile-head">${escapeHtml(compareText("currentAsset"))}</div>` +
            `<div class="updates-vcomp-tile-stage" data-vcomp-loupe-surface>` +
              `<canvas class="updates-vcomp-tile-canvas" data-vcomp-canvas="side-new"></canvas>` +
              `<div class="updates-vcomp-reticle" data-vcomp-reticle hidden></div>` +
            `</div>` +
          `</div>` +
          `<div class="updates-vcomp-tile">` +
            `<div class="updates-vcomp-tile-head">${escapeHtml(compareText("diffAsset"))}</div>` +
            `<div class="updates-vcomp-tile-stage" data-vcomp-loupe-surface>` +
              `<canvas class="updates-vcomp-tile-canvas" data-vcomp-canvas="side-diff"></canvas>` +
              `<div class="updates-vcomp-reticle" data-vcomp-reticle hidden></div>` +
            `</div>` +
          `</div>` +
        `</div>` +
        `<div class="updates-vcomp-loupe-bar">` +
          `<div class="updates-vcomp-loupe-patches" data-vcomp-loupe-patches hidden>` +
            `<div class="updates-vcomp-loupe-item"><span>${escapeHtml(compareText("previousAsset"))} 4\u00d7</span><canvas width="112" height="72" data-vcomp-canvas="loupe-old"></canvas></div>` +
            `<div class="updates-vcomp-loupe-item"><span>${escapeHtml(compareText("currentAsset"))} 4\u00d7</span><canvas width="112" height="72" data-vcomp-canvas="loupe-new"></canvas></div>` +
            `<div class="updates-vcomp-loupe-item"><span>${escapeHtml(compareText("diffAsset"))} 4\u00d7</span><canvas width="112" height="72" data-vcomp-canvas="loupe-diff"></canvas></div>` +
          `</div>` +
          `<div class="updates-vcomp-loupe-readout mono" data-vcomp-loupe-text>${escapeHtml(compareText("loupeHint"))}</div>` +
        `</div>` +
      `</div>` +

      // Mode 3: Full-size Thermal Diff Heatmap
      `<div class="updates-vcomp-pane" data-vcomp-pane="heatmap" hidden>` +
        `<div class="updates-vcomp-heatmap-stage">` +
          `<canvas class="updates-vcomp-main-canvas" data-vcomp-canvas="heatmap"></canvas>` +
        `</div>` +
        `<div class="updates-vcomp-heat-legend" aria-hidden="true">` +
          `<span class="is-zero">${escapeHtml(compareText("heatLegendZero"))}</span>` +
          `<span class="is-subtle">${escapeHtml(compareText("heatLegendSubtle"))}</span>` +
          `<span class="is-changed">${escapeHtml(compareText("heatLegendChanged"))}</span>` +
          `<span class="is-strong">${escapeHtml(compareText("heatLegendStrong"))}</span>` +
        `</div>` +
      `</div>` +

      // Mode 4: Blink / Onion-skin Blend
      `<div class="updates-vcomp-pane" data-vcomp-pane="blink" hidden>` +
        `<div class="updates-vcomp-blink-controls">` +
          `<button type="button" class="updates-vcomp-btn is-primary" data-vcomp-blink-flip>${escapeHtml(compareText("blinkFlip"))}</button>` +
          `<button type="button" class="updates-vcomp-btn" data-vcomp-blink-hold>${escapeHtml(compareText("blinkHoldOld"))}</button>` +
          `<label class="updates-vcomp-blend-wrap">` +
            `<span>${escapeHtml(compareText("blinkBlend"))}</span>` +
            `<input type="range" min="0" max="100" value="100" data-vcomp-blend-range>` +
          `</label>` +
          `<span class="updates-vcomp-blink-state mono" data-vcomp-blink-state>${escapeHtml(compareText("blinkShowingNew"))}</span>` +
        `</div>` +
        `<div class="updates-vcomp-blink-stage">` +
          `<canvas class="updates-vcomp-main-canvas" data-vcomp-canvas="blink"></canvas>` +
        `</div>` +
      `</div>` +

      `<div class="updates-detail-note updates-media-diff-note" data-vcomp-metrics>${escapeHtml(compareText("loadingDiff"))}</div>`
    );
  }

  function modifiedImageWorkbenchHtml(oldItem, newItem) {
    return (
      `<section class="updates-detail-panel updates-media-diff updates-vcomp-panel" ` +
        `data-vcomp-kind="image" data-old-src="${escapeHtml(oldItem.href)}" data-new-src="${escapeHtml(newItem.href)}">` +
        `<div class="updates-vcomp-header">` +
          `<h2>${escapeHtml(compareText("imageWorkbenchTitle"))}</h2>` +
        `</div>` +
        visualStageHtml("image") +
      `</section>`
    );
  }

  function videoPlayerCardHtml(item, role) {
    const size = formatBytesCompact(item.size);
    return (
      `<div class="updates-media-item">` +
        `<div class="updates-media-label">` +
          `<span>${escapeHtml(item.label || "")}</span>` +
          (size ? `<span>${escapeHtml(size)}</span>` : "") +
        `</div>` +
        `<video class="updates-media-video" src="${escapeHtml(item.href)}" preload="auto" playsinline data-update-sync-video="1" data-vcomp-video="${escapeHtml(role)}"></video>` +
        `<a class="updates-media-open" href="${escapeHtml(item.href)}" target="_blank" rel="noopener">` +
          `${escapeHtml(compareText("openFile"))}: ${escapeHtml(item.rel)}` +
        `</a>` +
      `</div>`
    );
  }

  function modifiedVideoComparisonHtml(oldItem, newItem) {
    return (
      `<div class="updates-video-comparison-root" data-vcomp-kind="video" ` +
        `data-old-src="${escapeHtml(oldItem.href)}" data-new-src="${escapeHtml(newItem.href)}" tabindex="-1">` +
        `<section class="updates-detail-panel updates-media-diff updates-vcomp-panel updates-video-workbench">` +
          `<div class="updates-vcomp-header">` +
            `<h2>${escapeHtml(compareText("videoWorkbenchTitle"))}</h2>` +
            `<span class="updates-vcomp-meta-badge mono" data-vcomp-video-meta></span>` +
          `</div>` +

          `<div class="updates-video-timeline-box">` +
            `<div class="updates-video-timeline-top">` +
              `<div class="updates-video-timeline-title-row">` +
                `<span class="updates-video-timeline-title">${escapeHtml(compareText("timelineTitle"))}</span>` +
                `<div class="updates-video-timeline-legend" aria-hidden="true">` +
                  `<span class="is-changed">${escapeHtml(compareText("timelineLegendChanged"))}</span>` +
                  `<span class="is-mae">${escapeHtml(compareText("timelineLegendMae"))}</span>` +
                  `<span class="is-tail" data-vcomp-tail-legend hidden>${escapeHtml(compareText("timelineLegendTail"))}</span>` +
                `</div>` +
              `</div>` +
              `<div class="updates-video-timeline-status mono" data-vcomp-timeline-status>${escapeHtml(compareText("timelineDragHint"))}</div>` +
            `</div>` +

            `<div class="updates-video-timeline-stage">` +
              `<canvas class="updates-video-timeline-canvas" data-vcomp-timeline-canvas role="img" aria-label="${escapeHtml(compareText("timelineTitle"))}"></canvas>` +
            `</div>` +

            `<div class="updates-video-scrubber-row">` +
              `<input type="range" class="updates-video-frame-range" data-vcomp-frame-range min="0" max="0" step="1" value="0" aria-label="${escapeHtml(compareText("frameLabel"))}">` +
            `</div>` +

            `<div class="updates-video-transport">` +
              `<div class="updates-video-step-group">` +
                `<button type="button" class="updates-vcomp-btn" data-vcomp-play-toggle>${escapeHtml(compareText("playSync"))}</button>` +
                `<button type="button" class="updates-vcomp-btn mono" data-vcomp-step="-10">${escapeHtml(compareText("stepBack10"))}</button>` +
                `<button type="button" class="updates-vcomp-btn" data-vcomp-step="-1">\u25c0 ${escapeHtml(compareText("stepBack1"))}</button>` +
                `<button type="button" class="updates-vcomp-btn" data-vcomp-step="1">${escapeHtml(compareText("stepFwd1"))} \u25b6</button>` +
                `<button type="button" class="updates-vcomp-btn mono" data-vcomp-step="10">${escapeHtml(compareText("stepFwd10"))}</button>` +
              `</div>` +

              `<div class="updates-video-frame-readout mono">` +
                `<label>${escapeHtml(compareText("frameLabel"))}` +
                  `<input type="number" class="updates-video-frame-input mono" data-vcomp-frame-input min="0" max="0" step="1" value="0">` +
                `</label>` +
                `<span data-vcomp-frame-total>/ 0</span>` +
                `<span class="updates-video-time-pill" data-vcomp-frame-time>0:00.00</span>` +
              `</div>` +

              `<div class="updates-video-jump-group">` +
                `<button type="button" class="updates-vcomp-btn" data-vcomp-jump="prev" disabled>${escapeHtml(compareText("prevDiff"))}</button>` +
                `<button type="button" class="updates-vcomp-btn is-accent-outline" data-vcomp-jump="peak" disabled>${escapeHtml(compareText("peakDiff"))}</button>` +
                `<button type="button" class="updates-vcomp-btn" data-vcomp-jump="next" disabled>${escapeHtml(compareText("nextDiff"))}</button>` +
              `</div>` +
            `</div>` +
          `</div>` +

          visualStageHtml("video") +
        `</section>` +

        `<section class="updates-detail-panel updates-media-preview updates-video-playback-panel">` +
          `<h2>${escapeHtml(compareText("videoPlaybackTitle"))}</h2>` +
          `<div class="updates-media-comparison is-comparison">` +
            videoPlayerCardHtml(oldItem, "old") +
            videoPlayerCardHtml(newItem, "new") +
          `</div>` +
        `</section>` +
      `</div>`
    );
  }

  // ---- Shared 4-Mode Visual Stage Controller ----

  function createVisualStageController(panelEl) {
    const state = {
      mode: "split",
      splitRatio: 0.5,
      overlayDiff: false,
      showBounds: true,
      gain: 1,
      blendRatio: 1,
      holdingOld: false,
      loupeNorm: null,
      oldFrame: null,
      newFrame: null,
      oldSourceDims: null,
      newSourceDims: null,
      oldEndedNote: "",
      newEndedNote: "",
      metrics: null,
      heatmapCache: null,
      heatmapCacheGain: 0,
    };

    const oldCanvasBuf = document.createElement("canvas");
    const newCanvasBuf = document.createElement("canvas");
    const heatCanvasBuf = document.createElement("canvas");

    const modeButtons = Array.from(panelEl.querySelectorAll("[data-vcomp-mode]"));
    const panes = Array.from(panelEl.querySelectorAll("[data-vcomp-pane]"));
    const overlayInput = panelEl.querySelector("[data-vcomp-overlay-diff]");
    const boundsInput = panelEl.querySelector("[data-vcomp-bounds]");
    const gainButtons = Array.from(panelEl.querySelectorAll("[data-vcomp-gain]"));
    const splitDivider = panelEl.querySelector("[data-vcomp-divider]");
    const splitRange = panelEl.querySelector("[data-vcomp-split-range]");
    const badgeOld = panelEl.querySelector("[data-vcomp-badge-old]");
    const badgeNew = panelEl.querySelector("[data-vcomp-badge-new]");
    const stripButtons = Array.from(panelEl.querySelectorAll("[data-vcomp-strip-action]"));
    const blinkFlipBtn = panelEl.querySelector("[data-vcomp-blink-flip]");
    const blinkHoldBtn = panelEl.querySelector("[data-vcomp-blink-hold]");
    const blendRange = panelEl.querySelector("[data-vcomp-blend-range]");
    const blinkStateEl = panelEl.querySelector("[data-vcomp-blink-state]");
    const metricsEl = panelEl.querySelector("[data-vcomp-metrics]");
    const loupeSurfaces = Array.from(panelEl.querySelectorAll("[data-vcomp-loupe-surface]"));
    const reticles = Array.from(panelEl.querySelectorAll("[data-vcomp-reticle]"));
    const loupePatches = panelEl.querySelector("[data-vcomp-loupe-patches]");
    const loupeText = panelEl.querySelector("[data-vcomp-loupe-text]");

    const canvases = {};
    panelEl.querySelectorAll("[data-vcomp-canvas]").forEach((el) => {
      canvases[el.dataset.vcompCanvas] = el;
    });

    function ensureHeatmapBuffer() {
      if (!state.oldFrame && !state.newFrame) return null;
      if (!state.heatmapCache || state.heatmapCacheGain !== state.gain) {
        state.heatmapCache = buildHeatmapImageData(state.oldFrame, state.newFrame, state.gain);
        state.heatmapCacheGain = state.gain;
        if (state.heatmapCache) {
          heatCanvasBuf.width = state.heatmapCache.width;
          heatCanvasBuf.height = state.heatmapCache.height;
          const hctx = heatCanvasBuf.getContext("2d");
          if (hctx) hctx.putImageData(state.heatmapCache, 0, 0);
        }
      }
      return state.heatmapCache ? heatCanvasBuf : null;
    }

    function putFrameToBuffer(buf, frame, endedLabel, fallbackW, fallbackH) {
      const w = frame ? frame.width : fallbackW;
      const h = frame ? frame.height : fallbackH;
      buf.width = w;
      buf.height = h;
      const ctx = buf.getContext("2d");
      if (!ctx) return;
      if (frame) {
        ctx.putImageData(frame, 0, 0);
      } else {
        drawEndedPlaceholder(ctx, w, h, endedLabel || compareText("diffUnavailable"));
      }
    }

    function drawScaledCanvas(target, sourceCanvas, width, height, drawBounds = false) {
      if (!target || !sourceCanvas) return;
      if (target.width !== width) target.width = width;
      if (target.height !== height) target.height = height;
      target.style.aspectRatio = `${width} / ${height}`;
      const ctx = target.getContext("2d");
      if (!ctx) return;
      ctx.clearRect(0, 0, width, height);
      ctx.drawImage(sourceCanvas, 0, 0, width, height);
      if (drawBounds && state.showBounds && state.metrics && state.metrics.bbox) {
        drawBoundingBoxOverlay(ctx, state.metrics.bbox, state.metrics.width, state.metrics.height, width, height);
      }
    }

    function syncToolbarVisibility() {
      const optOverlay = panelEl.querySelector("[data-vcomp-opt='overlay']");
      const optBounds = panelEl.querySelector("[data-vcomp-opt='bounds']");
      const optGain = panelEl.querySelector("[data-vcomp-opt='gain']");
      if (optOverlay) optOverlay.hidden = state.mode !== "split";
      if (optBounds) optBounds.hidden = state.mode === "blink";
      if (optGain) optGain.hidden = state.mode === "blink";
    }

    function renderSplitPane(width, height, heatBuf) {
      const canvas = canvases.split;
      if (!canvas) return;
      if (canvas.width !== width) canvas.width = width;
      if (canvas.height !== height) canvas.height = height;
      canvas.style.aspectRatio = `${width} / ${height}`;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.clearRect(0, 0, width, height);

      const splitX = Math.round(width * state.splitRatio);
      if (splitX > 0) {
        ctx.save();
        ctx.beginPath();
        ctx.rect(0, 0, splitX, height);
        ctx.clip();
        ctx.drawImage(oldCanvasBuf, 0, 0, width, height);
        ctx.restore();
      }
      if (splitX < width) {
        ctx.save();
        ctx.beginPath();
        ctx.rect(splitX, 0, width - splitX, height);
        ctx.clip();
        ctx.drawImage(newCanvasBuf, 0, 0, width, height);
        ctx.restore();
      }
      if (state.overlayDiff && heatBuf) {
        ctx.save();
        ctx.globalAlpha = 0.52;
        ctx.drawImage(heatBuf, 0, 0, width, height);
        ctx.restore();
      }
      if (state.showBounds && state.metrics && state.metrics.bbox) {
        drawBoundingBoxOverlay(ctx, state.metrics.bbox, state.metrics.width, state.metrics.height, width, height);
      }

      if (splitDivider) splitDivider.style.left = `${(state.splitRatio * 100).toFixed(2)}%`;
      if (badgeOld) {
        badgeOld.textContent = state.oldEndedNote
          ? `${compareText("previousAsset")} \u00b7 ${state.oldEndedNote}`
          : compareText("previousAsset");
      }
      if (badgeNew) {
        badgeNew.textContent = state.newEndedNote
          ? `${compareText("currentAsset")} \u00b7 ${state.newEndedNote}`
          : compareText("currentAsset");
      }

      const thumbScale = Math.min(1, THUMB_MAX_EDGE / Math.max(width, height, 1));
      const tw = Math.max(1, Math.round(width * thumbScale));
      const th = Math.max(1, Math.round(height * thumbScale));
      drawScaledCanvas(canvases["thumb-old"], oldCanvasBuf, tw, th, false);
      drawScaledCanvas(canvases["thumb-new"], newCanvasBuf, tw, th, false);
      if (heatBuf) drawScaledCanvas(canvases["thumb-diff"], heatBuf, tw, th, true);
    }

    function renderLoupe() {
      if (!state.loupeNorm || (!state.oldFrame && !state.newFrame)) {
        reticles.forEach((el) => { el.hidden = true; });
        if (loupePatches) loupePatches.hidden = true;
        if (loupeText) loupeText.textContent = compareText("loupeHint");
        return;
      }
      const ref = state.newFrame || state.oldFrame;
      const w = ref.width;
      const h = ref.height;
      const px = Math.max(0, Math.min(w - 1, Math.floor(state.loupeNorm.u * w)));
      const py = Math.max(0, Math.min(h - 1, Math.floor(state.loupeNorm.v * h)));

      reticles.forEach((el) => {
        el.hidden = false;
        el.style.left = `${(state.loupeNorm.u * 100).toFixed(2)}%`;
        el.style.top = `${(state.loupeNorm.v * 100).toFixed(2)}%`;
      });

      if (loupePatches) loupePatches.hidden = false;
      const patchW = 28;
      const patchH = 18;
      const sx = Math.max(0, Math.min(w - patchW, px - (patchW >> 1)));
      const sy = Math.max(0, Math.min(h - patchH, py - (patchH >> 1)));
      const heatBuf = ensureHeatmapBuffer();

      for (const [key, srcBuf] of [
        ["loupe-old", oldCanvasBuf],
        ["loupe-new", newCanvasBuf],
        ["loupe-diff", heatBuf],
      ]) {
        const dst = canvases[key];
        if (!dst || !srcBuf) continue;
        const lctx = dst.getContext("2d");
        if (!lctx) continue;
        lctx.imageSmoothingEnabled = false;
        lctx.clearRect(0, 0, dst.width, dst.height);
        lctx.drawImage(srcBuf, sx, sy, patchW, patchH, 0, 0, dst.width, dst.height);
        const cx = ((px - sx + 0.5) / patchW) * dst.width;
        const cy = ((py - sy + 0.5) / patchH) * dst.height;
        lctx.strokeStyle = "#ffe100";
        lctx.lineWidth = 1;
        lctx.strokeRect(Math.floor(cx - 2) + 0.5, Math.floor(cy - 2) + 0.5, 4, 4);
      }

      const idx = (py * w + px) * 4;
      const od = state.oldFrame ? state.oldFrame.data : null;
      const nd = state.newFrame ? state.newFrame.data : null;
      const or = od ? od[idx] : 0;
      const og = od ? od[idx + 1] : 0;
      const ob = od ? od[idx + 2] : 0;
      const oa = od ? od[idx + 3] : 0;
      const nr = nd ? nd[idx] : 0;
      const ng = nd ? nd[idx + 1] : 0;
      const nb = nd ? nd[idx + 2] : 0;
      const na = nd ? nd[idx + 3] : 0;
      const dmax = od && nd
        ? Math.max(Math.abs(nr - or), Math.abs(ng - og), Math.abs(nb - ob), Math.abs(na - oa))
        : 255;
      if (loupeText) {
        loupeText.textContent = compareText("loupeCoord", {
          x: px, y: py, or, og, ob, oa, nr, ng, nb, na, dmax,
        });
      }
    }

    function renderBlinkPane(width, height) {
      const canvas = canvases.blink;
      if (!canvas) return;
      if (canvas.width !== width) canvas.width = width;
      if (canvas.height !== height) canvas.height = height;
      canvas.style.aspectRatio = `${width} / ${height}`;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.clearRect(0, 0, width, height);

      const effectiveBlend = state.holdingOld ? 0 : state.blendRatio;
      if (effectiveBlend <= 0) {
        ctx.drawImage(oldCanvasBuf, 0, 0, width, height);
      } else if (effectiveBlend >= 1) {
        ctx.drawImage(newCanvasBuf, 0, 0, width, height);
      } else {
        ctx.drawImage(oldCanvasBuf, 0, 0, width, height);
        ctx.save();
        ctx.globalAlpha = effectiveBlend;
        ctx.drawImage(newCanvasBuf, 0, 0, width, height);
        ctx.restore();
      }

      if (blinkStateEl) {
        const newPct = Math.round(effectiveBlend * 100);
        blinkStateEl.textContent = newPct === 0
          ? compareText("blinkShowingOld")
          : newPct === 100
            ? compareText("blinkShowingNew")
            : compareText("blinkShowingBlend", { oldPct: 100 - newPct, newPct });
      }
    }

    function renderMetricsLine() {
      if (!metricsEl || !state.metrics) return;
      metricsEl.classList.remove("is-error");
      const m = state.metrics;
      const ow = state.oldSourceDims?.w || m.width;
      const oh = state.oldSourceDims?.h || m.height;
      const nw = state.newSourceDims?.w || m.width;
      const nh = state.newSourceDims?.h || m.height;
      const resolution = ow === nw && oh === nh ? `${nw}\u00d7${nh}` : `${ow}\u00d7${oh} \u2192 ${nw}\u00d7${nh}`;
      const base = compareText("metricsSummary", {
        changed: formatPct(m.changedPct),
        changedCount: formatNumber(m.changed),
        totalCount: formatNumber(m.total),
        mae: formatPct(m.maePct),
        maxDelta: m.maxChannelDelta,
        resolution,
      });
      const tailNotes = [state.oldEndedNote, state.newEndedNote].filter(Boolean);
      metricsEl.textContent = tailNotes.length ? `${base} \u00b7 ${tailNotes.join(" \u00b7 ")}` : base;
    }

    function redraw() {
      const ref = state.newFrame || state.oldFrame;
      if (!ref) return;
      const width = ref.width;
      const height = ref.height;
      panelEl.style.setProperty("--vcomp-aspect", (width / Math.max(1, height)).toFixed(5));
      const heatBuf = ensureHeatmapBuffer();

      syncToolbarVisibility();
      if (state.mode === "split") {
        renderSplitPane(width, height, heatBuf);
      } else if (state.mode === "side") {
        drawScaledCanvas(canvases["side-old"], oldCanvasBuf, width, height, false);
        drawScaledCanvas(canvases["side-new"], newCanvasBuf, width, height, false);
        if (heatBuf) drawScaledCanvas(canvases["side-diff"], heatBuf, width, height, true);
        renderLoupe();
      } else if (state.mode === "heatmap") {
        if (heatBuf) drawScaledCanvas(canvases.heatmap, heatBuf, width, height, true);
      } else if (state.mode === "blink") {
        renderBlinkPane(width, height);
      }
      renderMetricsLine();
    }

    function setMode(nextMode) {
      if (!["split", "side", "heatmap", "blink"].includes(nextMode)) return;
      state.mode = nextMode;
      modeButtons.forEach((btn) => {
        const active = btn.dataset.vcompMode === nextMode;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-selected", active ? "true" : "false");
      });
      panes.forEach((pane) => {
        pane.hidden = pane.dataset.vcompPane !== nextMode;
      });
      redraw();
    }

    function setFrames({
      oldFrame,
      newFrame,
      oldSourceDims = null,
      newSourceDims = null,
      oldEndedLabel = "",
      newEndedLabel = "",
      oldEndedSummary = "",
      newEndedSummary = "",
    }) {
      state.oldFrame = oldFrame || null;
      state.newFrame = newFrame || null;
      state.oldSourceDims = oldSourceDims;
      state.newSourceDims = newSourceDims;
      state.oldEndedNote = oldEndedSummary || "";
      state.newEndedNote = newEndedSummary || "";
      state.heatmapCache = null;
      state.metrics = measureFramePairMetrics(state.oldFrame, state.newFrame);
      const ref = state.newFrame || state.oldFrame;
      if (!ref) return null;
      putFrameToBuffer(oldCanvasBuf, state.oldFrame, oldEndedLabel, ref.width, ref.height);
      putFrameToBuffer(newCanvasBuf, state.newFrame, newEndedLabel, ref.width, ref.height);
      redraw();
      return state.metrics;
    }

    function setError(message) {
      if (!metricsEl) return;
      metricsEl.textContent = message || compareText("diffUnavailable");
      metricsEl.classList.add("is-error");
    }

    // Bind interactive UI events
    modeButtons.forEach((btn) => {
      btn.addEventListener("click", () => setMode(btn.dataset.vcompMode || "split"));
    });

    if (overlayInput) {
      overlayInput.addEventListener("change", () => {
        state.overlayDiff = Boolean(overlayInput.checked);
        redraw();
      });
    }
    if (boundsInput) {
      boundsInput.addEventListener("change", () => {
        state.showBounds = Boolean(boundsInput.checked);
        redraw();
      });
    }
    gainButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        state.gain = Math.max(1, Number(btn.dataset.vcompGain) || 1);
        gainButtons.forEach((item) => item.classList.toggle("is-active", item === btn));
        state.heatmapCache = null;
        redraw();
      });
    });

    if (splitRange) {
      const onSplitInput = () => {
        state.splitRatio = Math.max(0, Math.min(1, Number(splitRange.value) / 1000));
        redraw();
      };
      splitRange.addEventListener("input", onSplitInput);
      splitRange.addEventListener("change", onSplitInput);
    }

    stripButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const action = btn.dataset.vcompStripAction;
        if (action === "heatmap") {
          setMode("heatmap");
        } else if (action === "old") {
          state.splitRatio = 0.85;
          if (splitRange) splitRange.value = "850";
          redraw();
        } else if (action === "new") {
          state.splitRatio = 0.15;
          if (splitRange) splitRange.value = "150";
          redraw();
        }
      });
    });

    loupeSurfaces.forEach((surface) => {
      const updatePointer = (event) => {
        const rect = surface.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        state.loupeNorm = {
          u: Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)),
          v: Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height)),
        };
        renderLoupe();
      };
      surface.addEventListener("pointermove", updatePointer);
      surface.addEventListener("pointerdown", updatePointer);
      surface.addEventListener("pointerleave", () => {
        state.loupeNorm = null;
        renderLoupe();
      });
    });

    if (blinkFlipBtn) {
      blinkFlipBtn.addEventListener("click", () => {
        state.blendRatio = state.blendRatio >= 0.5 ? 0 : 1;
        if (blendRange) blendRange.value = String(Math.round(state.blendRatio * 100));
        redraw();
      });
    }
    if (blinkHoldBtn) {
      const releaseHold = () => {
        if (!state.holdingOld) return;
        state.holdingOld = false;
        redraw();
      };
      blinkHoldBtn.addEventListener("pointerdown", () => {
        state.holdingOld = true;
        redraw();
      });
      blinkHoldBtn.addEventListener("pointerup", releaseHold);
      blinkHoldBtn.addEventListener("pointerleave", releaseHold);
      blinkHoldBtn.addEventListener("pointercancel", releaseHold);
    }
    if (blendRange) {
      const onBlend = () => {
        state.blendRatio = Math.max(0, Math.min(1, Number(blendRange.value) / 100));
        redraw();
      };
      blendRange.addEventListener("input", onBlend);
      blendRange.addEventListener("change", onBlend);
    }

    syncToolbarVisibility();
    return { setFrames, setMode, setError, redraw };
  }

  // ---- Modified Image Initialization ----

  function loadImageElement(src) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.decoding = "async";
      img.addEventListener("load", () => resolve(img), { once: true });
      img.addEventListener("error", () => reject(new Error("image load failed")), { once: true });
      img.src = src;
    });
  }

  async function initModifiedImagePanel(panelEl) {
    const stage = createVisualStageController(panelEl);
    try {
      const [oldImg, newImg] = await Promise.all([
        loadImageElement(panelEl.dataset.oldSrc || ""),
        loadImageElement(panelEl.dataset.newSrc || ""),
      ]);
      if (!panelEl.isConnected) return;
      const dims = computeStageDimensions(
        oldImg.naturalWidth,
        oldImg.naturalHeight,
        newImg.naturalWidth,
        newImg.naturalHeight,
      );
      const scratch = document.createElement("canvas");
      const oldFrame = extractSourceImageData(oldImg, dims.width, dims.height, scratch);
      const newFrame = extractSourceImageData(newImg, dims.width, dims.height, scratch);
      stage.setFrames({
        oldFrame,
        newFrame,
        oldSourceDims: { w: oldImg.naturalWidth, h: oldImg.naturalHeight },
        newSourceDims: { w: newImg.naturalWidth, h: newImg.naturalHeight },
      });
    } catch (_error) {
      if (panelEl.isConnected) stage.setError(compareText("diffUnavailable"));
    }
  }

  // ---- Modified Video Timeline + Frame Scrubber + Stage Controller ----

  function waitForVideoMetadata(video, signal) {
    if (!video) return Promise.reject(new Error("missing video"));
    if (video.readyState >= 1 && Number(video.videoWidth) > 0 && Number.isFinite(Number(video.duration))) {
      return Promise.resolve();
    }
    return new Promise((resolve, reject) => {
      const cleanup = () => {
        video.removeEventListener("loadedmetadata", onReady);
        video.removeEventListener("loadeddata", onReady);
        video.removeEventListener("error", onErr);
        if (signal) signal.removeEventListener("abort", onAbort);
      };
      const onReady = () => {
        if (Number(video.videoWidth) > 0 || video.readyState >= 1) {
          cleanup();
          resolve();
        }
      };
      const onErr = () => {
        cleanup();
        reject(new Error("video metadata failed"));
      };
      const onAbort = () => {
        cleanup();
        reject(new DOMException("Aborted", "AbortError"));
      };
      video.addEventListener("loadedmetadata", onReady);
      video.addEventListener("loadeddata", onReady);
      video.addEventListener("error", onErr, { once: true });
      if (signal) {
        if (signal.aborted) {
          onAbort();
          return;
        }
        signal.addEventListener("abort", onAbort, { once: true });
      }
    });
  }

  function seekVideoExact(video, targetTime, signal) {
    if (!video) return Promise.resolve();
    const duration = Number(video.duration);
    const clamped = Number.isFinite(duration) && duration > 0
      ? Math.max(0, Math.min(targetTime, Math.max(0, duration - 0.004)))
      : Math.max(0, targetTime);

    if (!video.seeking && video.readyState >= 2 && Math.abs(Number(video.currentTime || 0) - clamped) < 0.002) {
      return Promise.resolve();
    }

    return new Promise((resolve, reject) => {
      let settled = false;
      const cleanup = () => {
        video.removeEventListener("seeked", onSeeked);
        video.removeEventListener("error", onError);
        if (signal) signal.removeEventListener("abort", onAbort);
      };
      const onSeeked = () => {
        if (settled) return;
        settled = true;
        cleanup();
        resolve();
      };
      const onError = () => {
        if (settled) return;
        settled = true;
        cleanup();
        reject(new Error("video seek failed"));
      };
      const onAbort = () => {
        if (settled) return;
        settled = true;
        cleanup();
        reject(new DOMException("Aborted", "AbortError"));
      };
      video.addEventListener("seeked", onSeeked);
      video.addEventListener("error", onError, { once: true });
      if (signal) {
        if (signal.aborted) {
          onAbort();
          return;
        }
        signal.addEventListener("abort", onAbort, { once: true });
      }
      try {
        video.currentTime = clamped;
      } catch (_err) {
        onSeeked();
      }
    });
  }

  function buildTimelineModel(oldMeta, newMeta, oldVideo, newVideo) {
    const oldDuration = Number(oldMeta?.duration) || Number(oldVideo?.duration) || 0;
    const newDuration = Number(newMeta?.duration) || Number(newVideo?.duration) || 0;
    const oldFps = Number(oldMeta?.fps) || 30;
    const newFps = Number(newMeta?.fps) || oldMeta?.fps || 30;
    const sameFps = Math.abs(oldFps - newFps) < 0.06;
    const fps = sameFps ? newFps : Math.max(oldFps, newFps, 1);

    const oldFrames = oldMeta?.frameCount || Math.max(1, Math.round(oldDuration * oldFps));
    const newFrames = newMeta?.frameCount || Math.max(1, Math.round(newDuration * newFps));
    const totalFrames = sameFps
      ? Math.max(oldFrames, newFrames, 1)
      : Math.max(1, Math.round(Math.max(oldDuration, newDuration) * fps));
    const overlapFrames = sameFps
      ? Math.min(oldFrames, newFrames)
      : Math.min(totalFrames, Math.max(0, Math.round(Math.min(oldDuration, newDuration) * fps)));

    const primaryMeta = (sameFps && newFrames >= oldFrames ? newMeta : oldMeta) || newMeta || oldMeta;

    function frameTime(frame) {
      const f = Math.max(0, Math.min(totalFrames - 1, Math.floor(Number(frame) || 0)));
      if (primaryMeta && f < primaryMeta.frameCount) return primaryMeta.frameMidTime(f);
      return (f + 0.5) / fps;
    }

    function frameFromTime(seconds) {
      const t = Math.max(0, Number(seconds) || 0);
      if (primaryMeta && t <= primaryMeta.duration) return primaryMeta.frameAtTime(t);
      return Math.max(0, Math.min(totalFrames - 1, Math.floor(t * fps + 1e-4)));
    }

    function oldHasFrame(frame) {
      if (oldFrames === newFrames) return true;
      return sameFps ? frame < oldFrames : frameTime(frame) < oldDuration - (0.25 / Math.max(1, oldFps));
    }

    function newHasFrame(frame) {
      if (oldFrames === newFrames) return true;
      return sameFps ? frame < newFrames : frameTime(frame) < newDuration - (0.25 / Math.max(1, newFps));
    }

    function oldSeekTime(frame) {
      if (sameFps && oldMeta && frame < oldMeta.frameCount) return oldMeta.frameMidTime(frame);
      const t = frameTime(frame);
      return oldDuration > 0 ? Math.min(t, Math.max(0, oldDuration - 0.5 / Math.max(1, oldFps))) : t;
    }

    function newSeekTime(frame) {
      if (sameFps && newMeta && frame < newMeta.frameCount) return newMeta.frameMidTime(frame);
      const t = frameTime(frame);
      return newDuration > 0 ? Math.min(t, Math.max(0, newDuration - 0.5 / Math.max(1, newFps))) : t;
    }

    return {
      fps,
      oldFps,
      newFps,
      sameFps,
      oldDuration,
      newDuration,
      maxDuration: Math.max(oldDuration, newDuration, totalFrames / fps),
      oldFrames,
      newFrames,
      totalFrames,
      overlapFrames,
      hasDurationDiff: Math.abs(oldFrames - newFrames) > 1,
      frameTime,
      frameFromTime,
      oldHasFrame,
      newHasFrame,
      oldSeekTime,
      newSeekTime,
    };
  }

  function buildTwoPassSampleSchedule(totalFrames, maxSamples) {
    const count = Math.min(totalFrames, maxSamples);
    const sampleFrames = [];
    if (count <= 1) return { sampleFrames: [0], order: [0] };
    for (let i = 0; i < count; i += 1) {
      sampleFrames.push(Math.round((i / (count - 1)) * (totalFrames - 1)));
    }
    // Pass 1: coarse forward sweep; Pass 2: medium forward sweep; Pass 3: remaining in forward order.
    const visited = new Uint8Array(count);
    const order = [];
    const coarseStep = Math.max(1, Math.floor((count - 1) / Math.max(1, COARSE_PASS_SAMPLES - 1)));
    for (const stride of [coarseStep, Math.max(1, coarseStep >> 2), 1]) {
      for (let i = 0; i < count; i += stride) {
        if (!visited[i]) {
          visited[i] = 1;
          order.push(i);
        }
      }
      if (!visited[count - 1]) {
        visited[count - 1] = 1;
        order.push(count - 1);
      }
    }
    return { sampleFrames, order };
  }

  function niceAxisCeiling(peakValue) {
    const v = Math.max(0.5, Number(peakValue) * 1.15);
    const steps = [0.5, 1, 2, 5, 10, 15, 20, 25, 40, 50, 75, 100];
    for (const s of steps) {
      if (v <= s) return s;
    }
    return 100;
  }

  function timelinePlotPadding() {
    return { left: 42, right: 14, top: 18, bottom: 22 };
  }

  function drawTimelineChart(canvas, model, profile, currentFrame, hoverFrame) {
    if (!canvas || !model) return;
    const cssWidth = Math.max(280, Math.round(canvas.clientWidth || canvas.parentElement?.clientWidth || 720));
    const cssHeight = 148;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const pxW = Math.round(cssWidth * dpr);
    const pxH = Math.round(cssHeight * dpr);
    if (canvas.width !== pxW) canvas.width = pxW;
    if (canvas.height !== pxH) canvas.height = pxH;

    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssWidth, cssHeight);

    const styles = window.getComputedStyle(canvas);
    const fgRgb = styles.getPropertyValue("--fg-rgb").trim() || "24, 26, 29";
    const accent = styles.getPropertyValue("--accent").trim() || "#ffe100";
    const accent2 = styles.getPropertyValue("--accent-2").trim() || "#1f9fbf";
    const deletedRgb = styles.getPropertyValue("--status-deleted-rgb").trim() || "214, 63, 63";
    const mutedColor = styles.getPropertyValue("--muted").trim() || "#666";
    const textColor = styles.getPropertyValue("--text").trim() || "#181a1d";
    const onAccent = styles.getPropertyValue("--on-accent").trim() || "#141517";

    const pad = timelinePlotPadding();
    const plotW = Math.max(40, cssWidth - pad.left - pad.right);
    const plotH = Math.max(30, cssHeight - pad.top - pad.bottom);
    const maxFrameIdx = Math.max(1, model.totalFrames - 1);
    const xForFrame = (f) => pad.left + (Math.max(0, Math.min(maxFrameIdx, f)) / maxFrameIdx) * plotW;

    // Determine Y-axis scale from overlap samples (so a 100% duration-tail doesn't flatten subtle scene diffs)
    let overlapPeak = 0;
    if (profile) {
      for (let i = 0; i < profile.sampleFrames.length; i += 1) {
        if (!profile.ready[i] || profile.tailKind[i]) continue;
        overlapPeak = Math.max(overlapPeak, profile.changedPct[i], profile.maePct[i]);
      }
    }
    const yCeiling = overlapPeak > 0 ? niceAxisCeiling(overlapPeak) : (model.hasDurationDiff ? 100 : 5);
    const yForPct = (pct) => pad.top + plotH - Math.min(1, Math.max(0, (Number(pct) || 0) / yCeiling)) * plotH;

    // Duration mismatch hatched zone
    if (model.hasDurationDiff && model.overlapFrames < model.totalFrames) {
      const tailX = xForFrame(model.overlapFrames);
      const tailW = pad.left + plotW - tailX;
      if (tailW > 1) {
        ctx.save();
        ctx.fillStyle = `rgba(${deletedRgb}, 0.11)`;
        ctx.fillRect(tailX, pad.top, tailW, plotH);
        ctx.beginPath();
        ctx.rect(tailX, pad.top, tailW, plotH);
        ctx.clip();
        ctx.strokeStyle = `rgba(${deletedRgb}, 0.24)`;
        ctx.lineWidth = 1;
        for (let sx = tailX - plotH; sx < tailX + tailW + plotH; sx += 10) {
          ctx.beginPath();
          ctx.moveTo(sx, pad.top + plotH);
          ctx.lineTo(sx + plotH, pad.top);
          ctx.stroke();
        }
        ctx.restore();
      }
    }

    // Gridlines & Y-axis labels
    ctx.font = "10px ui-monospace, Consolas, monospace";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (const frac of [0, 0.5, 1]) {
      const y = Math.round(pad.top + plotH * (1 - frac)) + 0.5;
      ctx.strokeStyle = `rgba(${fgRgb}, ${frac === 0 ? 0.22 : 0.1})`;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(pad.left + plotW, y);
      ctx.stroke();
      const labelVal = yCeiling * frac;
      const text = labelVal === 0 ? "0%" : labelVal >= 2 ? `${Math.round(labelVal * 10) / 10}%` : `${labelVal.toFixed(2)}%`;
      ctx.fillStyle = mutedColor;
      ctx.fillText(text, pad.left - 6, y);
    }

    // X-axis frame/time ticks
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    const tickCount = cssWidth >= 560 ? 4 : 2;
    for (let t = 0; t <= tickCount; t += 1) {
      const frac = t / tickCount;
      const frame = Math.round(frac * maxFrameIdx);
      const x = Math.round(pad.left + frac * plotW) + 0.5;
      ctx.strokeStyle = `rgba(${fgRgb}, 0.08)`;
      ctx.beginPath();
      ctx.moveTo(x, pad.top);
      ctx.lineTo(x, pad.top + plotH);
      ctx.stroke();
      ctx.fillStyle = mutedColor;
      if (t === 0) ctx.textAlign = "left";
      else if (t === tickCount) ctx.textAlign = "right";
      else ctx.textAlign = "center";
      ctx.fillText(`#${frame} (${formatPreciseTime(model.frameTime(frame), false)})`, x, pad.top + plotH + 5);
    }

    // Collect ready points in ascending frame order
    const points = [];
    if (profile) {
      for (let i = 0; i < profile.sampleFrames.length; i += 1) {
        if (!profile.ready[i]) continue;
        const f = profile.sampleFrames[i];
        points.push({
          frame: f,
          x: xForFrame(f),
          changed: profile.changedPct[i],
          mae: profile.maePct[i],
          tail: profile.tailKind[i],
        });
      }
    }

    if (points.length >= 2) {
      // Filled area for Changed pixels %
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(points[0].x, pad.top + plotH);
      for (const pt of points) {
        ctx.lineTo(pt.x, yForPct(pt.tail ? yCeiling : pt.changed));
      }
      ctx.lineTo(points[points.length - 1].x, pad.top + plotH);
      ctx.closePath();
      const grad = ctx.createLinearGradient(0, pad.top, 0, pad.top + plotH);
      grad.addColorStop(0, `rgba(${deletedRgb}, 0.38)`);
      grad.addColorStop(1, `rgba(${deletedRgb}, 0.04)`);
      ctx.fillStyle = grad;
      ctx.fill();

      // Changed pixels % stroke
      ctx.beginPath();
      points.forEach((pt, idx) => {
        const y = yForPct(pt.tail ? yCeiling : pt.changed);
        if (idx === 0) ctx.moveTo(pt.x, y);
        else ctx.lineTo(pt.x, y);
      });
      ctx.strokeStyle = `rgba(${deletedRgb}, 0.92)`;
      ctx.lineWidth = 1.65;
      ctx.stroke();

      // Mean pixel error (MAE %) stroke
      ctx.beginPath();
      points.forEach((pt, idx) => {
        const y = yForPct(pt.tail ? yCeiling : pt.mae);
        if (idx === 0) ctx.moveTo(pt.x, y);
        else ctx.lineTo(pt.x, y);
      });
      ctx.strokeStyle = accent2;
      ctx.lineWidth = 1.35;
      ctx.stroke();
      ctx.restore();

      // Peak marker
      if (profile && profile.peakFrame >= 0 && profile.peakChanged > 0) {
        const px = xForFrame(profile.peakFrame);
        const py = yForPct(profile.peakChanged);
        ctx.save();
        ctx.fillStyle = `rgb(${deletedRgb})`;
        ctx.beginPath();
        ctx.arc(px, py, 3.2, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }
    }

    // Hover crosshair
    if (hoverFrame !== null && hoverFrame >= 0 && hoverFrame <= maxFrameIdx) {
      const hx = Math.round(xForFrame(hoverFrame)) + 0.5;
      ctx.save();
      ctx.strokeStyle = `rgba(${fgRgb}, 0.36)`;
      ctx.setLineDash([3, 3]);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(hx, pad.top);
      ctx.lineTo(hx, pad.top + plotH);
      ctx.stroke();
      ctx.restore();
    }

    // Active playhead + top frame pill
    const cx = xForFrame(currentFrame);
    ctx.save();
    ctx.strokeStyle = textColor;
    ctx.lineWidth = 1.8;
    ctx.beginPath();
    ctx.moveTo(cx, pad.top - 2);
    ctx.lineTo(cx, pad.top + plotH);
    ctx.stroke();

    const tagText = `#${currentFrame}`;
    ctx.font = "700 10px ui-monospace, Consolas, monospace";
    const tagW = Math.max(26, Math.ceil(ctx.measureText(tagText).width) + 8);
    const tagH = 15;
    const tagX = Math.max(pad.left, Math.min(pad.left + plotW - tagW, cx - tagW * 0.5));
    ctx.fillStyle = accent;
    ctx.fillRect(tagX, 1, tagW, tagH);
    ctx.strokeStyle = `rgba(${fgRgb}, 0.35)`;
    ctx.lineWidth = 1;
    ctx.strokeRect(tagX + 0.5, 1.5, tagW - 1, tagH - 1);
    ctx.fillStyle = onAccent;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(tagText, tagX + tagW * 0.5, 1 + tagH * 0.5 + 0.5);
    ctx.restore();
  }

  function lookupNearestSample(profile, frame) {
    if (!profile || !profile.sampleFrames.length) return null;
    let bestIdx = -1;
    let bestDist = Infinity;
    for (let i = 0; i < profile.sampleFrames.length; i += 1) {
      if (!profile.ready[i]) continue;
      const dist = Math.abs(profile.sampleFrames[i] - frame);
      if (dist < bestDist) {
        bestDist = dist;
        bestIdx = i;
      }
    }
    if (bestIdx < 0) return null;
    return {
      frame: profile.sampleFrames[bestIdx],
      changedPct: profile.changedPct[bestIdx],
      maePct: profile.maePct[bestIdx],
      tailKind: profile.tailKind[bestIdx],
    };
  }

  function collectDiffSegments(profile) {
    if (!profile) return [];
    const thresholdChanged = 0.05;
    const thresholdMae = 0.15;
    const segments = [];
    let current = null;
    for (let i = 0; i < profile.sampleFrames.length; i += 1) {
      if (!profile.ready[i]) continue;
      const f = profile.sampleFrames[i];
      const score = profile.tailKind[i] ? 100 : Math.max(profile.changedPct[i], profile.maePct[i]);
      const isDiff = Boolean(profile.tailKind[i])
        || profile.changedPct[i] >= thresholdChanged
        || profile.maePct[i] >= thresholdMae;
      if (isDiff) {
        if (!current) {
          current = { startFrame: f, endFrame: f, peakFrame: f, peakScore: score };
          segments.push(current);
        } else {
          current.endFrame = f;
          if (score > current.peakScore) {
            current.peakScore = score;
            current.peakFrame = f;
          }
        }
      } else {
        current = null;
      }
    }
    return segments;
  }

  function rememberTimelineProfile(cacheKey, profile) {
    if (timelineErrorCache.has(cacheKey)) timelineErrorCache.delete(cacheKey);
    timelineErrorCache.set(cacheKey, profile);
    while (timelineErrorCache.size > TIMELINE_CACHE_LIMIT) {
      const oldest = timelineErrorCache.keys().next().value;
      timelineErrorCache.delete(oldest);
    }
  }

  function initModifiedVideoRoot(rootEl) {
    const abortController = new AbortController();
    const { signal } = abortController;
    const oldSrc = rootEl.dataset.oldSrc || "";
    const newSrc = rootEl.dataset.newSrc || "";
    const cacheKey = `${oldSrc}::${newSrc}`;

    const oldVideo = rootEl.querySelector("video[data-vcomp-video='old']");
    const newVideo = rootEl.querySelector("video[data-vcomp-video='new']");
    const panelEl = rootEl.querySelector(".updates-vcomp-panel");
    const metaBadge = rootEl.querySelector("[data-vcomp-video-meta]");
    const tailLegend = rootEl.querySelector("[data-vcomp-tail-legend]");
    const timelineStatus = rootEl.querySelector("[data-vcomp-timeline-status]");
    const timelineCanvas = rootEl.querySelector("[data-vcomp-timeline-canvas]");
    const frameRange = rootEl.querySelector("[data-vcomp-frame-range]");
    const frameInput = rootEl.querySelector("[data-vcomp-frame-input]");
    const frameTotalEl = rootEl.querySelector("[data-vcomp-frame-total]");
    const frameTimeEl = rootEl.querySelector("[data-vcomp-frame-time]");
    const playToggleBtn = rootEl.querySelector("[data-vcomp-play-toggle]");
    const prevDiffBtn = rootEl.querySelector("[data-vcomp-jump='prev']");
    const peakDiffBtn = rootEl.querySelector("[data-vcomp-jump='peak']");
    const nextDiffBtn = rootEl.querySelector("[data-vcomp-jump='next']");

    if (!oldVideo || !newVideo || !panelEl || !timelineCanvas) return;

    const stage = createVisualStageController(panelEl);
    const frameScratch = document.createElement("canvas");
    let scannerVideos = [];
    let resizeObserver = null;
    let themeObserver = null;
    let rafId = 0;

    let model = null;
    let profile = null;
    let currentFrame = 0;
    let hoverFrame = null;
    let seekInFlight = false;
    let pendingFrame = null;
    let programmaticSeek = false;
    let statusSummaryText = compareText("timelineDragHint");

    function cleanup() {
      activeCleanups.delete(cleanup);
      abortController.abort();
      if (rafId) cancelAnimationFrame(rafId);
      if (resizeObserver) resizeObserver.disconnect();
      if (themeObserver) themeObserver.disconnect();
      for (const vid of scannerVideos) {
        try {
          vid.pause();
          vid.removeAttribute("src");
          vid.load();
        } catch (_err) {}
      }
      scannerVideos = [];
    }
    activeCleanups.add(cleanup);

    function syncTimelineStatusText() {
      if (!timelineStatus) return;
      if (hoverFrame !== null && model) {
        const sample = lookupNearestSample(profile, hoverFrame);
        const timeStr = formatPreciseTime(model.frameTime(hoverFrame));
        if (sample && sample.tailKind === "old-only") {
          timelineStatus.textContent = compareText("timelineHoverTailOld", { frame: hoverFrame, time: timeStr });
          return;
        }
        if (sample && sample.tailKind === "new-only") {
          timelineStatus.textContent = compareText("timelineHoverTailNew", { frame: hoverFrame, time: timeStr });
          return;
        }
        if (sample) {
          timelineStatus.textContent = compareText("timelineHover", {
            frame: hoverFrame,
            time: timeStr,
            changed: formatPct(sample.changedPct),
            mae: formatPct(sample.maePct),
          });
          return;
        }
      }
      timelineStatus.textContent = statusSummaryText;
    }

    function syncJumpButtons() {
      const segments = collectDiffSegments(profile);
      const hasDiff = segments.length > 0;
      if (prevDiffBtn) prevDiffBtn.disabled = !hasDiff;
      if (nextDiffBtn) nextDiffBtn.disabled = !hasDiff;
      if (peakDiffBtn) {
        const hasPeak = Boolean(profile && profile.peakFrame >= 0 && (profile.peakChanged > 0 || profile.peakMae > 0 || segments.length > 0));
        peakDiffBtn.disabled = !hasPeak;
      }
    }

    function syncFrameControls() {
      if (!model) return;
      const last = Math.max(0, model.totalFrames - 1);
      if (frameRange) {
        frameRange.max = String(last);
        frameRange.value = String(currentFrame);
        const pct = last > 0 ? (currentFrame / last) * 100 : 0;
        frameRange.style.setProperty("--frame-progress", `${pct.toFixed(2)}%`);
      }
      if (frameInput && document.activeElement !== frameInput) {
        frameInput.max = String(last);
        frameInput.value = String(currentFrame);
      }
      if (frameTotalEl) frameTotalEl.textContent = `/ ${last}`;
      if (frameTimeEl) frameTimeEl.textContent = formatPreciseTime(model.frameTime(currentFrame));
      drawTimelineChart(timelineCanvas, model, profile, currentFrame, hoverFrame);
      syncTimelineStatusText();
    }

    function captureCurrentVideoFrames(frame) {
      if (!model || !rootEl.isConnected) return;
      const oldReady = oldVideo.readyState >= 2 && oldVideo.videoWidth > 0 && oldVideo.videoHeight > 0;
      const newReady = newVideo.readyState >= 2 && newVideo.videoWidth > 0 && newVideo.videoHeight > 0;
      if (!oldReady && !newReady) return;

      const dims = computeStageDimensions(
        oldVideo.videoWidth,
        oldVideo.videoHeight,
        newVideo.videoWidth,
        newVideo.videoHeight,
      );
      const oldValid = oldReady && model.oldHasFrame(frame);
      const newValid = newReady && model.newHasFrame(frame);
      const oldFrame = oldValid ? extractSourceImageData(oldVideo, dims.width, dims.height, frameScratch) : null;
      const newFrame = newValid ? extractSourceImageData(newVideo, dims.width, dims.height, frameScratch) : null;

      const oldEndTime = formatPreciseTime(model.oldDuration);
      const newEndTime = formatPreciseTime(model.newDuration);
      stage.setFrames({
        oldFrame,
        newFrame,
        oldSourceDims: oldReady ? { w: oldVideo.videoWidth, h: oldVideo.videoHeight } : null,
        newSourceDims: newReady ? { w: newVideo.videoWidth, h: newVideo.videoHeight } : null,
        oldEndedLabel: !oldValid ? compareText("endedBadge", { time: oldEndTime }) : "",
        newEndedLabel: !newValid ? compareText("endedBadge", { time: newEndTime }) : "",
        oldEndedSummary: !oldValid ? compareText("oldEndedAt", { endFrame: Math.max(0, model.oldFrames - 1), endTime: oldEndTime }) : "",
        newEndedSummary: !newValid ? compareText("newEndedAt", { endFrame: Math.max(0, model.newFrames - 1), endTime: newEndTime }) : "",
      });
    }

    async function drainFrameSeekQueue() {
      if (seekInFlight || pendingFrame === null || !model || signal.aborted) return;
      seekInFlight = true;
      rootEl.dataset.vcompProgrammaticSeek = "1";
      programmaticSeek = true;

      try {
        while (pendingFrame !== null && !signal.aborted) {
          const target = pendingFrame;
          pendingFrame = null;
          currentFrame = target;
          syncFrameControls();

          const tasks = [];
          if (model.oldHasFrame(target)) tasks.push(seekVideoExact(oldVideo, model.oldSeekTime(target), signal));
          if (model.newHasFrame(target)) tasks.push(seekVideoExact(newVideo, model.newSeekTime(target), signal));
          await Promise.all(tasks);
          if (signal.aborted) break;
          captureCurrentVideoFrames(target);
        }
      } catch (_err) {
        // Aborted or transient seek interruption
      } finally {
        seekInFlight = false;
        window.setTimeout(() => {
          programmaticSeek = false;
          delete rootEl.dataset.vcompProgrammaticSeek;
        }, 40);
      }
    }

    function requestFrame(nextFrame, pausePlayback = true) {
      if (!model) return;
      const clamped = Math.max(0, Math.min(model.totalFrames - 1, Math.round(Number(nextFrame) || 0)));
      if (pausePlayback) {
        if (!oldVideo.paused) oldVideo.pause();
        if (!newVideo.paused) newVideo.pause();
      }
      currentFrame = clamped;
      syncFrameControls();
      pendingFrame = clamped;
      drainFrameSeekQueue();
    }

    function syncPlayButtonState() {
      if (!playToggleBtn) return;
      const playing = !oldVideo.paused || !newVideo.paused;
      playToggleBtn.textContent = compareText(playing ? "pauseSync" : "playSync");
      playToggleBtn.classList.toggle("is-active", playing);
    }

    function tickPlaybackFollow() {
      rafId = 0;
      if (signal.aborted || !model) return;
      const leader = !newVideo.paused ? newVideo : (!oldVideo.paused ? oldVideo : null);
      if (!leader) {
        syncPlayButtonState();
        return;
      }
      const next = model.frameFromTime(leader.currentTime);
      if (next !== currentFrame) {
        currentFrame = next;
        syncFrameControls();
        captureCurrentVideoFrames(currentFrame);
      }
      rafId = requestAnimationFrame(tickPlaybackFollow);
    }

    function startPlaybackFollow() {
      syncPlayButtonState();
      if (!rafId) rafId = requestAnimationFrame(tickPlaybackFollow);
    }

    // Bind timeline chart pointer events (hover + click/drag scrub)
    function frameFromChartClientX(clientX) {
      if (!model) return 0;
      const rect = timelineCanvas.getBoundingClientRect();
      const pad = timelinePlotPadding();
      const plotW = Math.max(1, rect.width - pad.left - pad.right);
      const ratio = Math.max(0, Math.min(1, (clientX - rect.left - pad.left) / plotW));
      return Math.round(ratio * Math.max(0, model.totalFrames - 1));
    }

    let draggingChart = false;
    timelineCanvas.addEventListener("pointerdown", (event) => {
      if (!model || event.button !== 0) return;
      draggingChart = true;
      try { timelineCanvas.setPointerCapture(event.pointerId); } catch (_err) {}
      const f = frameFromChartClientX(event.clientX);
      hoverFrame = f;
      requestFrame(f, true);
    });
    timelineCanvas.addEventListener("pointermove", (event) => {
      if (!model) return;
      const f = frameFromChartClientX(event.clientX);
      hoverFrame = f;
      if (draggingChart) {
        requestFrame(f, true);
      } else {
        drawTimelineChart(timelineCanvas, model, profile, currentFrame, hoverFrame);
        syncTimelineStatusText();
      }
    });
    const endChartDrag = (event) => {
      if (draggingChart) {
        draggingChart = false;
        try { timelineCanvas.releasePointerCapture(event.pointerId); } catch (_err) {}
      }
    };
    timelineCanvas.addEventListener("pointerup", endChartDrag);
    timelineCanvas.addEventListener("pointercancel", endChartDrag);
    timelineCanvas.addEventListener("pointerleave", () => {
      if (draggingChart) return;
      hoverFrame = null;
      if (model) {
        drawTimelineChart(timelineCanvas, model, profile, currentFrame, null);
        syncTimelineStatusText();
      }
    });

    // Bind frame slider, numeric input, step buttons, play button, jump buttons, keyboard
    if (frameRange) {
      const onRange = () => requestFrame(Number(frameRange.value), true);
      frameRange.addEventListener("input", onRange);
      frameRange.addEventListener("change", onRange);
    }
    if (frameInput) {
      const commitInput = () => {
        requestFrame(Number(frameInput.value), true);
        if (model) frameInput.value = String(currentFrame);
      };
      frameInput.addEventListener("change", commitInput);
      frameInput.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          commitInput();
        }
      });
    }

    rootEl.querySelectorAll("[data-vcomp-step]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const delta = Number(btn.dataset.vcompStep) || 0;
        requestFrame(currentFrame + delta, true);
      });
    });

    if (playToggleBtn) {
      playToggleBtn.addEventListener("click", () => {
        const playing = !oldVideo.paused || !newVideo.paused;
        if (playing) {
          oldVideo.pause();
          newVideo.pause();
          syncPlayButtonState();
          requestFrame(currentFrame, false);
        } else {
          if (model && currentFrame >= model.totalFrames - 1) {
            oldVideo.currentTime = 0;
            newVideo.currentTime = 0;
            currentFrame = 0;
          }
          Promise.all([
            model?.oldHasFrame(currentFrame) !== false ? oldVideo.play().catch(() => {}) : Promise.resolve(),
            model?.newHasFrame(currentFrame) !== false ? newVideo.play().catch(() => {}) : Promise.resolve(),
          ]).then(startPlaybackFollow);
        }
      });
    }

    if (peakDiffBtn) {
      peakDiffBtn.addEventListener("click", () => {
        if (!profile) return;
        if (profile.peakFrame >= 0) {
          requestFrame(profile.peakFrame, true);
          return;
        }
        const segs = collectDiffSegments(profile);
        if (segs.length) requestFrame(segs[0].peakFrame, true);
      });
    }
    if (prevDiffBtn) {
      prevDiffBtn.addEventListener("click", () => {
        const segs = collectDiffSegments(profile);
        if (!segs.length) return;
        for (let i = segs.length - 1; i >= 0; i -= 1) {
          if (segs[i].endFrame < currentFrame - 1) {
            requestFrame(segs[i].peakFrame, true);
            return;
          }
        }
        requestFrame(segs[segs.length - 1].peakFrame, true);
      });
    }
    if (nextDiffBtn) {
      nextDiffBtn.addEventListener("click", () => {
        const segs = collectDiffSegments(profile);
        if (!segs.length) return;
        for (let i = 0; i < segs.length; i += 1) {
          if (segs[i].startFrame > currentFrame + 1) {
            requestFrame(segs[i].peakFrame, true);
            return;
          }
        }
        requestFrame(segs[0].peakFrame, true);
      });
    }

    rootEl.addEventListener("keydown", (event) => {
      const tag = event.target && event.target.tagName ? event.target.tagName.toLowerCase() : "";
      if (tag === "input" && event.target !== frameRange) return;
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        requestFrame(currentFrame - (event.shiftKey ? 10 : 1), true);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        requestFrame(currentFrame + (event.shiftKey ? 10 : 1), true);
      }
    });

    // Follow top media-player user play/pause/seek interactions
    for (const vid of [oldVideo, newVideo]) {
      vid.addEventListener("play", startPlaybackFollow);
      vid.addEventListener("pause", () => {
        syncPlayButtonState();
        if (!programmaticSeek && model && oldVideo.paused && newVideo.paused) {
          requestFrame(model.frameFromTime(vid.currentTime), false);
        }
      });
      vid.addEventListener("seeked", () => {
        if (!programmaticSeek && model && oldVideo.paused && newVideo.paused) {
          const next = model.frameFromTime(vid.currentTime);
          if (next !== currentFrame) requestFrame(next, false);
          else captureCurrentVideoFrames(currentFrame);
        }
      });
    }

    if (typeof ResizeObserver !== "undefined") {
      resizeObserver = new ResizeObserver(() => {
        if (model) drawTimelineChart(timelineCanvas, model, profile, currentFrame, hoverFrame);
      });
      resizeObserver.observe(timelineCanvas);
    }
    if (typeof MutationObserver !== "undefined") {
      themeObserver = new MutationObserver(() => {
        if (model) drawTimelineChart(timelineCanvas, model, profile, currentFrame, hoverFrame);
      });
      themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    }

    // Background progressive timeline error scanner
    function finalizeProfileSummary(prof) {
      let sumChanged = 0;
      let countOverlap = 0;
      let peakChanged = 0;
      let peakMae = 0;
      let peakFrame = -1;
      for (let i = 0; i < prof.sampleFrames.length; i += 1) {
        if (!prof.ready[i] || prof.tailKind[i]) continue;
        countOverlap += 1;
        sumChanged += prof.changedPct[i];
        if (
          prof.changedPct[i] > peakChanged
          || (prof.changedPct[i] === peakChanged && prof.maePct[i] > peakMae)
        ) {
          peakChanged = prof.changedPct[i];
          peakMae = prof.maePct[i];
          peakFrame = prof.sampleFrames[i];
        }
      }
      prof.peakFrame = peakFrame;
      prof.peakChanged = peakChanged;
      prof.peakMae = peakMae;
      prof.avgChanged = countOverlap ? sumChanged / countOverlap : 0;

      if (peakChanged <= 0 && peakMae < 0.02 && !model.hasDurationDiff) {
        statusSummaryText = compareText("timelineIdentical", { samples: prof.doneCount });
      } else {
        const displayPeak = peakFrame >= 0 ? peakFrame : model.overlapFrames;
        const displayPeakPct = peakFrame >= 0 ? peakChanged : 100;
        statusSummaryText = compareText("timelineReady", {
          samples: prof.doneCount,
          avgChanged: formatPct(prof.avgChanged),
          peakFrame: displayPeak,
          peakChanged: formatPct(displayPeakPct),
        });
      }
      syncJumpButtons();
      syncTimelineStatusText();
      drawTimelineChart(timelineCanvas, model, prof, currentFrame, hoverFrame);
    }

    async function runTimelineScan() {
      const cached = timelineErrorCache.get(cacheKey);
      if (cached && cached.totalFrames === model.totalFrames) {
        profile = cached;
        finalizeProfileSummary(profile);
        return;
      }

      const { sampleFrames, order } = buildTwoPassSampleSchedule(model.totalFrames, MAX_TIMELINE_SAMPLES);
      const count = sampleFrames.length;
      profile = {
        totalFrames: model.totalFrames,
        sampleFrames,
        changedPct: new Float32Array(count),
        maePct: new Float32Array(count),
        tailKind: new Array(count).fill(""),
        ready: new Uint8Array(count),
        doneCount: 0,
        complete: false,
        peakFrame: -1,
        peakChanged: 0,
        peakMae: 0,
        avgChanged: 0,
      };

      const scanOld = document.createElement("video");
      const scanNew = document.createElement("video");
      for (const [vid, src] of [[scanOld, oldSrc], [scanNew, newSrc]]) {
        vid.muted = true;
        vid.playsInline = true;
        vid.preload = "auto";
        vid.src = src;
      }
      scannerVideos = [scanOld, scanNew];

      try {
        await Promise.all([
          waitForVideoMetadata(scanOld, signal),
          waitForVideoMetadata(scanNew, signal),
        ]);
        const aspect = Math.max(0.25, (scanNew.videoWidth || scanOld.videoWidth || 16) / Math.max(1, scanNew.videoHeight || scanOld.videoHeight || 9));
        const scanW = TIMELINE_SCAN_WIDTH;
        const scanH = Math.max(36, Math.round(scanW / aspect));
        const scanScratch = document.createElement("canvas");

        let lastPaintAt = 0;
        for (let step = 0; step < order.length; step += 1) {
          if (signal.aborted) return;
          const idx = order[step];
          const frame = sampleFrames[idx];
          const hasOld = model.oldHasFrame(frame);
          const hasNew = model.newHasFrame(frame);

          if (!hasOld || !hasNew) {
            profile.tailKind[idx] = !hasOld ? "new-only" : "old-only";
            profile.changedPct[idx] = 100;
            profile.maePct[idx] = 100;
          } else {
            await Promise.all([
              seekVideoExact(scanOld, model.oldSeekTime(frame), signal),
              seekVideoExact(scanNew, model.newSeekTime(frame), signal),
            ]);
            if (signal.aborted) return;
            const fOld = extractSourceImageData(scanOld, scanW, scanH, scanScratch);
            const fNew = extractSourceImageData(scanNew, scanW, scanH, scanScratch);
            const m = measureFramePairMetrics(fOld, fNew);
            if (m) {
              profile.changedPct[idx] = m.changedPct;
              profile.maePct[idx] = m.maePct;
              if (
                m.changedPct > profile.peakChanged
                || (m.changedPct === profile.peakChanged && m.maePct > profile.peakMae)
              ) {
                profile.peakChanged = m.changedPct;
                profile.peakMae = m.maePct;
                profile.peakFrame = frame;
              }
            }
          }

          profile.ready[idx] = 1;
          profile.doneCount += 1;

          const now = performance.now();
          if (now - lastPaintAt > 90 || step === COARSE_PASS_SAMPLES - 1 || step === order.length - 1) {
            lastPaintAt = now;
            statusSummaryText = compareText("timelineScanning", {
              done: profile.doneCount,
              total: count,
              percent: Math.round((profile.doneCount / count) * 100),
            });
            syncJumpButtons();
            syncTimelineStatusText();
            drawTimelineChart(timelineCanvas, model, profile, currentFrame, hoverFrame);
          }
        }

        profile.complete = true;
        finalizeProfileSummary(profile);
        rememberTimelineProfile(cacheKey, profile);
      } catch (_err) {
        if (!signal.aborted && profile && profile.doneCount > 0) {
          finalizeProfileSummary(profile);
        }
      } finally {
        for (const vid of scannerVideos) {
          try {
            vid.pause();
            vid.removeAttribute("src");
            vid.load();
          } catch (_err) {}
        }
        scannerVideos = [];
      }
    }

    // Bootstrap metadata + initial frame 0 + background timeline scan
    (async () => {
      try {
        const [oldMeta, newMeta] = await Promise.all([
          probeMp4VideoTrack(oldSrc, signal),
          probeMp4VideoTrack(newSrc, signal),
          waitForVideoMetadata(oldVideo, signal),
          waitForVideoMetadata(newVideo, signal),
        ]);
        if (signal.aborted || !rootEl.isConnected) return;

        model = buildTimelineModel(oldMeta, newMeta, oldVideo, newVideo);
        if (tailLegend) tailLegend.hidden = !model.hasDurationDiff;
        if (metaBadge) {
          metaBadge.textContent = model.oldFrames === model.newFrames
            ? compareText("frameMetaSame", {
                fps: formatFpsLabel(model.fps),
                frames: formatNumber(model.totalFrames),
                duration: formatPreciseTime(model.maxDuration),
              })
            : compareText("frameMetaDiff", {
                fps: formatFpsLabel(model.fps),
                oldFrames: formatNumber(model.oldFrames),
                oldDuration: formatPreciseTime(model.oldDuration),
                newFrames: formatNumber(model.newFrames),
                newDuration: formatPreciseTime(model.newDuration),
              });
        }

        syncFrameControls();
        requestFrame(0, false);
        runTimelineScan();
      } catch (_err) {
        if (!signal.aborted && rootEl.isConnected) {
          stage.setError(compareText("diffUnavailable"));
        }
      }
    })();
  }

  // ---- Public Integration API on window.WebUI.updatesMediaCompare ----

  function disposeActiveMediaComparisons() {
    for (const fn of Array.from(activeCleanups)) {
      try { fn(); } catch (_err) {}
    }
    activeCleanups.clear();
  }

  function initMediaComparisonModules(root) {
    if (!root) return;
    root.querySelectorAll(".updates-video-comparison-root").forEach((el) => {
      if (el.dataset.vcompInitialized === "1") return;
      el.dataset.vcompInitialized = "1";
      initModifiedVideoRoot(el);
    });
    root.querySelectorAll(".updates-vcomp-panel[data-vcomp-kind='image']").forEach((el) => {
      if (el.dataset.vcompInitialized === "1") return;
      el.dataset.vcompInitialized = "1";
      initModifiedImagePanel(el);
    });
  }

  window.WebUI.updatesMediaCompare = {
    modifiedVideoComparisonHtml,
    modifiedImageWorkbenchHtml,
    initMediaComparisonModules,
    disposeActiveMediaComparisons,
    // Exposed for deterministic unit testing
    _internal: {
      parseMp4MoovBuffer,
      buildTimelineModel,
      buildTwoPassSampleSchedule,
      measureFramePairMetrics,
      buildHeatmapImageData,
      collectDiffSegments,
    },
  };
})();
