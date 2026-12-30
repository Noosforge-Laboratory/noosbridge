// Trang này chỉ thu dữ liệu và vẽ kết quả. Mọi kết luận do Python đưa ra, đừng viết lại quy tắc ở đây.
"use strict";

const $ = id => document.getElementById(id);
const FIRST_ROWS = 100, MORE_ROWS = 500, FIRST_NAMES = 5;
const SEVERITY = ["hot", "warn", ""];  // cùng thứ tự với counts trong câu trả lời: ảnh hưởng, thiếu dữ liệu, không ảnh hưởng

let start;                       // token, limit, labels, names
const state = {
  id: "",                        // mục id của thông báo đang mở
  saved: "",                     // biểu mẫu lúc mở hoặc lưu lần cuối, để biết có gì chưa lưu
  file: null, amount: null,      // tệp khách và số khách trong đó
  sample: {notice: false, file: false},
  detected: null, columns: {},   // cột nhận ra được, và cột người dùng tự chọn
  last: null,                    // lần rà gần nhất: dữ liệu đã gửi và kết quả
};

function el(tag, props = {}, ...children) {
  const {attrs = {}, ...rest} = props;
  const node = Object.assign(document.createElement(tag), rest);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}
const label = column => start.labels[column] || column;
const number = n => n.toLocaleString("vi-VN");
const day = iso => iso.split("-").reverse().join("/");
const fold = text => text.normalize("NFD").replace(/\p{M}/gu, "").replace(/đ/gi, "d").toLowerCase().trim();
const say = text => { $("live").textContent = text; };

// ---------- Gọi máy chủ ----------

class Problem extends Error {
  constructor(data) { super(data.error); this.where = data.where; this.fields = data.fields || {}; }
}

async function call(path, meta, file = "") {
  const body = new Blob([JSON.stringify(meta), "\n", file]);
  const send = () => fetch(path, {method: "POST", headers: {"X-NoosBridge-Token": start.token}, body});
  let response, data;
  try {
    response = await send();
    if (response.status === 403) {  // noosbridge serve vừa được chạy lại, mã cũ không còn dùng được
      start = await (await fetch("api/start")).json();
      response = await send();
    }
    data = await response.json();
  } catch {
    throw new Problem({error: "Không kết nối được với NoosBridge. Hãy xem cửa sổ lệnh còn chạy “noosbridge serve” không, chạy lại rồi bấm lại nút này. Nội dung trên trang vẫn còn."});
  }
  if (!response.ok) throw new Problem(data);
  return data;
}

// ---------- Báo lỗi ----------

function clearErrors() {
  for (const p of document.querySelectorAll(".error")) p.textContent = "";
  for (const input of document.querySelectorAll("[aria-invalid]")) input.removeAttribute("aria-invalid");
}

function showFields(fields) {
  let first;
  for (const box of document.querySelectorAll("[data-field]")) {
    const message = fields[box.dataset.field];
    if (!message) continue;
    const input = box.querySelector("input:not([hidden]), select, textarea") || box.querySelector("button");
    let p = box.querySelector(":scope > .error");
    if (!p) box.append(p = el("p", {className: "error", id: `error-${box.dataset.field}`}));
    p.textContent = message;
    const bad = [...box.querySelectorAll("input:not([hidden])")].find(i => !i.value) || input;
    if (bad.tagName !== "BUTTON") bad.setAttribute("aria-invalid", "true");
    const described = (bad.getAttribute("aria-describedby") || "").split(" ").filter(id => id && id !== p.id);
    bad.setAttribute("aria-describedby", [...described, p.id].join(" "));
    if (box.closest("details")) box.closest("details").open = true;
    first ||= bad;
  }
  first?.focus();
}

function show(error, fallback = "run-error") {
  if (!(error instanceof Problem)) throw error;
  if (Object.keys(error.fields).length) return showFields(error.fields);
  const place = {notice: "notice-error", customers: "file-error", names: "names-error"}[error.where] || fallback;
  if (error.where === "names") $("names-box").open = true;
  $(place).textContent = error.message;
  $(place).scrollIntoView({block: "nearest"});
}

// ---------- Biểu mẫu thông báo ----------

const OTHER = "\0";  // mục "Cột khác" trong danh sách cột

function columnSelect(column, name) {
  const known = Object.keys(start.labels).filter(c => c !== "customer" && c !== "status");
  const select = el("select", {attrs: {"aria-label": name}},
    ...known.map(c => el("option", {value: c}, label(c))), el("option", {value: OTHER}, "Cột khác…"));
  const custom = el("input", {type: "text", value: known.includes(column) ? "" : column,
    attrs: {"aria-label": "Tiêu đề cột trong tệp khách", placeholder: "Tiêu đề cột"}});
  select.value = known.includes(column) ? column : OTHER;
  custom.hidden = select.value !== OTHER;
  select.addEventListener("change", () => {
    custom.hidden = select.value !== OTHER;
    if (!custom.hidden) custom.focus();
  });
  return {select, custom, get value() { return select.value === OTHER ? custom.value.trim() : select.value; }};
}

function suggest(input, column) {
  if (start.names[column]) input.setAttribute("list", `names-${column}`);
  else input.removeAttribute("list");
}

function addCondition(column, values = [""]) {
  const used = readConditions().map(c => c.column);
  column ??= Object.keys(start.names).find(c => !used.includes(c)) ?? "";
  const picker = columnSelect(column, "Cột của điều kiện");
  const list = el("div", {className: "value-list"});
  const more = el("button", {type: "button", className: "text"}, "hoặc giá trị khác");
  const addValue = value => {
    const input = el("input", {type: "text", value, attrs: {"aria-label": "Giá trị của điều kiện"}});
    suggest(input, picker.value);
    more.before(el("div", {}, el("span", {}, list.children.length > 1 ? "hoặc" : "là"), input));
    return input;
  };
  list.append(more);
  values.forEach(addValue);
  more.addEventListener("click", () => addValue("").focus());
  picker.select.addEventListener("change", () => list.querySelectorAll("input").forEach(i => suggest(i, picker.value)));
  const remove = el("button", {type: "button", className: "remove", ariaLabel: "Xoá điều kiện"}, "Xoá");
  const item = el("li", {className: "condition"}, el("div", {}, picker.select, picker.custom), remove, list);
  item.read = () => ({column: picker.value, values: [...list.querySelectorAll("input")].map(i => i.value)});
  remove.addEventListener("click", () => removeRow(item, $("add-condition")));
  $("conditions").append(item);
  renumber();
  return picker.select;
}

function addName({column, alias = "", name = ""}) {
  const picker = columnSelect(column, "Cột có tên này");
  const from = el("input", {type: "text", value: alias});
  const to = el("input", {type: "text", value: name});
  suggest(to, picker.value);
  picker.select.addEventListener("change", () => suggest(to, picker.value));
  const remove = el("button", {type: "button", className: "remove", ariaLabel: "Xoá tên riêng"}, "Xoá");
  const item = el("li", {className: "own"}, el("div", {className: "column"}, picker.select, picker.custom), remove,
    el("label", {}, "Trong tệp ghi", from), el("label", {}, "Nghĩa là", to));
  item.read = () => ({column: picker.value, alias: from.value, name: to.value});
  remove.addEventListener("click", () => removeRow(item, $("add-name")));
  $("names").append(item);
  renumber();
  return from;
}

function removeRow(item, fallback) {
  const next = item.nextElementSibling || item.previousElementSibling;
  item.remove();
  renumber();
  (next?.querySelector("select") || fallback).focus();
  changed();
  refreshColumns();
}

function renumber() {
  [...$("conditions").children].forEach((li, i) => { li.dataset.field = `match-${i}`; });
  [...$("names").children].forEach((li, i) => { li.dataset.field = `name-${i}`; });
  $("names-count").textContent = $("names").children.length ? `(${$("names").children.length})` : "";
}

const TEXT_FIELDS = ["title", "provider", "deadline", "announced", "source", "note"];
const readConditions = () => [...$("conditions").children].map(li => li.read());

function readForm() {
  return {
    id: state.id, ...Object.fromEntries(TEXT_FIELDS.map(k => [k, $(k).value])),
    match: readConditions(), actions: $("actions").value.split("\n"),
    names: [...$("names").children].map(li => li.read()),
    draft: !$("draft-box").hidden && !$("draft-ok").checked,
  };
}

/** Bản nháp của AI: hiện câu trích ngay dưới từng mục, và đòi đánh dấu đã so trước khi rà hoặc lưu. */
function drawDraft({draft, quotes, match, note}) {
  $("draft-box").hidden = !draft;
  $("draft-ok").checked = false;
  $("draft-note").textContent = note;
  document.querySelectorAll(".quote").forEach(p => p.remove());
  if (!draft) return;
  for (const [key, text] of Object.entries(quotes)) {
    const [group, ...rest] = key.split("."), at = match.findIndex(c => c.column === rest.join("."));
    const box = document.querySelector(`[data-field="${group === "match" ? `match-${at}` : group}"]`);
    box?.append(el("p", {className: "hint quote"}, `Trích: “${text}”`));
  }
}

function fillForm(form) {
  state.id = form.id;
  for (const key of TEXT_FIELDS) $(key).value = form[key];
  $("actions").value = form.actions.join("\n");
  $("conditions").replaceChildren();
  form.match.forEach(c => addCondition(c.column, c.values));
  $("names").replaceChildren();
  form.names.forEach(addName);
  $("names-box").open = false;
  renumber();
  drawDraft(form);
  drawDates();
  state.saved = JSON.stringify(readForm());
}

/** Ô ngày hiện theo ngôn ngữ của trình duyệt (01/02 có thể là tháng 1), nên ghi lại bằng chữ. */
function drawDates() {
  for (const key of ["deadline", "announced"]) {
    const [y, m, d] = $(key).value.split("-").map(Number);
    $(`${key}-text`).textContent = d ? `${d} tháng ${m}, ${y}` : "";
  }
}

const unsaved = () => JSON.stringify(readForm()) !== state.saved;

/** Ngày gõ dở được trình duyệt trả về như ô trống, nên phải hỏi riêng để không mất hạn. */
function checkDates() {
  const bad = ["deadline", "announced"].filter(k => $(k).validity.badInput);
  if (bad.length) throw new Problem({error: "", fields: Object.fromEntries(bad.map(k => [k, "Ngày chưa đủ hoặc không có thật."]))});
}

async function openNotice(file, isSample = false) {
  if (!isSample && unsaved() && !confirm("Thông báo đang nhập chưa được lưu. Thay bằng tệp này?")) return;
  clearErrors();
  try {
    const {form} = await call("api/open", {name: file.name}, file);
    fillForm(form);
    state.sample.notice = isSample;
    drawSampleNote();
    say(`Đã mở thông báo: ${form.title}`);
  } catch (e) { return show(e, "notice-error"); }
  await refreshColumns();
  changed();
}

// ---------- Tệp khách và cột ----------

function pickFile(file, isSample = false) {
  $("file-error").textContent = "";
  if (file.size > start.limit) {
    $("file-error").textContent = `${file.name} quá lớn. Giới hạn là ${start.limit / 1024 / 1024} MB.`;
    return;
  }
  Object.assign(state, {file, amount: null, detected: null});
  state.sample.file = isSample;
  drawSampleNote();
  changed();
  return refreshColumns();
}

function drawFileInfo() {
  const amount = state.amount === null ? "" : `, ${number(state.amount)} khách`;
  $("file-info").textContent = state.file ? `${state.file.name}${amount}` : "hoặc kéo tệp vào đây";
}

const neededColumns = () => ["customer", ...new Set(readConditions().map(c => c.column).filter(Boolean)), "status"];

/** Đọc tệp ngay lúc cần, để phát hiện tệp đã được sửa sau khi chọn. */
async function readFile() {
  try {
    return await state.file.arrayBuffer();
  } catch {
    throw new Problem({where: "customers", error: `${state.file.name} đã được sửa hoặc chuyển chỗ sau khi chọn. Hãy chọn lại tệp.`});
  }
}

let columnCall = 0;
/** Trả về false khi đã báo lỗi. */
async function refreshColumns() {
  drawFileInfo();
  if (!state.file) return;
  const turn = ++columnCall;
  try {
    const found = await call("api/columns", {fields: neededColumns(), columns: state.columns}, await readFile());
    if (turn !== columnCall) return;
    $("file-error").textContent = $("run-error").textContent = "";
    state.detected = found;
    state.amount = found.customers;
    // Giữ lựa chọn cũ khi người dùng chọn lại tệp đã sửa, miễn là tiêu đề đó còn.
    for (const [name, header] of Object.entries(state.columns)) if (!found.headers.includes(header)) delete state.columns[name];
  } catch (e) {
    if (turn !== columnCall) return;
    Object.assign(state, {amount: null, detected: null});
    show(e);
  }
  drawFileInfo();
  drawColumns();
  return Boolean(state.detected);
}

function drawColumns() {
  const box = $("column-rows");
  $("columns").hidden = !state.detected;
  if (!state.detected) { box.replaceChildren(); return; }
  const {headers, found} = state.detected, names = Object.keys(found);
  const shape = JSON.stringify([headers, names]);
  if (box.dataset.shape !== shape || !box.children.length) {  // chỉ dựng lại khi cần, để không mất tiêu điểm bàn phím
    box.dataset.shape = shape;
    box.replaceChildren(...names.map(name => {
      const id = `column-${name}`;
      const select = el("select", {id, attrs: {"aria-describedby": `${id}-note`}},
        el("option", {value: ""}, name === "status" && !found.status.length ? "Không có cột này" : "Chọn cột…"),
        ...headers.map(h => el("option", {value: h}, h)));
      select.addEventListener("change", () => {
        if (select.value && !(found[name].length === 1 && found[name][0] === select.value)) state.columns[name] = select.value;
        else delete state.columns[name];
        drawColumns();
        changed();
        refreshColumns();
      });
      const row = el("div", {}, el("label", {htmlFor: id}, label(name)), select, el("p", {id: `${id}-note`}));
      row.draw = () => {
        select.value = state.columns[name] || (found[name].length === 1 ? found[name][0] : "");
        const note = row.lastChild, need = !select.value && (name !== "status" || found[name].length);
        note.className = need ? "need" : "hint";
        note.textContent = need
          ? found[name].length ? `Có ${found[name].length} cột phù hợp, hãy chọn một.` : "Chưa nhận ra cột này. Hãy chọn trong tệp."
          : name === "status" && !select.value ? "Mọi kết nối sẽ được coi là đang dùng." : "";
        select.toggleAttribute("data-need", Boolean(need));
      };
      return row;
    }));
  }
  for (const row of box.children) row.draw();
}

// ---------- Rà ----------

/** Khoá so sánh giữa nội dung đang có trên trang và lần rà gần nhất. */
const snapshot = () => JSON.stringify([readForm(), state.columns, state.file && [state.file.name, state.file.size, state.file.lastModified]]);

let busy = false;
async function run() {
  if (busy) return;
  busy = true;
  clearErrors();
  const button = $("run"), slow = setTimeout(() => { button.textContent = "Đang rà…"; }, 250);
  button.setAttribute("aria-busy", "true");
  try {
    checkDates();
    if (await refreshColumns() === false) return;
    const meta = {form: readForm(), columns: {...state.columns}};
    const missing = document.querySelector("#column-rows [data-need]");
    if (!state.file || missing) {
      await call("api/file", {...meta, kind: "yaml"});  // thông báo cũng sai thì báo chỗ đó trước
      if (!state.file) $("file-error").textContent = "Chưa chọn tệp khách.";
      if (missing) missing.setAttribute("aria-invalid", "true");
      (missing || $("csv")).focus();
      return;
    }
    const key = snapshot(), file = await readFile();
    const result = await call("api/review", meta, file);
    for (const r of result.results) r.text = fold([r.customer, ...r.reasons].join(" "));
    state.last = {key, meta, file, result, name: state.file.name, time: new Date(), sample: state.sample.file || state.sample.notice};
    drawResult();
  } catch (e) {
    show(e);
  } finally {
    clearTimeout(slow);
    button.textContent = "Rà danh sách khách";
    button.removeAttribute("aria-busy");
    busy = false;
  }
}

/** Gọi sau mỗi lần sửa: kết quả đang hiện có còn đúng với nội dung trên trang không. */
function changed() {
  if (!state.last) return;
  const {time, result, name, key} = state.last, at = time.toLocaleTimeString("vi-VN", {hour: "2-digit", minute: "2-digit"});
  const stale = key !== snapshot();
  $("ran").className = stale ? "warn" : "hint";
  $("ran").textContent = stale
    ? `Thông báo hoặc tệp đã đổi sau lần rà lúc ${at}. Hãy rà lại.`
    : `Rà lúc ${at}, ${number(result.results.length)} khách trong ${name}.`;
}

// ---------- Kết quả ----------

const total = () => state.last.result.results.length;
const verdicts = () => Object.keys(state.last.result.counts);
const view = () => document.querySelector("#counts input:checked").value;
const capital = text => text[0].toUpperCase() + text.slice(1);

function drawResult() {
  const {result, sample} = state.last, {notice, counts} = result;
  $("empty").hidden = true;
  $("done").hidden = false;
  const facts = [notice.provider, notice.deadline && `hạn ${day(notice.deadline)}`].filter(Boolean).join(", ");
  $("about").replaceChildren(el("b", {}, notice.title), el("br"), `${sample ? "Dữ liệu mẫu. " : ""}${facts}. `, el("b", {}, `${notice.time_left}.`));
  $("rule").textContent = `Bị ảnh hưởng khi ${Object.entries(notice.match).map(([c, v]) => `${label(c)} là ${v.join(" hoặc ")}`).join(" và ")}, trên cùng một kết nối.`;
  $("no-source").hidden = Boolean(notice.source);
  changed();

  const choice = (value, count, name, tone) => el("label", {className: tone},
    el("input", {type: "radio", name: "view", value, checked: value === ""}), el("b", {}, number(count)), el("span", {}, name));
  $("counts").replaceChildren($("counts").querySelector("legend"),
    ...verdicts().map((v, i) => choice(v, counts[v], v, SEVERITY[i])), choice("", total(), "tất cả", ""));

  $("search").value = "";
  drawStrange(false);
  drawGroups();
  const box = $("warnings"), [summary, list] = box.children;
  box.hidden = !result.warnings.length;
  box.open = result.warnings.length <= 5;
  summary.textContent = `Lưu ý về tệp dữ liệu (${number(result.warnings.length)})`;
  list.replaceChildren(...result.warnings.map(w => el("li", {}, w)));

  const title = $("result-title"), {top} = title.getBoundingClientRect();
  title.focus({preventScroll: true});
  if (top < 0 || top > innerHeight * 0.4) title.scrollIntoView();
  say(`Đã rà xong. ${verdicts().map(v => `${number(counts[v])} khách ${v}`).join(", ")}.`);
}

function drawGroups() {
  const {results, counts} = state.last.result, query = fold($("search").value), chosen = view();
  const matches = results.filter(r => r.text.includes(query));
  const groups = [];
  verdicts().forEach((verdict, i) => {
    if (chosen && chosen !== verdict) return;
    const rows = matches.filter(r => r.verdict === verdict);
    if (rows.length || !query) groups.push(group(verdict, rows, SEVERITY[i], query));
  });
  if (!groups.length) {
    const elsewhere = matches.length;
    groups.push(el("div", {className: "group"},
      el("p", {}, elsewhere ? `Không có ai khớp “${$("search").value.trim()}” trong nhóm ${chosen}, nhưng có ${number(elsewhere)} khách ở nhóm khác.`
        : `Không thấy “${$("search").value.trim()}” trong tệp này. Khách không có trong tệp thì chưa được rà.`)));
  }
  // Đang xem riêng nhóm "không ảnh hưởng" thì vẫn phải nhắc còn khách chưa kết luận được.
  const [, unknown, clear] = verdicts();
  if (chosen === clear && counts[unknown]) {
    groups.unshift(el("p", {className: "warn"}, `Còn ${number(counts[unknown])} khách thiếu dữ liệu, không nằm trong nhóm này và chưa thể coi là an toàn.`));
  }
  $("groups").replaceChildren(...groups);
  return matches.length;
}

function group(verdict, rows, tone, query) {
  const {counts} = state.last.result, [affected, unknown] = verdicts();
  const amount = query ? `${number(rows.length)} trên ${number(counts[verdict])}` : number(rows.length);
  const box = el("section", {className: "group"}, el("h3", {className: tone}, `${capital(verdict)} (${amount})`));
  if (verdict === affected && !rows.length) {
    box.append(el("p", {}, "Không có khách nào khớp đủ điều kiện."
      + (counts[unknown] ? ` Vẫn còn ${number(counts[unknown])} khách chưa kết luận được ở nhóm bên dưới.` : "")));
  }
  if (verdict === unknown && rows.length) box.append(el("p", {}, "Chưa kết luận được các khách này. Hãy bổ sung rồi rà lại, đừng coi là an toàn."));
  if (!rows.length) {
    if (verdict !== affected) box.append(el("p", {className: "hint"}, "Không có khách nào."));
    return box;
  }
  const body = el("tbody"), more = el("button", {type: "button", className: "text"});
  const head = ["Mã khách", "Lý do", "Dòng"].map(h => el("th", {scope: "col"}, h));
  box.append(el("table", {}, el("thead", {}, el("tr", {}, ...head)), body), more);
  let shown = 0;
  const fill = count => {
    const next = rows.slice(shown, shown + count);
    body.append(...next.map(r => {
      const lines = r.lines.slice(0, 10).join(", ") + (r.lines.length > 10 ? ` và ${r.lines.length - 10} dòng nữa` : "");
      return el("tr", {}, el("td", {}, r.customer), el("td", {}, ...r.reasons.map(x => el("div", {}, x))), el("td", {}, lines));
    }));
    shown += next.length;
    more.hidden = shown === rows.length;
    more.textContent = `Hiện thêm ${number(Math.min(MORE_ROWS, rows.length - shown))} khách (đang hiện ${number(shown)} trên ${number(rows.length)})`;
  };
  more.addEventListener("click", () => {
    const first = shown;
    fill(MORE_ROWS);
    if (more.hidden) {  // nút biến mất thì đưa tiêu điểm tới dòng đầu vừa thêm
      const cell = body.children[first].firstChild;
      cell.tabIndex = -1;
      cell.focus();
    }
  });
  fill(FIRST_ROWS);
  return box;
}

function drawStrange(all) {
  const {unknown_names: names, notice} = state.last.result;
  $("strange").hidden = !names.length;
  const OWN = "\0own";
  const keep = all ? [...$("strange-rows").children] : [];
  const rows = names.slice(keep.length, all ? names.length : FIRST_NAMES).map((item, i) => {
    const id = `strange-${keep.length + i}`, targets = notice.match[item.column];
    const own = readForm().names.filter(n => n.column === item.column).map(n => n.name);
    const others = [...new Set([...(start.names[item.column] || []), ...own])].filter(n => n && !targets.includes(n));
    const select = el("select", {id}, el("option", {value: ""}, "Chưa biết"),
      el("optgroup", {label: "Tên trong thông báo"}, ...targets.map(t => el("option", {value: t}, t))),
      el("optgroup", {label: "Khác"}, el("option", {value: OWN}, `Là tên khác, giữ nguyên “${item.name}”`), ...others.map(n => el("option", {value: n}, n))));
    const li = el("li", {}, el("label", {htmlFor: id}, el("b", {}, item.name), el("small", {}, `${label(item.column)}, ${number(item.rows)} dòng`)), select);
    li.read = () => select.value && {column: item.column, alias: item.name, name: select.value === OWN ? item.name : select.value};
    return li;
  });
  $("strange-rows").replaceChildren(...keep, ...rows);
  $("strange-more").hidden = $("strange-rows").children.length === names.length;
  $("strange-more").textContent = `Hiện đủ ${number(names.length)} tên`;
  if (all) rows[0]?.querySelector("select").focus();
}

async function download(kind, meta, file, place) {
  $(place).textContent = "";
  try {
    const {name, text} = await call("api/file", {...meta, kind}, file);
    const link = el("a", {href: URL.createObjectURL(new Blob([text])), download: name});
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    say(`Đã tải ${name}`);
    return true;
  } catch (e) { show(e, place); }
}

// ---------- Dữ liệu mẫu ----------

function drawSampleNote() {
  const {notice, file} = state.sample;
  $("sample-note").hidden = !notice && !file;
  $("sample-note").textContent = file
    ? "Đang dùng dữ liệu mẫu: danh sách khách không có thật, đừng dùng để báo khách."
    : "Đang dùng thông báo mẫu. Hãy mở lại nguồn trước khi báo khách.";
}

async function openSample() {
  if (unsaved() && !confirm("Thông báo đang nhập chưa được lưu. Thay bằng dữ liệu mẫu?")) return;
  try {
    const [yaml, csv] = await Promise.all(["thong-bao.yaml", "khach.csv"].map(async name =>
      new File([await (await fetch(`sample/${name}`)).blob()], name)));
    state.columns = {};
    await openNotice(yaml, true);
    await pickFile(csv, true);
  } catch {
    $("run-error").textContent = "Không mở được dữ liệu mẫu. Hãy xem cửa sổ lệnh còn chạy “noosbridge serve” không.";
    return;
  }
  await run();
}

// ---------- Nối sự kiện ----------

function takeFiles(files) {
  for (const file of files) /\.ya?ml$/i.test(file.name) ? openNotice(file) : pickFile(file);
}

function wire() {
  for (const id of ["open", "csv"]) $(id).addEventListener("change", e => {
    const files = [...e.target.files];
    e.target.value = "";  // để chọn lại đúng tệp đó sau khi sửa
    id === "open" ? files.forEach(f => openNotice(f)) : files.forEach(f => pickFile(f));
  });
  // Nhận tệp thả ở bất kỳ đâu: nếu bỏ qua, trình duyệt sẽ rời trang để mở tệp và mất nội dung đang nhập.
  const hasFiles = e => e.dataTransfer.types.includes("Files");
  addEventListener("dragover", e => { if (hasFiles(e)) { e.preventDefault(); $("drop").classList.add("over"); } });
  addEventListener("dragleave", e => { if (!e.relatedTarget) $("drop").classList.remove("over"); });
  addEventListener("drop", e => {
    $("drop").classList.remove("over");
    if (hasFiles(e)) { e.preventDefault(); takeFiles(e.dataTransfer.files); }
  });

  $("form").addEventListener("submit", e => { e.preventDefault(); run(); });
  $("form").addEventListener("input", e => {
    const box = e.target.closest("[data-field]");
    if (box) {
      box.querySelectorAll(".error").forEach(p => { p.textContent = ""; });
      box.querySelectorAll("[aria-invalid]").forEach(i => i.removeAttribute("aria-invalid"));
    }
    if (e.target.id === "title") state.id = "";  // tiêu đề mới là thông báo mới, đừng giữ tên tệp cũ
    drawDates();
    changed();
  });
  $("conditions").addEventListener("change", refreshColumns);
  $("add-condition").addEventListener("click", () => { addCondition().focus(); refreshColumns(); changed(); });
  $("add-name").addEventListener("click", () => { addName({column: readConditions()[0]?.column || "carrier"}).focus(); changed(); });
  $("save").addEventListener("click", async () => {
    clearErrors();
    try { checkDates(); } catch (e) { return show(e); }
    const now = JSON.stringify(readForm());
    if (await download("yaml", {form: readForm()}, "", "notice-error")) state.saved = now;
  });
  $("sample").addEventListener("click", openSample);
  $("restart").addEventListener("click", () => location.reload());
  addEventListener("beforeunload", e => { if (unsaved()) e.preventDefault(); });

  $("counts").addEventListener("change", () => say(`Đang hiện ${number(drawGroups())} khách.`));
  let typing;
  $("search").addEventListener("input", () => {
    clearTimeout(typing);
    typing = setTimeout(() => say(`${number(drawGroups())} khách khớp.`), 120);
  });
  for (const button of document.querySelectorAll("[data-file]")) {
    button.addEventListener("click", () => download(button.dataset.file, state.last.meta, state.last.file, "download-error"));
  }
  $("strange-more").addEventListener("click", () => drawStrange(true));
  $("strange").addEventListener("submit", async e => {
    e.preventDefault();
    const picked = [...$("strange-rows").children].map(li => li.read()).filter(Boolean);
    $("strange-error").textContent = picked.length ? "" : "Chưa chọn tên nào.";
    if (!picked.length) return;
    const known = readForm().names.map(n => JSON.stringify(n));
    picked.filter(n => !known.includes(JSON.stringify(n))).forEach(addName);
    await run();
  });
}

async function main() {
  try {
    start = await (await fetch("api/start")).json();
  } catch {
    $("run-error").textContent = "Không kết nối được với NoosBridge. Hãy chạy lại “noosbridge serve” rồi tải lại trang.";
    return;
  }
  const options = names => names.map(value => el("option", {value}));
  for (const [column, names] of Object.entries(start.names)) document.body.append(el("datalist", {id: `names-${column}`}, ...options(names)));
  $("all-names").append(...options([...new Set(Object.values(start.names).flat())].sort((a, b) => a.localeCompare(b, "vi"))));
  addCondition("platform");
  state.saved = JSON.stringify(readForm());
  wire();
}

main();
