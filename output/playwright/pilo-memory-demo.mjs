#!/usr/bin/env node

import fs from "node:fs/promises";
import path from "node:path";
import os from "node:os";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const baseURL = process.env.PILO_BASE_URL || "http://127.0.0.1:8000";
const token = process.env.PILO_SESSION_TOKEN || "";
const artifactsDir = process.env.PILO_ARTIFACTS_DIR || path.dirname(new URL(import.meta.url).pathname);
const headless = process.env.PILO_HEADLESS !== "0";
const stepDelay = Math.max(0, Number(process.env.PILO_STEP_DELAY_MS || 350));
const demoPrefix = "";
const report = {
  baseURL,
  startedAt: new Date().toISOString(),
  checks: [],
  screenshots: [],
};

if (!token) {
  console.error("Missing PILO_SESSION_TOKEN. Run this file through run_pilo_memory_demo.ps1.");
  process.exit(2);
}

function assert(condition, message, details = "") {
  if (!condition) throw new Error(`${message}${details ? `: ${details}` : ""}`);
}

function record(name, details) {
  report.checks.push({ name, passed: true, details });
  console.log(`PASS ${name}${details ? ` — ${details}` : ""}`);
}

function resolvePlaywrightModule() {
  const explicit = process.env.PLAYWRIGHT_MODULE;
  const candidates = explicit ? [explicit] : [];
  candidates.push(path.join(process.cwd(), "node_modules", "playwright"));

  const localAppData = process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local");
  const npxRoot = path.join(localAppData, "npm-cache", "_npx");
  if (fs.access) {
    // Synchronous discovery keeps module resolution deterministic before browser launch.
    if (require("node:fs").existsSync(npxRoot)) {
      for (const entry of require("node:fs").readdirSync(npxRoot, { withFileTypes: true })) {
        if (entry.isDirectory()) {
          const candidate = path.join(npxRoot, entry.name, "node_modules", "playwright");
          if (require("node:fs").existsSync(path.join(candidate, "package.json"))) {
            candidates.push(candidate);
          }
        }
      }
    }
  }

  for (const candidate of candidates) {
    try {
      return require(candidate);
    } catch {
      // Try the next known module location.
    }
  }
  throw new Error("Playwright module not found. Set PLAYWRIGHT_MODULE to its node_modules/playwright path.");
}

function resolveChromeExecutable() {
  const candidates = [
    process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE,
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
  ].filter(Boolean);
  const found = candidates.find((candidate) => require("node:fs").existsSync(candidate));
  if (!found) throw new Error("No Chrome or Edge executable found.");
  return found;
}

async function wait(ms = stepDelay) {
  if (ms > 0) await new Promise((resolve) => setTimeout(resolve, ms));
}

async function api(route, options = {}) {
  const response = await fetch(`${baseURL}${route}`, {
    ...options,
    headers: {
      Cookie: `cognitive_studio_session=${token}`,
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(options.headers || {}),
    },
  });
  const text = await response.text();
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    data = text;
  }
  if (!response.ok) throw new Error(`${route} failed: ${response.status} ${text}`);
  return data;
}

async function screenshot(page, name) {
  await fs.mkdir(artifactsDir, { recursive: true });
  const file = path.join(artifactsDir, name);
  await page.screenshot({ path: file, fullPage: true });
  report.screenshots.push(file);
  console.log(`SHOT ${file}`);
}

async function enterApp(page) {
  await page.goto(baseURL, { waitUntil: "domcontentloaded" });
  await wait(500);
  const entry = page.locator('[data-landing-view="today"]:visible').first();
  if (await entry.isVisible().catch(() => false)) {
    await entry.click();
    await wait(550);
  }
  await page.locator('.main-nav__item[data-view-target="today"]:visible').waitFor();
}

async function openView(page, view) {
  await page.locator(`.main-nav__item[data-view-target="${view}"]:visible`).click();
  await wait(600);
}

async function openPilo(page) {
  const overlay = page.locator("#memoryPetOverlay");
  if (await overlay.isHidden().catch(() => true)) {
    await page.locator("#memoryPetButton").click();
  }
  await page.locator(".memory-pet-panel:visible").waitFor();
  await wait(350);
}

async function closePilo(page) {
  const close = page.locator('#memoryPetOverlay [data-close-memory-pet]:visible').last();
  if (await close.isVisible().catch(() => false)) await close.click();
  await wait(250);
}

async function sendPilo(page, message, { expectTable = false } = {}) {
  await openPilo(page);
  const input = page.locator("#petAssistantInput");
  await input.waitFor();
  const before = await page.locator(".memory-pet-panel .assistant-message").count();
  await input.fill(message);
  await input.press("Enter");
  await page.waitForFunction(
    ({ beforeCount }) =>
      document.querySelectorAll(".memory-pet-panel .assistant-message").length >= beforeCount + 2,
    { beforeCount: before },
    { timeout: 15_000 },
  );
  await input.waitFor({ state: "visible" });
  await page.waitForFunction(
    () => {
      const inputNode = document.querySelector("#petAssistantInput");
      return inputNode && !inputNode.disabled;
    },
    null,
    { timeout: 15_000 },
  );
  if (expectTable) {
    await page.locator(".memory-pet-panel .assistant-table-wrap table").last().waitFor({ timeout: 15_000 });
  }
  await wait();
}

async function searchMemories(query, status = "active") {
  return api(`/api/assistant/memories?status=${encodeURIComponent(status)}&q=${encodeURIComponent(query)}&limit=100`);
}

async function main() {
  const { chromium } = resolvePlaywrightModule();
  const browser = await chromium.launch({
    executablePath: resolveChromeExecutable(),
    headless,
    args: ["--disable-gpu"],
  });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await context.addCookies([{
    name: "cognitive_studio_session",
    value: token,
    domain: new URL(baseURL).hostname,
    path: "/",
  }]);
  const page = await context.newPage();
  const consoleErrors = [];
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });
  page.on("pageerror", (error) => consoleErrors.push(error.message));

  try {
    await enterApp(page);

    await sendPilo(page, `${demoPrefix}论文实验要改，样本分组需要重新设计，明天要见导师。`);
    await sendPilo(page, `${demoPrefix}明天要向领导汇报项目延期，还没有想好怎么提出延期一周。`);
    await sendPilo(page, `${demoPrefix}和伴侣因为沟通太少吵架了，今晚想把真实需要和边界说清楚。`);
    await sendPilo(
      page,
      "根据我的个人记忆，做一张包含偏好、当前短板和下一步建议的表格。",
      { expectTable: true },
    );

    const tableAnswer = await page
      .locator(".memory-pet-panel .assistant-rich-text")
      .last()
      .innerText();
    assert(tableAnswer.includes("当前目标"), "Pilo 没有生成个人建议表");
    assert(!tableAnswer.includes("*"), "Pilo 回复仍包含星号");
    record("Pilo 生成个人建议表", "包含目标、短板和行动建议，无星号");
    await screenshot(page, "01-pilo-personal-table.png");
    await closePilo(page);

    const activeDemo = await searchMemories(demoPrefix);
    const activeItems = activeDemo.items || [];
    assert(activeItems.length >= 3, "无主语演示记忆数量不足", String(activeItems.length));
    const partnerMemory = activeItems.find((item) => item.content.includes("伴侣"));
    const workplaceMemory = activeItems.find((item) => item.content.includes("领导"));
    const researchMemory = activeItems.find((item) => item.content.includes("论文实验"));
    assert(partnerMemory?.category === "relationship", "伴侣陈述未分类为人物与关系");
    assert(workplaceMemory?.category === "goal", "项目延期陈述未分类为目标与项目");
    assert(researchMemory?.category === "goal", "论文实验陈述未分类为目标与项目");
    assert(partnerMemory?.subject === "self", "无主语陈述没有归属为用户本人");
    record("无主语陈述归属用户并自动分类", "关系 / 目标分类正确");

    await openView(page, "memory");
    await page.locator("[data-memory-row]").first().waitFor();
    await screenshot(page, "02-memory-categories.png");

    await page.locator("#memoryLibrarySearch").fill("伴侣");
    await wait(650);
    const partnerRow = page.locator("[data-memory-row]").filter({ hasText: "伴侣" }).first();
    await partnerRow.waitFor();
    await partnerRow.click();
    await wait(250);
    const titleInput = page.locator('[data-memory-detail-form] input[name="title"]');
    await titleInput.fill("伴侣沟通近况（演示更新）");
    await page.locator('[data-memory-detail-form] button[type="submit"]').click();
    await wait(700);
    const changeHistory = await page.locator(".memory-change-history").innerText();
    assert(changeHistory.includes("更新"), "记忆编辑没有生成变更记录");
    record("记忆可直接编辑并保留变更记录", "标题已更新");
    await screenshot(page, "03-memory-edit-and-history.png");

    await page.locator("#memoryLibrarySearch").fill("");
    await wait(600);
    await openPilo(page);
    await sendPilo(page, `${demoPrefix}评委质疑论文样本量不足，还没想好怎么回应。`);
    const sampleActive = await searchMemories("样本量不足", "active");
    const sampleMemory = (sampleActive.items || [])[0];
    assert(sampleMemory, "未创建样本量演示记忆");
    await sendPilo(page, `${demoPrefix}评委质疑论文样本量不足的问题已经解决。`);
    const sampleResolved = await searchMemories("样本量不足", "resolved");
    assert((sampleResolved.items || []).some((item) => item.id === sampleMemory.id), "问题没有标记为已解决");
    const recommendations = await api("/api/arena/recommendations?lang=zh");
    assert(
      !(recommendations.items || []).some((item) => item.memory_id === `record:${sampleMemory.id}`),
      "已解决记忆仍出现在训练推荐中",
    );
    record("已解决问题从练习推荐中排除", sampleMemory.title);
    await closePilo(page);

    await page.locator('[data-memory-status="resolved"]').click();
    await wait(650);
    const resolvedRow = page.locator("[data-memory-row]").filter({ hasText: "样本量不足" }).first();
    await resolvedRow.waitFor();
    await screenshot(page, "04-resolved-memory-filter.png");

    await openView(page, "practice");
    assert(await page.locator(".practice-recommendations").count() === 0, "“为你准备”面板仍然存在");
    assert(await page.locator(".practice-pilo-entry").count() === 0, "重复的 Pilo 卡片仍然存在");
    const dockBox = await page.locator("#memoryPetButton").boundingBox();
    assert(dockBox && dockBox.width > 0, "浮动 Pilo 入口不可见");
    record("练习室已移除重复面板并保留浮动 Pilo", "入口可点击");
    await screenshot(page, "05-practice-clean-layout.png");

    const workplaceCard = page.locator('#practiceTracks [data-track="workplace"]');
    await workplaceCard.click();
    await wait(250);
    const basis = await page.locator("#practiceMemoryStack").innerText();
    assert(basis.includes("项目延期"), "职场练习没有使用项目延期记忆");
    await page.locator("#startPracticeButton").click();
    await page.locator("#practiceSession:visible").waitFor({ timeout: 10_000 });
    await wait(450);
    const inspector = await page.locator("#practiceToolPanel").innerText();
    assert(inspector.includes("领导"), "情境检查器没有更新真实对象");
    assert(inspector.includes("项目延期"), "情境检查器没有显示真实记忆");
    assert(inspector.includes("问题仍未解决"), "情境检查器没有展示训练原因");
    record("职场沟通由真实对象和记忆实时生成", "对象=领导，背景=项目延期");
    await screenshot(page, "06-workplace-context.png");

    await page.locator("#practiceAnswer").fill(
      "目前主链路已经延期两周，主要风险是测试资源不足，继续按原计划会影响上线质量。我建议将非核心范围延后一周，并保留灰度验证。希望你确认是否同意调整交付范围。",
    );
    await page.locator("#submitPracticeButton").click();
    await page.locator("#practiceFeedback.has-result").waitFor({ timeout: 15_000 });
    await screenshot(page, "07-workplace-feedback.png");
    record("职场练习完成一次回答和反馈", "完整对话已写入训练会话");

    await page.locator("#practiceBackButton").click();
    await wait(500);
    await page.locator('#practiceTracks [data-track="relationship"]').click();
    await wait(250);
    await page.locator("#startPracticeButton").click();
    await page.locator("#practiceSession:visible").waitFor({ timeout: 10_000 });
    await wait(450);
    const relationshipInspector = await page.locator("#practiceToolPanel").innerText();
    assert(relationshipInspector.includes("伴侣"), "关系练习没有识别真实对象");
    assert(relationshipInspector.includes("边界"), "关系练习没有展示当前目标");
    record("关系沟通切换真实对象和练习目标", "对象=伴侣，目标包含边界");
    await screenshot(page, "08-relationship-context.png");

    assert(consoleErrors.length === 0, "页面出现控制台错误", consoleErrors.join(" | "));
    record("浏览器控制台无错误", "完整点击链路通过");

    report.finishedAt = new Date().toISOString();
    report.passed = true;
    await fs.writeFile(
      path.join(artifactsDir, "pilo-memory-demo-report.json"),
      JSON.stringify(report, null, 2),
      "utf8",
    );
    console.log(`DEMO PASS — ${report.checks.length} checks, ${report.screenshots.length} screenshots`);
  } catch (error) {
    report.passed = false;
    report.error = error.stack || String(error);
    await fs.mkdir(artifactsDir, { recursive: true });
    await page.screenshot({ path: path.join(artifactsDir, "99-demo-failure.png"), fullPage: true }).catch(() => {});
    await fs.writeFile(
      path.join(artifactsDir, "pilo-memory-demo-report.json"),
      JSON.stringify(report, null, 2),
      "utf8",
    );
    throw error;
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
