import { chromium } from "playwright-core";
import { execFileSync } from "node:child_process";
import { realpathSync } from "node:fs";
import assert from "node:assert/strict";

const url = process.env.WORKFLOW_URL;
if (!url || !url.startsWith("http://127.0.0.1:") || url.endsWith(":8765"))
  throw Error("Run via tests/web_workflow.py with an isolated database");
const browser = await chromium.launch({ channel: "msedge", headless: true });
const page = await browser.newPage({
  viewport: { width: 1280, height: 850 },
  reducedMotion: "reduce",
});
page.setDefaultTimeout(18000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("response", (r) => {
  if (r.status() >= 400) errors.push([r.status(), r.url().split("?")[0]]);
});
const click = async (name) =>
  page.getByRole("button", { name, exact: true }).first().click();
const input = (name) => page.locator('form [name="' + name + '"]');
const see = async (txt) =>
  page.getByText(txt, { exact: true }).first().waitFor({ state: "visible" });
const finish = async () => {
  await click("保存");
  await page.locator("[role=dialog]").waitFor({ state: "hidden" });
};
try {
  const ticket = execFileSync(
    realpathSync("../.venv/Scripts/python.exe"),
    ["-c", "from backend import db;print(db.ticket())"],
    { cwd: "..", encoding: "utf8" },
  ).trim();
  await page.goto(url + "/#ticket=" + ticket + "&page=models");
  await see("Qwen4-Max");
  assert.equal(new URL(page.url()).hash, "");
  assert.equal(await page.locator(".official").count(), 2);
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 850 });
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await page.screenshot({
      path: "../.runtime/official-" + width + ".png",
      fullPage: true,
      animations: "disabled",
    });
  }
  await page.setViewportSize({ width: 1280, height: 850 });
  for (const provider of ["qianwenai", "deepseek"]) {
    const card = page.locator(".official." + provider);
    const verify = card.getByRole("button", { name: "验证连接" });
    assert(await verify.isDisabled());
    await card.getByRole("button", { name: "填写密钥" }).click();
    const key = input("key");
    assert.equal(await key.getAttribute("type"), "password");
    await key.fill("sk-simulated-only-" + provider);
    await click("保存配置");
    await card.getByText("待验证").waitFor();
    await verify.click();
    assert((await input("input").isEditable()) === false);
    await click("发送测试");
    await see("模型已响应");
    await see("21");
    await click("关闭");
    await card.getByText("验证通过").waitFor();
    await card.getByRole("button", { name: "管理配置" }).click();
    assert.equal(await key.inputValue(), "");
    await input("clear").check();
    await click("保存配置");
    await card.getByText("待填密钥").waitFor();
    assert(await verify.isDisabled());
  }
  await click("添加模型");
  await input("name").fill("校验实例");
  await page.locator("form select").first().selectOption("local");
  await input("max").fill("24");
  await finish();
  await see("校验实例");
  await page
    .locator(".cards section")
    .last()
    .getByRole("button", { name: "测试连接" })
    .click();
  await click("发送测试");
  await see("模型已响应");
  await click("关闭");
  await click("课程知识库");
  await click("导入资料");
  await input("title").fill("联调摘录");
  await input("first").fill("15");
  await input("file").setInputFiles({
    name: "fragment.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("素数有无穷多个。列表包含全部素数，因此 q 整除 P。"),
  });
  await click("保存并建立索引");
  await see("联调摘录");
  await click("检索");
  await page.locator(".chunk").first().waitFor();
  assert.match(await page.locator(".chunk").first().innerText(), /第 15 页/);
  await click("智能体管理");
  const proof = page.locator(".agentRow").filter({ hasText: "数学证明智能体" });
  await proof.getByText("数学证明智能体", { exact: true }).waitFor();
  assert.equal(await proof.getByRole("button", { name: "调试" }).count(), 0);
  await proof.getByRole("button", { name: "查看配置" }).click();
  await see("数学证明智能体 · 受控协作");
  const config = await page.locator("[role=dialog]").innerText();
  assert.match(config, /主用 DeepSeek V4.1 Flash/);
  assert.match(config, /备用 Qwen4-Max/);
  await click("关闭");
  await click("协作调试");
  assert.equal(
    await page.locator('main option[value="Math_Proof_Agent"]').count(),
    0,
  );
  await click("智能体管理");
  await click("新建智能体");
  assert.equal(
    await page
      .locator('input[name="delegates"][value="Math_Proof_Agent"]')
      .count(),
    0,
  );
  await input("name").fill("测试发起");
  await input("capability").fill("转交结果");
  await input("model").selectOption({ index: 1 });
  await input("prompt").fill("转交回复");
  await input("output").selectOption("forward");
  await input("delegates").first().check();
  await finish();
  await see("测试发起");
  await page
    .locator(".agentRow")
    .last()
    .getByRole("button", { name: "停用" })
    .click();
  await page
    .locator(".agentRow")
    .last()
    .getByRole("button", { name: "启用" })
    .click();
  await page
    .locator(".agentRow")
    .last()
    .getByRole("button", { name: "停用" })
    .waitFor();
  await click("教学数据库");
  await click("新增课程");
  await input("title").fill("测试课程");
  await finish();
  await click("添加代号");
  await input("alias").fill("S001");
  await click("保存");
  await see("学生代号已创建");
  await click("关闭");
  await click("协作调试");
  await page.locator("main select").first().selectOption({ label: "测试发起" });
  await page.locator("main select").last().selectOption({ index: 1 });
  await click("运行任务");
  await see("记录人工评价");
  assert.equal(await page.locator(".trace").count(), 2);
  assert.match(
    await page.locator(".trace .answer").first().innerText(),
    /联调摘录/,
  );
  await click("记录人工评价");
  await input("score").fill("90");
  await input("feedback").fill("已核对证明依据");
  await finish();
  await page.reload();
  await click("教学数据库");
  await page.locator(".taskRow").first().click();
  await see("90 分 · 已核对证明依据");
  assert.deepEqual(errors, []);
  console.log(
    "PASS configuration, model call, upload, search, registration, model assignment, toggle, class, pseudonym, relay, evaluation, reload",
  );
} catch (e) {
  console.error(errors);
  throw e;
} finally {
  await browser.close();
}
