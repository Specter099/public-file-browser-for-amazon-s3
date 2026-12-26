// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0
import type { MouseEvent } from "react";

import { breadcrumbSegments, parentPrefix } from "../lib/s3.ts";
import { locationToSearch } from "../lib/useBrowserLocation.ts";

export interface BreadcrumbsProps {
  prefix: string;
  onNavigate: (prefix: string) => void;
}

const ROOT_LABEL = "All files";

/**
 * Page title for the current folder, with links to the folders above it.
 *
 * Segment names come from the `?p=` query parameter, i.e. straight from
 * attacker-controllable input. React escapes text children, so the DOM-based
 * XSS the pre-rebuild app had to guard with `escapeHtml()` is structurally
 * absent here -- there is no `dangerouslySetInnerHTML` anywhere in this app.
 */
export function Breadcrumbs({ prefix, onNavigate }: BreadcrumbsProps) {
  const segments = breadcrumbSegments(prefix);
  const current = segments.at(-1);
  const ancestors = [{ name: ROOT_LABEL, prefix: "" }, ...segments.slice(0, -1)];

  const linkTo = (target: string) => ({
    href: `/${locationToSearch({ prefix: target, startAfter: "" })}`,
    onClick: (event: MouseEvent) => {
      event.preventDefault();
      onNavigate(target);
    },
  });

  return (
    <div className="flex min-w-0 flex-col gap-1">
      {current !== undefined && (
        <nav aria-label="Breadcrumb" className="flex items-center text-[0.9375rem] text-band-soft">
          <a
            {...linkTo(parentPrefix(prefix))}
            aria-label="Up one folder"
            title="Up one folder"
            className="-ml-3 flex size-11 shrink-0 items-center justify-center rounded-lg hover:text-white"
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
              className="size-4"
            >
              <path d="M19 12H5m6-6-6 6 6 6" />
            </svg>
          </a>
          <ol className="flex min-w-0 flex-wrap items-center gap-x-2">
            {ancestors.map((segment, index) => (
              <li key={segment.prefix} className="flex min-w-0 items-center gap-2">
                {index > 0 && <span aria-hidden="true">/</span>}
                <a
                  {...linkTo(segment.prefix)}
                  className="flex min-h-11 min-w-0 items-center wrap-anywhere hover:text-white hover:underline"
                >
                  {segment.name}
                </a>
              </li>
            ))}
          </ol>
        </nav>
      )}
      <h1 className="font-display text-[2.5rem] leading-[1.05] font-bold tracking-[-0.01em] wrap-anywhere sm:text-6xl">
        {current?.name ?? ROOT_LABEL}
      </h1>
    </div>
  );
}
