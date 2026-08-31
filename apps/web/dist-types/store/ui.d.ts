import type { Lang } from "../i18n/dict";
interface UiState {
    lang: Lang;
    selectedProjectId: string | null;
    expandedSessionId: string | null;
    setLang: (lang: Lang) => void;
    toggleLang: () => void;
    selectProject: (projectId: string | null) => void;
    expandSession: (sessionId: string | null) => void;
}
export declare const useUiStore: import("zustand").UseBoundStore<import("zustand").StoreApi<UiState>>;
export {};
//# sourceMappingURL=ui.d.ts.map