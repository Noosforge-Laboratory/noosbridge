// The control panel. Python asks GitHub and decides what may be done; this page only shows it and sends what a person clicked.
"use strict";

const WORDS = {
  vi: {
    skip: "Tới nội dung chính", title: "Các công ty AI của bạn", lead: "Trang này chạy trên máy bạn và dùng tài khoản GitHub của bạn. Duyệt, từ chối, bật và tắt đều do bạn bấm.", notices: "Rà thông báo đối tác", other: "English",
    companies: "Công ty", add: "Thêm một công ty", folder: "Thư mục dự án", addNow: "Thêm", none: "Chưa có công ty nào. Trong thư mục dự án, chạy noosbridge company new docs, hoặc thêm thư mục ở bên trái.",
    loading: "Đang hỏi GitHub…", on: "Đang bật", off: "Đang tắt", unknown: "Không xem được cài đặt trên GitHub", until: "tới hết", turnOn: "Bật", turnOff: "Tắt", again: "Tải lại", forget: "Bỏ khỏi danh sách",
    offline: "Chưa ở trên GitHub. Trong thư mục dự án, chạy noosbridge company check để biết còn thiếu gì.",
    waiting: "Chờ bạn duyệt", nothing: "Không có gì chờ bạn.", read: "Xem thay đổi", close: "Đóng lại", lines: "Các dòng việc", line: "Dòng việc", last: "Lượt gần nhất", done: "Đã ghép", refused: "Đã từ chối", stuck: "Chưa giải được", see: "Xem danh sách",
    alone: "chữ và dữ liệu tự đăng", waits: "chờ bạn duyệt", never: "Chưa chạy", success: "xong", failure: "hỏng", cancelled: "bị huỷ", running: "đang chạy", skipped: "bỏ qua", in_progress: "đang chạy", queued: "đang đợi", utc: "giờ UTC", daily: "mỗi ngày lúc",
    plan: "Gói Claude đã dùng", role: "Vai", day: "Ngày", minutes: "phút", week: "Hạn mức tuần", now: "Hạn mức 5 giờ", noUsage: "Chưa có vai AI nào chạy.",
    diff: "Thay đổi", files: "tệp", cut: "Thay đổi này quá dài nên chỉ hiện phần đầu. Hãy mở trên GitHub để đọc hết.", checks: "Kiểm thử", noChecks: "Không có kiểm thử nào chạy trên thay đổi này.", github: "Mở trên GitHub",
    approve: "Duyệt và ghép", reject: "Từ chối", sure: "Ghép thay đổi này vào nhánh chính?", sureCalls: "Ghép, và cho gửi các lệnh gọi dịch vụ ngoài ghi ở trên? Không rút lại được.", asks: "được hỏi", proposes: "đề xuất, chờ duyệt", lastCalls: "Lần gọi dịch vụ ngoài gần nhất", sureNo: "Từ chối? Công ty sẽ không đề nghị lại việc này.", yes: "Đúng, ghép", yesNo: "Đúng, từ chối", back: "Chưa", merged: "Đã ghép.", closed: "Đã từ chối.",
    lost: "Không kết nối được với NoosBridge. Hãy xem cửa sổ lệnh còn chạy noosbridge serve không, rồi bấm Tải lại.",
  },
  en: {
    skip: "To the main part", title: "Your AI companies", lead: "This page runs on your machine and uses your GitHub account. You approve, refuse, switch on and switch off.", notices: "Partner notices", other: "Tiếng Việt",
    companies: "Companies", add: "Add a company", folder: "Folder of the project", addNow: "Add", none: "No company yet. Run noosbridge company new docs in a project, or add its folder on the left.",
    loading: "Asking GitHub…", on: "On", off: "Off", unknown: "GitHub does not show the settings to you", until: "until the end of", turnOn: "Switch on", turnOff: "Switch off", again: "Load again", forget: "Take off the list",
    offline: "Not on GitHub yet. Run noosbridge company check in the project to see what is missing.",
    waiting: "Waiting for you", nothing: "Nothing waits for you.", read: "Read the change", close: "Close", lines: "Lines of work", line: "Line", last: "Last run", done: "Merged", refused: "Refused", stuck: "Not solved", see: "See the list",
    alone: "words and data go live alone", waits: "waits for you", never: "Never", success: "done", failure: "failed", cancelled: "cancelled", running: "running", skipped: "skipped", in_progress: "running", queued: "queued", utc: "UTC", daily: "every day at",
    plan: "Used of the Claude plan", role: "Role", day: "Day", minutes: "min", week: "Weekly limit", now: "Five-hour limit", noUsage: "No AI role has worked yet.",
    diff: "The change", files: "files", cut: "This change is too long, so only its beginning is shown. Open it on GitHub to read all of it.", checks: "Tests", noChecks: "No tests ran on this change.", github: "Open on GitHub",
    approve: "Approve and merge", reject: "Refuse", sure: "Merge this change into the main branch?", sureCalls: "Merge it, and make the calls to other services shown above? They cannot be taken back.", asks: "may ask", proposes: "proposes, waits for you", lastCalls: "Last calls to other services", sureNo: "Refuse it? The company will not offer it again.", yes: "Yes, merge", yesNo: "Yes, refuse", back: "Not yet", merged: "Merged.", closed: "Refused.",
    lost: "NoosBridge does not answer. See whether noosbridge serve still runs, then load again.",
  },
};
let lang = localStorage.getItem("lang") || (navigator.language.startsWith("vi") ? "vi" : "en");
let token = "", folder = "", turn = 0;
const $ = id => document.getElementById(id);
const t = key => WORDS[lang][key] ?? key;

function el(tag, props = {}, ...children) {
  const {attrs = {}, ...rest} = props;
  const node = Object.assign(document.createElement(tag), rest);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  node.append(...children.filter(c => c !== null && c !== undefined && c !== false));
  return node;
}
// The engine writes its reports in English, for GitHub. Its own fixed words are said in the language of this page; what a role wrote stays as it is.
const SAID = {
  "What the check says:": "Lệnh kiểm cho biết:", "What the writer says:": "Vai viết cho biết:", "What a second role says that did not see the reasons of the first one:": "Vai soát, không được biết lý do của vai viết, cho biết:",
  "After your yes, a job without AI makes these calls. A merge is that yes:": "Khi bạn duyệt, một bước không có AI sẽ gọi những lệnh này. Ghép nghĩa là duyệt:", "What the writer asked other services:": "Vai viết đã hỏi các dịch vụ ngoài:",
  "A person has to decide, because:": "Cần bạn quyết định, vì:", "No problem found.": "Không thấy vấn đề gì.", "There is no review.": "Không có lượt soát.", "Solved:": "Đã giải:", "Not solved:": "Chưa giải:", "New:": "Mới phát sinh:",
  "company.yaml says that this line waits for a person": "company.yaml quy định dòng việc này chờ người duyệt", "departures.yaml says that code waits for a person": "departures.yaml quy định mã chờ người duyệt",
  "the reviewer still sees a problem": "vai soát vẫn thấy vấn đề", "there is no review": "không có lượt soát", "No program can prove that this task is done.": "Không máy nào chứng minh được là việc này đã xong.", "no program can prove that a task is done": "không máy nào chứng minh được là việc đã xong",
};
const said = line => lang === "vi" ? SAID[line.trim()] ?? line.replace(/^Problems before: (\d+)\. After: (\d+)\.$/, "Số vấn đề trước: $1. Sau: $2.") : line;

function when(cron) {
  const [minute, hour, ...rest] = cron.split(" ");
  if (!/^\d+$/.test(minute) || !/^\d+$/.test(hour) || rest.join(" ") !== "* * *") return `${cron} ${t("utc")}`;
  const at = new Date();
  at.setUTCHours(+hour, +minute, 0, 0);
  return `${t("daily")} ${at.toLocaleTimeString(lang === "vi" ? "vi-VN" : "en-GB", {hour: "2-digit", minute: "2-digit"})}`;
}
const button = (text, onclick, className = "") => el("button", {type: "button", className, onclick}, text);
const link = (text, href) => /^https:\/\/github\.com\//.test(href || "") ? el("a", {href, target: "_blank", rel: "noopener"}, text) : text;
const say = text => { $("live").textContent = text; };

async function call(path, meta = {}) {
  const send = () => fetch(path, {method: "POST", headers: {"X-NoosBridge-Token": token}, body: JSON.stringify({...meta, lang}) + "\n"});
  let response, data;
  try {
    response = token ? await send() : {status: 403};
    if (response.status === 403) {  // the first call, or noosbridge serve was started again
      token = (await (await fetch("/api/start")).json()).token;
      response = await send();
    }
    data = await response.json();
  } catch {
    throw new Error(t("lost"));
  }
  if (!response.ok) throw new Error(data.error);
  return data;
}

function words() {
  document.documentElement.lang = lang;
  document.title = `${t("title")} · NoosBridge`;
  for (const node of document.querySelectorAll("[data-t]")) node.textContent = t(node.dataset.t);
  $("language").textContent = t("other");
  $("language").lang = lang === "vi" ? "en" : "vi";
}

// ---------- The list ----------

async function list(data) {
  const {companies} = data || await call("/api/companies");
  if (!companies.some(c => c.folder === folder)) folder = companies[0]?.folder || "";
  $("list").replaceChildren(...companies.map(c => {
    const b = button("", () => { folder = c.folder; list({companies}).then(show); });
    b.append(c.name, el("small", {}, c.repository || c.folder));
    if (c.folder === folder) b.setAttribute("aria-current", "true");
    return el("li", {}, b);
  }));
  $("add-box").open = !companies.length;
  return companies.find(c => c.folder === folder);
}

// ---------- One company ----------

const run = r => !r ? el("span", {className: "empty"}, t("never")) : el("span", {},
  el("span", {className: "dot " + ({success: "good", failure: "hot"}[r.conclusion] || (r.status === "completed" ? "" : "warn"))}, link(t(r.conclusion || "running"), r.url)), " ",
  el("small", {}, new Date(r.createdAt).toLocaleString(lang === "vi" ? "vi-VN" : "en-GB", {dateStyle: "medium", timeStyle: "short"})));

async function show(chosen, data) {
  const mine = ++turn, main = $("main");
  if (!chosen) return main.replaceChildren(el("p", {className: "empty"}, t("none")));
  const forget = button(t("forget"), async () => show(await list(await call("/api/company/forget", {folder}))), "text");
  if (chosen.error) return main.replaceChildren(el("div", {}, el("h2", {}, chosen.name), el("p", {className: "error"}, chosen.error), forget));
  if (!data) {
    main.setAttribute("aria-busy", "true");
    if (main.dataset.folder !== folder) main.replaceChildren(el("p", {className: "empty"}, t("loading")));
    try {
      data = await call("/api/company", {folder});
    } catch (e) {
      if (mine === turn) main.replaceChildren(el("p", {className: "error", attrs: {role: "alert"}}, e.message), el("div", {className: "buttons"}, button(t("again"), () => show(chosen)), forget));
      return;
    } finally { main.removeAttribute("aria-busy"); }
  }
  if (mine !== turn) return;  // another company was chosen in the meantime
  main.dataset.folder = folder;
  const problem = el("p", {className: "error", attrs: {role: "alert"}});
  const flip = async (event) => {
    event.target.disabled = true;
    try { show(chosen, await call("/api/company/switch", {folder, on: !data.on})); } catch (e) { problem.textContent = e.message; event.target.disabled = false; }
  };
  const waiting = [...data.lines.flatMap(l => l.waiting), ...data.others];
  const usage = el("div", {}, el("p", {className: "empty"}, t("loading")));
  main.replaceChildren(
    el("div", {className: "title"},
      el("div", {}, el("h2", {}, data.name), el("p", {}, data.mission), el("p", {}, data.repository ? link(data.repository, `https://github.com/${data.repository}`) : t("offline"))),
      el("div", {className: "state"},
        data.repository && el("span", {className: "dot " + (data.on ? "good" : "")}, data.on === null ? t("unknown") : t(data.on ? "on" : "off") + (data.on && data.until ? `, ${t("until")} ${data.until}` : "")),
        data.on !== null && button(t(data.on ? "turnOff" : "turnOn"), flip)),
      problem),
    el("section", {}, el("h3", {}, `${t("waiting")}${waiting.length ? ` (${waiting.length})` : ""}`),
      waiting.length ? el("ul", {className: "list"}, ...waiting.map(p => {
        const place = el("li", {}, el("strong", {}, p.title));
        place.append(button(t("read"), e => read(place, p, e.target, chosen)));
        return place;
      })) : el("p", {className: "empty"}, t("nothing"))),
    el("section", {}, el("h3", {}, t("lines")), el("div", {className: "wrap"}, el("table", {},
      el("thead", {}, el("tr", {}, ...["line", "last", "done", "refused", "stuck"].map(k => el("th", {scope: "col"}, t(k))))),
      el("tbody", {}, ...data.lines.map(l => el("tr", {},
        el("td", {}, el("strong", {}, l.name), el("small", {}, `${t(l.alone ? "alone" : "waits")} · ${when(l.schedule_utc)}`),
          ...Object.entries(l.tools || {}).flatMap(([name, x]) => [["asks", x.reads], ["proposes", x.waits_for_you]].filter(([, some]) => some.length).map(([k, some]) => el("small", {}, `${name}, ${t(k)}: ${some.join(", ")}`)))),
        el("td", {}, run(l.last_run)), el("td", {className: "n"}, l.merged), el("td", {className: "n"}, l.closed_by_a_person),
        el("td", {}, l.stuck ? link(t("see"), l.stuck) : "0")))))),
      data.last_calls && el("p", {}, t("lastCalls") + ": ", run(data.last_calls))),
    el("section", {}, el("h3", {}, t("plan")), usage),
    el("div", {className: "buttons"}, button(t("again"), () => show(chosen)), forget));
  if (!data.repository) return usage.replaceChildren(el("p", {className: "empty"}, t("noUsage")));
  try {
    const rows = (await call("/api/company/usage", {folder})).usage;
    const part = x => x === null ? "" : el("span", {}, el("meter", {min: 0, max: 1, high: .75, value: x, attrs: {"aria-hidden": "true"}}), ` ${Math.round(x * 100)}%`);
    usage.replaceChildren(rows.length ? el("div", {className: "wrap"}, el("table", {},
      el("thead", {}, el("tr", {}, ...["role", "day", "week", "now"].map(k => el("th", {scope: "col"}, t(k))))),
      el("tbody", {}, ...rows.map(u => el("tr", {}, el("td", {}, u.role), el("td", {}, u.day, el("small", {}, `${u.minutes} ${t("minutes")}`)), el("td", {className: "n"}, part(u.week)), el("td", {className: "n"}, part(u.now)))))))
      : el("p", {className: "empty"}, t("noUsage")));
  } catch (e) { usage.replaceChildren(el("p", {className: "error"}, e.message)); }
}

// ---------- One change ----------

function text(body) {
  // The engine writes plain lines and blocks of text. Everything stays text here: words of an AI or a stranger never become a link or a picture.
  const parts = body.replace(/\r/g, "").replace(/<!--[\s\S]*?-->/g, "").split(/^```(?:text)?$/m);
  return parts.map((p, i) => i % 2 ? el("pre", {tabIndex: 0}, p.trim().split("\n").map(said).join("\n")) : el("div", {className: "said"}, ...p.trim().split(/\n{2,}/).map(x => el("p", {}, said(x.replace(/\*\*/g, "")))))).filter(n => n.textContent.trim());
}

function painted(diff) {
  let head = false;
  return el("pre", {className: "diff", tabIndex: 0}, ...diff.replace(/\n$/, "").split("\n").map(line => {
    if (line.startsWith("diff --git ")) { head = true; return el("span", {className: "file"}, line.replace(/^diff --git a\/(.*) b\/.*$/, "$1")); }
    if (line.startsWith("@@")) { head = false; return el("span", {className: "at"}, line); }
    if (head) return /^(new|deleted|old) /.test(line) ? el("span", {className: "at"}, line) : "";
    return el("span", {className: line[0] === "+" ? "plus" : line[0] === "-" ? "minus" : ""}, line);
  }));
}

async function read(place, p, opener, chosen) {
  opener.disabled = true;
  const box = el("li", {}, el("div", {className: "change"}, el("p", {className: "empty"}, t("loading"))));
  try {
    const c = await call("/api/company/change", {folder, number: p.number});
    const problem = el("p", {className: "error", attrs: {role: "alert"}}), bar = el("div", {className: "decide"});
    const close = () => { box.replaceWith(place); opener.disabled = false; opener.focus(); };
    const ask = (question, yes, approve) => {
      const go = button(yes, async () => {
        go.disabled = true;
        try {
          const data = await call("/api/company/decide", {folder, number: c.number, head: c.headRefOid, approve});
          say(t(approve ? "merged" : "closed"));
          await show(chosen, data);
          $("main").focus();
        } catch (e) { problem.textContent = e.message; first(); }
      }, "primary");
      bar.replaceChildren(problem, el("div", {className: "buttons"}, el("span", {}, question), go, button(t("back"), first)));
      go.focus();
    };
    const first = () => bar.replaceChildren(problem, el("div", {className: "buttons"},
      button(t("approve"), () => { problem.textContent = ""; ask(t(c.calls ? "sureCalls" : "sure"), t("yes"), true); }, "primary"), button(t("reject"), () => { problem.textContent = ""; ask(t("sureNo"), t("yesNo"), false); }), button(t("close"), close, "text")));
    first();
    const tone = {success: "good", failure: "hot", neutral: "", skipped: ""};
    box.firstChild.replaceChildren(el("h3", {tabIndex: -1}, c.title), el("p", {className: "hint"}, `+${c.additions} −${c.deletions}, ${c.changedFiles} ${t("files")} · `, link(t("github"), c.url)),
      ...text(c.body), el("div", {className: "said"}, el("p", {}, t("checks") + ":"), c.checks.length ? el("ul", {}, ...c.checks.map(k => el("li", {className: "dot " + (tone[k.state] ?? "warn")}, `${k.name}: ${t(k.state)}`))) : el("p", {className: "empty"}, t("noChecks"))),
      el("div", {className: "said"}, el("p", {}, t("diff") + ":"), c.cut && el("p", {className: "warn"}, t("cut")), painted(c.diff)), bar);
    place.replaceWith(box);
    box.querySelector("h3").focus();
  } catch (e) {
    opener.disabled = false;
    place.querySelector(".error")?.remove();
    place.append(el("p", {className: "error", attrs: {role: "alert"}}, e.message));
  }
}

$("add").addEventListener("submit", async event => {
  event.preventDefault();
  $("add-error").textContent = "";
  try {
    const wanted = $("folder").value.trim(), data = await call("/api/company/add", {folder: wanted});
    folder = data.companies.at(-1).folder;
    $("folder").value = "";
    show(await list(data));
  } catch (e) { $("add-error").textContent = e.message; $("folder").focus(); }
});
$("language").addEventListener("click", () => { lang = lang === "vi" ? "en" : "vi"; localStorage.setItem("lang", lang); words(); begin(); });
const begin = () => list().then(chosen => { delete $("main").dataset.folder; return show(chosen); }).catch(e => $("main").replaceChildren(el("p", {className: "error", attrs: {role: "alert"}}, e.message), button(t("again"), begin)));
words();
begin();
