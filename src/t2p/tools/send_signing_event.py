"""Send a correctly signed signing-provider event, for trying the webhook by hand.

    uv run python -m t2p.tools.send_signing_event \\
        --firm-id <FIRM_ID> --secret <WEBHOOK_SECRET> --proposal-id <PROPOSAL_ID> --event signed

The firm id and webhook secret are what the firm received at sign-up. This stands in for the
signing provider: it builds the JSON body, signs its exact bytes with the secret (HMAC-SHA256),
and posts it with the ``X-Signature`` header. The proposal must already be ``sent``.
"""

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime

from t2p.security.webhook_signature import sign


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Send a signed e-sign webhook event.")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--firm-id", required=True)
    parser.add_argument("--secret", required=True, help="the firm's webhook secret")
    parser.add_argument("--proposal-id", required=True)
    parser.add_argument("--event", choices=["signed", "declined"], default="signed")
    parser.add_argument("--event-id", default=None, help="optional provider event id for replay tests")
    parser.add_argument(
        "--tamper", action="store_true", help="sign, then change the body: should be rejected (401)"
    )
    args = parser.parse_args(argv)

    payload: dict[str, object] = {
        "proposal_id": args.proposal_id,
        "event": args.event,
        "timestamp": datetime.now(UTC).isoformat(),
    }
    if args.event_id:
        payload["event_id"] = args.event_id
    body = json.dumps(payload).encode("utf-8")

    signature = sign(body, args.secret)
    if args.tamper:
        body = body.replace(b'"event"', b'"EVENT"')  # signature no longer matches

    url = f"{args.base_url.rstrip('/')}/webhooks/esign/{args.firm_id}"
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "X-Signature": signature},
    )
    try:
        with urllib.request.urlopen(request) as response:  # noqa: S310 - our own URL
            print(f"{response.status} {response.read().decode()}")
            return 0
    except urllib.error.HTTPError as error:
        print(f"{error.code} {error.read().decode()}", file=sys.stderr)
        return 1
    except urllib.error.URLError as error:
        print(f"could not reach {url}: {error.reason}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
