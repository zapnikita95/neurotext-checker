(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const state = { rules: [], findings: [], text: "" };

  const source = $("#source-text");
  const analyzeButton = $("#analyze");
  const checkerStatus = $("#checker-status");
  const rulesStatus = $("#rules-status");

  const percent = (value) => {
    const number = Number(value ?? 0);
    // API percentages are already on the 0..100 scale: 1 means 1%, not 100%.
    return Number.isFinite(number) ? Math.max(0, Math.min(100, Math.round(number))) : 0;
  };

  const request = async (url, options = {}) => {
    const token = $("#api-token")?.value.trim();
    const response = await fetch(url, {
      ...options,
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(options.headers || {}) },
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || data.error || `Ошибка ${response.status}`);
    return data;
  };

  const getFindings = (payload) => (payload.findings || payload.matches || payload.issues || []).map((item, index) => ({
    id: item.id ?? index,
    fragment: item.fragment ?? item.text ?? item.match ?? "",
    reason: item.explanation ?? item.reason ?? item.message ?? item.description ?? "Сработало редакционное правило.",
    suggestion: item.suggestion ?? item.replacement ?? item.fix ?? "Переформулируйте фрагмент конкретнее.",
    start: Number.isInteger(item.start) ? item.start : (Number.isInteger(item.start_offset) ? item.start_offset : null),
    end: Number.isInteger(item.end) ? item.end : (Number.isInteger(item.end_offset) ? item.end_offset : null),
  }));

  const getRules = (payload) => {
    const sourceRules = Array.isArray(payload)
      ? payload
      : payload.rules || [
        ...(payload.builtin || []).map((rule) => ({ ...rule, builtin: true })),
        ...(payload.custom || []).map((rule) => ({ ...rule, builtin: false })),
      ];
    return sourceRules.map((rule, index) => ({
    id: rule.id ?? `rule-${index}`,
    category: rule.category ?? rule.name ?? rule.title ?? "Без категории",
    pattern: rule.pattern ?? rule.phrase ?? "",
    weight: Number(rule.weight ?? 1),
    explanation: rule.explanation ?? rule.reason ?? rule.description ?? "",
    suggestion: rule.suggestion ?? rule.replacement ?? "",
    enabled: rule.enabled !== false,
    builtin: Boolean(rule.builtin ?? rule.is_builtin ?? rule.readonly ?? rule.read_only),
    }));
  };

  const setTab = (name) => {
    $$(".tab").forEach((button) => {
      const active = button.dataset.tab === name;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-selected", String(active));
    });
    $$(".view").forEach((view) => {
      const active = view.id === name;
      view.hidden = !active;
      view.classList.toggle("is-active", active);
    });
    if (name === "rules") loadRules();
    history.replaceState(null, "", `#${name}`);
  };

  $$(".tab").forEach((button) => button.addEventListener("click", () => setTab(button.dataset.tab)));

  source.addEventListener("input", () => {
    $("#char-count").textContent = `${source.value.length.toLocaleString("ru-RU")} знаков`;
  });

  $("#clear-text").addEventListener("click", () => {
    source.value = "";
    source.dispatchEvent(new Event("input"));
    source.focus();
  });

  const renderFindings = (findings) => {
    const host = $("#findings");
    host.replaceChildren();
    if (!findings.length) {
      const message = document.createElement("div");
      message.className = "no-findings";
      message.textContent = "По активным правилам ничего не найдено. Это не подтверждение качества текста: проверьте смысл и источники.";
      host.append(message);
      return;
    }
    findings.forEach((finding, index) => {
      const card = $("#finding-template").content.firstElementChild.cloneNode(true);
      card.dataset.finding = String(index);
      $(".finding-index", card).textContent = String(index + 1).padStart(2, "0");
      $(".finding-fragment", card).textContent = `«${finding.fragment}»`;
      $(".finding-reason", card).textContent = finding.reason;
      $(".finding-suggestion", card).textContent = finding.suggestion;
      const trigger = $(".finding-trigger", card);
      trigger.setAttribute("aria-expanded", "false");
      trigger.addEventListener("click", () => {
        const open = card.classList.toggle("is-open");
        trigger.setAttribute("aria-expanded", String(open));
      });
      host.append(card);
    });
  };

  const locateFindings = (text, findings) => {
    // Python reports Unicode code-point offsets; JavaScript slices UTF-16.
    const offsets = [0];
    let utf16 = 0;
    for (const character of text) {
      utf16 += character.length;
      offsets.push(utf16);
    }
    let cursor = 0;
    return findings.map((finding) => {
      if (finding.start !== null && finding.end !== null && finding.start >= 0 && finding.end > finding.start && finding.end < offsets.length) {
        const start = offsets[finding.start];
        const end = offsets[finding.end];
        if (text.slice(start, end).replace(/\s+/gu, " ").trim() === finding.fragment.replace(/\s+/gu, " ").trim()) {
          return { ...finding, start, end };
        }
      }
      const start = finding.fragment ? text.indexOf(finding.fragment, cursor) : -1;
      if (start < 0) return { ...finding, start: null, end: null };
      cursor = start + finding.fragment.length;
      return { ...finding, start, end: cursor };
    });
  };

  const renderHighlightedText = (text, findings) => {
    const host = $("#highlighted-text");
    host.replaceChildren();
    const ranges = findings
      .map((finding, index) => ({ ...finding, index }))
      .filter((finding) => finding.start !== null && finding.end !== null && finding.start >= 0 && finding.end <= text.length)
      .sort((a, b) => a.start - b.start || b.end - a.end);
    let cursor = 0;
    ranges.forEach((finding) => {
      if (finding.start < cursor) return;
      host.append(document.createTextNode(text.slice(cursor, finding.start)));
      const mark = document.createElement("mark");
      mark.tabIndex = 0;
      mark.textContent = text.slice(finding.start, finding.end);
      mark.title = finding.reason;
      mark.setAttribute("aria-label", `${mark.textContent}: ${finding.reason}`);
      const reveal = () => {
        const card = $(`[data-finding="${finding.index}"]`);
        if (!card) return;
        card.classList.add("is-open");
        $(".finding-trigger", card).setAttribute("aria-expanded", "true");
        card.scrollIntoView({ behavior: "smooth", block: "center" });
      };
      mark.addEventListener("click", reveal);
      mark.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") { event.preventDefault(); reveal(); }
      });
      host.append(mark);
      cursor = finding.end;
    });
    host.append(document.createTextNode(text.slice(cursor)));
  };

  const analyze = async () => {
    const text = source.value.trim();
    checkerStatus.textContent = "";
    if (!text) {
      checkerStatus.textContent = "Вставьте текст, который нужно проверить.";
      source.focus();
      return;
    }
    analyzeButton.disabled = true;
    analyzeButton.classList.add("is-loading");
    $(".button-label", analyzeButton).textContent = "Проверяем…";
    try {
      const kind = $("input[name='kind']:checked")?.value || "article";
      const data = await request("/api/analyze", { method: "POST", body: JSON.stringify({ text, kind }) });
      const risk = percent(data.risk_percent ?? data.riskPercent ?? data.risk ?? data.score);
      const coverage = percent(data.coverage_percent ?? data.coveragePercent ?? data.coverage);
      state.text = text;
      state.findings = locateFindings(text, getFindings(data));
      $("#risk-value").textContent = `${risk}%`;
      $("#coverage-value").textContent = `${coverage}%`;
      $("#risk-meter").style.width = `${risk}%`;
      $("#coverage-meter").style.width = `${coverage}%`;
      $("#finding-count").textContent = state.findings.length;
      $("#empty-result").hidden = true;
      $("#analysis-result").hidden = false;
      const briefing = data.stranger_briefing;
      const box = $("#briefing-box");
      if (briefing && briefing.answer) {
        box.hidden = false;
        box.dataset.verdict = briefing.verdict || "";
        $("#briefing-kind-label").textContent = briefing.kind === "presentation" ? "Понятность слайдов" : "Понятность лендинга";
        $("#briefing-question").textContent = briefing.question || "Поймёт ли незнакомый с системой человек, о чём тут?";
        $("#briefing-verdict").textContent = ({ "да": "Да", "нет": "Нет", "слабо": "Слабо" }[briefing.verdict] || briefing.verdict || "");
        $("#briefing-answer").textContent = briefing.answer;
      } else {
        box.hidden = true;
        box.dataset.verdict = "";
      }
      renderFindings(state.findings);
      renderHighlightedText(text, state.findings);
      $("#highlight-section").hidden = false;
      checkerStatus.textContent = state.findings.length ? `Нужна редакторская проверка: ${state.findings.length} замечаний, даже при низком индексе.` : "Срабатываний нет. Автоматическая проверка не разрешает публикацию.";
    } catch (error) {
      checkerStatus.textContent = `Не удалось проверить текст: ${error.message}`;
    } finally {
      analyzeButton.disabled = false;
      analyzeButton.classList.remove("is-loading");
      $(".button-label", analyzeButton).textContent = "Проверить текст";
    }
  };

  analyzeButton.addEventListener("click", analyze);
  source.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") analyze();
  });

  const renderRules = () => {
    const host = $("#rule-list");
    host.replaceChildren();
    const enabledCount = state.rules.filter((rule) => rule.enabled).length;
    $("#rule-summary").textContent = `${state.rules.length} правил · ${enabledCount} включено`;
    if (!state.rules.length) {
      const empty = document.createElement("div");
      empty.className = "rule-empty";
      empty.textContent = "Правил пока нет. Добавьте первое выше.";
      host.append(empty);
      return;
    }
    state.rules.forEach((rule) => {
      const card = $("#rule-template").content.firstElementChild.cloneNode(true);
      card.classList.toggle("is-disabled", !rule.enabled);
      card.classList.toggle("is-builtin", rule.builtin);
      $(".rule-name", card).textContent = rule.category;
      $(".rule-kind", card).textContent = rule.builtin ? `Встроенное · вес ${rule.weight}` : `Своё · вес ${rule.weight}`;
      $(".rule-pattern", card).textContent = rule.pattern;
      $(".rule-reason", card).textContent = rule.explanation || rule.suggestion || "Без пояснения";
      const toggle = $(".rule-enabled", card);
      toggle.checked = rule.enabled;
      toggle.disabled = rule.builtin;
      toggle.setAttribute("aria-label", `${rule.enabled ? "Выключить" : "Включить"} правило «${rule.category}»`);
      toggle.addEventListener("change", () => updateRule(rule.id, { enabled: toggle.checked }));
      const editButton = $(".edit-rule", card);
      const deleteButton = $(".delete-rule", card);
      editButton.disabled = rule.builtin;
      deleteButton.disabled = rule.builtin;
      if (!rule.builtin) {
        editButton.addEventListener("click", () => beginEdit(rule));
        deleteButton.addEventListener("click", () => deleteRule(rule));
      }
      host.append(card);
    });
  };

  const loadRules = async () => {
    rulesStatus.textContent = "";
    try {
      const data = await request("/api/rules");
      state.rules = getRules(data);
      if (data.mutable === false) {
        $("#rule-form").hidden = true;
        $("#form-title").textContent = "Изменение правил отключено в облачном API";
      }
      renderRules();
    } catch (error) {
      $("#rule-summary").textContent = "Не удалось загрузить";
      rulesStatus.textContent = `Ошибка загрузки правил: ${error.message}`;
    }
  };

  const saveRules = async (nextRules, successMessage) => {
    rulesStatus.textContent = "Сохраняем…";
    const customRules = nextRules.filter((rule) => !rule.builtin).map(({ builtin, ...rule }) => rule);
    const data = await request("/api/rules", { method: "PUT", body: JSON.stringify({ rules: customRules }) });
    state.rules = getRules(data).length ? getRules(data) : nextRules;
    renderRules();
    rulesStatus.textContent = successMessage;
  };

  const updateRule = async (id, changes) => {
    const previous = state.rules;
    const next = previous.map((rule) => rule.id === id ? { ...rule, ...changes } : rule);
    state.rules = next;
    renderRules();
    try {
      await saveRules(next, "Правило обновлено.");
    } catch (error) {
      state.rules = previous;
      renderRules();
      rulesStatus.textContent = `Не удалось обновить правило: ${error.message}`;
    }
  };

  const resetForm = () => {
    $("#rule-form").reset();
    $("#rule-id").value = "";
    $("#form-title").textContent = "Новое правило";
    $("#save-rule-label").textContent = "Добавить правило";
    $("#cancel-edit").hidden = true;
  };

  const beginEdit = (rule) => {
    $("#rule-id").value = rule.id;
    $("#rule-category").value = rule.category;
    $("#rule-pattern").value = rule.pattern;
    $("#rule-weight").value = rule.weight;
    $("#rule-explanation").value = rule.explanation;
    $("#rule-suggestion").value = rule.suggestion;
    $("#form-title").textContent = "Редактирование правила";
    $("#save-rule-label").textContent = "Сохранить изменения";
    $("#cancel-edit").hidden = false;
    $("#rule-category").focus();
    $("#rule-form").scrollIntoView({ behavior: "smooth", block: "center" });
  };

  $("#cancel-edit").addEventListener("click", resetForm);
  $("#reload-rules").addEventListener("click", loadRules);

  $("#rule-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const id = $("#rule-id").value;
    const rule = {
      id: id || (globalThis.crypto?.randomUUID?.() ?? `custom-${Date.now()}`),
      category: $("#rule-category").value.trim(),
      pattern: $("#rule-pattern").value.trim(),
      weight: Number($("#rule-weight").value),
      explanation: $("#rule-explanation").value.trim(),
      suggestion: $("#rule-suggestion").value.trim(),
      enabled: true,
      builtin: false,
    };
    const next = id ? state.rules.map((current) => String(current.id) === id ? rule : current) : [...state.rules, rule];
    try {
      await saveRules(next, id ? "Изменения сохранены." : "Правило добавлено.");
      resetForm();
    } catch (error) {
      rulesStatus.textContent = `Не удалось сохранить правило: ${error.message}`;
    }
  });

  const deleteRule = async (rule) => {
    if (!window.confirm(`Удалить правило «${rule.category}»?`)) return;
    const previous = state.rules;
    const next = previous.filter((item) => item.id !== rule.id);
    state.rules = next;
    renderRules();
    try {
      await saveRules(next, "Правило удалено.");
      if ($("#rule-id").value === String(rule.id)) resetForm();
    } catch (error) {
      state.rules = previous;
      renderRules();
      rulesStatus.textContent = `Не удалось удалить правило: ${error.message}`;
    }
  };

  const initialTab = location.hash === "#rules" ? "rules" : "checker";
  setTab(initialTab);
})();
