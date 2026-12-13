// These are separate conditional paths. A response reaching selection does
// not imply that selection, queueing, or a speech-channel lookup succeeded.
(() => {
  "use strict";

  function response(policy, proof, input) {
    if (proof?.status !== "validated" || !Number.isInteger(policy.invalidStates)
        || !Number.isFinite(policy.probability) || !Number.isInteger(policy.voLimitType)
        || !Number.isFinite(policy.cdTime)) return null;
    const steps = [];
    const check = (reason, pass) => {
      steps.push({ reason, pass, code: proof.reasons[reason] });
      return pass;
    };
    if (!check("STATE_CHECK_FAILED", !(policy.invalidStates & input.state))) return steps;
    if (policy.probability < proof.probabilityBypass && !check("RANDOM_FAILED", input.dice)) return steps;
    if (policy.voLimitType === proof.band && !check("BAND_LIMIT_FAILED", input.remaining > 0)) return steps;
    check("COOL_DOWN_FAILED", input.elapsed >= policy.cdTime);
    return steps;
  }

  function channel(policy, proof, input) {
    const gate = proof?.channel;
    if (gate?.status !== "validated" || !Number.isInteger(policy.priority)
        || !Number.isInteger(policy.interruptType) || typeof policy.samePriorityInterrupt !== "boolean") return null;
    const route = ["_HandleSpeakChannelStatus"];
    const end = (result, reason) => ({ route: [...route, result], reason, result });
    if (input.status === "Idle") {
      route.push("_HandleChannelCdTime");
      if (proof.idle?.status !== "validated" || !Number.isFinite(input.channelCd)
          || !Number.isFinite(policy.cdTime)) return null;
      if (input.channelElapsed >= input.channelCd) {
        route.push("_HandleVoiceCdTime");
        if (policy.cdTime < 0 || !input.history || input.voiceElapsed >= policy.cdTime) {
          return end("_PlayVoice", "clear");
        }
      }
    } else if (!["Speaking", "InChat"].includes(input.status)) {
      return end("_DiscardVoice", "status");
    }
    route.push("_HandleInterrupt");
    if (policy.interruptType !== gate.interruptable &&
        (input.activeType !== gate.abandoned || policy.interruptType === gate.abandoned)) {
      return end("_DiscardVoice", "interrupt");
    }
    route.push("_HandlePriority");
    if (policy.priority < input.activePriority) return end("_DiscardVoice", "lower");
    if (policy.priority === input.activePriority && !policy.samePriorityInterrupt) return end("_DiscardVoice", "tie");
    route.push("StopVoice");
    return end("_PlayVoice", policy.priority === input.activePriority ? "tieWin" : "higher");
  }

  window.WebUI.voiceChecks = { response, channel };

  window.WebUI.createVoiceChecks = ({ tr, node, field, time, percent }) => {
    function select(label, options, initial) {
      const control = node("select");
      for (const [value, text] of options) control.append(new Option(text, String(value)));
      if (initial != null) control.value = String(initial);
      return labelled(label, control);
    }

    function number(label, initial, integer = false) {
      const control = node("input");
      control.type = "number";
      control.step = integer ? "1" : "any";
      if (!integer) control.min = "0";
      control.required = true;
      control.value = String(initial);
      return labelled(label, control);
    }

    function labelled(label, control) {
      const box = node("label", "audio-check-input");
      box.append(node("span", "", label), control);
      return { box, control, value: () => control.value, num: () => Number(control.value) };
    }

    function controls(parent, inputs, update) {
      const grid = node("div", "audio-check-fields");
      grid.append(...inputs.map(input => input.box));
      const result = node("div", "audio-check-result");
      result.setAttribute("aria-live", "polite");
      function refresh() {
        result.replaceChildren();
        update(result);
        if (inputs.some(({ box, control }) => !box.hidden && !control.validity.valid)) {
          result.replaceChildren(node("span", "", tr("Enter a valid value for each field.", "请填写有效数值。")));
        }
      }
      grid.addEventListener("input", refresh);
      grid.addEventListener("change", refresh);
      parent.append(grid, result);
      refresh();
    }

    function responseForm(parent, policy, proof, fields) {
      const stateNames = Object.entries(fields.invalidStates?.values || {}).filter(([key]) => {
        const value = Number(key);
        return value > 0 && !(value & (value - 1));
      });
      const states = [[0, tr("No flags", "无状态标记")], ...stateNames];
      const state = select(tr("Game state", "游戏状态"), states, 0);
      const dice = select(tr("Dice outcome", "随机判定结果") + " · " + percent(policy.probability),
        [["pass", tr("Pass", "通过")], ["fail", tr("Fail", "失败")]]);
      const remaining = number(tr("Band slots left", "剩余并发数"), policy.bandLimitCount, true);
      const elapsed = number(tr("Since trigger (s)", "距上次触发（秒）"), Math.max(0, policy.cdTime));
      const inputs = [state];
      if (policy.probability < proof.probabilityBypass) inputs.push(dice);
      if (policy.voLimitType === proof.band) inputs.push(remaining);
      inputs.push(elapsed);

      parent.append(node("h4", "", tr("Response checks", "响应判定")));
      const labels = {
        STATE_CHECK_FAILED: tr("State", "状态"),
        RANDOM_FAILED: tr("Dice", "随机"),
        BAND_LIMIT_FAILED: tr("Band", "并发"),
        COOL_DOWN_FAILED: tr("Cooldown", "冷却"),
      };
      controls(parent, inputs, result => {
        const steps = response(policy, proof, {
          state: state.num(), dice: dice.value() === "pass", remaining: remaining.num(), elapsed: elapsed.num(),
        });
        if (!steps) return;
        const last = steps.at(-1);
        const chain = node("div", "audio-check-chain");
        for (const step of steps) {
          chain.append(node("span", step.pass ? "passed" : "blocked", (step.pass ? "✓ " : "× ") + labels[step.reason]));
        }
        result.append(chain);
        if (last.pass) result.append(node("strong", "", tr("Continue to line selection", "进入台词选择") + " · _HandleSelection"));
        else {
          result.append(node("strong", "", last.reason + " (" + last.code + ")"));
          if (last.reason === "COOL_DOWN_FAILED") {
            result.append(node("span", "", tr("Time remaining ", "剩余时间 ") + time(policy.cdTime - elapsed.num())));
          }
        }
      });
    }

    function channelForm(parent, raw, pinned, proof, fields, records) {
      const p = raw.policy;
      const preset = pinned && pinned !== raw && !pinned.responses.some(slot => slot.variants) ? pinned : null;
      const active = preset?.policy || p;
      const idle = proof.idle?.status === "validated" && Number.isFinite(raw.channelCd);
      const status = select(tr("Channel state", "频道状态"),
        Object.values(proof.channel.states).filter(s => s !== "Idle" || idle).map(s => [s, s]),
        preset || !idle ? "Speaking" : "Idle");
      const priority = number(tr("Current priority", "当前优先级"), active.priority, true);
      const mode = select(tr("Current interruption type", "当前打断类型"),
        Object.keys(fields.interruptType.values).map(v => [v, field("interruptType", Number(v))]), active.interruptType);
      const channelElapsed = number(tr("Since channel play (s)", "距频道播放（秒）"), Math.max(0, raw.channelCd));
      const history = select(tr("Voice ID history", "语音 ID 历史"),
        [["none", tr("No previous entry", "无记录")], ["known", tr("Previous entry", "有记录")]]);
      const voiceElapsed = number(tr("Since this voice (s)", "距该语音播放（秒）"), Math.max(0, p.cdTime));
      // Treat another row as a hypothetical current channel snapshot.
      // Do not infer that the two triggers ever co-occurred.
      const examples = records.filter(row => row.speaker === raw.speaker && row.policy
        && Number.isInteger(row.policy.priority) && Number.isInteger(row.policy.interruptType)
        && !row.responses.some(slot => slot.variants));
      if (preset && !examples.includes(preset)) examples.unshift(preset);
      const current = select(tr("Current voice preset", "当前语音预设"),
        [["", tr("Custom values", "自定义数值")]], "");
      const buckets = new Map();
      for (const row of examples) {
        const outcome = channel(p, proof, {
          status: "Speaking", activeType: row.policy.interruptType, activePriority: row.policy.priority,
        });
        if (!outcome) continue;
        const title = outcome.result === "_PlayVoice" ? tr("Incoming wins", "新语音优先") :
          outcome.reason === "interrupt" ? tr("Blocked before priority", "未进入优先级比较") :
          tr("Blocked on priority", "优先级判定未通过");
        if (!buckets.has(title)) buckets.set(title, []);
        const name = (row === preset ? tr("Pinned · ", "已固定 · ") + row.speaker + " / " : "")
          + row.trigger + " · P" + row.policy.priority + " · " + field("interruptType", row.policy.interruptType)
          + " · " + row.sentenceTypes.join("/");
        buckets.get(title).push(new Option(name, row.id));
      }
      for (const [title, options] of buckets) {
        const group = node("optgroup");
        group.label = title + " (" + options.length + ")";
        group.append(...options);
        current.control.append(group);
      }
      current.control.value = (preset || raw).id;
      current.box.classList.add("audio-check-preset");
      function applyPreset() {
        const selected = examples.find(row => row.id === current.value());
        if (!selected) return;
        status.control.value = "Speaking";
        priority.control.value = String(selected.policy.priority);
        mode.control.value = String(selected.policy.interruptType);
      }
      current.control.addEventListener("input", applyPreset);
      current.control.addEventListener("change", applyPreset);
      for (const item of [priority, mode]) {
        item.control.addEventListener("input", () => { current.control.value = ""; });
      }
      const descriptions = {
        clear: tr("Channel and voice cooldowns allow the call.", "频道与语音冷却允许调用。"),
        status: tr("This channel state discards the request.", "此频道状态会丢弃请求。"),
        interrupt: tr("Interruption is blocked before comparing priorities.", "打断判定未通过，未比较优先级。"),
        lower: tr("Incoming priority is lower.", "新语音优先级较低。"),
        tie: tr("Equal priority. The incoming voice cannot break the tie.", "优先级相同，新语音不能同级打断。"),
        tieWin: tr("Equal priority. The incoming voice can break the tie.", "优先级相同，新语音允许同级打断。"),
        higher: tr("Incoming priority is higher.", "新语音优先级较高。"),
      };
      parent.append(node("h4", "", tr("Speech channel", "语音频道")));
      const incoming = [tr("Incoming", "新语音"), "P" + p.priority, field("interruptType", p.interruptType),
        p.samePriorityInterrupt ? tr("Wins ties", "允许同级打断") : tr("Loses ties", "禁止同级打断")];
      parent.append(node("p", "audio-detail-note", incoming.join(" · ")));
      parent.append(node("p", "audio-detail-note", tr(
        "Choose a preset to test a speaking channel. Groups show how the incoming voice fares against this speaker’s other triggers and any pinned trigger.",
        "选择预设以测试说话中的频道。分组展示新语音与该说话人的其他触发及已固定触发的判定结果。")));
      const inputs = [current, status, channelElapsed, history, voiceElapsed, priority, mode];
      controls(parent, inputs, result => {
        const input = {
          status: status.value(), activePriority: priority.num(), activeType: mode.num(),
          channelElapsed: channelElapsed.num(), channelCd: raw.channelCd,
          history: history.value() === "known", voiceElapsed: voiceElapsed.num(),
        };
        const outcome = channel(p, proof, input);
        const testsVoice = outcome?.route.includes("_HandleVoiceCdTime");
        channelElapsed.box.hidden = input.status !== "Idle";
        history.box.hidden = !testsVoice || p.cdTime < 0;
        voiceElapsed.box.hidden = history.box.hidden || !input.history;
        priority.box.hidden = mode.box.hidden = !outcome?.route.includes("_HandleInterrupt");
        if (!outcome) return;
        if (input.status === "Idle" && !mode.box.hidden) {
          result.append(node("span", "", testsVoice
            ? tr("Voice cooldown routes to interruption.", "语音冷却中，进入打断判定。")
            : tr("Channel cooldown routes to interruption.", "频道冷却中，进入打断判定。")));
        }
        result.append(node("strong", "", descriptions[outcome.reason]),
          node("div", "audio-voice-path", outcome.route.join(" → ")));
      });
    }

    return (raw, pinned, routes, fields, records) => {
      const proof = routes?.admission;
      if (!proof || raw.responses.some(slot => slot.variants) || !Object.keys(raw.policy).length) return null;
      const showResponse = proof.response?.status === "validated" && fields.invalidStates;
      const showChannel = proof.channel?.status === "validated" && fields.interruptType;
      if (!showResponse && !showChannel) return null;
      const box = node("details", "audio-voice-extra audio-checks");
      box.append(node("summary", "", tr("Test voice rules", "测试语音判定")));
      box.append(node("p", "audio-detail-note", tr(
        "Try hypothetical inputs for two independent native handlers. Channel checks assume this voice reached that channel. Selection, queueing and actual playback are unknown.",
        "可修改假设值，分别测试两个原生处理流程。频道判定假设语音已到达该频道。实际选择、入队与播放情况未知。")));
      if (showResponse) responseForm(box, raw.policy, proof.response, fields);
      if (showChannel) channelForm(box, raw, pinned, proof, fields, records);
      return box;
    };
  };
})();
