"use strict";
/* Keeps the days right, filters the board and copies the command. The page is complete without it. */
(() => {
  for (const button of document.querySelectorAll("[data-done]")) {
    const label = button.textContent, code = button.parentElement.querySelector("code");
    button.setAttribute("aria-live", "polite");
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(code.textContent);
        button.textContent = button.dataset.done;
      } catch {
        getSelection().selectAllChildren(code);
        button.textContent = button.dataset.failed;
      }
      setTimeout(() => { button.textContent = label; }, 2000);
    });
  }

  const board = document.querySelector("[data-board]");
  if (!board) return;
  const words = JSON.parse(board.dataset.board), [lastCall, boarding] = words.limits;
  const rows = [...board.children], DAY = 864e5;

  // --- Days. A date with only a month counts as the last day of that month, as in noosbridge/registry.py
  const utc = date => { const [y, m, d] = date.split("-").map(Number); return d ? Date.UTC(y, m - 1, d) : Date.UTC(y, m, 0); };
  const built = utc(document.documentElement.dataset.built);
  let day = built;

  const put = (box, key, n, date) => {
    const [before, after] = words.phrases[key].replace("{date}", date).split("{n}"), b = document.createElement("b");
    b.textContent = n;
    box.replaceChildren(before, ...(after === undefined ? [] : [b, after]));
  };

  const setDays = () => {
    const now = new Date();
    // Nobody can open a page before it was built, so a clock that says so is wrong. West of London it may still be the day before
    const today = Math.max(built - DAY, Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()));
    if (today === day) return false;
    day = today;
    for (const row of rows) {
      const time = row.querySelector("time"), effect = row.dataset.e ?? "stops";
      const left = Math.round((utc(time.dateTime) - today) / DAY), n = Math.abs(left);
      const key = `${effect}_${left < 0 ? "gone" : "left"}_${n < 2 ? n : "n"}${time.dateTime.length === 10 ? "" : "_month"}`;
      put(row.querySelector(".left"), key, n, time.textContent);
      row.left = left;
      row.dataset.s = left < 0 ? (effect === "stops" ? "departed" : effect) : left <= lastCall ? "last-call" : left <= boarding ? "boarding" : "scheduled";
      row.querySelector(".state span").textContent = words.states[row.dataset.s];
    }
    const order = rows.toSorted?.((a, b) => (a.left < 0) - (b.left < 0) || Math.abs(a.left) - Math.abs(b.left)) ?? rows;
    if (order.some((row, i) => row !== rows[i])) {
      rows.splice(0, rows.length, ...order);
      board.append(...rows);
    }
    return true;
  };
  setDays();

  // --- Filters
  const form = document.querySelector(".filters");
  if (!form) {
    addEventListener("visibilitychange", setDays);
    return;
  }
  const LIMIT = matchMedia("(max-width: 46rem)").matches ? 12 : 25;
  const shown = document.getElementById("shown"), more = document.querySelector(".more"), none = document.querySelector(".none");
  const { q, category, provider } = form.elements, states = [...form.querySelectorAll("[type=checkbox]")];
  const plain = text => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/gi, "d").toLowerCase();
  const tight = text => text.replace(/[\s._/-]+/g, "");
  for (const row of rows) {
    row.text = plain(`${row.cells[1].textContent} ${row.cells[2].textContent} ${row.dataset.k ?? ""}`);
    row.tight = tight(row.text);
  }
  let slots = null, open = false;

  const count = () => {
    for (const box of states) box.parentElement.querySelector("b").textContent = rows.filter(row => row.dataset.s === box.value).length;
  };

  const draw = () => {
    const terms = plain(q.value).split(/\s+/).filter(Boolean), wanted = states.filter(box => box.checked).map(box => box.value);
    const hits = rows.filter(row => (!category.value || row.dataset.c === category.value) && (!provider.value || row.dataset.p === provider.value)
      && (!wanted.length || wanted.includes(row.dataset.s)) && terms.every(term => row.text.includes(term) || tight(term).length > 2 && row.tight.includes(tight(term))));
    const seen = open ? hits : hits.slice(0, LIMIT), visible = new Set(seen);
    let month = "";
    for (const row of rows) {
      row.hidden = !visible.has(row);
      row.classList.remove("turn", "month");
    }
    for (const row of seen) {
      const its = row.querySelector("time").dateTime.slice(0, 7);
      row.classList.toggle("month", month !== "" && its !== month);
      month = its;
    }
    shown.textContent = words.shown.replace("{shown}", seen.length).replace("{n}", hits.length || rows.length);
    more.hidden = seen.length === hits.length;
    more.textContent = words.all.replace("{n}", hits.length);
    none.hidden = hits.length > 0;
    board.parentElement.hidden = !hits.length;
    if (slots) { // like the real thing: a slot turns only when its text changes
      const turning = seen.slice(0, LIMIT).filter((row, i) => row !== slots[i] && (row.style.setProperty("--slot", i), true));
      void board.offsetWidth;
      for (const row of turning) row.classList.add("turn");
    }
    slots = seen;

    const view = new URLSearchParams();
    if (q.value.trim()) view.set("q", q.value.trim());
    if (category.value) view.set("category", category.value);
    if (provider.value) view.set("provider", provider.value);
    if (wanted.length) view.set("status", wanted.join(","));
    const search = `?${view}`.replaceAll("%2C", ",").replace(/^\?$/, "");
    if (search !== location.search) history.replaceState(null, "", location.pathname + search + location.hash);
    document.querySelector(".lang").search = search;
  };

  const read = () => {
    const view = new URLSearchParams(location.search), wanted = (view.get("status") ?? "").split(",");
    q.value = view.get("q") ?? "";
    category.value = view.get("category") ?? "";
    provider.value = view.get("provider") ?? "";
    if (category.selectedIndex < 0) category.value = "";
    if (provider.selectedIndex < 0) provider.value = "";
    for (const box of states) box.checked = wanted.includes(box.value);
  };

  form.addEventListener("submit", event => event.preventDefault());
  form.addEventListener("input", () => { open = false; draw(); });
  more.addEventListener("click", () => {
    const next = slots.length;
    open = true;
    draw();
    slots[next]?.querySelector("a").focus({ preventScroll: true });
  });
  none.querySelector("button").addEventListener("click", () => { form.reset(); history.replaceState(null, "", location.pathname); read(); open = false; draw(); q.focus(); });
  addEventListener("popstate", () => { read(); draw(); });
  addEventListener("visibilitychange", () => { if (setDays()) { count(); draw(); } });
  read();
  count();
  draw();
})();
