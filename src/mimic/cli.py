from __future__ import annotations

import argparse
import ipaddress
import os

import uvicorn


def _is_loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    return address.is_loopback


def main() -> None:
    parser = argparse.ArgumentParser(prog="mimic")
    subcommands = parser.add_subparsers(dest="command", required=True)
    serve = subcommands.add_parser("serve", help="start the MIMIC API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.command == "serve":
        if not _is_loopback_host(args.host):
            api_key = os.environ.get("MIMIC_API_KEY", "")
            if len(api_key) < 32 or not api_key.strip():
                parser.error(
                    "binding to a non-loopback host requires MIMIC_API_KEY "
                    "with at least 32 non-whitespace characters"
                )
        uvicorn.run("mimic.api:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
