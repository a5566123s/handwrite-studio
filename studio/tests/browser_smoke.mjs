// Run against a local Studio with an installed Chrome or Edge. No npm packages.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdir, readFile, realpath, rm, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { randomUUID } from "node:crypto";
import { setTimeout as delay } from "node:timers/promises";

const [, , address = "http://127.0.0.1:8787", executable, song] = process.argv;
const site = new URL(address);
assert.equal(site.hostname, "127.0.0.1");
assert(executable, "Pass the installed Chrome or Edge executable as the second argument");
const work = resolve(fileURLToPath(new URL("../.studio", import.meta.url)));
await mkdir(work, { recursive: true });
const profile = join(work, "browser-" + randomUUID());
const chrome = spawn(executable, ["--headless=new", "--disable-gpu", "--disable-background-networking",
  "--disable-component-update", "--disable-sync", "--no-first-run", "--no-default-browser-check",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
  "--remote-debugging-port=0", "--user-data-dir=" + profile, "about:blank"],
{ windowsHide: true, stdio: ["ignore", "ignore", "pipe"] });
let stderr = "";
chrome.stderr.setEncoding("utf8");
chrome.stderr.on("data", (data) => { stderr = (stderr + data).slice(-2000); });
const exited = new Promise((resolveExit) => {
  chrome.once("exit", resolveExit);
  chrome.once("error", resolveExit);
});

async function until(callback, label) {
  for (let i = 0; i < 350; i++) {
    const result = await callback();
    if (result) return result;
    await delay(100);
  }
  throw new Error("Timed out waiting for " + label);
}

let socket;
try {
  const port = await until(async () => {
    if (chrome.exitCode !== null) throw new Error("Chrome exited during startup. " + stderr);
    const info = await readFile(join(profile, "DevToolsActivePort"), "utf8").catch(() => "");
    return info.split("\n")[0];
  }, "DevTools");
  const [page] = await fetch("http://127.0.0.1:" + port + "/json/list").then((r) => r.json());
  socket = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((resolveOpen, reject) => {
    socket.addEventListener("open", resolveOpen, { once: true });
    socket.addEventListener("error", reject, { once: true });
  });
  let sequence = 0;
  const pending = new Map();
  const errors = [];
  socket.addEventListener("message", (event) => {
    const payload = JSON.parse(event.data);
    if (payload.method === "Runtime.exceptionThrown") errors.push(payload.params.exceptionDetails.text);
    if (!pending.has(payload.id)) return;
    const { resolveCall, reject } = pending.get(payload.id);
    pending.delete(payload.id);
    if (payload.error) reject(new Error(payload.error.message));
    else resolveCall(payload.result);
  });
  function call(method, params = {}) {
    return new Promise((resolveCall, reject) => {
      const id = ++sequence;
      pending.set(id, { resolveCall, reject });
      socket.send(JSON.stringify({ id, method, params }));
    });
  }
  async function evaluate(expression) {
    const { result, exceptionDetails } = await call("Runtime.evaluate", { expression, returnByValue: true });
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description || exceptionDetails.text);
    return result.value;
  }
  await call("Runtime.enable");
  await call("Network.enable");
  await call("Network.setBlockedURLs", { urls: ["https://*", "http://localhost:*"] });
  await call("Page.navigate", { url: site.href });
  await until(() => evaluate("document.querySelector('#project-select')?.length"), "project selector");
  await evaluate("document.querySelector('#import-path').value = " + JSON.stringify(resolve(song)));
  await evaluate("document.querySelector('#import-form button[type=submit]').click()");
  await until(() => evaluate("document.querySelector('[data-style=Han]')?.value === 'static'"), "import");
  if (process.argv.includes("--noto")) {
    assert.equal(await evaluate("document.querySelector('#glyph-source-default option[value=noto]')?.textContent"), "Noto 黑体（实验）");
    await evaluate("document.querySelector('#glyph-source-default').value = 'noto'");
  }
  await evaluate(`document.querySelector('[data-style=Han]').value = 'cn';
     document.querySelector('[data-style=Nihon]').value = 'jp';
     document.querySelector('#project-form button[type=submit]').click()`);
  await until(() => evaluate("document.querySelector('#project-status')?.textContent === '工程已保存'"), "role map");
  if (process.argv.includes("--noto")) {
    assert.equal(await evaluate("document.querySelector('#glyph-source-default').value"), "noto");
    assert.equal(await evaluate("document.querySelector('[data-tab=glyph]').hidden"), true);
  }
  await evaluate("document.querySelector('[data-tab=style]').click()");
  await until(() => evaluate("document.querySelector('#still')?.naturalWidth"), "real preview");
  assert.equal(await evaluate("document.querySelector('#gold-enabled').checked"), true);
  await evaluate("document.querySelector('#gold-enabled').click()");
  assert.equal(await evaluate("document.querySelector('[data-section=gold]').hidden"), true);
  await until(() => evaluate("document.querySelector('#project-status').textContent === '已保存样式与参数'"), "save gold toggle");
  await call("Page.reload", {ignoreCache:true});
  await until(() => evaluate("document.querySelector('#gold-enabled')?.checked === false"), "reload gold toggle");
  await evaluate("document.querySelector('[data-tab=style]').click()");
  await until(() => evaluate("document.querySelector('#still')?.naturalWidth"), "plain preview");
  await evaluate(`document.querySelector('#writing-duration-enabled').click();
    const compact = document.querySelector('#compact');
    compact.value = 'paired';
    compact.dispatchEvent(new Event('change', {bubbles:true}));`);
  assert.equal(await evaluate("document.querySelector('#writing-duration-ms').value"), '500');
  await evaluate("document.querySelector('#export').click()");
  await until(() => evaluate("document.querySelector('#exports a')?.href.includes('effect_bilingual.ass')"), "export");
  assert.deepEqual(errors, []);
  console.log("Browser: import, roles, frame, duration and export passed");
} catch (error) {
  if (stderr) console.error(stderr.trim());
  throw error;
} finally {
  socket?.close();
  chrome.kill();
  await exited;
  const actual = await realpath(profile).catch((error) => {
    if (error.code !== "ENOENT") throw error;
    return null;
  });
  if (actual && dirname(actual) === await realpath(work)) {
    await rm(actual, { recursive: true, force: true, maxRetries: 5, retryDelay: 150 });
  }
}
