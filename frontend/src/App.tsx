// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0
import { useCallback, useEffect, useMemo, useState } from "react";
import type { S3Client } from "@aws-sdk/client-s3";

import { Breadcrumbs } from "./components/Breadcrumbs.tsx";
import { FilterBox } from "./components/FilterBox.tsx";
import { FolderMark } from "./components/FolderMark.tsx";
import { FolderShelf } from "./components/FolderShelf.tsx";
import { ListingGrid } from "./components/ListingGrid.tsx";
import { ListingTable } from "./components/ListingTable.tsx";
import { ThemeToggle } from "./components/ThemeToggle.tsx";
import { ViewToggle, type ViewMode } from "./components/ViewToggle.tsx";
import type { SiteConfig } from "./lib/config.ts";
import { formatSize } from "./lib/format.ts";
import {
  listPrefix,
  type Entry,
  type FileEntry,
  type FolderEntry,
  type Listing,
} from "./lib/s3.ts";
import { DEFAULT_SORT, filterEntries, sortEntries, type SortColumn, type SortState } from "./lib/sort.ts";
import { useBrowserLocation } from "./lib/useBrowserLocation.ts";
import { useTheme } from "./lib/useTheme.ts";

export interface AppProps {
  config: SiteConfig;
  client: S3Client;
}

/** Stable empty-listing reference; see the useMemo note below. */
const NO_ENTRIES: readonly Entry[] = [];

/** Past this many, large folder shapes would push the files off the screen. */
const MAX_SHELF_FOLDERS = 12;

const isFolder = (entry: Entry): entry is FolderEntry => entry.kind === "folder";
const isFile = (entry: Entry): entry is FileEntry => entry.kind === "file";

const count = (total: number, noun: string) =>
  `${total.toLocaleString()} ${noun}${total === 1 ? "" : "s"}`;

export function App({ config, client }: AppProps) {
  const { location, navigate } = useBrowserLocation();
  const { preference, setPreference } = useTheme();

  const [listing, setListing] = useState<Listing | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [query, setQuery] = useState("");
  const [view, setView] = useState<ViewMode>("table");
  const [sort, setSort] = useState<SortState>(DEFAULT_SORT);

  const { prefix, startAfter } = location;

  useEffect(() => {
    document.title = `${config.siteName} - /${prefix}`;
  }, [config.siteName, prefix]);

  useEffect(() => {
    let cancelled = false;

    // State updates all happen inside this async function rather than
    // synchronously in the effect body. A synchronous setState during the
    // commit phase forces an extra cascading render before paint, which is what
    // react-hooks/set-state-in-effect flags.
    const load = async () => {
      setIsLoading(true);
      setError(null);
      try {
        const result = await listPrefix(client, config, {
          prefix,
          ...(startAfter ? { startAfter } : {}),
        });
        if (!cancelled) setListing(result);
      } catch (cause: unknown) {
        if (cancelled) return;
        setListing(null);
        setError(
          cause instanceof Error
            ? cause.message
            : "Could not list the bucket contents. Please try again.",
        );
      } finally {
        if (!cancelled) setIsLoading(false);
      }
    };

    void load();

    return () => {
      cancelled = true;
    };
  }, [client, config, prefix, startAfter]);

  // A filter applies to the folder being viewed, so drop it on navigation.
  const goTo = useCallback(
    (nextPrefix: string, nextStartAfter = "") => {
      setQuery("");
      navigate({ prefix: nextPrefix, startAfter: nextStartAfter });
    },
    [navigate],
  );

  const onSortChange = useCallback((column: SortColumn) => {
    setSort((current) =>
      current.column === column
        ? { column, direction: current.direction === "asc" ? "desc" : "asc" }
        : { column, direction: "asc" },
    );
  }, []);

  // NO_ENTRIES is a module-level constant, not an inline `?? []`: a fresh array
  // literal here would be a new reference on every render, so the useMemo below
  // would recompute every time and the memo would do nothing.
  const allEntries = listing?.entries ?? NO_ENTRIES;
  // Any page reached via `?s=` is part of a multi-page listing, even the final
  // un-truncated one, so ordering mode must not flip on the last page.
  const isPaginated = (listing?.isTruncated ?? false) || startAfter !== "";

  const visibleEntries = useMemo(
    () => sortEntries(filterEntries(allEntries, query), sort, isPaginated),
    [allEntries, query, sort, isPaginated],
  );

  // Folders get the shelf only when the whole listing is on one page. A
  // paginated listing keeps them as rows, interleaved in S3's own order; pulling
  // them out page by page is the odd-looking grouping sortEntries() avoids. The
  // choice ignores the filter so the layout does not flip while typing.
  const folderCount = allEntries.filter(isFolder).length;
  const usesShelf = !isPaginated && folderCount <= MAX_SHELF_FOLDERS;

  const isReady = !isLoading && error === null;
  const shelfFolders = isReady && usesShelf ? visibleEntries.filter(isFolder) : [];
  const listed = usesShelf ? visibleEntries.filter(isFile) : visibleEntries;
  const listedTotal = usesShelf ? allEntries.length - folderCount : allEntries.length;
  const isFiltering = query.trim() !== "";

  return (
    <div className="min-h-dvh bg-page font-sans text-ink">
      <header className="bg-band-bg text-white">
        <div
          className={`mx-auto flex max-w-292 flex-col gap-9 px-4 pt-5 sm:px-6 ${shelfFolders.length > 0 ? "pb-25" : "pb-9"}`}
        >
          <div className="flex items-center justify-between gap-4">
            <a
              href="/"
              onClick={(event) => {
                event.preventDefault();
                goTo("");
              }}
              className="flex min-h-11 min-w-0 items-center gap-3 font-semibold"
            >
              <FolderMark className="w-6.5" />
              <span className="min-w-0 wrap-anywhere">{config.siteName}</span>
            </a>
            <ThemeToggle preference={preference} onPreferenceChange={setPreference} />
          </div>
          <div className="flex flex-col gap-6 sm:flex-row sm:flex-wrap sm:items-end sm:justify-between">
            <Breadcrumbs prefix={prefix} onNavigate={goTo} />
            <FilterBox query={query} onQueryChange={setQuery} />
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-292 px-4 pb-8 sm:px-6">
        {shelfFolders.length > 0 && <FolderShelf folders={shelfFolders} onNavigate={goTo} />}

        {error !== null ? (
          <div
            role="alert"
            className="mt-8 rounded-[14px] border border-red-300 bg-red-50 p-5 text-red-800 dark:border-red-900 dark:bg-red-950/50 dark:text-red-200"
          >
            <p className="font-medium">Could not load this folder.</p>
            <p className="mt-1 text-[0.9375rem] wrap-anywhere">{error}</p>
          </div>
        ) : isLoading ? (
          <p role="status" className="py-16 text-center text-soft">
            Loading…
          </p>
        ) : (
          <>
            <div className="flex items-center justify-between gap-4 pt-8 pb-4">
              <h2 aria-live="polite" className="text-[1.0625rem] font-semibold">
                {summarize({ listed, listedTotal, folderCount, usesShelf, isPaginated, isFiltering })}
              </h2>
              <ViewToggle view={view} onViewChange={setView} />
            </div>

            {listed.length === 0 ? (
              (isFiltering || shelfFolders.length === 0) && (
                <p className="rounded-[14px] bg-sheet px-6 py-12 text-center text-soft">
                  {!isFiltering
                    ? `This ${prefix ? "folder" : "bucket"} is empty.`
                    : shelfFolders.length > 0
                      ? "No files match your filter."
                      : "Nothing matches your filter."}
                </p>
              )
            ) : view === "table" ? (
              <ListingTable
                entries={listed}
                sort={sort}
                onSortChange={onSortChange}
                onNavigate={goTo}
                filesOpenInNewTab={config.filesOpenInNewTab}
              />
            ) : (
              <ListingGrid
                entries={listed}
                onNavigate={goTo}
                filesOpenInNewTab={config.filesOpenInNewTab}
              />
            )}
          </>
        )}

        {isReady && listing?.nextStartAfter != null && !isFiltering && (
          <nav aria-label="Pagination" className="flex justify-center pt-6">
            <button
              type="button"
              onClick={() => goTo(prefix, listing.nextStartAfter ?? "")}
              className={
                "min-h-11 cursor-pointer rounded-[10px] border border-line bg-sheet px-5 " +
                "text-[0.9375rem] font-medium transition-colors hover:border-soft"
              }
            >
              Next page
            </button>
          </nav>
        )}

        <footer className="pt-7 text-sm text-soft">
          Powered by{" "}
          <a
            href="https://github.com/aws-samples/public-file-browser-for-amazon-s3"
            target="_blank"
            rel="noopener noreferrer"
            className="underline underline-offset-3 hover:text-ink"
          >
            Public File Browser for Amazon S3
          </a>
        </footer>
      </main>
    </div>
  );
}

interface SummaryInput {
  listed: readonly Entry[];
  listedTotal: number;
  folderCount: number;
  usesShelf: boolean;
  isPaginated: boolean;
  isFiltering: boolean;
}

/** Heading above the listing. On a paginated listing the total covers this page only. */
function summarize({
  listed,
  listedTotal,
  folderCount,
  usesShelf,
  isPaginated,
  isFiltering,
}: SummaryInput): string {
  const noun = usesShelf ? "file" : "item";
  if (isFiltering) return `${listed.length.toLocaleString()} of ${count(listedTotal, noun)} shown`;
  if (listed.length === 0 && folderCount > 0) return count(folderCount, "folder");

  const files = listed.filter(isFile);
  const bytes = files.reduce((sum, file) => sum + file.size, 0);
  const where = isPaginated ? " on this page" : "";
  const size = files.length > 0 ? `, ${formatSize(bytes)}` : "";
  return `${count(listed.length, noun)}${where}${size}`;
}
