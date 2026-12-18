import { chromium } from "playwright-core";
import fs from "node:fs";
import { execFileSync } from "node:child_process";
import assert from "node:assert/strict";

const browser = await chromium.launch({ channel: "msedge", headless: true });
const base = process.env.TEST_WEB_URL || "http://127.0.0.1:8765";
const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
page.setDefaultTimeout(15000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const press = async (name) =>
  page.getByRole("button", { name, exact: true }).first().click();
const see = async (t) =>
  page.getByText(t, { exact: true }).first().waitFor({ state: "visible" });
const snap = async (name) =>
  page.screenshot({
    path: "../.runtime/" + name + ".png",
    fullPage: true,
    animations: "disabled",
  });
try {
  await page.goto(base);
  await see("打开开发工作台");
  const code = execFileSync(
    fs.realpathSync("../.venv/Scripts/python.exe"),
    ["-c", "from backend import db;print(db.ticket())"],
    { cwd: "..", encoding: "utf8" },
  ).trim();
  await page.locator("input[type=password]").fill(code);
  await press("进入工作台");
  await see("教学智能体工作台");
  await snap("overview");
  await press("新建智能体");
  await see("能力说明");
  await press("关闭");
  await press("课程知识库");
  await press("检索");
  await page.locator(".chunk").first().waitFor();
  assert.match(await page.locator(".chunk").first().innerText(), /第 15 页/);
  await snap("library");
  await press("智能体管理");
  await page.locator("[title=编辑智能体]").first().click();
  await see("系统提示词");
  await press("关闭");
  await press("模型管理");
  await press("测试连接");
  await see("测试问题");
  await press("关闭");
  await press("教学数据库");
  await see("学生记录");
  await press("运行日志");
  await see("耗时");
  await press("协作调试");
  await page.locator(".taskRow").first().click();
  await page.locator(".trace").first().waitFor();
  assert.equal(await page.locator(".trace").count(), 2);
  await snap("trace");
  await press("关闭");
  for (const width of [1366, 1024, 390]) {
    await page.setViewportSize({ width, height: 850 });
    for (let i = 0; i < 7; i++) {
      if (width <= 1100) await page.locator("header .mobile").click();
      await page.locator("nav button").nth(i).click();
      if (i === 0) await snap("screen-" + width);
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      );
      assert.equal(
        overflow,
        0,
        "horizontal overflow at " + width + " page " + i,
      );
    }
  }
  await page.setViewportSize({ width: 1280, height: 860 });
  await page.route("**/api/health", (route) =>
    route.fulfill({ status: 503, body: "{}" }),
  );
  await page.locator("header [title=刷新数据]").click();
  await see("服务离线");
  await page.unroute("**/api/health");
  await page.locator("header [title=刷新数据]").click();
  await see("服务已连接");
  assert.deepEqual(errors, []);
  console.log(
    "PASS login, overview, 7 pages (desktop/tablet/mobile), editor, knowledge search, model dialog, task trace, offline and recovery",
  );
} catch (e) {
  await snap("browser-failure");
  throw e;
} finally {
  await browser.close();
}
