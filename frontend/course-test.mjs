import { chromium } from "playwright-core";
import { execFileSync } from "node:child_process";
import { realpathSync } from "node:fs";
import assert from "node:assert/strict";
const url = process.env.WORKFLOW_URL;
assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(url) && !url.endsWith(":8765"));
const browser = await chromium.launch({ channel: "msedge", headless: true });
const page = await browser.newPage({
  viewport: { width: 1440, height: 970 },
  reducedMotion: "reduce",
});
page.setDefaultTimeout(12000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("response", (r) => {
  if (r.status() >= 400) errors.push([r.status(), r.url().split("?")[0]]);
});
const click = (name) =>
  page.getByRole("button", { name, exact: true }).first().click();
const see = (txt) => page.getByText(txt, { exact: true }).first().waitFor();
const input = page.getByLabel("课件检索内容");
const agree = async (name, note) => {
  await page.getByLabel("审核意见").fill(note);
  await page.locator("dialog input[name=confirmed]").check();
  await click("确认" + name);
  await page.locator("dialog").waitFor({ state: "detached" });
};
try {
  const ticket = execFileSync(
    realpathSync("../.venv/Scripts/python.exe"),
    ["-c", "from backend import db;print(db.ticket())"],
    { cwd: "..", encoding: "utf8" },
  ).trim();
  await page.goto(url + "/#ticket=" + ticket + "&page=library");
  await see("证明步骤 F");
  assert.equal(new URL(page.url()).hash, "");
  assert.equal(await page.locator(".kb-quote").count(), 4);
  assert(await page.getByRole("button", { name: "发布到课堂" }).isDisabled());
  for (const width of [1440, 390, 768, 320]) {
    await page.setViewportSize({ width, height: 970 });
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      "overflow " + width,
    );
    if (width === 1440 || width === 390)
      await page.screenshot({
        path: "../.runtime/course-" + width + ".png",
        animations: "disabled",
      });
  }
  await page.setViewportSize({ width: 1440, height: 970 });
  await click("查看原页");
  const img = page.locator("dialog img");
  await img.waitFor();
  assert.equal(
    await img.evaluate(async (i) => {
      await i.decode();
      return i.naturalWidth;
    }),
    1440,
  );
  await click("关闭");
  await click("E · q 必在原列表中");
  await see("证明步骤 E");
  await click("q∣N");
  await see("证明步骤 G");
  await click("整除差");
  await see("证明（续） · 第（3）条");
  await input.fill("第 15 页哪里定义大写 P？");
  await page.getByLabel("只看原文").check();
  await click("检索");
  await page.getByText(/大写 P 是整理简写/).waitFor();
  assert.equal(await page.locator(".kb-quote").count(), 0);
  await click("q∣P");
  await see("证明步骤 F");
  await page.locator(".kb-hints summary").click();
  await see("反设列出了哪些素数？");
  await click("标记疑点");
  await agree("标记疑点", "仅用于隔离库核验");
  await see("有待处理的疑点");
  await click("处理疑点");
  await agree("处理疑点", "模拟解决");
  await see("待核验");
  await click("核验条目");
  await page.locator("dialog input[name=hints]").check();
  await agree("记录人工核验", "模拟界面核验");
  await see("已人工核验");
  await click("普通资料与摘编 · 1");
  await see("第一章 基础知识 · 整除与素数（课件摘编）");
  await click("课件与核验");
  await see("已人工核验");
  assert.deepEqual(errors, []);
  console.log(
    "PASS 4 widths, source image, references, equations, original mode, review, history and loose uploads",
  );
} catch (e) {
  console.error(errors);
  throw e;
} finally {
  await browser.close();
}
