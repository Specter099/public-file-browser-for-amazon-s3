// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0
import { extensionLabel, fileKind, type FileKind } from "../lib/fileKind.ts";

/** Hue (oklch degrees) per file kind; lightness and chroma come from the theme. */
const HUE_BY_KIND: Record<FileKind, number> = {
  image: 160,
  video: 300,
  audio: 345,
  archive: 75,
  pdf: 25,
  spreadsheet: 145,
  document: 255,
  presentation: 45,
  code: 215,
  text: 250,
  binary: 280,
  font: 320,
  other: 250,
};

export interface FileTagProps {
  itemKey: string;
  size: "row" | "tile";
}

/**
 * Colored tag showing a file's extension. Decorative: the file name next to it
 * already says the same thing to assistive tech, so color is never the only cue.
 *
 * `style` here is safe under the site's CSP, which has no 'unsafe-inline': React
 * sets it through the CSSOM rather than as a `style` attribute in markup.
 */
export function FileTag({ itemKey, size }: FileTagProps) {
  const label = extensionLabel(itemKey);
  const sizeClass =
    size === "tile"
      ? "aspect-10/7 w-full font-display text-[2.5rem] font-bold"
      : `h-10 w-11.5 rounded-sm rounded-tr-xl font-semibold ${label.length > 4 ? "text-[0.625rem]" : "text-xs"}`;

  return (
    <span
      aria-hidden="true"
      style={{ "--file-hue": HUE_BY_KIND[fileKind(itemKey)] }}
      className={`file-tag flex shrink-0 items-center justify-center ${sizeClass}`}
    >
      {label}
    </span>
  );
}
