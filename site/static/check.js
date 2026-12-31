"use strict";
/* "Check your code": takes a repository, a folder or a text and shows what static/worker.js finds in it. */
(() => {
  const ways = document.querySelector(".ways"), { worker: address, engine, runtime, skip, words: said } = ways.dataset;
  const words = JSON.parse(said), skipped = new Set(skip.split(" "));
  const repoForm = ways.querySelector(".repo"), textForm = ways.querySelector(".text"), folder = ways.querySelector(".folder button"), chooser = ways.querySelector("[type=file]");
  const busy = document.querySelector(".busy"), status = busy.querySelector("p"), bar = busy.querySelector("progress");
  const answer = document.querySelector(".answer"), share = document.querySelector(".share");
  const absolute = path => new URL(path, document.baseURI).href;
  let worker;

  const fill = (key, values = {}) => words[key].replace(/\{(\w+)\}/g, (all, name) => values[name] ?? all);
  const show = (key, values) => {
    status.textContent = fill(key, values);
    busy.hidden = false;
  };

  // The worker is started from a blob, because then the policy of this page binds it too
  const send = message => {
    if (!worker) {
      worker = new Worker(URL.createObjectURL(new Blob([`import ${JSON.stringify(absolute(address))};`], { type: "text/javascript" })), { type: "module" });
      worker.onmessage = hear;
      worker.onerror = () => { stop("offline"); worker = undefined; };
    }
    worker.postMessage({ engine: absolute(engine), runtime: absolute(runtime), ...message });
  };
  const warm = () => send({ warm: true });

  const stop = (key, values) => {
    show(key, values);
    bar.hidden = true;
    busy.dataset.problem = key;
  };

  const begin = message => {
    const now = new Date(), two = n => String(n).padStart(2, "0");
    answer.hidden = share.hidden = bar.hidden = true;
    delete busy.dataset.problem;
    if (message.repo) {
      const url = new URL(location.pathname, location.href);
      url.search = `?repo=${message.repo}`;
      history.replaceState(null, "", url);
      share.querySelector("code").textContent = url.href;
    } else {
      history.replaceState(null, "", location.pathname);
    }
    bar.hidden = false;
    bar.removeAttribute("value");
    show("start");
    share.repo = message.repo;
    busy.scrollIntoView({ block: "nearest" });
    send({ lang: document.documentElement.lang, today: `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`, ...message });
  };

  const hear = ({ data }) => {
    if (data.state === "problem") {
      stop(data.key, data.values);
    } else if (data.state === "done") {
      busy.hidden = true;
      // Drawn by the same tested code as every page here, which escapes all names. Parsed apart, so nothing in it could run
      answer.replaceChildren(...new DOMParser().parseFromString(data.html, "text/html").body.childNodes);
      answer.hidden = false;
      share.hidden = !share.repo;
      answer.querySelector("h2").focus();
    } else {
      show(data.state, data);
      if (data.total) Object.assign(bar, { max: data.total, value: data.done });
    }
  };

  // --- A repository
  const field = repoForm.elements.repo;
  const NAME = /^(?:(?:https?:\/\/)?(?:www\.)?github\.com\/|git@github\.com:)?([\w-]+)\/([\w.-]+?)(?:\.git)?(?:[/?#].*)?$/;
  repoForm.addEventListener("submit", event => {
    event.preventDefault();
    const name = field.value.trim().match(NAME);
    if (!name) return stop("name");
    field.value = `${name[1]}/${name[2]}`;
    begin({ repo: field.value });
  });

  // --- A folder. Folders nobody wants to have read are left out at once, or a click could list 100,000 files of node_modules
  const inHandle = async (handle, path, files) => {
    for await (const item of handle.values()) {
      if (item.kind === "file") files.push({ path: path + item.name, file: item });
      else if (!skipped.has(item.name)) await inHandle(item, `${path}${item.name}/`, files);
    }
    return files;
  };
  const inEntry = async (entry, path, files) => {
    if (entry.isFile) {
      files.push({ path: path + entry.name, file: await new Promise((done, failed) => entry.file(done, failed)).catch(() => null) });
    } else if (path === null || !skipped.has(entry.name)) {
      const reader = entry.createReader(), inside = path === null ? "" : `${path}${entry.name}/`;
      for (let some; (some = await new Promise((done, failed) => reader.readEntries(done, failed)).catch(() => [])).length;) {
        for (const item of some) await inEntry(item, inside, files);
      }
    }
    return files;
  };
  folder.addEventListener("click", async () => {
    if (!window.showDirectoryPicker) return chooser.click();
    warm();
    try {
      begin({ files: await inHandle(await showDirectoryPicker(), "", []) });
    } catch (error) {
      if (error.name !== "AbortError") chooser.click();
    }
  });
  chooser.addEventListener("change", () => {
    const files = [...chooser.files].map(file => ({ path: file.webkitRelativePath.split("/").slice(1).join("/") || file.name, file }));
    if (files.length) begin({ files: files.filter(({ path }) => !path.split("/").slice(0, -1).some(name => skipped.has(name))) });
    chooser.value = "";
  });
  addEventListener("dragover", event => {
    if (event.dataTransfer.types.includes("Files")) event.preventDefault();
  });
  addEventListener("drop", async event => {
    const entries = [...event.dataTransfer.items].map(item => item.webkitGetAsEntry?.()).filter(Boolean);
    if (!entries.length) return;
    event.preventDefault();
    warm();
    const files = [], alone = entries.length === 1;
    for (const entry of entries) await inEntry(entry, alone && entry.isDirectory ? null : "", files);
    begin({ files: files.filter(({ file }) => file) });
  });

  // --- A text
  textForm.addEventListener("submit", event => {
    event.preventDefault();
    begin({ text: textForm.elements.text.value });
  });

  ways.addEventListener("focusin", warm, { once: true });  // so that Python is ready by the time there is something to read
  const wanted = new URLSearchParams(location.search).get("repo");
  if (wanted) {
    field.value = wanted;
    repoForm.requestSubmit();
  }
})();
