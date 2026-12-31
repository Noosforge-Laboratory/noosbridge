/* The scan of "Check your code": runs site/browser.py on Python for the browser, away from the page so that it stays smooth.
   One check at a time; a new one ends the one before. */
const API = "https://api.github.com/repos/", RAW = "https://raw.githubusercontent.com/";
const LARGEST = 2e6, AT_ONCE = 32;  // bytes as scan.MAX_BYTES
let engine, ready = false, job = 0;

class Problem extends Error {
  constructor(key, values = {}) {
    super(key);
    Object.assign(this, { key, values });
  }
}

const start = ({ runtime, engine: packed }) => engine ??= (async () => {
  const [{ loadPyodide }, files] = await Promise.all([
    import(`${runtime}pyodide.mjs`),
    fetch(packed).then(answer => answer.ok ? answer.arrayBuffer() : Promise.reject(new Problem("offline"))),
  ]);
  const python = await loadPyodide({ indexURL: runtime });
  python.unpackArchive(files, "zip", { extractDir: "/engine" });
  python.runPython("import sys; sys.path.insert(0, '/engine')");
  const browser = python.pyimport("browser");
  ready = true;
  return { browser, providers: browser.load(), bytes: raw => python.toPy(raw).tobytes() };
})();

const ask = async (url, options) => {
  try {
    return await fetch(url, options);
  } catch {
    throw new Problem("offline");
  }
};

const inRepository = async repo => {
  const answer = await ask(`${API}${repo}/git/trees/HEAD?recursive=1`, { headers: { Accept: "application/vnd.github+json" } });
  if (answer.status === 403 || answer.status === 429) {
    const again = new Date((answer.headers.get("x-ratelimit-reset") || Date.now() / 1000 + 3600) * 1000);
    throw new Problem("limit", { time: again.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) });
  }
  if (answer.status === 409) throw new Problem("empty");
  if (!answer.ok) throw new Problem("missing", { name: repo });
  const { tree } = await answer.json();
  return tree.filter(file => file.type === "blob" && file.mode !== "120000" && file.size <= LARGEST).map(({ path }) => ({
    path,
    bytes: async () => {
      const file = await ask(`${RAW}${repo}/HEAD/${path.split("/").map(encodeURIComponent).join("/")}`);
      return file.ok ? file.arrayBuffer() : null;
    },
  }));
};

const onDisk = files => files.map(({ path, file }) => ({
  path,
  bytes: async () => {
    try {
      const found = file.getFile ? await file.getFile() : file;
      return found.size <= LARGEST ? await found.arrayBuffer() : undefined;  // the command leaves those out as well
    } catch {
      return null;  // gone or locked since it was listed
    }
  },
}));

const run = async (message, now) => {
  const say = (state, values) => { if (now === job) postMessage({ state, ...values }); };
  say(!ready ? "start" : message.repo ? "list" : "look");
  const [{ browser, providers, bytes }, files] = await Promise.all([start(message), message.repo ? inRepository(message.repo) : onDisk(message.files ?? [])]);
  if (now !== job) return;
  const check = browser.Check(message.lang, message.today, providers);
  try {
    if (message.text !== undefined) {
      check.paste(message.text);
    } else {
      const chosen = JSON.parse(browser.choose(check, JSON.stringify(files.map(file => file.path)), message.repo ? browser.MOST : 0));
      if (!chosen.length) throw new Problem("empty");
      let next = 0, done = 0, found = 0, said = 0;
      await Promise.all(Array.from({ length: AT_ONCE }, async () => {
        while (next < chosen.length && now === job) {
          const { path, bytes: read } = files[chosen[next++]], raw = await read();
          if (now !== job) return;
          if (raw) found = check.read(path, bytes(new Uint8Array(raw)));
          else if (raw === undefined) check.missed += 1;
          done++;
          if (performance.now() - said > 100) {
            said = performance.now();
            say("read", { done, total: chosen.length, found });
          }
        }
      }));
    }
    if (now === job) say("done", { html: check.html(message.repo ?? "") });
  } finally {
    check.destroy();
  }
};

onmessage = async ({ data }) => {
  if (data.warm) {
    start(data).catch(() => { engine = undefined; });
    return;
  }
  const now = ++job;
  try {
    await run(data, now);
  } catch (error) {
    if (!(error instanceof Problem) || error.key === "offline") engine = (await engine?.catch(() => undefined)) && engine;
    if (now === job) postMessage({ state: "problem", key: error.key ?? "failed", values: error.values ?? { why: String(error.message ?? error).trim().split("\n").pop() } });
  }
};
