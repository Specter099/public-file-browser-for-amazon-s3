// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0
import { useState } from "react";

import { isThumbnailable } from "../lib/fileKind.ts";
import { formatFileDetail } from "../lib/format.ts";
import { objectUrl, type Entry } from "../lib/s3.ts";
import { locationToSearch } from "../lib/useBrowserLocation.ts";
import { FileTag } from "./FileTag.tsx";
import { FolderMark } from "./FolderMark.tsx";

export interface ListingGridProps {
  entries: readonly Entry[];
  onNavigate: (prefix: string) => void;
  filesOpenInNewTab: boolean;
}

const tileClass =
  "group flex flex-col overflow-hidden rounded-[6px_24px_14px_14px] border border-line bg-sheet " +
  "transition-colors hover:border-soft";

/**
 * Thumbnail for an image object. Falls back to the file tag if the image fails
 * to load, so a broken or non-image payload with an image extension does not
 * leave an empty tile.
 */
function Thumbnail({ entry }: { entry: Extract<Entry, { kind: "file" }> }) {
  const [failed, setFailed] = useState(false);

  if (failed || !isThumbnailable(entry.key)) {
    return <FileTag itemKey={entry.key} size="tile" />;
  }

  return (
    <img
      src={objectUrl(entry.key)}
      alt=""
      loading="lazy"
      decoding="async"
      onError={() => setFailed(true)}
      className="aspect-10/7 w-full bg-line object-cover"
    />
  );
}

function Caption({ name, detail }: { name: string; detail: string }) {
  return (
    <span className="flex flex-col gap-1 px-4 pt-3.5 pb-4">
      <span title={name} className="truncate text-[0.9375rem] font-medium">
        {name}
      </span>
      <span className="truncate text-[0.8125rem] text-soft">{detail}</span>
    </span>
  );
}

export function ListingGrid({ entries, onNavigate, filesOpenInNewTab }: ListingGridProps) {
  return (
    <ul
      aria-label="Files"
      className="grid grid-cols-2 gap-4 sm:grid-cols-[repeat(auto-fill,minmax(196px,1fr))]"
    >
      {entries.map((entry) => (
        <li key={entry.key} className="min-w-0">
          {entry.kind === "folder" ? (
            <a
              href={`/${locationToSearch({ prefix: entry.key, startAfter: "" })}`}
              onClick={(event) => {
                event.preventDefault();
                onNavigate(entry.key);
              }}
              className={tileClass}
            >
              <span className="flex aspect-10/7 items-center justify-center bg-line">
                <FolderMark className="w-16" />
              </span>
              <Caption name={entry.name} detail="Folder" />
            </a>
          ) : (
            <a
              href={objectUrl(entry.key)}
              {...(filesOpenInNewTab ? { target: "_blank", rel: "noopener noreferrer" } : {})}
              className={tileClass}
            >
              <Thumbnail entry={entry} />
              <Caption name={entry.name} detail={formatFileDetail(entry)} />
            </a>
          )}
        </li>
      ))}
    </ul>
  );
}
