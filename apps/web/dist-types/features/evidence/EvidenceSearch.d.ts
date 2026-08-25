/**
 * Full-text search over a project's evidence traces. Renders a debounced
 * query input plus a flat result list; opening a hit is delegated to the
 * caller via `onOpen` (the evidence viewer is wired up by the shell).
 */
export declare function EvidenceSearch({ projectId, onOpen, }: {
    projectId: string;
    onOpen: (evidenceId: string) => void;
}): import("react/jsx-runtime").JSX.Element;
//# sourceMappingURL=EvidenceSearch.d.ts.map