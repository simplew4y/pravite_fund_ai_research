export interface Citation {
    evidenceId: string;
    excerpt: string;
}
/**
 * Pull citations out of an evidence tool result. Tool results arrive as
 * untyped JSON from the agent loop, so every shape check is defensive:
 * anything malformed is skipped rather than thrown.
 */
export declare function extractToolCitations(toolName: unknown, result: unknown): Citation[];
/** Deduplicate by evidenceId, keeping the first occurrence's excerpt and order. */
export declare function dedupeCitations(citations: Citation[]): Citation[];
export type AnswerSegment = {
    type: "text";
    value: string;
} | {
    type: "citation";
    evidenceId: string;
};
/**
 * Split answer text on inline citation tokens like [chunk:abc-1]. Text between
 * tokens is preserved verbatim (whitespace included); unknown prefixes such as
 * [foo:x] stay in the surrounding text segment.
 */
export declare function splitCitationTokens(text: string): AnswerSegment[];
//# sourceMappingURL=citations.d.ts.map