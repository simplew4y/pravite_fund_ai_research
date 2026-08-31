import { type ResearchAsset, type ResearchAssetVersion, type SourceFolderAssignment, type SourceFolderTreeEntry } from "@private-fund/contracts";
import { z } from "zod";
export type { ResearchAsset, ResearchAssetVersion, SourceFolderAssignment, SourceFolderTreeEntry, };
export declare function listAssets(projectId: string, limit?: number): Promise<ResearchAsset[]>;
declare const assetDetailSchema: z.ZodObject<{
    asset: z.ZodObject<{
        id: z.ZodString;
        assetType: z.ZodString;
        title: z.ZodString;
        status: z.ZodEnum<{
            running: "running";
            failed: "failed";
            archived: "archived";
            completed: "completed";
            draft: "draft";
            stale: "stale";
        }>;
        currentVersionId: z.ZodNullable<z.ZodString>;
        currentVersionNo: z.ZodNumber;
        createdAt: z.ZodISODateTime;
        updatedAt: z.ZodISODateTime;
        archivedAt: z.ZodNullable<z.ZodISODateTime>;
        deletedAt: z.ZodNullable<z.ZodISODateTime>;
    }, z.core.$strip>;
    version: z.ZodNullable<z.ZodObject<{
        id: z.ZodString;
        assetId: z.ZodString;
        versionNo: z.ZodNumber;
        status: z.ZodEnum<{
            running: "running";
            failed: "failed";
            archived: "archived";
            completed: "completed";
            draft: "draft";
            stale: "stale";
        }>;
        summary: z.ZodString;
        contentMarkdown: z.ZodString;
        contentHash: z.ZodString;
        sourceResponseId: z.ZodNullable<z.ZodString>;
        structuredContent: z.ZodRecord<z.ZodString, z.ZodUnknown>;
        metadata: z.ZodRecord<z.ZodString, z.ZodUnknown>;
        tags: z.ZodArray<z.ZodString>;
        createdAt: z.ZodISODateTime;
    }, z.core.$strip>>;
}, z.core.$loose>;
export type AssetDetail = z.infer<typeof assetDetailSchema>;
export declare function fetchAsset(projectId: string, assetId: string): Promise<AssetDetail>;
export declare function deleteAssets(projectId: string, assetIds: string[]): Promise<void>;
export declare function addAssetToSession(sessionId: string, assetId: string): Promise<void>;
declare const folderSnapshotSchema: z.ZodObject<{
    folders: z.ZodArray<z.ZodObject<{
        id: z.ZodString;
        parentId: z.ZodNullable<z.ZodString>;
        name: z.ZodString;
        normalizedName: z.ZodString;
        folderKind: z.ZodString;
        classificationKey: z.ZodNullable<z.ZodString>;
        sortOrder: z.ZodNumber;
        metadata: z.ZodRecord<z.ZodString, z.ZodUnknown>;
        createdAt: z.ZodISODateTime;
        updatedAt: z.ZodISODateTime;
        deletedAt: z.ZodNullable<z.ZodISODateTime>;
        depth: z.ZodNumber;
        path: z.ZodArray<z.ZodString>;
        childCount: z.ZodNumber;
        documentCount: z.ZodNumber;
    }, z.core.$strip>>;
    assignments: z.ZodArray<z.ZodObject<{
        documentId: z.ZodString;
        folderId: z.ZodString;
        assignmentSource: z.ZodString;
        classificationKey: z.ZodNullable<z.ZodString>;
        legacyFileName: z.ZodNullable<z.ZodString>;
        metadata: z.ZodRecord<z.ZodString, z.ZodUnknown>;
        assignedAt: z.ZodISODateTime;
        updatedAt: z.ZodISODateTime;
    }, z.core.$strip>>;
}, z.core.$loose>;
export type SourceFolderSnapshot = z.infer<typeof folderSnapshotSchema>;
export declare function fetchSourceFolders(projectId: string): Promise<SourceFolderSnapshot>;
export declare function createSourceFolder(projectId: string, name: string): Promise<SourceFolderSnapshot>;
export declare function deleteSourceFolder(projectId: string, folderId: string): Promise<SourceFolderSnapshot>;
export declare function assignDocumentToFolder(projectId: string, folderId: string, documentId: string): Promise<SourceFolderSnapshot>;
export declare function unassignDocumentFromFolder(projectId: string, folderId: string, documentId: string): Promise<SourceFolderSnapshot>;
//# sourceMappingURL=assets.d.ts.map