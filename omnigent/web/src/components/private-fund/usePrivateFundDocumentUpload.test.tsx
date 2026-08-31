import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  getPrivateFundPipelineJob,
  runPrivateFundPipeline,
  uploadPrivateFundFiles,
} from "@/lib/privateFundApi";
import { extractPrivateFundInvestmentCandidates } from "@/lib/privateFundInvestmentApi";
import { PrivateFundUploadDialog } from "./PrivateFundUploadDialog";
import { usePrivateFundDocumentUpload } from "./usePrivateFundDocumentUpload";

vi.mock("@/lib/privateFundApi", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/privateFundApi")>();
  return {
    ...actual,
    getPrivateFundPipelineJob: vi.fn(),
    runPrivateFundPipeline: vi.fn(),
    uploadPrivateFundFiles: vi.fn(),
  };
});

vi.mock("@/lib/privateFundInvestmentApi", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/privateFundInvestmentApi")>();
  return {
    ...actual,
    extractPrivateFundInvestmentCandidates: vi.fn(),
  };
});

function UploadFixture() {
  const upload = usePrivateFundDocumentUpload("阳光电源");
  return (
    <>
      <button onClick={upload.openDialog} type="button">
        打开左侧上传
      </button>
      <PrivateFundUploadDialog {...upload.dialogProps} />
    </>
  );
}

function renderFixture() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <UploadFixture />
    </QueryClientProvider>,
  );
}

describe("usePrivateFundDocumentUpload", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(uploadPrivateFundFiles).mockResolvedValue({
      project: {} as never,
      files: [],
      job: {
        jobId: "job-upload",
        datasetId: "阳光电源",
        status: "queued",
      },
    });
    vi.mocked(runPrivateFundPipeline).mockResolvedValue({
      jobId: "job-upload",
      datasetId: "阳光电源",
      status: "queued",
    });
    vi.mocked(extractPrivateFundInvestmentCandidates).mockResolvedValue({
      candidates: [],
      summary: null,
    });
  });

  it("keeps the dialog locked until the real pipeline job completes", async () => {
    let finish!: (value: Awaited<ReturnType<typeof getPrivateFundPipelineJob>>) => void;
    vi.mocked(getPrivateFundPipelineJob).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve;
      }),
    );
    renderFixture();

    fireEvent.click(screen.getByRole("button", { name: "打开左侧上传" }));
    const pdf = new File(["pdf"], "新增交流会.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText("选择资料文档"), {
      target: { files: [pdf] },
    });

    await waitFor(() => expect(uploadPrivateFundFiles).toHaveBeenCalledWith("阳光电源", [pdf]));
    expect(runPrivateFundPipeline).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "索引完成后可关闭" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Close" })).toBeNull();

    finish({ jobId: "job-upload", datasetId: "阳光电源", status: "completed" });
    expect(await screen.findByText("索引已完成")).toBeInTheDocument();
    expect(extractPrivateFundInvestmentCandidates).toHaveBeenCalledWith("阳光电源");
    expect(screen.getByRole("button", { name: "完成" })).toBeEnabled();
  });

  it("treats completed-with-warnings as a finished, closable pipeline", async () => {
    vi.mocked(getPrivateFundPipelineJob).mockResolvedValueOnce({
      jobId: "job-upload",
      datasetId: "阳光电源",
      status: "completed_with_warnings",
      message: "One source needs OCR.",
    });
    renderFixture();

    fireEvent.click(screen.getByRole("button", { name: "打开左侧上传" }));
    const pdf = new File(["scanned-pdf"], "扫描报告.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText("选择资料文档"), {
      target: { files: [pdf] },
    });

    expect(await screen.findByText("索引已完成，但有资料需要处理")).toBeInTheDocument();
    expect(screen.queryByText("索引失败，请重试")).toBeNull();
    const close = screen.getByRole("button", { name: "完成" });
    expect(close).toBeEnabled();
    fireEvent.click(close);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("uses the backend Agent result without starting a duplicate extraction", async () => {
    vi.mocked(getPrivateFundPipelineJob).mockResolvedValueOnce({
      jobId: "job-upload",
      datasetId: "阳光电源",
      status: "completed",
      result: {
        preinvestment_extraction: {
          status: "completed",
          recognized_category_count: 5,
        },
      },
    });
    renderFixture();

    fireEvent.click(screen.getByRole("button", { name: "打开左侧上传" }));
    const pdf = new File(["pdf"], "新增研报.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText("选择资料文档"), {
      target: { files: [pdf] },
    });

    expect(await screen.findByText("索引已完成")).toBeInTheDocument();
    expect(extractPrivateFundInvestmentCandidates).not.toHaveBeenCalled();
    expect(
      screen.getByText("1 份资料已完成解析，投前 Agent 已生成待确认字段。"),
    ).toBeInTheDocument();
  });

  it("keeps indexing successful while the backend Agent returns partial fields", async () => {
    vi.mocked(uploadPrivateFundFiles).mockResolvedValueOnce({
      project: {} as never,
      files: [],
      job: {
        jobId: "job-upload",
        datasetId: "阳光电源",
        status: "extracting",
        message: "Indexing is complete. The pre-investment Agent is extracting fields.",
      },
    });
    vi.mocked(getPrivateFundPipelineJob).mockResolvedValueOnce({
      jobId: "job-upload",
      datasetId: "阳光电源",
      status: "completed",
      result: {
        preinvestment_extraction: {
          status: "partial",
          recognized_category_count: 2,
        },
      },
    });
    renderFixture();

    fireEvent.click(screen.getByRole("button", { name: "打开左侧上传" }));
    const workbook = new File(["xlsx"], "估值模型.xlsx", {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
    fireEvent.change(screen.getByLabelText("选择资料文档"), {
      target: { files: [workbook] },
    });

    expect(await screen.findByText("索引已完成")).toBeInTheDocument();
    expect(screen.queryByText("索引失败，请重试")).toBeNull();
    expect(screen.queryByText("索引已完成，但有资料需要处理")).toBeNull();
    expect(
      screen.getByText("1 份资料已完成解析，投前 Agent 已生成待确认字段。"),
    ).toBeInTheDocument();
    expect(extractPrivateFundInvestmentCandidates).not.toHaveBeenCalled();
  });

  it("keeps an indexed upload successful without warning when field extraction is deferred", async () => {
    vi.mocked(getPrivateFundPipelineJob).mockResolvedValueOnce({
      jobId: "job-upload",
      datasetId: "阳光电源",
      status: "completed",
    });
    vi.mocked(extractPrivateFundInvestmentCandidates).mockRejectedValueOnce(
      new Error("security identity is incomplete"),
    );
    renderFixture();

    fireEvent.click(screen.getByRole("button", { name: "打开左侧上传" }));
    const pdf = new File(["pdf"], "新增纪要.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText("选择资料文档"), {
      target: { files: [pdf] },
    });

    expect(await screen.findByText("索引已完成")).toBeInTheDocument();
    expect(screen.getByText("1 份资料已完成解析和索引。")).toBeInTheDocument();
    expect(screen.queryByText("索引已完成，但有资料需要处理")).toBeNull();
    expect(screen.getByRole("button", { name: "完成" })).toBeEnabled();
  });

  it("allows a failed pipeline dialog to close", async () => {
    vi.mocked(getPrivateFundPipelineJob).mockResolvedValueOnce({
      jobId: "job-upload",
      datasetId: "阳光电源",
      status: "failed",
      message: "Parser failed.",
    });
    renderFixture();

    fireEvent.click(screen.getByRole("button", { name: "打开左侧上传" }));
    const pdf = new File(["bad-pdf"], "损坏报告.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText("选择资料文档"), {
      target: { files: [pdf] },
    });

    expect(await screen.findByText("索引失败，请重试")).toBeInTheDocument();
    const close = screen.getByRole("button", { name: "取消" });
    expect(close).toBeEnabled();
    fireEvent.click(close);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });
});
