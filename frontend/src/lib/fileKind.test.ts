// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0
import { describe, expect, it } from "vitest";

import { extensionLabel } from "./fileKind.ts";

describe("extensionLabel", () => {
  it.each([
    ["docs/guide.pdf", "PDF"],
    ["site.tar.gz", "GZ"],
    ["font.woff2", "WOFF2"],
    ["v1.0/LICENSE", "FILE"],
    [".gitignore", "FILE"],
    ["notes.something-long", "FILE"],
    ["trailing.", "FILE"],
  ])("labels %s as %s", (key, label) => {
    expect(extensionLabel(key)).toBe(label);
  });
});
