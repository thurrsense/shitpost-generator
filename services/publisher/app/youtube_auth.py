#!/usr/bin/env python3
"""One-time interactive OAuth authorization for a YouTube channel."""

import argparse
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--client-secrets", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    flow = InstalledAppFlow.from_client_secrets_file(
        str(args.client_secrets),
        [
            "https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/youtube.force-ssl",
        ],
    )
    credentials = flow.run_local_server(port=0, prompt="consent select_account")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(credentials.to_json(), encoding="utf-8")
    print(f"Токен сохранён: {args.output}")


if __name__ == "__main__":
    main()
