#!/usr/bin/env python3
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Write website.zip's digest into sam/template.yaml. Run by `npm run bundle`.

CloudFormation re-runs the seeding Lambda only when one of the custom resource's
properties changes. The CDK app computes this digest itself while synthesizing;
a SAM template cannot, so the value is stored in it and a test compares the two.
"""

import hashlib
import re
from pathlib import Path

SAM_DIR = Path(__file__).resolve().parent.parent / "sam"
BUNDLE = SAM_DIR / "seed_s3_data" / "website.zip"
TEMPLATE = SAM_DIR / "template.yaml"

digest = hashlib.sha256(BUNDLE.read_bytes()).hexdigest()
text, count = re.subn(
    r"(?<=SiteBundleHash: ')[0-9a-f]{64}(?=')", digest, TEMPLATE.read_text()
)
if count != 1:
    raise SystemExit(f"update-bundle-hash: expected one SiteBundleHash, found {count}")
TEMPLATE.write_text(text)
print(f"update-bundle-hash: {digest}")
