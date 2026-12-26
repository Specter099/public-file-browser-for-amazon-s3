// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0
/** Small two-tone folder: the site mark, and the icon for folders shown as rows. */
export function FolderMark({ className = "" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 26 22"
      aria-hidden="true"
      focusable="false"
      className={`shrink-0 ${className}`}
    >
      <path d="M0 3a3 3 0 0 1 3-3h6l3 4h11a3 3 0 0 1 3 3v3H0z" className="fill-brand-deep" />
      <path d="M0 8h26v11a3 3 0 0 1-3 3H3a3 3 0 0 1-3-3z" className="fill-brand" />
    </svg>
  );
}
