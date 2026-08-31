import { type Job } from "@private-fund/contracts";
import { z } from "zod";
/**
 * Account endpoints proxy the cloud service verbatim, so their payloads are
 * not covered by @private-fund/contracts — validate loosely and read what we
 * render. All of them 404 (cloud_accounts_disabled) in development mode.
 */
declare const usageSchema: z.ZodObject<{
    items: z.ZodDefault<z.ZodArray<z.ZodRecord<z.ZodString, z.ZodUnknown>>>;
    summary: z.ZodOptional<z.ZodObject<{
        request_count: z.ZodOptional<z.ZodNumber>;
        prompt_tokens: z.ZodOptional<z.ZodNumber>;
        completion_tokens: z.ZodOptional<z.ZodNumber>;
        total_tokens: z.ZodOptional<z.ZodNumber>;
        charged_amount_cny: z.ZodOptional<z.ZodString>;
    }, z.core.$loose>>;
    page: z.ZodOptional<z.ZodNumber>;
    page_size: z.ZodOptional<z.ZodNumber>;
}, z.core.$loose>;
export type AccountUsage = z.infer<typeof usageSchema>;
export declare function fetchAccountUsage(page?: number, pageSize?: number): Promise<AccountUsage>;
declare const balanceRecordsSchema: z.ZodObject<{
    items: z.ZodDefault<z.ZodArray<z.ZodObject<{
        id: z.ZodOptional<z.ZodString>;
        amount_cny: z.ZodOptional<z.ZodString>;
    }, z.core.$loose>>>;
    page: z.ZodOptional<z.ZodNumber>;
    page_size: z.ZodOptional<z.ZodNumber>;
}, z.core.$loose>;
export type BalanceRecords = z.infer<typeof balanceRecordsSchema>;
export declare function fetchBalanceRecords(page?: number, pageSize?: number): Promise<BalanceRecords>;
export declare function submitFeedback(input: {
    feedback_type: string;
    title: string;
    content: string;
    rating?: number | null;
}): Promise<void>;
/**
 * On success the server responds 204 AND clears the session cookie — the
 * caller must route the user back to the login screen afterwards.
 */
export declare function changePassword(oldPassword: string, newPassword: string): Promise<void>;
export type { Job };
export declare function listJobs(options: {
    projectId?: string;
    status?: string;
    limit?: number;
}): Promise<Job[]>;
//# sourceMappingURL=account.d.ts.map