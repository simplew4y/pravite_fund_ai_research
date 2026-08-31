import { FileSearch, Quote } from "lucide-react";
import { useTranslation } from "react-i18next";

import { InlineSourcePopover } from "@/components/private-fund/InlineSourcePopover";
import type { PrivateFundInvestmentEvidence } from "@/lib/privateFundInvestmentApi";
import type { PdfSourceSelection } from "@/shell/FileViewerContext";

function evidenceLabel(evidence: PrivateFundInvestmentEvidence, fallback: string): string {
  const document = evidence.documentName || evidence.documentId || fallback;
  if (evidence.sheetName) {
    return `${document} · ${evidence.sheetName}${evidence.cellRange ? `!${evidence.cellRange}` : ""}`;
  }
  return evidence.pageNumber ? `${document} · p.${evidence.pageNumber}` : document;
}

function sourceSelection(
  datasetId: string,
  evidence: PrivateFundInvestmentEvidence,
): PdfSourceSelection | null {
  if (evidence.sheetName) {
    return {
      kind: "excel",
      datasetId,
      workbookName: evidence.documentName || evidence.documentId,
      sheetName: evidence.sheetName,
      rangeRef: evidence.cellRange ?? undefined,
      evidenceId: evidence.evidenceId ?? undefined,
      label: evidenceLabel(evidence, evidence.documentId),
    };
  }
  if (evidence.pageNumber) {
    return {
      kind: "pdf",
      datasetId,
      pdfName: evidence.documentName || undefined,
      pageNo: evidence.pageNumber,
      pageEnd: evidence.pageEnd ?? evidence.pageNumber,
      quote: evidence.sourceText || undefined,
      evidenceId: evidence.evidenceId ?? undefined,
      label: evidenceLabel(evidence, evidence.documentId),
    };
  }
  return null;
}

export function InvestmentEvidenceSummary({
  datasetId,
  evidence,
  compact = false,
}: {
  datasetId: string;
  evidence: PrivateFundInvestmentEvidence[];
  compact?: boolean;
}) {
  const { t } = useTranslation();
  if (!evidence.length) {
    return <p className="text-[10px] text-[var(--pf-ink-muted)]">{t("prePost.evidence.none")}</p>;
  }

  return (
    <div className="space-y-2">
      {evidence.map((item, index) => {
        const selection = sourceSelection(datasetId, item);
        const label = evidenceLabel(item, t("prePost.evidence.unknownDocument"));
        return (
          <article
            className="rounded-lg border border-[var(--pf-line)] bg-[var(--pf-panel-subtle)] px-3 py-2"
            key={
              item.evidenceId || `${item.documentId}-${item.pageNumber}-${item.cellRange}-${index}`
            }
          >
            <div className="flex min-w-0 items-center gap-2">
              <Quote className="size-3 shrink-0 text-[var(--pf-accent-ink)]" />
              {selection ? (
                <InlineSourcePopover
                  className="inline-flex min-w-0 items-center gap-1 truncate text-[10px] font-semibold text-[var(--pf-accent-ink)] hover:underline"
                  presentation="dialog"
                  source={selection}
                >
                  <span className="truncate">{label}</span>
                  <FileSearch className="size-3 shrink-0" />
                </InlineSourcePopover>
              ) : (
                <span className="truncate text-[10px] font-semibold text-[var(--pf-ink-secondary)]">
                  {label}
                </span>
              )}
            </div>
            {item.sourceText ? (
              <p
                className={`${compact ? "line-clamp-2" : "line-clamp-3"} mt-1.5 whitespace-pre-wrap text-[10px] leading-4 text-[var(--pf-ink-muted)]`}
              >
                {item.sourceText}
              </p>
            ) : null}
          </article>
        );
      })}
    </div>
  );
}
