import { type DocumentTextPreview, type ExcelSourcePayload, type PdfSourcePage, type ResearchDocumentVersion, type ResearchEvidenceTrace } from "@private-fund/contracts";
import { z } from "zod";
export type { DocumentTextPreview, ExcelSourcePayload, PdfSourcePage, ResearchDocumentVersion, ResearchEvidenceTrace, };
declare const evidenceSearchPageSchema: z.ZodObject<{
    items: z.ZodArray<z.ZodObject<{
        evidence: z.ZodObject<{
            evidenceId: z.ZodString;
            kind: z.ZodEnum<{
                chunk: "chunk";
                fact: "fact";
                cell: "cell";
                page: "page";
            }>;
            documentVersionId: z.ZodString;
            title: z.ZodNullable<z.ZodString>;
            summary: z.ZodNullable<z.ZodString>;
            originalText: z.ZodString;
            contentHash: z.ZodString;
            locator: z.ZodObject<{
                displayText: z.ZodOptional<z.ZodString>;
                sourceRef: z.ZodOptional<z.ZodString>;
                pageStart: z.ZodOptional<z.ZodNumber>;
                pageEnd: z.ZodOptional<z.ZodNumber>;
                pageNumbers: z.ZodOptional<z.ZodArray<z.ZodNumber>>;
                bbox: z.ZodOptional<z.ZodTuple<[z.ZodNumber, z.ZodNumber, z.ZodNumber, z.ZodNumber], null>>;
                slideStart: z.ZodOptional<z.ZodNumber>;
                slideEnd: z.ZodOptional<z.ZodNumber>;
                sheetName: z.ZodOptional<z.ZodString>;
                cellRange: z.ZodOptional<z.ZodString>;
                cellRef: z.ZodOptional<z.ZodString>;
                headingPath: z.ZodOptional<z.ZodString>;
                formula: z.ZodOptional<z.ZodString>;
                displayValue: z.ZodOptional<z.ZodString>;
                rawValue: z.ZodOptional<z.ZodString>;
            }, z.core.$strip>;
            pageStart: z.ZodNullable<z.ZodNumber>;
            pageEnd: z.ZodNullable<z.ZodNumber>;
            bbox: z.ZodNullable<z.ZodTuple<[z.ZodNumber, z.ZodNumber, z.ZodNumber, z.ZodNumber], null>>;
            sheetName: z.ZodNullable<z.ZodString>;
            cellRange: z.ZodNullable<z.ZodString>;
            cellRef: z.ZodNullable<z.ZodString>;
            formula: z.ZodNullable<z.ZodString>;
            displayValue: z.ZodNullable<z.ZodString>;
            rawValue: z.ZodNullable<z.ZodString>;
            metadata: z.ZodRecord<z.ZodString, z.ZodUnknown>;
            createdAt: z.ZodISODateTime;
            document: z.ZodObject<{
                id: z.ZodString;
                logicalKey: z.ZodString;
                sourceRoot: z.ZodNullable<z.ZodString>;
                sourceRelpath: z.ZodString;
                title: z.ZodString;
                status: z.ZodEnum<{
                    active: "active";
                    archived: "archived";
                    removed: "removed";
                }>;
                currentVersionId: z.ZodNullable<z.ZodString>;
                currentVersionNo: z.ZodNumber;
                metadata: z.ZodRecord<z.ZodString, z.ZodUnknown>;
                createdAt: z.ZodISODateTime;
                updatedAt: z.ZodISODateTime;
                deletedAt: z.ZodNullable<z.ZodISODateTime>;
            }, z.core.$strip>;
            documentVersion: z.ZodObject<{
                id: z.ZodString;
                documentId: z.ZodString;
                versionNo: z.ZodNumber;
                supersedesVersionId: z.ZodNullable<z.ZodString>;
                sha256: z.ZodString;
                originalFilename: z.ZodString;
                storedPath: z.ZodString;
                fileType: z.ZodString;
                mimeType: z.ZodNullable<z.ZodString>;
                fileSize: z.ZodNumber;
                status: z.ZodEnum<{
                    failed: "failed";
                    parsing: "parsing";
                    indexed: "indexed";
                    needs_ocr: "needs_ocr";
                    review_required: "review_required";
                }>;
                lifecycle: z.ZodEnum<{
                    active: "active";
                    removed: "removed";
                    pending: "pending";
                    superseded: "superseded";
                    failed_attempt: "failed_attempt";
                }>;
                parserName: z.ZodNullable<z.ZodString>;
                parserVersion: z.ZodNullable<z.ZodString>;
                metadata: z.ZodRecord<z.ZodString, z.ZodUnknown>;
                createdAt: z.ZodISODateTime;
                updatedAt: z.ZodISODateTime;
            }, z.core.$strip>;
        }, z.core.$strip>;
        score: z.ZodNumber;
    }, z.core.$strip>>;
    total: z.ZodNumber;
    hasMore: z.ZodBoolean;
}, z.core.$loose>;
export type EvidenceSearchPage = z.infer<typeof evidenceSearchPageSchema>;
export declare function searchEvidence(projectId: string, q: string, limit?: number): Promise<EvidenceSearchPage>;
export declare function fetchEvidence(projectId: string, evidenceId: string): Promise<ResearchEvidenceTrace>;
export declare function fetchPdfSourcePage(projectId: string, evidenceId: string, pageNumber: number, quote?: string): Promise<PdfSourcePage>;
export declare function fetchExcelSource(projectId: string, evidenceId: string, options?: {
    sheetName?: string;
    rangeRef?: string;
}): Promise<ExcelSourcePayload>;
export declare function evidenceDownloadUrl(projectId: string, evidenceId: string): string;
export declare function fetchDocumentTextPreview(projectId: string, documentId: string, versionId?: string): Promise<DocumentTextPreview>;
export declare function listDocumentVersions(projectId: string, documentId: string): Promise<ResearchDocumentVersion[]>;
export declare function documentDownloadUrl(projectId: string, documentId: string, versionId?: string): string;
//# sourceMappingURL=research.d.ts.map