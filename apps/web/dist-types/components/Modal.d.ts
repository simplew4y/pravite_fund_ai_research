import { type ReactNode } from "react";
/**
 * Shared overlay dialog. `wide` switches to the viewer layout (evidence
 * sources, document previews, diffs) which needs most of the viewport.
 */
export declare function Modal({ title, onClose, wide, children, }: {
    title: ReactNode;
    onClose: () => void;
    wide?: boolean;
    children: ReactNode;
}): import("react/jsx-runtime").JSX.Element;
//# sourceMappingURL=Modal.d.ts.map