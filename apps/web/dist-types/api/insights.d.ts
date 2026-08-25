import { z } from "zod";
export interface MemoVersionList {
    versions: Record<string, unknown>[];
    raw: Record<string, unknown>;
}
export declare function fetchMemoVersions(projectId: string): Promise<MemoVersionList>;
declare const memoSectionChangeSchema: z.ZodObject<{
    sectionKey: z.ZodString;
    title: z.ZodDefault<z.ZodString>;
    changeType: z.ZodEnum<{
        added: "added";
        changed: "changed";
        not_mentioned: "not_mentioned";
        unchanged: "unchanged";
    }>;
    similarity: z.ZodDefault<z.ZodNumber>;
    oldContent: z.ZodDefault<z.ZodString>;
    newContent: z.ZodDefault<z.ZodString>;
}, z.core.$loose>;
export type MemoSectionChange = z.infer<typeof memoSectionChangeSchema>;
declare const memoComparisonSchema: z.ZodObject<{
    fromVersion: z.ZodRecord<z.ZodString, z.ZodUnknown>;
    toVersion: z.ZodRecord<z.ZodString, z.ZodUnknown>;
    sectionChanges: z.ZodDefault<z.ZodArray<z.ZodObject<{
        sectionKey: z.ZodString;
        title: z.ZodDefault<z.ZodString>;
        changeType: z.ZodEnum<{
            added: "added";
            changed: "changed";
            not_mentioned: "not_mentioned";
            unchanged: "unchanged";
        }>;
        similarity: z.ZodDefault<z.ZodNumber>;
        oldContent: z.ZodDefault<z.ZodString>;
        newContent: z.ZodDefault<z.ZodString>;
    }, z.core.$loose>>>;
    itemChanges: z.ZodDefault<z.ZodArray<z.ZodRecord<z.ZodString, z.ZodUnknown>>>;
}, z.core.$loose>;
export type MemoComparison = z.infer<typeof memoComparisonSchema>;
export declare function compareMemoVersions(projectId: string, fromVersionId: string, toVersionId: string): Promise<MemoComparison>;
export declare function generateMemo(projectId: string, instruction: string, topic?: string): Promise<unknown>;
export declare function memoDownloadUrl(projectId: string, memoVersionId: string): string;
export declare function addDocumentToSession(sessionId: string, documentId: string): Promise<void>;
export {};
//# sourceMappingURL=insights.d.ts.map