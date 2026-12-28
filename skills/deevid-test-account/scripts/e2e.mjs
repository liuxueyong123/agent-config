// Deevid e2e 的公用函数。在 ego-browser 脚本里用：
//   const e2e = await import("file:///…/deevid-test-account/scripts/e2e.mjs");
// 每个函数的第一个参数都是 page；用法清单见同目录上一层的 SKILL.md 第 4 节。
// 这里只放换个需求也用得上的；只服务某个场景的写在自己的脚本里。
// 页面里执行的代码（evaluate 的回调）看不到这个文件里的变量，要用的值从参数传进去。
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname } from "node:path";

// 测试环境的地址只登记在 dev-flow-stage 的 projects.json 里。
const PROJECTS = JSON.parse(
  await readFile(new URL("../../dev-flow-stage/projects.json", import.meta.url), "utf8"),
);
export const SITE = PROJECTS["deevid-frontend-v2"].devUrls.site;
const API = PROJECTS["apollo-backend"].devUrls.api;
const CONTROLS =
  "button,a,[role=button],[role=menuitem],[role=menuitemradio],[role=menuitemcheckbox],[role=option],[role=tab],[role=radio],[role=switch],[role=checkbox]";

export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// 每隔 every 毫秒看一次，check 返回真值就返回它；到时间返回 null，不抛错。
export async function until(check, { timeout = 30_000, every = 500 } = {}) {
  const deadline = Date.now() + timeout;
  for (;;) {
    const value = await check();
    if (value) return value;
    if (Date.now() + every > deadline) return null;
    await sleep(every);
  }
}

// ---------- 页面 ----------

// 固定视口，并让页面以为自己有焦点（不然动画、快捷键和部分轮询会停）。
// 只在这一次脚本里有效，每个脚本开头都要调。
export async function prepare(page, { width = 1440, height = 900 } = {}) {
  await page.cdp("Emulation.setFocusEmulationEnabled", { enabled: true });
  await page.cdp("Emulation.setDeviceMetricsOverride", {
    width,
    height,
    deviceScaleFactor: 1,
    mobile: false,
  });
}

// 截图偶尔会卡住，单次限时、最多试 3 次。返回文件路径，都不行才抛错。
export async function shot(page, path) {
  await mkdir(dirname(path), { recursive: true });
  let last;
  for (let i = 0; i < 3; i += 1) {
    try {
      const { data } = await page.cdp("Page.captureScreenshot", { format: "png" }, { timeout: 8000 });
      await writeFile(path, Buffer.from(data, "base64"));
      return path;
    } catch (error) {
      last = error;
      await sleep(500);
    }
  }
  throw new Error(`截图 3 次都没成功：${String(last?.message ?? last).split("\n")[0]}`);
}

// 找可见的控件：name 是字符串时和 aria-label、整段文字或第一行文字完全相等，是正则时匹配其中一个。
// within 限定范围（CSS 选择器，有多个时取最后一个可见的，也就是最上层的弹窗、菜单）。
// 同名的有几个时，只有一个没被挡住就用它。切到时间线后画布还留在页面里，所以要排除看不见的层。
async function locate(page, name, { within, nth } = {}) {
  const pattern = name instanceof RegExp ? { source: name.source, flags: name.flags } : null;
  return page.evaluate(
    ({ name, pattern, within, nth, controls }) => {
      const visible = (element) => {
        const box = element.getBoundingClientRect();
        return (
          box.width > 0 &&
          box.height > 0 &&
          !element.closest("[inert]") &&
          element.checkVisibility({ opacityProperty: true, visibilityProperty: true })
        );
      };
      const reachable = (element) => {
        const box = element.getBoundingClientRect();
        const top = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
        return !!top && (element.contains(top) || top.contains(element));
      };
      const root = within
        ? [...document.querySelectorAll(within)].filter(visible).at(-1)
        : document;
      if (!root) return { error: `没有可见的 ${within}` };
      const names = (element) => {
        const text = (element.innerText ?? "").trim();
        const label = (element.getAttribute("aria-label") ?? "").trim();
        return [label, text.replace(/\s*\n\s*/g, " "), text.split("\n")[0].trim()].filter(Boolean);
      };
      const regex = pattern && new RegExp(pattern.source, pattern.flags.replace("g", ""));
      const all = [...root.querySelectorAll(controls)].filter(visible);
      let found = all.filter((element) =>
        names(element).some((text) => (regex ? regex.test(text) : text === name)),
      );
      if (found.length > 1 && nth === undefined) {
        const clear = found.filter(reachable);
        if (clear.length === 1) found = clear;
      }
      const list = (elements) => elements.map((element) => names(element)[0]?.slice(0, 40)).filter(Boolean);
      if (found.length === 0) return { error: "没找到", seen: list(all).slice(0, 60) };
      if (found.length > 1 && nth === undefined) {
        return { error: `有 ${found.length} 个，用 nth 或 within 指定`, seen: list(found) };
      }
      const element = found.at(nth ?? 0);
      if (!element) return { error: `只有 ${found.length} 个，没有第 ${nth} 个`, seen: list(found) };
      element.scrollIntoView({ block: "nearest", inline: "nearest" });
      const box = element.getBoundingClientRect();
      return {
        x: box.x + box.width / 2,
        y: box.y + box.height / 2,
        text: names(element)[0],
        disabled: element.disabled === true || element.getAttribute("aria-disabled") === "true",
        covered: !reachable(element),
      };
    },
    { name: pattern ? "" : name, pattern, within, nth, controls: CONTROLS },
  );
}

// 点一个控件，用真实的鼠标事件。会等它出现、变得可点；等不到时抛错，错误里列出当时看得见的控件。
export async function click(page, name, { within, nth, button = "left", timeout = 10_000 } = {}) {
  let last;
  const target = await until(
    async () => {
      last = await locate(page, name, { within, nth });
      return !last.error && !last.disabled && !last.covered && last;
    },
    { timeout, every: 300 },
  );
  if (!target) {
    const why = last.error ?? (last.disabled ? "是禁用状态" : "被别的元素挡住");
    throw new Error(`点不了 ${name}：${why}${last.seen ? `。看得见的有：${last.seen.join("、")}` : ""}`);
  }
  await page.mouse.click(target.x, target.y, { button, label: "click control" });
  return target.text;
}

// 控件现在的状态，不点。没有时返回 null。
export async function control(page, name, options) {
  const found = await locate(page, name, { nth: 0, ...options });
  return found.error ? null : found;
}

// 当前开着的弹窗、菜单、浮层和提示气泡里的文字，禁用的按钮单独列出。
export const overlays = (page) =>
  page.evaluate(() => {
    const selector =
      "[role=dialog],[role=alertdialog],[role=menu],[role=listbox],[role=tooltip],[data-radix-popper-content-wrapper]";
    const open = [...document.querySelectorAll(selector)].filter((element) => {
      const box = element.getBoundingClientRect();
      return box.width > 1 && box.height > 1 && !element.parentElement?.closest(selector);
    });
    return open.map((element) => ({
      kind:
        element.getAttribute("role") ??
        element.querySelector("[role=menu],[role=listbox],[role=tooltip],[role=dialog]")?.getAttribute("role") ??
        "popover",
      text: element.innerText.trim().replace(/\s*\n+\s*/g, " | "),
      disabled: [...element.querySelectorAll("button,[role=menuitem],[role=option]")]
        .filter((item) => item.disabled || item.getAttribute("aria-disabled") === "true")
        .map((item) => (item.innerText || item.getAttribute("aria-label") || "").trim()),
    }));
  });

// 开始记提示条和发往后端的写请求（非 GET，不含查进度的轮询）。整页刷新后记录就没了，要重新调一次；重复调没有影响。
export const record = (page) =>
  page.evaluate((api) => {
    if (window.__e2eLog) return;
    const log = (window.__e2eLog = { start: Date.now(), toasts: [], requests: [] });
    const shown = new WeakMap();
    const scan = () => {
      for (const element of document.querySelectorAll("[role=alert],[data-sonner-toast]")) {
        const text = element.innerText.trim().replace(/\s*\n+\s*/g, " | ");
        if (!text || shown.get(element) === text) continue;
        shown.set(element, text);
        log.toasts.push({ at: Date.now() - log.start, text: text.slice(0, 300) });
      }
    };
    scan();
    new MutationObserver(scan).observe(document.documentElement, {
      childList: true,
      subtree: true,
      characterData: true,
    });
    const original = window.fetch;
    window.fetch = async function (input, init) {
      const url = input instanceof Request ? input.url : String(input);
      const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();
      const noise = /\/event\/report|\/progress\/batch|\/canvas\/nodes\/task$/;
      if (!url.startsWith(api) || method === "GET" || noise.test(url)) {
        return original.apply(this, arguments);
      }
      const row = { at: Date.now() - log.start, method, path: url.slice(api.length) };
      if (typeof init?.body === "string") row.body = init.body.slice(0, 6000);
      log.requests.push(row);
      try {
        const response = await original.apply(this, arguments);
        row.status = response.status;
        response
          .clone()
          .text()
          .then((text) => (row.response = text.slice(0, 3000)))
          .catch(() => {});
        return response;
      } catch (error) {
        row.status = 0;
        throw error;
      }
    };
  }, API);

// 记到的内容：{ toasts: [{at, text}], requests: [{at, method, path, body, status, response}] }，at 是开始记之后的毫秒数。
export const recorded = (page) =>
  page.evaluate(() => {
    if (!window.__e2eLog) throw new Error("还没调 record，或者页面整个刷新过");
    const { toasts, requests } = window.__e2eLog;
    return { toasts, requests };
  });

// 等一条匹配的提示条，返回它的文字；没等到返回 null。要先调 record，一闪而过的也算。
export const waitToast = (page, pattern, { timeout = 30_000 } = {}) =>
  until(async () => (await recorded(page)).toasts.findLast((toast) => pattern.test(toast.text))?.text, {
    timeout,
  });

// ---------- 接口 ----------

// 用页面的登录态调测试环境的后端，一次可以给多个 [方法, 路径, 请求体]，按顺序返回 { status, body }。
// 令牌留在页面里。evaluate 单次最多 15 秒，所以分几轮跑；到时间还没跑到的返回 null。
// 请求没发成时 status 是 0、body 是原因：GET 会再试两次，写请求可能已经生效，不重发。
export async function apiMany(page, requests, { timeout = 40_000, concurrency = 6 } = {}) {
  const results = Array(requests.length).fill(null);
  const deadline = Date.now() + timeout;
  const tries = Array(requests.length).fill(0);
  let rest = requests.map((_, index) => index);
  while (rest.length > 0 && Date.now() < deadline) {
    const batch = rest.slice(0, 60);
    const part = await page.evaluate(
      async ({ api, batch, concurrency }) => {
        const raw = document.cookie
          .split("; ")
          .map((item) => [item.slice(0, item.indexOf("=")), item.slice(item.indexOf("=") + 1)])
          .filter(([name]) => /^sb-.+-auth-token(\.\d+)?$/.test(name))
          .sort(([a], [b]) => a.localeCompare(b, undefined, { numeric: true }))
          .map(([, value]) => decodeURIComponent(value))
          .join("");
        if (!raw) throw new Error("页面没有登录");
        const text = raw.startsWith("base64-")
          ? atob(raw.slice(7).replace(/-/g, "+").replace(/_/g, "/"))
          : raw;
        const headers = {
          Authorization: `Bearer ${JSON.parse(text).access_token}`,
          "Content-Type": "application/json",
          "x-client-source": "v2",
        };
        const began = Date.now();
        const out = Array(batch.length).fill(null);
        let next = 0;
        const worker = async () => {
          while (next < batch.length && Date.now() - began < 7000) {
            const index = next++;
            const [method, path, body] = batch[index];
            const signal = AbortSignal.timeout(Math.max(1000, 12_500 - (Date.now() - began)));
            try {
              const response = await fetch(api + path, {
                method,
                headers,
                signal,
                cache: "no-store",
                // 没给请求体时，传进页面的是 null。
                body: body == null ? undefined : JSON.stringify(body),
              });
              const text = await response.text();
              let parsed;
              try {
                parsed = JSON.parse(text);
              } catch {
                parsed = text.slice(0, 500);
              }
              out[index] = { status: response.status, body: parsed };
            } catch (error) {
              out[index] = { status: 0, body: String(error) };
            }
          }
        };
        await Promise.all(Array.from({ length: concurrency }, worker));
        return out;
      },
      { api: API, batch: batch.map((index) => requests[index]), concurrency },
    );
    batch.forEach((index, i) => {
      results[index] = part[i];
      if (part[i]) tries[index] += 1;
    });
    rest = rest.filter((index) => {
      const failedGet = results[index]?.status === 0 && requests[index][0] === "GET";
      return !results[index] || (failedGet && tries[index] < 3);
    });
  }
  return results;
}

// 调一个接口，返回后端包了两层的 data 里面的内容；不是 2xx 时抛错。
export async function api(page, method, path, body) {
  const [result] = await apiMany(page, [[method, path, body]]);
  if (!result) throw new Error(`${method} ${path} 超时`);
  if (result.status === 0) throw new Error(`${method} ${path} 没发成：${result.body}`);
  if (result.status < 200 || result.status >= 300) {
    throw new Error(`${method} ${path} 返回 ${result.status}：${JSON.stringify(result.body).slice(0, 300)}`);
  }
  return result.body?.data?.data ?? result.body?.data ?? result.body;
}

// ---------- 生成任务 ----------

// 账号最近的素材和它们的任务状态，新的在前；给了 projectId 时只看这个项目的。type 是 VIDEO、IMAGE 或 AUDIO。
// state 为 null 的不是生成出来的，比如上传的。
export async function assets(page, type, { projectId, limit = 50 } = {}) {
  const { groups = [] } = await api(page, "GET", `/my-assets?assetType=${type}&limit=${limit}`);
  return groups
    .flatMap((group) => group.items ?? [])
    .map((item) => ({
      id: item.id,
      title: item.title ?? null,
      state: item.detail?.creation?.taskState ?? null,
      projectId: item.projectAssociation?.directProjectId ?? null,
    }))
    .filter((item) => !projectId || item.projectId === projectId);
}

// 等项目里至少有 count 个这种素材，而且都生成结束（成功或失败都算）。
// 生成视频要好几分钟：timeout 别超过命令的超时，没等完时 done 是 false，再调一次接着等。
export async function waitAssets(page, type, projectId, { count = 1, timeout = 90_000 } = {}) {
  let items = [];
  const done = await until(
    async () => {
      items = await assets(page, type, { projectId });
      return items.length >= count && items.every(({ state }) => !state || /SUCCESS|FAIL/.test(state));
    },
    { timeout, every: 5000 },
  );
  return { done: Boolean(done), items };
}

// ---------- 项目和画布 ----------

// 新建一个空项目并停在它的画布上，返回项目 id。
export async function newProject(page, { site = SITE } = {}) {
  await page.goto(`${site}/app/projects`, { waitUntil: "commit", timeout: 45_000 });
  await click(page, "New project", { nth: 0, timeout: 45_000 });
  const id = await until(
    async () => /projects\/([0-9a-f-]{36})/.exec(await page.url())?.[1],
    { timeout: 30_000 },
  );
  if (!id) throw new Error("点了 New project，30 秒没有进到新项目");
  await waitCanvas(page);
  return id;
}

// 打开项目的画布，等到能操作。
export async function openCanvas(page, projectId, { site = SITE } = {}) {
  await page.goto(`${site}/app/projects/${projectId}/canvas`, { waitUntil: "commit", timeout: 45_000 });
  await waitCanvas(page);
}

async function waitCanvas(page) {
  await page.waitForSelector(".react-flow__viewport", { timeout: 60_000 });
  await settle(page);
}

// 等画布停下来：平移、缩放动画结束，节点的位置和大小也不再变。
export async function settle(page, { timeout = 10_000 } = {}) {
  let previous = "";
  let same = 0;
  return until(
    async () => {
      const now = await page.evaluate(() =>
        [...document.querySelectorAll(".react-flow__viewport,.react-flow__node")]
          .map((element) => `${element.style.transform}${element.offsetWidth}x${element.offsetHeight}`)
          .join(),
      );
      same = now === previous ? same + 1 : 0;
      previous = now;
      return same >= 3;
    },
    { timeout, every: 120 },
  );
}

// 画布上的节点：标题、选中没有、在屏幕上的位置。
export const nodes = (page) =>
  page.evaluate(() =>
    [...document.querySelectorAll(".react-flow__node")].map((node) => {
      const box = node.getBoundingClientRect();
      const title = node.querySelector('button[aria-label="Rename node"]')?.innerText.trim();
      return {
        id: node.dataset.id,
        title: title ?? null,
        selected: node.classList.contains("selected"),
        text: node.innerText.trim().replace(/\s*\n+\s*/g, " | ").slice(0, 160),
        x: Math.round(box.x),
        y: Math.round(box.y),
        width: Math.round(box.width),
        height: Math.round(box.height),
      };
    }),
  );

// 节点上没被挡住、又不是按钮的一点。which 是节点标题，或者节点 id 的开头。
async function nodePoint(page, which) {
  const point = await page.evaluate((which) => {
    const all = [...document.querySelectorAll(".react-flow__node")];
    const title = (node) =>
      node.querySelector('button[aria-label="Rename node"]')?.innerText.trim();
    const found = all.filter((node) => title(node) === which);
    const matched = found.length > 0 ? found : all.filter((node) => node.dataset.id.startsWith(which));
    if (matched.length !== 1) return { error: `匹配到 ${matched.length} 个节点` };
    const box = matched[0].getBoundingClientRect();
    for (const fy of [0.5, 0.35, 0.65, 0.2, 0.8, 0.1, 0.9]) {
      for (const fx of [0.5, 0.3, 0.7, 0.15, 0.85]) {
        const x = box.x + box.width * fx;
        const y = box.y + box.height * fy;
        const top = document.elementFromPoint(x, y);
        if (top && matched[0].contains(top) && !top.closest("button,input,textarea,[contenteditable=true]")) {
          return { x, y };
        }
      }
    }
    return { error: "节点不在屏幕里，或者被挡住了" };
  }, which);
  if (point.error) throw new Error(`点不到节点 ${which}：${point.error}`);
  return point;
}

export async function selectNode(page, which) {
  const { x, y } = await nodePoint(page, which);
  await page.mouse.click(x, y, { label: "select node" });
  const selected = await until(
    async () => (await nodes(page)).find((n) => n.selected && (n.title === which || n.id.startsWith(which))),
    { timeout: 5000, every: 200 },
  );
  if (!selected) throw new Error(`点了节点 ${which}，没有选中`);
  return selected;
}

// 右键节点，返回菜单里的文字。接着用 click(page, "<菜单项>", { within: "[role=menu]" }) 点。
export async function nodeMenu(page, which) {
  const { x, y } = await nodePoint(page, which);
  await page.mouse.click(x, y, { button: "right", label: "open node menu" });
  await page.waitForSelector("[role=menu]", { timeout: 5000 });
  return (await overlays(page)).filter((item) => item.kind === "menu");
}

// 画布上的一块空白处，用来取消选中或右键空白。没有时返回 null。
export const blankPoint = (page) =>
  page.evaluate(() => {
    const box = document.querySelector(".react-flow").getBoundingClientRect();
    for (let y = box.top + 60; y < box.bottom - 20; y += 17) {
      for (let x = box.right - 20; x > box.left + 20; x -= 23) {
        if (document.elementFromPoint(x, y)?.classList.contains("react-flow__pane")) return { x, y };
      }
    }
    return null;
  });

// 让全部节点都进到屏幕里。
export async function fitCanvas(page) {
  await page.keyboard.press("Meta+Shift+1");
  await settle(page);
}

// ---------- 时间线 ----------

// 时间线上的视频和音频片段。字幕片段没有 data-clip-id，不在里面。
export const clips = (page) =>
  page.evaluate(() =>
    [...document.querySelectorAll("[data-clip-id]")]
      .map((clip) => {
        const box = clip.getBoundingClientRect();
        return {
          id: clip.dataset.clipId,
          label: clip.getAttribute("aria-label"),
          text: clip.innerText.trim().replace(/\s*\n+\s*/g, " | ").slice(0, 120),
          x: Math.round(box.x),
          y: Math.round(box.y),
          width: Math.round(box.width),
          height: Math.round(box.height),
        };
      })
      .filter((clip) => clip.width > 0),
  );

// ---------- 和 agent 对话 ----------

// 等 agent 空下来：连续 4 秒没有停止按钮。没等到返回 false，再调一次接着等。
export async function waitChat(page, { timeout = 90_000 } = {}) {
  let idle = 0;
  const done = await until(
    async () => {
      const running = await page.evaluate(
        () => !!document.querySelector('button[aria-label^="Stop"]'),
      );
      idle = running ? 0 : idle + 1;
      return idle >= 4;
    },
    { timeout, every: 1000 },
  );
  return Boolean(done);
}

// 发一条消息。agent 还在回复时先等它结束。发完就返回，用 waitChat 等回复。
export async function sendChat(page, text) {
  if (!(await waitChat(page, { timeout: 60_000 }))) throw new Error("agent 还在回复，没有发送");
  const focused = await page.evaluate(() => {
    const send = [...document.querySelectorAll('button[aria-label="Send message"]')].at(-1);
    let scope = send;
    while (scope && !scope.querySelector("[contenteditable=true]")) scope = scope.parentElement;
    const editor = scope?.querySelector("[contenteditable=true]");
    editor?.focus();
    return Boolean(editor);
  });
  if (!focused) throw new Error("没找到聊天输入框；聊天面板收起来时先 click(page, \"Agent\") 展开");
  await page.keyboard.insertText(text);
  await click(page, "Send message", { nth: -1 });
  const sent = await until(
    () => page.evaluate(() => !!document.querySelector('button[aria-label^="Stop"]')),
    { timeout: 15_000, every: 200 },
  );
  if (!sent) throw new Error("点了发送，15 秒没看到 agent 开始回复");
}

// 对话区最后 length 个字，会先滚到底。
export const chatText = (page, { length = 2000 } = {}) =>
  page.evaluate((length) => {
    let scope = [...document.querySelectorAll('button[aria-label="Send message"],button[aria-label^="Stop"]')].at(-1);
    for (; scope; scope = scope.parentElement) {
      const list = [...scope.querySelectorAll("div")].find(
        (element) =>
          /auto|scroll/.test(getComputedStyle(element).overflowY) &&
          element.clientHeight > 120 &&
          !element.querySelector("[contenteditable=true]") &&
          !element.closest("[contenteditable=true]"),
      );
      if (list) {
        list.scrollTop = list.scrollHeight;
        return list.innerText.trim().slice(-length);
      }
    }
    return null;
  }, length);
