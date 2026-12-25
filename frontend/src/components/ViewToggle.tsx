// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0
export type ViewMode = "table" | "grid";

export interface ViewToggleProps {
  view: ViewMode;
  onViewChange: (view: ViewMode) => void;
}

const OPTIONS: ReadonlyArray<{ mode: ViewMode; label: string }> = [
  { mode: "table", label: "List" },
  { mode: "grid", label: "Grid" },
];

export function ViewToggle({ view, onViewChange }: ViewToggleProps) {
  return (
    <div role="group" aria-label="View mode" className="flex shrink-0 gap-1 rounded-xl bg-line p-1">
      {OPTIONS.map(({ mode, label }) => (
        <button
          key={mode}
          type="button"
          onClick={() => onViewChange(mode)}
          aria-pressed={view === mode}
          className={
            "min-h-11 cursor-pointer rounded-[9px] px-4.5 text-[0.9375rem] font-medium " +
            (view === mode ? "bg-white dark:bg-[#45536a]" : "")
          }
        >
          {label}
        </button>
      ))}
    </div>
  );
}
