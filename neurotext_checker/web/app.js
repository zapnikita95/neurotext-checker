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
      const editorialBox = $("#editorial-review-box");
      const editorialHost = $("#editorial-review-result");
      editorialHost.replaceChildren();
      editorialBox.hidden = !data.editorial_review;
      editorialBox.open = kind === "case_study" || kind === "publication";
      if (data.editorial_review) renderEditorial(editorialHost, data.editorial_review);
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

  const qualityResult = $("#quality-result");
  const qualityStatus = $("#quality-status");
  const qualityMode = $("#quality-mode");
  const qualityButton = $("#quality-run");
  let lastQualityReport = null;

  const lines = (selector) => $(selector).value.split(/\r?\n/).map(x => x.trim()).filter(Boolean);
  const value = (selector) => $(selector).value.trim();
  const node = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  const add = (host, tag, text, cls) => { const el = node(tag, text, cls); host.append(el); return el; };
  const metric = (host, label, amount) => { const item = add(host, "div", undefined, "quality-metric"); add(item,"strong",String(amount)); add(item,"span",label); };
  const section = (host, title) => { const el=add(host,"section",undefined,"quality-section"); add(el,"h3",title); return el; };
  const fragment = (host, span) => { if (span?.fragment) add(host,"blockquote",span.fragment,"quality-evidence"); };
  const card = (host, title, detail) => { const el=add(host,"article",undefined,"quality-card"); add(el,"h4",title); if(detail) add(el,"p",detail); return el; };
  const labels = { exact_evidence:"Прямая опора", candidate_evidence:"Возможная опора", not_located:"Текстовой опоры не найдено", potential_conflict:"Возможное противоречие",
    retained:"Сохранено", preserved:"Сохранено", missing_from_original:"Нет в исходнике", missing_from_revised:"Нет в правке", count_changed:"Изменилось число повторений", missing:"Не найдено", changed:"Изменено", added:"Добавлено", removed:"Удалено", rewritten:"Изменено", unchanged:"Без изменений" };
  const statusLabel = (status) => labels[status] || status || "Требует проверки";

  const editorialLabels = { needs_review:"Есть вопрос к фрагменту", candidate_evidence:"Найдена возможная опора", manual_review:"Нужна редакторская оценка", not_applicable:"Нет явного сигнала к проверке" };
  const renderEditorial = (host, review) => {
    const metrics=add(host,"div",undefined,"quality-metrics");
    metric(metrics,"Критерии с вопросами",review.summary.criteria_needing_review);
    if(review.case_profile) metric(metrics,"Этапы кейса без явной опоры",review.summary.case_stages_needing_review);
    const panel=section(host,"10 принципов смысловой редакторской проверки");
    for(const check of review.criteria){
      const el=card(panel,check.label,editorialLabels[check.status] || check.status);
      add(el,"p",check.question);
      for(const issue of check.issues||[]){fragment(el,issue);add(el,"p",issue.question,"meta");}
      for(const span of (check.evidence||[]).slice(0,2)){add(el,"small","Возможная текстовая опора","meta");fragment(el,span);}
      add(el,"p",check.suggestion,"meta");
    }
    if(review.case_profile){
      const stage=section(host,"Структура кейса");
      for(const check of review.case_profile){const el=card(stage,check.label,editorialLabels[check.status]||check.status);add(el,"p",check.question);for(const span of (check.evidence||[]).slice(0,2)) fragment(el,span);}
    }
    add(host,"p",review.limitations,"meta");
  };

  const renderAudience = (report) => {
    add(qualityResult,"h2",report.status === "needs_review" ? "Есть вопросы к понятности" : "Есть текстовая опора для проверки");
    const metrics=add(qualityResult,"div",undefined,"quality-metrics");
    metric(metrics,"Пробелы",report.summary.gap_count); metric(metrics,"Мысли без точной опоры",report.summary.unresolved_expectations); metric(metrics,"Стилевой риск",`${report.style_risk_percent}%`);
    if(report.stranger_briefing){ const panel=section(qualityResult,"Понятность первого экрана"); add(panel,"p",report.stranger_briefing.answer); }
    if(report.expectations.length){const panel=section(qualityResult,"Ожидаемые мысли и цель"); for(const item of report.expectations){const el=card(panel,item.expected,statusLabel(item.status)); fragment(el,item.evidence);}}
    if(report.gaps.length){const panel=section(qualityResult,"Что требует пояснения"); for(const gap of report.gaps){const el=card(panel,gap.fragment,gap.explanation); add(el,"p",gap.suggestion,"meta");}}
    const panel=section(qualityResult,"Вопросы читателя"); for(const check of report.checks){const el=card(panel,check.question,statusLabel(check.status)); for(const span of check.evidence||[]) fragment(el,span);}
    if(report.editorial_review) renderEditorial(qualityResult, report.editorial_review);
    add(qualityResult,"p","Выводы основаны на найденных фрагментах. Понимание смысла оценивает читатель.","meta");
  };

  const renderCompare = (report) => {
    add(qualityResult,"h2",report.review_required ? "Есть изменения для проверки" : "Не найдено защищённых потерь");
    const metrics=add(qualityResult,"div",undefined,"quality-metrics");
    metric(metrics,"Изменения деталей",report.literal_changes.length); metric(metrics,"Изменения утверждений",report.claim_changes.length);
    const protectedItems=[...report.protected_phrases,...report.required_claims];
    if(protectedItems.length){const panel=section(qualityResult,"Защищённые сведения"); for(const item of protectedItems){const el=card(panel,item.value,statusLabel(item.status)); for(const span of (item.revised_spans||[]).slice(0,2)) fragment(el,span);}}
    if(report.literal_changes.length){const panel=section(qualityResult,"Факты, числа и ссылки"); for(const item of report.literal_changes.slice(0,50)){const categories={number:"Число",quantity:"Величина",url:"Ссылка",quote:"Цитата",identifier:"Идентификатор",polarity:"Отрицание"};const el=card(panel,item.value,`${categories[item.category]||item.category} · ${statusLabel(item.change)}`); if(item.original_spans?.length){add(el,"strong","До"); for(const span of item.original_spans.slice(0,2)) fragment(el,span);} if(item.revised_spans?.length){add(el,"strong","После"); for(const span of item.revised_spans.slice(0,2)) fragment(el,span);}}}
    if(report.claim_changes.length){const panel=section(qualityResult,"Изменившиеся утверждения"); for(const item of report.claim_changes.slice(0,50)){const el=card(panel,statusLabel(item.change)); if(item.original_spans?.length){add(el,"strong","До"); for(const span of item.original_spans) fragment(el,span);} if(item.revised_spans?.length){add(el,"strong","После"); for(const span of item.revised_spans) fragment(el,span);}}}
    if(report.literal_changes.length>50||report.claim_changes.length>50) add(qualityResult,"p","Показаны первые 50 записей каждого типа. Полный список в JSON.","meta");
    add(qualityResult,"p","Сравнение показывает изменения. Достоверность сведений и смысловую эквивалентность нужно проверить.","meta");
  };

  const renderCorpus = (report) => {
    add(qualityResult,"h2","Ошибки в коллекции"); const metrics=add(qualityResult,"div",undefined,"quality-metrics");
    metric(metrics,"Документы",report.aggregate.document_count); metric(metrics,"Документы с замечаниями",report.aggregate.affected_documents); metric(metrics,"Замечания на 1000 слов",report.aggregate.findings_per_1000_words ?? "—");
    const frequency=section(qualityResult,"Частые правила");
    for(const entry of report.rule_frequencies.slice(0,30)){const el=card(frequency,entry.rule_id||entry.id,`${entry.occurrences} замеч. · ${entry.affected_documents} док.`); for(const span of (entry.representative_spans||[]).slice(0,2)){add(el,"small",span.document_id,"meta"); fragment(el,span);}}
    if(!report.rule_frequencies.length) add(frequency,"p","Срабатываний нет.","meta");
    const repeats=section(qualityResult,"Повторяющиеся шаблоны"); for(const item of report.repeated_templates.slice(0,20)){const el=card(repeats,item.template,`${item.occurrences} повторов · ${item.affected_documents} документов`); for(const span of (item.representative_spans||[]).slice(0,3)){add(el,"small",span.document_id,"meta"); fragment(el,span);}}
    if(!report.repeated_templates.length) add(repeats,"p","Совпадающих шаблонов не найдено.","meta");
    for(const [key, title] of [["source","По источникам"],["model","По моделям"]]){const groups=report.groups[key]; if(!groups?.length) continue;const panel=section(qualityResult,title); for(const group of groups){const el=card(panel,group.label||group.value||group.name||group.key||"Не указан",`${group.document_count} док. · ${group.findings} замеч. · ${group.findings_per_1000_words ?? "—"} на 1000 слов`); for(const rule of (group.rule_frequencies||[]).slice(0,3)) add(el,"p",`${rule.rule_id}: ${rule.occurrences}`,"meta");}}
    add(qualityResult,"p","Все примеры и показатели доступны в отчёте JSON.","meta");
  };

  const payloadForQuality = (operation) => {
    if(operation === "audience"){
      const glossary={}; for(const line of lines("#quality-glossary")){const index=line.indexOf("="); if(index<1 || !line.slice(index+1).trim()) throw new Error("Укажите термин и пояснение через знак =."); glossary[line.slice(0,index).trim()]=line.slice(index+1).trim();}
      return {text:$("#quality-audience-text").value,audience:value("#quality-profile")==="custom"?value("#quality-custom-profile"):value("#quality-profile"),kind:value("#quality-kind"),goal:value("#quality-goal"),expected_takeaways:lines("#quality-takeaways"),glossary};
    }
    if(operation === "compare") return {original:$("#quality-original").value,revised:$("#quality-revised").value,protected_phrases:lines("#quality-protected"),required_claims:lines("#quality-claims")};
    const raw=value("#quality-corpus");
    const documents=raw.startsWith("[")?JSON.parse(raw):raw.split(/^---\s*$/m).map(text=>text.trim()).filter(Boolean).map((text,index)=>({id:`doc-${index+1}`,text,source:value("#quality-corpus-source")||undefined,model:value("#quality-corpus-model")||undefined}));
    return {documents};
  };

  qualityMode.addEventListener("change",()=>{ $$('[data-quality-panel]').forEach(panel=>panel.hidden=panel.dataset.qualityPanel!==qualityMode.value); qualityResult.replaceChildren(node("p","Готово к новой проверке.","meta")); lastQualityReport=null; $("#quality-download").hidden=true; qualityStatus.textContent=""; });
  $("#quality-profile").addEventListener("change",()=>$("#quality-custom-profile-row").hidden=value("#quality-profile")!=="custom");
  $("#quality-token").addEventListener("input",()=>$("#api-token").value=$("#quality-token").value);
  $("#api-token").addEventListener("input",()=>$("#quality-token").value=$("#api-token").value);
  $("#quality-corpus-file").addEventListener("change",async event=>{const file=event.target.files?.[0];if(!file)return;if(file.size>700000){qualityStatus.textContent="Файл больше допустимого размера.";return;}try{$("#quality-corpus").value=await file.text();qualityStatus.textContent="Файл загружен.";}catch(error){qualityStatus.textContent="Не удалось прочитать файл.";}});
  qualityButton.addEventListener("click",async()=>{
    const mode=qualityMode.value;qualityButton.disabled=true; qualityStatus.textContent="Проверяем…"; lastQualityReport=null;$("#quality-download").hidden=true;
    try{const report=await request(`/api/quality/${mode}`,{method:"POST",body:JSON.stringify(payloadForQuality(mode))});qualityResult.replaceChildren();({audience:renderAudience,compare:renderCompare,corpus:renderCorpus})[mode](report);lastQualityReport=report;$("#quality-download").hidden=false;qualityStatus.textContent="Проверка завершена.";}
    catch(error){qualityResult.replaceChildren(node("p",error.message,"status"));qualityStatus.textContent="Не удалось выполнить проверку.";}
    finally{qualityButton.disabled=false;}
  });
  $("#quality-download").addEventListener("click",()=>{if(!lastQualityReport)return;const url=URL.createObjectURL(new Blob([JSON.stringify(lastQualityReport,null,2)],{type:"application/json"}));const link=node("a");link.href=url;link.download=`neurotext-${qualityMode.value}.json`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});

  const initialTab = location.hash === "#rules" ? "rules" : location.hash === "#quality" ? "quality" : "checker";
  setTab(initialTab);
})();
