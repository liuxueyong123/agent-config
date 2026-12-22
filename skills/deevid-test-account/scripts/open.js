// 由 account.py 拼上 `const INPUT = {...}` 后交给 ego-browser 执行。
// 密码只在这个进程里从钥匙串读出来、填进表单，不打印，报错时先抹掉。
const RESULT = "@@RESULT@@";
const report = (result) => console.log(RESULT + JSON.stringify(result));
let password = "";
const scrub = (text) => {
  const line = String(text).split("\n")[0];
  return password ? line.split(password).join("***") : line;
};

// 读登录态：只把邮箱带出页面，令牌留在页面里。
const readSession = (page) =>
  page.evaluate(() => {
    const parts = document.cookie
      .split("; ")
      .map((item) => [item.slice(0, item.indexOf("=")), item.slice(item.indexOf("=") + 1)])
      .filter(([name]) => /^sb-.+-auth-token(\.\d+)?$/.test(name))
      .sort(([a], [b]) => a.localeCompare(b, undefined, { numeric: true }));
    if (parts.length === 0) return null;
    try {
      const raw = parts.map(([, value]) => decodeURIComponent(value)).join("");
      const text = raw.startsWith("base64-")
        ? new TextDecoder().decode(
            Uint8Array.from(atob(raw.slice(7).replace(/-/g, "+").replace(/_/g, "/")), (c) =>
              c.charCodeAt(0),
            ),
          )
        : raw;
      return { email: JSON.parse(text).user?.email ?? null };
    } catch {
      return null;
    }
  });

// 用页面自己的登录态查套餐和积分。令牌失效时接口返回 401。
const readStatus = (page, input) =>
  page.evaluate(async ({ api }) => {
    const raw = document.cookie
      .split("; ")
      .map((item) => [item.slice(0, item.indexOf("=")), item.slice(item.indexOf("=") + 1)])
      .filter(([name]) => /^sb-.+-auth-token(\.\d+)?$/.test(name))
      .sort(([a], [b]) => a.localeCompare(b, undefined, { numeric: true }))
      .map(([, value]) => decodeURIComponent(value))
      .join("");
    const text = raw.startsWith("base64-")
      ? atob(raw.slice(7).replace(/-/g, "+").replace(/_/g, "/"))
      : raw;
    const headers = {
      Authorization: `Bearer ${JSON.parse(text).access_token}`,
      "Content-Type": "application/json",
      "x-client-source": "v2",
    };
    const plan = await fetch(`${api}/subscription/plan`, { headers, cache: "no-store" });
    if (!plan.ok) return { http: plan.status };
    const data = (await plan.json())?.data?.data ?? {};
    // 和前端 assemblePlanInfo 同一个算法：四类额度之和减去四类用量，等于侧栏显示的积分。
    const quota = data.message_quota ?? {};
    const sum = (...keys) => keys.reduce((total, key) => total + (quota[key] || 0), 0);
    const granted = sum(
      "subscription_quota_count",
      "once_pack_quota_count",
      "offer_quota_count",
      "invite_reward_quota_count",
    );
    const used = sum(
      "subscription_quota_used",
      "once_pack_used_count",
      "offer_used_count",
      "invite_reward_used_count",
    );
    return {
      http: plan.status,
      plan: data.subscription_plan ?? null,
      planType: data.subscription_plan_type ?? null,
      planEnds: data.subscription_end_time ?? null,
      credits: Math.max(0, granted - used),
    };
  }, input);

// 读登录态和查接口不用等页面加载完，导航提交就继续：dev 站点慢的时候 DOM 要等四十多秒。
// 本地开发服务第一次编译慢，超时放宽。
const open = (page, url) => page.goto(url, { waitUntil: "commit", timeout: 45_000 });

async function login(page) {
  const { execFileSync } = await import("node:child_process");
  try {
    password = execFileSync(
      "/usr/bin/security",
      ["find-generic-password", "-s", "deevid-e2e", "-a", INPUT.id, "-w"],
      { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], timeout: 30_000 },
    ).replace(/\n$/, "");
  } catch {
    return `钥匙串里读不到 ${INPUT.id} 的密码`;
  }
  const url = new URL(INPUT.url);
  url.searchParams.set("dialog", "login");
  await open(page, url.href);
  // 跳到别的站点时不填密码。
  if (new URL(await page.url()).origin !== url.origin) return "页面跳到了别的站点，没有填密码";
  // 全新的 profile 第一次要把前端的 JS 全下载一遍，实测 69 秒弹窗才出来，之后十几秒。
  await page.waitForSelector("[role=dialog] button[type=button]", { timeout: 100_000 });
  const hasForm = () => page.evaluate(() => !!document.querySelector("#auth-password"));
  if (!(await hasForm())) {
    // 弹窗里的按钮依次是 Google、Apple、邮箱。
    await page.evaluate(() => {
      const buttons = [...document.querySelectorAll("[role=dialog] button[type=button]")];
      buttons.at(-1)?.click();
    });
    await page.waitForSelector("#auth-password", { timeout: 10_000 });
  }
  const isSignIn = () =>
    page.evaluate(
      () => document.querySelector("#auth-password")?.autocomplete === "current-password",
    );
  if (!(await isSignIn())) {
    await page.evaluate(() => document.querySelector("[role=dialog] h2 + p button")?.click());
  }
  // 停在注册表单上提交会建出新账号，宁可不登录。
  if (!(await isSignIn())) return "没能切到登录表单，没有提交";
  await page.fill("#auth-email", INPUT.email, { clearFirst: true });
  await page.fill("#auth-password", password, { clearFirst: true });
  await page.click("form[name=auth] button[type=submit]");
  for (let i = 0; i < 40; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 500));
    const state = await page
      .evaluate(() => ({
        done: /(^|; )sb-[^=]+-auth-token(\.0)?=/.test(document.cookie),
        error: document.querySelector("form[name=auth] .bg-error-3")?.textContent?.trim() ?? "",
      }))
      .catch(() => ({ done: false, error: "" })); // 登录后页面可能正在刷新
    if (state.error) return `登录失败：${state.error}`;
    if (state.done) return "";
  }
  return "提交后 20 秒没有登录成功";
}

try {
  const profile = (await profiles()).find((item) => item.name === INPUT.id);
  if (!profile) throw new Error(`ego 里没有名为 ${INPUT.id} 的 profile`);
  const spaces = await listTaskSpaces();
  const existing = spaces.find((item) => item.name === INPUT.space);
  if (existing && existing.profileId !== profile.id) {
    throw new Error(`task space “${INPUT.space}” 用的是另一个 profile，换个名字`);
  }
  const sharedWith = spaces
    .filter((item) => INPUT.sameAccount.includes(item.profileName))
    .filter((item) => item.ownership !== "user" && item.name !== INPUT.space)
    .map((item) => item.name);
  const task = existing
    ? await useTaskSpace(INPUT.space)
    : await createTaskSpace(INPUT.space, { profileId: profile.id });
  const page = existing ? await task.newPage() : task.page("p1");
  const base = { id: INPUT.id, space: INPUT.space, page: page.label, sharedWith };

  await open(page, INPUT.url);
  let session = await readSession(page);
  if (!INPUT.email) {
    // 访客的分组跟着访客 ID 走，交给 account.py 记下来，切换分组时用。
    const visitorId = await page.evaluate(
      () => /(?:^|; )visitorId=([^;]+)/.exec(document.cookie)?.[1] ?? null,
    );
    const error = session ? "访客 profile 里有登录态" : undefined;
    report({ ...base, ok: !session, error, visitorId });
  } else {
    let status = session?.email === INPUT.email ? await readStatus(page, INPUT) : null;
    let signedIn = false;
    if (session && session.email !== INPUT.email) {
      throw new Error("这个 profile 登录着另一个账号，没有动它");
    }
    if (!status || status.http === 401) {
      const error = await login(page);
      if (error) throw new Error(error);
      signedIn = true;
      await open(page, INPUT.url);
      session = await readSession(page);
      if (session?.email !== INPUT.email) throw new Error("登录后的账号和清单不一致");
      status = await readStatus(page, INPUT);
    }
    if (status.http !== 200) throw new Error(`查套餐的接口返回 ${status.http}`);
    const loginState = signedIn ? "已登录（这次刚登录）" : "已登录（沿用原来的登录状态）";
    report({ ...base, ok: true, login: loginState, email: session.email, status });
  }
} catch (error) {
  report({ id: INPUT.id, space: INPUT.space, ok: false, error: scrub(error?.message ?? error) });
}
