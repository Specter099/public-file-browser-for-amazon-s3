// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0
import "react";

declare module "react" {
  interface CSSProperties {
    /** Read by the `file-tag` utility in styles.css. */
    "--file-hue"?: number;
  }
}
