import { z } from "zod";
/**
 * Research workflow (agentic_research_graph_v2): a fixed 9-node graph
 * (source review → analysis → assumptions → 3 scenarios → valuation →
 * conclusion). Response records come from the workflow store and are not in
 * @private-fund/contracts, so we validate the fields we render, loosely.
 * All endpoints 503 (workflow_store_disabled) when the store is off.
 */
declare const workflowNodeSchema: z.ZodObject<{
    nodeId: z.ZodString;
    nodeType: z.ZodDefault<z.ZodString>;
    title: z.ZodString;
    objective: z.ZodDefault<z.ZodString>;
    summary: z.ZodDefault<z.ZodString>;
    status: z.ZodString;
    currentVersionNo: z.ZodDefault<z.ZodNumber>;
    positionNo: z.ZodDefault<z.ZodNumber>;
    x: z.ZodDefault<z.ZodNumber>;
    y: z.ZodDefault<z.ZodNumber>;
    tone: z.ZodDefault<z.ZodString>;
    kind: z.ZodDefault<z.ZodString>;
}, z.core.$loose>;
export type WorkflowNode = z.infer<typeof workflowNodeSchema>;
declare const workflowSnapshotSchema: z.ZodObject<{
    workflow: z.ZodObject<{
        workflowId: z.ZodString;
        status: z.ZodString;
        currentNodeId: z.ZodNullable<z.ZodString>;
    }, z.core.$loose>;
    nodes: z.ZodArray<z.ZodObject<{
        nodeId: z.ZodString;
        nodeType: z.ZodDefault<z.ZodString>;
        title: z.ZodString;
        objective: z.ZodDefault<z.ZodString>;
        summary: z.ZodDefault<z.ZodString>;
        status: z.ZodString;
        currentVersionNo: z.ZodDefault<z.ZodNumber>;
        positionNo: z.ZodDefault<z.ZodNumber>;
        x: z.ZodDefault<z.ZodNumber>;
        y: z.ZodDefault<z.ZodNumber>;
        tone: z.ZodDefault<z.ZodString>;
        kind: z.ZodDefault<z.ZodString>;
    }, z.core.$loose>>;
    dependencies: z.ZodDefault<z.ZodArray<z.ZodObject<{
        nodeId: z.ZodString;
        dependsOnNodeId: z.ZodString;
    }, z.core.$loose>>>;
    context: z.ZodObject<{
        nodeIds: z.ZodDefault<z.ZodArray<z.ZodString>>;
    }, z.core.$loose>;
}, z.core.$loose>;
export type WorkflowSnapshot = z.infer<typeof workflowSnapshotSchema>;
/** GET is initialize-on-read: the default graph is created on first call. */
export declare function fetchWorkflow(projectId: string): Promise<WorkflowSnapshot>;
export declare function setCurrentNode(projectId: string, nodeId: string | null): Promise<WorkflowSnapshot>;
export declare function setWorkflowContext(projectId: string, nodeIds: string[]): Promise<WorkflowSnapshot>;
export declare function startNode(projectId: string, nodeId: string): Promise<WorkflowSnapshot>;
export declare function completeNode(projectId: string, nodeId: string, outputMarkdown: string): Promise<WorkflowSnapshot>;
export declare function listAssumptions(projectId: string, nodeId: string): Promise<Record<string, unknown>[]>;
export declare function addAssumption(projectId: string, nodeId: string, content: string): Promise<unknown>;
export declare function listNodeVersions(projectId: string, nodeId: string): Promise<Record<string, unknown>[]>;
export declare function listReports(projectId: string): Promise<Record<string, unknown>[]>;
export declare function createReport(projectId: string, title: string, markdown: string): Promise<unknown>;
export {};
//# sourceMappingURL=workflow.d.ts.map