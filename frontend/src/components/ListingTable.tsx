// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0
import {
  formatDate,
  formatExactBytes,
  formatFileDetail,
  formatRelative,
  formatSize,
  formatTimestamp,
} from "../lib/format.ts";
import { objectUrl, type Entry } from "../lib/s3.ts";
import type { SortColumn, SortState } from "../lib/sort.ts";
import { locationToSearch } from "../lib/useBrowserLocation.ts";
import { FileTag } from "./FileTag.tsx";
import { FolderMark } from "./FolderMark.tsx";

export interface ListingTableProps {
  entries: readonly Entry[];
  sort: SortState;
  onSortChange: (column: SortColumn) => void;
  onNavigate: (prefix: string) => void;
  filesOpenInNewTab: boolean;
}

/* On phones only the name column shows; size and date move under the name. */
const COLUMN_CLASS: Record<SortColumn, string> = {
  name: "text-left",
  size: "hidden w-[13%] text-right sm:table-cell",
  modified: "hidden w-[24%] text-right sm:table-cell lg:w-[19%]",
  storageClass: "hidden w-[19%] text-left lg:table-cell",
};

const COLUMNS: ReadonlyArray<{ column: SortColumn; label: string }> = [
  { column: "name", label: "Name" },
  { column: "size", label: "Size" },
  { column: "modified", label: "Last modified" },
  { column: "storageClass", label: "Storage class" },
];

const cellClass = "border-b border-line px-5 py-2.5 group-last:border-0 group-hover:bg-hover";

const nameLinkClass = "flex min-h-11 items-center gap-4 rounded font-medium hover:underline";

function SortIndicator({ active, direction }: { active: boolean; direction: "asc" | "desc" }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={`size-3.5 transition-opacity ${active ? "opacity-100" : "opacity-0 group-hover/sort:opacity-50"}`}
    >
      <path d={direction === "desc" && active ? "M12 5v14m-6-6 6 6 6-6" : "M12 19V5m-6 6 6-6 6 6"} />
    </svg>
  );
}

export function ListingTable({
  entries,
  sort,
  onSortChange,
  onNavigate,
  filesOpenInNewTab,
}: ListingTableProps) {
  return (
    <table className="w-full table-fixed border-separate border-spacing-0 overflow-clip rounded-[14px] border border-line bg-sheet text-[0.9375rem]">
      <thead>
        <tr>
          {COLUMNS.map(({ column, label }) => {
            const active = sort.column === column;
            return (
              <th
                key={column}
                scope="col"
                aria-sort={active ? (sort.direction === "asc" ? "ascending" : "descending") : "none"}
                className={`${COLUMN_CLASS[column]} border-b border-line px-5`}
              >
                <button
                  type="button"
                  onClick={() => onSortChange(column)}
                  className={
                    "group/sort inline-flex min-h-12 cursor-pointer items-center gap-1 text-sm " +
                    "font-medium text-soft transition-colors hover:text-ink" +
                    (column === "size" || column === "modified" ? " flex-row-reverse" : "")
                  }
                >
                  {label}
                  <SortIndicator active={active} direction={sort.direction} />
                </button>
              </th>
            );
          })}
        </tr>
      </thead>
      <tbody>
        {entries.map((entry) => (
          <tr key={entry.key} className="group">
            <td className={`${cellClass} ${COLUMN_CLASS.name}`}>
              {entry.kind === "folder" ? (
                <a
                  href={`/${locationToSearch({ prefix: entry.key, startAfter: "" })}`}
                  onClick={(event) => {
                    event.preventDefault();
                    onNavigate(entry.key);
                  }}
                  className={nameLinkClass}
                >
                  <span className="flex w-11.5 shrink-0 justify-center">
                    <FolderMark className="w-9" />
                  </span>
                  <span title={entry.name} className="min-w-0 truncate">
                    {entry.name}
                  </span>
                </a>
              ) : (
                <a
                  href={objectUrl(entry.key)}
                  {...(filesOpenInNewTab
                    ? { target: "_blank", rel: "noopener noreferrer" }
                    : {})}
                  className={nameLinkClass}
                >
                  <FileTag itemKey={entry.key} size="row" />
                  <span className="flex min-w-0 flex-col gap-0.5">
                    <span title={entry.name} className="truncate">
                      {entry.name}
                    </span>
                    <span className="text-[0.8125rem] font-normal text-soft sm:hidden">
                      {formatFileDetail(entry)}
                    </span>
                  </span>
                </a>
              )}
            </td>
            <td className={`${cellClass} ${COLUMN_CLASS.size} whitespace-nowrap tabular-nums`}>
              {entry.kind === "file" && (
                <span title={formatExactBytes(entry.size)}>{formatSize(entry.size)}</span>
              )}
            </td>
            <td className={`${cellClass} ${COLUMN_CLASS.modified} whitespace-nowrap text-soft tabular-nums`}>
              {entry.kind === "file" && (
                <span
                  title={`${formatTimestamp(entry.lastModified)} (${formatRelative(entry.lastModified)})`}
                >
                  {formatDate(entry.lastModified)}
                </span>
              )}
            </td>
            <td className={`${cellClass} ${COLUMN_CLASS.storageClass} truncate text-soft`}>
              {entry.kind === "file" && entry.storageClass}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
