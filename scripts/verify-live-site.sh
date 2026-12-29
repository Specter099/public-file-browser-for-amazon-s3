#!/usr/bin/env bash
# The pipeline's last step: check the live site after a deploy, with sam/verify.sh.
#
# CloudFormation reports success before every CloudFront location has the new
# settings, so this retries for up to 9 minutes before it fails.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2

: "${SITE_URL:?Set SITE_URL to the address of the site}"
for attempt in {1..10}; do
  echo "Attempt $attempt of 10: $SITE_URL"
  if bash sam/verify.sh "$SITE_URL"; then
    exit 0
  fi
  [ "$attempt" = 10 ] || sleep "${VERIFY_WAIT_SECONDS:-45}"
done
echo "$SITE_URL is deployed, but did not pass sam/verify.sh" >&2
exit 1
