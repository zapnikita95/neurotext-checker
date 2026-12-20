"use strict";
const $ = id => document.getElementById(id);
const isCloud = typeof window !== "undefined" && window.location.pathname.startsWith("/batch");
const prefix = isCloud ? "/batch" : "";
let requestCap = isCloud ? 700000 : 1048576;
const formatBytes = number => number.toLocaleString("ru-RU") + " байт";
const maxXlsxBytes = () => Math.floor((requestCap - new TextEncoder().encode(JSON.stringify({format: "xlsx", base64: ""})).length) / 4) * 3;
function serializePayload(payload) { const body = JSON.stringify(payload); if (new TextEncoder().encode(body).length > requestCap) throw new Error("Размер запроса превышает " + formatBytes(requestCap) + ". Уменьшите число строк или размер текста."); return body; }
function showLimits() { $("request-limits").textContent = "До 100 строк. Текущий лимит запроса: " + formatBytes(requestCap) + (isCloud ? " (облачный сервис)." : " (локально).") + " XLSX: до " + formatBytes(maxXlsxBytes()) + " с учётом base64. Для CSV и JSON учитывается размер запроса после кодирования; при превышении приложение покажет ошибку. Облачный предел — 700 000 байт, локальный — 1 048 576 байт."; }
const requestHeaders = extra => { const headers = {...extra}; if (isCloud && $("access-key").value.trim()) headers.Authorization = "Bearer " + $("access-key").value.trim(); return headers; };
const request = (path, options = {}) => fetch(prefix + path, {...options, headers: requestHeaders(options.headers)});
let results = [];
let serial = 0;
let selectedJob = null;
let pollGeneration = 0;
const statuses = {fixed: "Исправлено", unchanged: "Без изменений", review_required: "Нужна проверка", rejected: "Правки отклонены"};
const make = (tag, text, className) => { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; if (className) node.className = className; return node; };
const message = (text, error = false) => { $("message").textContent = text; $("message").className = error ? "error" : ""; };
function tab(step) { if (typeof step === "boolean") step = step ? "result" : "input"; for (const name of ["input", "queue", "result"]) { $(name + "-panel").hidden = step !== name; $(name + "-tab").classList.toggle("active", step === name); } }
function field(parent, title, tag, value, name) { const label = make("label", title); const node = make(tag); node.dataset.field = name; node.value = value; label.append(node); parent.append(label); return node; }
function addRow(row = {}) {
  if ($("rows").children.length >= 100) { message("Допускается не более 100 строк", true); return; }
  if (row.id === undefined) { const ids = new Set(Array.from($("rows").querySelectorAll('[data-field="id"]'), node => node.value)); do { serial += 1; } while (ids.has(String(serial))); }
  const box = make("article", undefined, "row");
  if (row.proposed_edits !== undefined) box.proposedEdits = row.proposed_edits;
  const header = make("div", undefined, "row-header");
  field(header, "ID", "input", String(row.id ?? serial), "id");
  const label = make("label", "Тип текста"); const select = make("select"); select.dataset.field = "type";
  for (const [value, title] of [["card", "Карточка товара"], ["seo", "SEO-текст"], ["post", "Пост"], ["presentation", "Клиентская презентация"]]) { const option = make("option", title); option.value = value; select.append(option); }
  select.value = row.type ?? "card"; label.append(select); header.append(label);
  const remove = make("button", "Удалить"); remove.addEventListener("click", () => box.remove()); header.append(remove); box.append(header);
  field(box, "Исходный текст", "textarea", row.text ?? "", "text"); const fields = make("div", undefined, "fields");
  field(fields, "Обязательные ключи (по одному на строку)", "textarea", (row.keywords ?? []).join("\n"), "keywords");
  field(fields, "Защищённые фразы (по одной на строку)", "textarea", (row.locked ?? []).join("\n"), "locked"); box.append(fields); $("rows").append(box);
}
function collectRows() { return Array.from($("rows").children, box => { const row = {}; for (const input of box.querySelectorAll("[data-field]")) { const name = input.dataset.field; row[name] = ["keywords", "locked"].includes(name) ? input.value.split(/\r?\n/).map(x => x.trim()).filter(Boolean) : input.value; } if (box.proposedEdits !== undefined) row.proposed_edits = box.proposedEdits; return row; }); }
async function api(path, payload) { const body = serializePayload(payload); const response = await request(path, {method: "POST", headers: {"Content-Type": "application/json"}, body}); const data = await response.json(); if (!response.ok) throw new Error(response.status === 413 ? "Сервис отклонил запрос: превышен лимит " + formatBytes(requestCap) : data.error || (response.status === 401 ? "Проверьте ключ доступа к сервису" : "Не удалось обработать запрос")); return data; }
const display = value => typeof value === "string" ? value : JSON.stringify(value, null, 2);
function detail(parent, title, value, cls) { if (!value || (Array.isArray(value) && !value.length)) return; const box = make("div", undefined, "details"); box.append(make("h3", title, cls), make("pre", display(value))); parent.append(box); }
function renderResults() {
  $("results").replaceChildren();
  for (const result of results) { const box = make("article", undefined, "result"); box.append(make("h2", "Строка " + result.id), make("span", statuses[result.status] || result.status, "badge " + result.status)); const compare = make("div", undefined, "comparison"); for (const [title, value] of [["До", result.original], ["После", result.clean_text]]) { const col = make("div"); col.append(make("h3", title), make("pre", value)); compare.append(col); } box.append(compare); detail(box, "Изменения (diff)", result.diff); detail(box, "Принятые правки", result.edits); detail(box, "Отклонённые правки", result.rejected_edits); detail(box, "Отсутствующие обязательные ключи", result.missing_keywords, "missing"); box.append(make("p", result.keys_ok ? "Обязательные ключи сохранены." : "Проверка обязательных ключей не пройдена.", result.keys_ok ? "" : "missing")); detail(box, "Оставшиеся замечания", result.remaining_findings); box.append(make("p", "Факты не проверены.")); $("results").append(box); }
  for (let index = 0; index < results.length; index++) {
    detail($("results").children[index], "Отсутствующие защищённые фразы", results[index].missing_locked, "missing");
    detail($("results").children[index], "Причина отклонения строки", results[index].errors, "missing");
  }
  $("result-count").textContent = "(" + results.length + ")"; for (const kind of ["csv", "json", "xlsx", "zip"]) $("export-" + kind).disabled = !results.length;
}
function download(name, content, type) { const url = URL.createObjectURL(new Blob([content], {type})); const link = make("a"); link.href = url; link.download = name; document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000); }
function csvCell(value) { let text = value == null ? "" : display(value); if (/^[\s\uFEFF]*[=+\-@]/u.test(text)) text = "'" + text; return '"' + text.replaceAll('"', '""') + '"'; }
function csvExport(rows, fields) { return "\uFEFF" + [fields.map(csvCell).join(","), ...rows.map(row => fields.map(key => csvCell(row[key])).join(","))].join("\r\n"); }
async function getJSON(path, options) { const response = await request(path, options); const data = await response.json(); if (!response.ok) throw new Error(data.error || (response.status === 401 ? "Проверьте ключ доступа к сервису" : "Не удалось получить задание")); return data; }
const jobLabels = {queued: "В очереди", running: "Обработка", completed: "Готово", failed: "Ошибка"};
async function history() {
  const data = await getJSON("/api/jobs"); $("history").replaceChildren();
  if (!data.jobs.length) $("history").append(make("p", "История пока пуста."));
  for (const job of data.jobs) { const box = make("article", undefined, "row"); const id = job.id || job.job_id; box.append(make("p", (jobLabels[job.status] || job.status) + " · " + (job.row_count ?? job.total ?? "—") + " строк"), make("p", "ID: " + id, "notice")); if (job.created_at) { const date = typeof job.created_at === "number" ? new Date(job.created_at * 1000) : new Date(job.created_at); if (!Number.isNaN(date.getTime())) box.append(make("p", date.toLocaleString("ru-RU"), "notice")); }
    const open = make("button", "Открыть задание"); open.addEventListener("click", () => { selectedJob = id; tab("queue"); poll(id); });
    const remove = make("button", "Удалить из истории"); remove.addEventListener("click", async () => { if (!window.confirm("Удалить это задание и его тексты из истории?")) return; try { await getJSON("/api/jobs/" + encodeURIComponent(id), {method: "DELETE"}); if (selectedJob === id) { pollGeneration += 1; selectedJob = null; results = []; renderResults(); $("queue-status").textContent = "Задание удалено."; $("queue-progress").value = 0; $("queue-id").textContent = ""; } await history(); message("Задание удалено из истории."); } catch (error) { message(error.message, true); } }); const actions = make("div", undefined, "actions"); actions.append(open, remove); box.append(actions); $("history").append(box);
  }
}
async function poll(id) {
  const generation = ++pollGeneration; $("retry-poll").hidden = true; $("queue-id").textContent = "ID задания: " + id;
  const update = async () => { if (generation !== pollGeneration) return; try { const job = await getJSON("/api/jobs/" + encodeURIComponent(id)); if (generation !== pollGeneration) return; const count = job.done ?? job.completed_rows ?? job.processed ?? 0; const total = job.total_rows ?? job.total ?? job.row_count ?? 0;
      $("queue-status").textContent = (jobLabels[job.status] || job.status) + (total ? " · " + count + " из " + total + " строк" : "");
      if (job.status === "completed") { $("queue-progress").value = 100; results = job.results || []; renderResults(); tab("result"); message("Задание завершено. Проверьте результаты."); await history(); }
      else if (job.status === "failed") { $("queue-progress").value = 0; message(job.error || "Задание не удалось обработать", true); await history(); }
      else { if (total) $("queue-progress").value = Math.round(count / total * 100); else $("queue-progress").removeAttribute("value"); setTimeout(update, 1000); }
    } catch (error) { if (generation === pollGeneration) { message(error.message, true); $("retry-poll").hidden = false; } }
  }; await update();
}
async function binaryExport(format) {
  const button = $("export-" + format); button.disabled = true;
  try { let body; try { body = serializePayload(selectedJob ? {format, job_id: selectedJob} : {format, results}); } catch { throw new Error("Экспорт превышает лимит запроса " + formatBytes(requestCap) + ". Скачайте CSV или JSON."); } const response = await request("/api/export", {method: "POST", headers: {"Content-Type": "application/json"}, body}); if (!response.ok) { const data = await response.json(); throw new Error(response.status === 413 ? "Экспорт превышает лимит сервиса. Скачайте CSV или JSON." : data.error || "Ошибка экспорта"); } download("Результаты_редактирования." + format, await response.blob(), response.headers.get("Content-Type")); }
  catch (error) { message(error.message, true); } finally { button.disabled = !results.length; }
}
async function txtRows(files, defaults) {
  const selected = Array.from(files).filter(file => /\.txt$/i.test(file.name));
  if (!selected.length || selected.length > 100) throw new Error("Выберите от 1 до 100 TXT-файлов");
  const rows = []; let total = 0;
  for (const file of selected) { if (file.size > 80004) throw new Error("TXT-файл превышает допустимый размер для 20 000 символов"); const text = (await file.text()).replace(/^\uFEFF/, ""); const count = Array.from(text).length;
    if (!text.trim()) throw new Error("В выборе есть пустой TXT-файл"); if (count > 20000) throw new Error("Один из TXT-файлов превышает 20 000 символов"); total += count; if (total > 300000) throw new Error("TXT-файлы превышают общий лимит 300 000 символов");
    rows.push({id: String(rows.length + 1), text, keywords: [...defaults.keywords], locked: [...defaults.locked], type: defaults.type});
  }
  serializePayload({rows});
  return {rows, skipped: files.length - selected.length};
}
async function importTxt(event) {
  if (!event.target.files.length) return;
  try { const lines = id => $(id).value.split(/\r?\n/).map(text => text.trim()).filter(Boolean); const defaults = {keywords: lines("txt-keywords"), locked: lines("txt-locked"), type: $("txt-type").value};
    const imported = await txtRows(event.target.files, defaults); $("rows").replaceChildren(); for (const row of imported.rows) addRow(row); tab("input"); message("Загружено TXT: " + imported.rows.length + ". Пропущено других файлов: " + imported.skipped + ". Проверьте общие ключи и тип в строках перед обработкой.");
  } catch (error) { message(error.message, true); } finally { event.target.value = ""; }
}
$("file").addEventListener("change", async event => {
  const file = event.target.files[0]; if (!file) return;
  try { const xlsx = /\.xlsx$/i.test(file.name); const fileCap = xlsx ? maxXlsxBytes() : requestCap; if (file.size > fileCap) throw new Error("Файл превышает " + formatBytes(fileCap) + (xlsx ? ". XLSX передаётся в base64, что увеличивает запрос." : ". Уменьшите размер файла.")); let rows; if (xlsx) { const bytes = new Uint8Array(await file.arrayBuffer()); let binary = ""; for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192)); rows = (await api("/api/import", {format: "xlsx", base64: btoa(binary)})).rows; } else if (/\.csv$/i.test(file.name)) rows = (await api("/api/import", {csv: await file.text()})).rows; else if (/\.json$/i.test(file.name)) { const data = JSON.parse(await file.text()); rows = Array.isArray(data) ? data : data.rows; } else throw new Error("Поддерживаются CSV, JSON и XLSX");
    if (!Array.isArray(rows) || !rows.length || rows.length > 100) throw new Error("Нужен список от 1 до 100 строк");
    for (const row of rows) { if (!row || typeof row.text !== "string" || !["card", "seo", "post", "presentation"].includes(row.type) || !Array.isArray(row.keywords) || !Array.isArray(row.locked) || !row.keywords.every(x => typeof x === "string") || !row.locked.every(x => typeof x === "string") || !["string", "number"].includes(typeof row.id)) throw new Error("Проверьте поля id, text, keywords, locked, type"); }
    $("rows").replaceChildren(); for (const row of rows) addRow(row); message("Загружено строк: " + rows.length); tab(false);
  } catch (error) { message(error.message, true); } finally { event.target.value = ""; }
});
$("run").addEventListener("click", async () => { $("run").disabled = true; message("Создание задания…"); try { const job = await api("/api/jobs", {rows: collectRows()}); selectedJob = job.id; results = []; renderResults(); tab("queue"); message("Задание сохранено в истории и поставлено в очередь."); await history(); poll(selectedJob); } catch (error) { message(error.message, true); } finally { $("run").disabled = false; } });
$("add").addEventListener("click", () => addRow()); $("input-tab").addEventListener("click", () => tab("input")); $("result-tab").addEventListener("click", () => tab("result")); $("queue-tab").addEventListener("click", () => tab("queue")); $("history-button").addEventListener("click", async () => { tab("queue"); try { await history(); } catch (error) { message(error.message, true); } }); $("retry-poll").addEventListener("click", () => { if (selectedJob) poll(selectedJob); });
$("txt-files").addEventListener("change", importTxt); $("txt-folder").addEventListener("change", importTxt);
$("export-json").addEventListener("click", () => download("Результаты_редактирования.json", JSON.stringify({results}, null, 2), "application/json;charset=utf-8"));
$("export-csv").addEventListener("click", () => download("Результаты_редактирования.csv", csvExport(results, ["id", "original", "clean_text", "status", "edits", "diff", "rejected_edits", "missing_keywords", "keys_ok", "remaining_findings", "facts_verified"]), "text/csv;charset=utf-8"));
for (const format of ["xlsx", "zip"]) $("export-" + format).addEventListener("click", () => binaryExport(format));
$("example").addEventListener("click", () => download("Пример_импорта.csv", csvExport([{id: "1", text: "Эта кружка — идеальное решение для утреннего кофе. Объём 300 мл.", keywords: ["кружка", "300 мл"], locked: ["300 мл"], type: "card"}], ["id", "text", "keywords", "locked", "type"]), "text/csv;charset=utf-8"));
addRow();
async function connect() { const data = await getJSON("/api/status"); if (Number.isSafeInteger(data.max_body_bytes) && data.max_body_bytes > 0) requestCap = Math.min(requestCap, data.max_body_bytes); showLimits(); $("endpoint-status").textContent = (isCloud ? "Сервис доступен." : "Локальный сервис доступен.") + " Режим: правила; LLM не подключена. Хранение: " + data.retention_hours + " ч."; await history(); }
if (isCloud) { $("cloud-access").hidden = false; $("storage-notice").textContent = "Обработка по правилам на защищённом сервере этого сервиса. LLM не подключена. Факты не проверяются. Задания и тексты хранятся на сервере 24 часа; их можно удалить вручную."; $("history-title").textContent = "История за 24 часа"; $("history-notice").textContent = "Можно вернуться к заданию после обновления страницы, введя ключ доступа. История хранится на сервере сервиса."; $("endpoint-status").textContent = "Введите ключ доступа и подключитесь к сервису."; }
else connect().catch(error => { $("endpoint-status").textContent = "Локальный сервис недоступен. Проверьте, что приложение запущено."; message(error.message, true); });
$("connect").addEventListener("click", async () => { $("connect").disabled = true; try { if (!$("access-key").value.trim()) throw new Error("Введите ключ доступа"); await connect(); message("Подключено. История загружена."); } catch (error) { message(error.message, true); } finally { $("connect").disabled = false; } });
showLimits();
