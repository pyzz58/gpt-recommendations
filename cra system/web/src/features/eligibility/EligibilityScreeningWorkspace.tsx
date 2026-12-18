import {
  type FormEvent,
  useCallback,
  useEffect,
  useMemo,
  useState
} from "react";

import {
  ApiError,
  type DocumentVersionView,
  type DocumentView,
  type EligibilityAssessmentSummaryView,
  type EligibilityAssessmentView,
  type EligibilityMatrixView,
  type EligibilityPreviewView,
  type EligibilityResultView,
  createEligibilityAssessment,
  createEligibilityMatrix,
  documentContentUrl,
  getDocumentVersions,
  getDocuments,
  getEligibilityAssessment,
  getEligibilityAssessments,
  getEligibilityMatrices,
  getJob,
  previewEligibility,
  reviewEligibilityResult,
  uploadDocument
} from "../../api/client";
import { SourcePdfViewer } from "../../components/SourcePdfViewer";
import "./eligibility.css";

type Props = {
  studyId: string;
  siteId: string;
};

type VersionOption = {
  document: DocumentView;
  version: DocumentVersionView;
};

type PdfEvidence = {
  versionId: string;
  pageNumber: number;
  bbox?: number[] | null;
  quote: string;
};

const OUTCOME_LABEL: Record<string, string> = {
  met: "符合",
  not_met: "不符合",
  not_found: "病历未找到",
  needs_review: "相关记录需核实",
  manual_review: "当前无法自动核查"
};

const SUMMARY_LABEL: Record<string, string> = {
  not_met_candidate: "发现不符合入排的候选证据",
  evidence_gap: "现有病历证据不足",
  supported_criteria_met: "已有证据支持全部可自动核对项"
};

const REVIEW_LABEL: Record<string, string> = {
  unreviewed: "未复核",
  confirmed: "CRA已确认",
  changed: "CRA已更正",
  needs_clarification: "CRA标记需核实"
};

const REVIEWED_OUTCOME_OPTIONS = [
  ["met", "符合该条"],
  ["not_met", "不符合该条"],
  ["not_found", "病历未找到"],
  ["needs_review", "相关记录需核实"],
  ["manual_review", "当前无法自动核查"]
] as const;

function errorMessage(reason: unknown): string {
  return reason instanceof ApiError
    ? `${reason.message}（${reason.code}）`
    : reason instanceof Error
      ? reason.message
      : "筛选核对失败";
}

function sleep(milliseconds: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds));
}

async function waitForParse(jobId: string): Promise<void> {
  for (let attempt = 0; attempt < 80; attempt += 1) {
    const job = await getJob(jobId);
    if (job.status === "succeeded") {
      return;
    }
    if (job.status === "failed") {
      throw new Error(job.error_summary || "资料解析失败，请查看解析覆盖或重试。");
    }
    await sleep(750);
  }
  throw new Error("资料解析超过等待时间，请稍后在资料与模板中查看状态。");
}

function outcomeLabel(result: EligibilityResultView, outcome = result.outcome): string {
  if (result.kind === "exclusion") {
    if (outcome === "met") {
      return "触发排除条件";
    }
    if (outcome === "not_met") {
      return "排除条件未触发";
    }
  }
  return OUTCOME_LABEL[outcome] ?? outcome;
}

function statusTone(outcome: string): string {
  if (outcome === "met") {
    return "met";
  }
  if (outcome === "not_met") {
    return "not-met";
  }
  if (outcome === "not_found") {
    return "not-found";
  }
  return "review";
}

export function EligibilityScreeningWorkspace({ studyId, siteId }: Props) {
  const [documents, setDocuments] = useState<DocumentView[]>([]);
  const [protocolOptions, setProtocolOptions] = useState<VersionOption[]>([]);
  const [recordOptions, setRecordOptions] = useState<VersionOption[]>([]);
  const [matrices, setMatrices] = useState<EligibilityMatrixView[]>([]);
  const [assessmentSummaries, setAssessmentSummaries] = useState<
    EligibilityAssessmentSummaryView[]
  >([]);
  const [selectedProtocolVersionId, setSelectedProtocolVersionId] =
    useState("");
  const [selectedMatrixId, setSelectedMatrixId] = useState("");
  const [selectedRecordVersionId, setSelectedRecordVersionId] = useState("");
  const [selectedAssessmentId, setSelectedAssessmentId] = useState("");
  const [preview, setPreview] = useState<EligibilityPreviewView | null>(null);
  const [assessment, setAssessment] =
    useState<EligibilityAssessmentView | null>(null);
  const [pdfEvidence, setPdfEvidence] = useState<PdfEvidence | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const selectedMatrix = useMemo(
    () => matrices.find((item) => item.id === selectedMatrixId) ?? null,
    [matrices, selectedMatrixId]
  );
  const activeRecordVersion = useMemo(
    () =>
      recordOptions.find((item) => item.version.id === selectedRecordVersionId)
        ?.version ??
      recordOptions.find(
        (item) => item.version.id === assessment?.record_document_version_id
      )?.version ??
      null,
    [assessment?.record_document_version_id, recordOptions, selectedRecordVersionId]
  );

  const load = useCallback(async () => {
    setError(null);
    try {
      const [nextDocuments, nextMatrices, nextAssessments] = await Promise.all([
        getDocuments(studyId, siteId),
        getEligibilityMatrices(studyId, siteId),
        getEligibilityAssessments(studyId, siteId)
      ]);
      const protocolDocs = nextDocuments.filter(
        (item) => item.document_type === "protocol" && item.purpose === "rule"
      );
      const recordDocs = nextDocuments.filter(
        (item) =>
          item.purpose === "fact" &&
          ["other", "text", "manual"].includes(item.document_type)
      );
      const [protocolVersions, recordVersions] = await Promise.all([
        Promise.all(
          protocolDocs.map(async (document) => ({
            document,
            versions: await getDocumentVersions(document.id)
          }))
        ),
        Promise.all(
          recordDocs.map(async (document) => ({
            document,
            versions: await getDocumentVersions(document.id)
          }))
        )
      ]);
      const nextProtocolOptions = protocolVersions.flatMap(({ document, versions }) =>
        versions
          .filter((version) =>
            ["completed", "partial"].includes(version.parse_status)
          )
          .map((version) => ({ document, version }))
      );
      const nextRecordOptions = recordVersions.flatMap(({ document, versions }) =>
        versions
          .filter((version) =>
            /\.(docx|pdf|txt)$/i.test(version.original_filename)
          )
          .map((version) => ({ document, version }))
      );
      setDocuments(nextDocuments);
      setProtocolOptions(nextProtocolOptions);
      setRecordOptions(nextRecordOptions);
      setMatrices(nextMatrices);
      setAssessmentSummaries(nextAssessments);
      setSelectedProtocolVersionId((current) =>
        nextProtocolOptions.some((item) => item.version.id === current)
          ? current
          : nextProtocolOptions[0]?.version.id ?? ""
      );
      setSelectedRecordVersionId((current) =>
        nextRecordOptions.some((item) => item.version.id === current)
          ? current
          : nextRecordOptions[0]?.version.id ?? ""
      );
      setSelectedMatrixId((current) =>
        nextMatrices.some((item) => item.id === current)
          ? current
          : nextMatrices[0]?.id ?? ""
      );
      setSelectedAssessmentId((current) =>
        nextAssessments.some((item) => item.id === current)
          ? current
          : nextAssessments[0]?.id ?? ""
      );
    } catch (reason) {
      setError(errorMessage(reason));
    }
  }, [siteId, studyId]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const refresh = () => {
      void load();
    };
    window.addEventListener("cra-document-updated", refresh);
    return () =>
      window.removeEventListener("cra-document-updated", refresh);
  }, [load]);

  useEffect(() => {
    if (assessment || !selectedAssessmentId) {
      return;
    }
    let cancelled = false;
    void getEligibilityAssessment(selectedAssessmentId)
      .then((saved) => {
        if (!cancelled) {
          setAssessment(saved);
        }
      })
      .catch((reason) => {
        if (!cancelled) {
          setError(errorMessage(reason));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [assessment, selectedAssessmentId]);

  async function uploadProtocol(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const file = form.get("file");
    if (!(file instanceof File) || !file.name) {
      setError("请选择合成方案文件。");
      return;
    }
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const uploaded = await uploadDocument(studyId, siteId, {
        title: String(form.get("title") ?? "").trim(),
        documentType: "protocol",
        purpose: "rule",
        versionLabel: "v1",
        publishedOn: "",
        userStartsOn: "",
        file,
        idempotencyKey: crypto.randomUUID()
      });
      await waitForParse(uploaded.job_id);
      await load();
      setSelectedProtocolVersionId(uploaded.document_version_id);
      setPreview(await previewEligibility(uploaded.document_version_id));
      formElement.reset();
      setMessage("方案已保存并解析，已完成入排标准提取。");
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function extractProtocol() {
    if (!selectedProtocolVersionId) {
      setError("请先上传或选择已解析的方案。");
      return;
    }
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      setPreview(await previewEligibility(selectedProtocolVersionId));
      setMessage(
        "已提取明确标注的入选/排除标准。无法结构化的条目已保留原文并标记人工核查。"
      );
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function confirmMatrix(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!preview) {
      return;
    }
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const matrix = await createEligibilityMatrix({
        sourceDocumentVersionId: preview.source_document_version_id,
        title: String(form.get("title") ?? "").trim(),
        idempotencyKey: crypto.randomUUID()
      });
      setSelectedMatrixId(matrix.id);
      setPreview(null);
      await load();
      setMessage("入排清单已确认并保存，后续每个病历都可复用同一清单。");
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function uploadRecord(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const file = form.get("file");
    if (!(file instanceof File) || !file.name) {
      setError("请选择合成病历文件。");
      return;
    }
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const uploaded = await uploadDocument(studyId, siteId, {
        title: String(form.get("title") ?? "").trim(),
        documentType: "other",
        purpose: "fact",
        versionLabel: "v1",
        publishedOn: "",
        userStartsOn: "",
        file,
        idempotencyKey: crypto.randomUUID()
      });
      await waitForParse(uploaded.job_id);
      await load();
      setSelectedRecordVersionId(uploaded.document_version_id);
      formElement.reset();
      setMessage("合成病历已上传并提取文字来源。");
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function runAssessment() {
    if (!selectedMatrixId || !selectedRecordVersionId) {
      setError("请先选择已确认入排清单和一份病历。");
      return;
    }
    setBusy(true);
    setError(null);
    setMessage(null);
    setPdfEvidence(null);
    try {
      const created = await createEligibilityAssessment({
        matrixId: selectedMatrixId,
        recordDocumentVersionId: selectedRecordVersionId,
        idempotencyKey: crypto.randomUUID()
      });
      setAssessment(created);
      setSelectedAssessmentId(created.id);
      const summaries = await getEligibilityAssessments(studyId, siteId);
      setAssessmentSummaries(summaries);
      setMessage("已逐条核对本次可读取病历。下方每条均给出结论、原因和来源定位。");
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function openAssessment() {
    if (!selectedAssessmentId) {
      setError("当前没有可打开的核对结果。");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setAssessment(await getEligibilityAssessment(selectedAssessmentId));
      setPdfEvidence(null);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function saveReview(
    event: FormEvent<HTMLFormElement>,
    result: EligibilityResultView
  ) {
    event.preventDefault();
    if (!assessment) {
      return;
    }
    const form = new FormData(event.currentTarget);
    const decision = String(
      form.get("decision") ?? "confirmed"
    ) as "confirmed" | "changed" | "needs_clarification";
    const note = String(form.get("note") ?? "").trim();
    if (decision === "needs_clarification" && !note) {
      setError("标记“需核实”时必须填写说明。");
      return;
    }
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const updated = await reviewEligibilityResult(result, {
        decision,
        finalOutcome:
          decision === "changed" ? String(form.get("final_outcome") ?? "") : null,
        note,
        idempotencyKey: crypto.randomUUID()
      });
      setAssessment((current) =>
        current
          ? {
              ...current,
              results: current.results.map((item) =>
                item.id === updated.id ? updated : item
              )
            }
          : current
      );
      setMessage(`${updated.criterion_key} 的 CRA 复核已保存，自动结果未被改写。`);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  const resultCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const item of assessment?.results ?? []) {
      const outcome = item.reviewed_outcome ?? item.outcome;
      counts[outcome] = (counts[outcome] ?? 0) + 1;
    }
    return counts;
  }, [assessment?.results]);

  return (
    <div className="module-stack eligibility-workspace">
      <section className="workspace-module eligibility-section">
        <div className="module-heading">
          <div>
            <p className="eyebrow">监察阶段 · 筛选期</p>
            <h2>方案入排提取与病历逐条证据核对</h2>
            <p>
              先确认入排清单，再对每份可读文字病历逐条查找来源。
              “未找到病历记录”、 “明确不符合”和“需人工核实”分开呈现，不生成最终入组决定。
            </p>
          </div>
          <span className="status-chip muted">
            {matrixLabelCount(matrices.length, "个入排清单")}
          </span>
        </div>
        <div className="inline-warning">
          当前启用的是有锚点确定性规则子集，只接受文字可提取的 DOCX、文字 PDF、TXT
          病历。普通病历图片 OCR、自由文本语义模型和诊断同义/上下位推断未启用；
          这些条目会明确标记“当前无法自动核查”。
        </div>
        {message && <div className="notice" role="status">{message}</div>}
        {error && <div className="notice notice-error" role="alert">{error}</div>}
      </section>

      <section className="workspace-module eligibility-section">
        <div className="eligibility-step-heading">
          <span className="step-number">1</span>
          <div>
            <h3>上传方案并提取入排标准</h3>
            <p>只识别明确“入选/纳入标准”“排除标准”章节及带编号或列表标记的条目。</p>
          </div>
        </div>
        <div className="eligibility-two-column">
          <form className="subject-import-form" onSubmit={(event) => void uploadProtocol(event)}>
            <label>
              方案名称
              <input
                name="title"
                required
                defaultValue="合成筛选期方案"
                maxLength={255}
              />
            </label>
            <label className="file-field">
              方案文件（DOCX / 文字 PDF / TXT）
              <input
                type="file"
                name="file"
                accept=".docx,.pdf,.txt"
                required
              />
            </label>
            <button className="secondary-button" type="submit" disabled={busy}>
              {busy ? "正在上传并解析…" : "上传方案并提取"}
            </button>
          </form>
          <div className="eligibility-source-box">
            <label>
              或选择已解析方案
              <select
                aria-label="已解析方案"
                value={selectedProtocolVersionId}
                onChange={(event) => setSelectedProtocolVersionId(event.target.value)}
              >
                {protocolOptions.length === 0 && <option value="">尚无可用方案</option>}
                {protocolOptions.map((item) => (
                  <option key={item.version.id} value={item.version.id}>
                    {item.document.title} · {item.version.version_label}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="secondary-button"
              type="button"
              disabled={busy || !selectedProtocolVersionId}
              onClick={() => void extractProtocol()}
            >
              从所选方案提取入排
            </button>
            <small>
              当前范围：{documents.length} 份资料；只使用当前项目/中心的私有版本。
            </small>
          </div>
        </div>

        {preview && (
          <form className="eligibility-preview" onSubmit={(event) => void confirmMatrix(event)}>
            <div className="eligibility-preview-title">
              <div>
                <p className="eyebrow">提取候选 · 待确认</p>
                <h3>{preview.protocol_title}</h3>
              </div>
              <span className="status-chip">
                {preview.inclusion_count} 条入选 · {preview.exclusion_count} 条排除
              </span>
            </div>
            {preview.warnings.map((warning, index) => (
              <div className="inline-warning" key={index}>
                {String(warning.message ?? warning.code)}
              </div>
            ))}
            <label>
              入排清单名称
              <input
                name="title"
                required
                maxLength={255}
                defaultValue={`${preview.protocol_title} · 入排清单`}
              />
            </label>
            <div className="eligibility-criteria-list">
              {preview.criteria.map((criterion) => (
                <article className="eligibility-criterion" key={criterion.criterion_key}>
                  <div className="eligibility-criterion-top">
                    <strong>{criterion.criterion_key}</strong>
                    <span className={`outcome-badge ${criterion.kind === "exclusion" ? "exclusion" : "inclusion"}`}>
                      {criterion.kind === "exclusion" ? "排除标准" : "入选标准"}
                    </span>
                    <span className={`outcome-badge ${criterion.parser_status === "ready" ? "met" : "review"}`}>
                      {criterion.parser_status === "ready" ? "可自动核对" : "需人工核查"}
                    </span>
                  </div>
                  <p>{criterion.statement}</p>
                  <small>
                    来源：{criterion.source_locator} · “{criterion.source_quote}”
                  </small>
                  {criterion.parser_note && <p className="eligibility-note">{criterion.parser_note}</p>}
                </article>
              ))}
            </div>
            <button
              className="primary-button"
              type="submit"
              disabled={busy || preview.criteria.length === 0}
            >
              确认并保存入排清单
            </button>
          </form>
        )}
      </section>

      <section className="workspace-module eligibility-section">
        <div className="eligibility-step-heading">
          <span className="step-number">2</span>
          <div>
            <h3>上传本次患者病历并逐条核对</h3>
            <p>同一份已确认入排清单可以反复用于不同患者病历，来源版本不会覆盖。</p>
          </div>
        </div>
        <div className="eligibility-two-column">
          <form className="subject-import-form" onSubmit={(event) => void uploadRecord(event)}>
            <label>
              病历名称
              <input
                name="title"
                required
                defaultValue="合成筛选期病历"
                maxLength={255}
              />
            </label>
            <label className="file-field">
              病历文件（DOCX / 文字 PDF / TXT）
              <input
                type="file"
                name="file"
                accept=".docx,.pdf,.txt"
                required
              />
            </label>
            <button className="secondary-button" type="submit" disabled={busy}>
              {busy ? "正在上传并解析…" : "上传病历"}
            </button>
          </form>
          <div className="eligibility-source-box">
            <label>
              已确认入排清单
              <select
                aria-label="已确认入排清单"
                value={selectedMatrixId}
                onChange={(event) => setSelectedMatrixId(event.target.value)}
              >
                {matrices.length === 0 && <option value="">尚无已确认清单</option>}
                {matrices.map((matrix) => (
                  <option key={matrix.id} value={matrix.id}>
                    {matrix.title} · {matrix.criteria.length} 条
                  </option>
                ))}
              </select>
            </label>
            <label>
              本次病历
              <select
                aria-label="本次病历"
                value={selectedRecordVersionId}
                onChange={(event) => setSelectedRecordVersionId(event.target.value)}
              >
                {recordOptions.length === 0 && <option value="">尚无可用文字病历</option>}
                {recordOptions.map((item) => (
                  <option key={item.version.id} value={item.version.id}>
                    {item.document.title} · {item.version.version_label} ·{" "}
                    {item.version.parse_status}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="primary-button"
              type="button"
              disabled={busy || !selectedMatrixId || !selectedRecordVersionId}
              onClick={() => void runAssessment()}
            >
              逐条核对这份病历
            </button>
            {selectedMatrix && (
              <small>
                清单提取器：{selectedMatrix.provider_name} ·{" "}
                <a
                  href={documentContentUrl(selectedMatrix.source_document_version_id)}
                  target="_blank"
                  rel="noreferrer"
                >
                  打开方案原文件
                </a>
              </small>
            )}
          </div>
        </div>
      </section>

      <section className="workspace-module eligibility-section">
        <div className="eligibility-step-heading">
          <span className="step-number">3</span>
          <div>
            <h3>逐条对照结果</h3>
            <p>每条显示自动状态、原因和病历原文；CRA复核单独保存，不改写自动结果。</p>
          </div>
        </div>

        {(assessmentSummaries.length > 0 || assessment) && (
          <div className="eligibility-review-toolbar">
            <label>
              已保存核对
              <select
                value={selectedAssessmentId}
                onChange={(event) => setSelectedAssessmentId(event.target.value)}
              >
                {assessmentSummaries.length === 0 && assessment && (
                  <option value={assessment.id}>{assessment.id.slice(0, 8)}</option>
                )}
                {assessmentSummaries.map((item) => (
                  <option key={item.id} value={item.id}>
                    {new Date(item.created_at).toLocaleString()} ·{" "}
                    {SUMMARY_LABEL[item.summary_status] ?? item.summary_status}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="secondary-button"
              type="button"
              disabled={busy || !selectedAssessmentId}
              onClick={() => void openAssessment()}
            >
              打开保存结果
            </button>
          </div>
        )}

        {assessment && (
          <>
            <div className={`eligibility-summary-card ${assessment.summary_status}`}>
              <div>
                <p className="eyebrow">自动核对摘要 · 不是最终入组决定</p>
                <h3>{SUMMARY_LABEL[assessment.summary_status] ?? assessment.summary_status}</h3>
                <p>{assessment.summary_text}</p>
              </div>
              <div className="eligibility-count-grid">
                {REVIEWED_OUTCOME_OPTIONS.map(([outcome, label]) => (
                  <span key={outcome}>
                    <strong>{resultCounts[outcome] ?? 0}</strong>
                    {label}
                  </span>
                ))}
              </div>
            </div>

            <div className="eligibility-result-list">
              {assessment.results.map((result) => {
                const effectiveOutcome = result.reviewed_outcome ?? result.outcome;
                return (
                  <article className="eligibility-result-card" key={result.id}>
                    <div className="eligibility-result-heading">
                      <div>
                        <strong>{result.criterion_key}</strong>
                        <span className={`outcome-badge ${result.kind === "exclusion" ? "exclusion" : "inclusion"}`}>
                          {result.kind === "exclusion" ? "排除标准" : "入选标准"}
                        </span>
                        <h4>{result.statement}</h4>
                      </div>
                      <div className="eligibility-status-stack">
                        <span className={`outcome-badge ${statusTone(effectiveOutcome)}`}>
                          {outcomeLabel(result, effectiveOutcome)}
                        </span>
                        <small className={`review-state ${result.review_status}`}>
                          {REVIEW_LABEL[result.review_status] ?? result.review_status}
                        </small>
                      </div>
                    </div>
                    <p className="eligibility-reason">{result.reason_text}</p>
                    <p className="eligibility-criterion-source">
                      标准来源：{result.source_locator} · “{result.source_quote}”
                    </p>

                    {result.evidence.length > 0 ? (
                      <div className="eligibility-evidence-list">
                        <h5>病历依据</h5>
                        {result.evidence.map((evidence, index) => (
                          <div className="eligibility-evidence-item" key={`${evidence.anchor_key}-${index}`}>
                            <div>
                              <strong>{evidence.locator}</strong>
                              <q>{evidence.quote}</q>
                              {evidence.extracted_value && (
                                <small>提取值：{evidence.extracted_value}</small>
                              )}
                              {evidence.extraction_note && (
                                <small>{evidence.extraction_note}</small>
                              )}
                            </div>
                            {activeRecordVersion?.media_type === "application/pdf" &&
                              evidence.page_number && (
                                <button
                                  className="text-button"
                                  type="button"
                                  onClick={() =>
                                    setPdfEvidence({
                                      versionId: activeRecordVersion.id,
                                      pageNumber: evidence.page_number!,
                                      bbox: evidence.bbox,
                                      quote: evidence.quote
                                    })
                                  }
                                >
                                  定位到 PDF
                                </button>
                              )}
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="eligibility-no-evidence">
                        没有可引用的病历锚点。未找到不等于病历不存在，更不等于已确认正常。
                      </p>
                    )}

                    <details className="eligibility-review">
                      <summary>记录CRA复核</summary>
                      <form onSubmit={(event) => void saveReview(event, result)}>
                        <label>
                          复核决定
                          <select name="decision" defaultValue="confirmed">
                            <option value="confirmed">确认当前自动结果</option>
                            <option value="changed">更正为其他状态</option>
                            <option value="needs_clarification">标记需进一步核实</option>
                          </select>
                        </label>
                        <label>
                          若更正，最终状态
                          <select name="final_outcome" defaultValue={result.outcome}>
                            {REVIEWED_OUTCOME_OPTIONS.map(([value, label]) => (
                              <option key={value} value={value}>{label}</option>
                            ))}
                          </select>
                        </label>
                        <label>
                          复核说明
                          <textarea
                            name="note"
                            rows={2}
                            placeholder="例如：已核对原始病历第2页；或说明需向中心补充的资料。"
                          />
                        </label>
                        <button className="secondary-button" type="submit" disabled={busy}>
                          保存CRA复核
                        </button>
                      </form>
                    </details>
                  </article>
                );
              })}
            </div>

            {pdfEvidence && (
              <div className="eligibility-pdf-panel">
                <div className="eligibility-pdf-heading">
                  <div>
                    <p className="eyebrow">病历原文定位</p>
                    <strong>{pdfEvidence.quote}</strong>
                  </div>
                  <button
                    className="text-button"
                    type="button"
                    onClick={() => setPdfEvidence(null)}
                  >
                    关闭原文
                  </button>
                </div>
                <SourcePdfViewer
                  url={documentContentUrl(pdfEvidence.versionId)}
                  pageNumber={pdfEvidence.pageNumber}
                  bbox={pdfEvidence.bbox}
                />
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
}

function matrixLabelCount(count: number, suffix: string): string {
  return `${count} ${suffix}`;
}
