// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0
import type { FolderEntry } from "../lib/s3.ts";
import { locationToSearch } from "../lib/useBrowserLocation.ts";

export interface FolderShelfProps {
  folders: readonly FolderEntry[];
  onNavigate: (prefix: string) => void;
}

/** Folders drawn as folders, overlapping the bottom edge of the header band. */
export function FolderShelf({ folders, onNavigate }: FolderShelfProps) {
  return (
    <ul
      aria-label="Folders"
      className="-mt-16 grid grid-cols-[repeat(auto-fit,minmax(min(150px,100%),1fr))] gap-5"
    >
      {folders.map((folder) => {
        const name = folder.name.replace(/\/$/, "");
        return (
          <li key={folder.key} className="max-w-75">
            <a
              href={`/${locationToSearch({ prefix: folder.key, startAfter: "" })}`}
              title={name}
              onClick={(event) => {
                event.preventDefault();
                onNavigate(folder.key);
              }}
              className="group relative block h-34 rounded-xl"
            >
              <span className="absolute top-0 left-0 h-7.5 w-[46%] rounded-t-[10px] bg-brand-deep" />
              <span className="absolute inset-x-0 top-3.5 bottom-0 rounded-xl rounded-tl-none bg-brand-deep" />
              <span className="absolute inset-x-3 top-5.5 h-10 rounded bg-white" />
              <span
                className={
                  "absolute inset-x-0 top-8.5 bottom-0 flex items-end rounded-xl bg-brand px-4 py-3.5 " +
                  "text-[1.0625rem] leading-snug font-semibold text-band transition-transform " +
                  "group-hover:translate-y-1.5 motion-reduce:transition-none"
                }
              >
                <span className="line-clamp-2 min-w-0 wrap-anywhere">{name}</span>
              </span>
            </a>
          </li>
        );
      })}
    </ul>
  );
}
