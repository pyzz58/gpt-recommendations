import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const ROOT = resolve(process.cwd(), "..");

function artifact(relative: string): Buffer {
  return readFileSync(resolve(ROOT, relative));
}

test("blank project extracts eligibility and checks one record criterion by criterion", async ({
  page
}) => {
  await page.goto("/");
  const login = page.getByRole("button", { name: "进入合成工作台" });
  if (await login.isVisible().catch(() => false)) {
    await login.click();
  }

  await expect(
    page.getByRole("heading", { name: "项目与中心", level: 1 })
  ).toBeVisible();
  const createStudy = page.getByTestId("create-study-form");
  if (!(await createStudy.isVisible().catch(() => false))) {
    await page.getByText("新建项目", { exact: true }).click();
  }
  await expect(createStudy).toBeVisible();
  await page.getByLabel("项目编号").fill("ELIG-E2E");
  await page
    .getByLabel("项目名称")
    .fill("Synthetic eligibility browser study");
  await page.getByRole("button", { name: "保存项目" }).click();
  await expect(page.getByText("项目已保存")).toBeVisible();

  const createSite = page.getByTestId("create-site-form");
  if (!(await createSite.isVisible().catch(() => false))) {
    await page.getByText("新建中心", { exact: true }).click();
  }
  await createSite.getByLabel("中心编号").fill("ES01");
  await createSite.getByLabel("中心名称").fill("Synthetic eligibility site");
  await createSite.getByRole("button", { name: "保存中心" }).click();
  await expect(page.getByText("中心已保存")).toBeVisible();

  await page.getByTestId("workspace-module-eligibility").click();
  await expect(
    page.getByRole("heading", {
      name: "方案入排提取与病历逐条证据核对"
    })
  ).toBeVisible();
  await expect(page.getByText(/普通病历图片 OCR/)).toBeVisible();

  await page.getByLabel("方案名称").fill("Synthetic eligibility protocol");
  await page
    .getByLabel(/方案文件/)
    .setInputFiles({
      name: "synthetic_eligibility_protocol.docx",
      mimeType:
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      buffer: artifact(
        "tests/fixtures/eligibility/artifacts/synthetic_eligibility_protocol.docx"
      )
    });
  await page.getByRole("button", { name: "上传方案并提取" }).click();
  await expect(page.getByText("方案已保存并解析，已完成入排标准提取")).toBeVisible();
  await expect(page.getByText("4 条入选 · 4 条排除")).toBeVisible();
  await expect(page.getByText("E04：研究者认为存在其他不适合参加研究的情况")).toBeVisible();
  await expect(page.getByText("需人工核查", { exact: true })).toBeVisible();

  await page
    .getByLabel("入排清单名称")
    .fill("Synthetic eligibility matrix");
  await page.getByRole("button", { name: "确认并保存入排清单" }).click();
  await expect(
    page.getByText("入排清单已确认并保存，后续每个病历都可复用同一清单")
  ).toBeVisible();

  await page.getByLabel("病历名称").fill("Synthetic patient record");
  await page
    .getByLabel(/病历文件/)
    .setInputFiles({
      name: "synthetic_patient_record.txt",
      mimeType: "text/plain",
      buffer: artifact(
        "tests/fixtures/eligibility/artifacts/synthetic_patient_record.txt"
      )
    });
  await page.getByRole("button", { name: "上传病历" }).click();
  await expect(page.getByText("合成病历已上传并提取文字来源")).toBeVisible();

  await page.getByRole("button", { name: "逐条核对这份病历" }).click();
  await expect(
    page.getByRole("heading", { name: "发现不符合入排的候选证据" })
  ).toBeVisible();
  await expect(page.getByText("每条显示自动状态、原因和病历原文")).toBeVisible();

  const ageCard = page
    .locator(".eligibility-result-card")
    .filter({ hasText: "I01" });
  await expect(ageCard).toContainText("符合");
  await expect(ageCard).toContainText("年龄：64岁");

  const ecogCard = page
    .locator(".eligibility-result-card")
    .filter({ hasText: "I04" });
  await expect(ecogCard).toContainText("不符合");
  await expect(ecogCard).toContainText("ECOG体能状态评分：2");

  const priorTherapyCard = page
    .locator(".eligibility-result-card")
    .filter({ hasText: "E01" });
  await expect(priorTherapyCard).toContainText("触发排除条件");

  const manualCard = page
    .locator(".eligibility-result-card")
    .filter({ hasText: "E04" });
  await expect(manualCard).toContainText("当前无法自动核查");
  await expect(manualCard).toContainText("通用语义模型未配置");

  await ageCard.locator("summary").click();
  await ageCard.getByLabel("复核决定").selectOption("confirmed");
  await ageCard
    .getByLabel("复核说明")
    .fill("CRA verified the synthetic age quote.");
  await ageCard.getByRole("button", { name: "保存CRA复核" }).click();
  await expect(ageCard).toContainText("CRA已确认");
  await expect(page.getByText("I01 的 CRA 复核已保存")).toBeVisible();
});
