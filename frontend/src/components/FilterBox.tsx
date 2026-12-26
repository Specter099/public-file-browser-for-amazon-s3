// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0
export interface FilterBoxProps {
  query: string;
  onQueryChange: (query: string) => void;
}

export function FilterBox({ query, onQueryChange }: FilterBoxProps) {
  return (
    <div className="relative w-full sm:w-95">
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        aria-hidden="true"
        className="pointer-events-none absolute top-4 left-4 size-5 text-[#566275]"
      >
        <circle cx="11" cy="11" r="7" />
        <path d="m20 20-3.5-3.5" />
      </svg>
      <input
        type="search"
        value={query}
        onChange={(event) => onQueryChange(event.target.value)}
        placeholder="Filter this folder"
        aria-label="Filter this folder by name"
        className={
          "h-13 w-full rounded-xl bg-white pr-4 pl-12 text-base text-[#17212f] scheme-light " +
          "placeholder:text-[#566275]"
        }
      />
    </div>
  );
}
