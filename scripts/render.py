"""Minimal Render API helper.

The key is read from ``RENDER_API_KEY`` or ``~/.config/render/api_key`` so it
never lives in the repository. Useful for future projects too.

    python -m scripts.render services
    python -m scripts.render status <service_id>
    python -m scripts.render deploy <service_id>
    python -m scripts.render deploys <service_id>
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import httpx

BASE_URL = "https://api.render.com/v1"


def load_key() -> str:
    key = os.environ.get("RENDER_API_KEY")
    if key and key.strip():
        return key.strip()
    for candidate in (
        Path.home() / ".config" / "render" / "api_key",
        Path.home() / ".render" / "api_key",
    ):
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8").strip()
    raise SystemExit(
        "Render API key not found. Set RENDER_API_KEY or create ~/.config/render/api_key."
    )


def client() -> httpx.Client:
    return httpx.Client(
        base_url=BASE_URL,
        headers={"Authorization": f"Bearer {load_key()}", "Content-Type": "application/json"},
        timeout=60,
    )


def _latest_deploy(http: httpx.Client, service_id: str) -> dict:
    response = http.get(f"/services/{service_id}/deploys", params={"limit": 1})
    response.raise_for_status()
    payload = response.json()
    if not payload:
        return {}
    return payload[0].get("deploy", payload[0])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="render", description="Render API helper")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("services", help="List services")
    for name in ("service", "deploys", "status", "deploy"):
        command = subparsers.add_parser(name)
        command.add_argument("service_id")
        if name == "deploy":
            command.add_argument("--commit", default=None)

    args = parser.parse_args(argv)

    with client() as http:
        if args.command == "services":
            response = http.get("/services", params={"limit": 20})
            response.raise_for_status()
            for entry in response.json():
                service = entry.get("service", entry)
                details = service.get("serviceDetails") or {}
                print(
                    f"{service.get('id')}  {service.get('name'):32} "
                    f"{service.get('type'):14} {details.get('url') or ''}"
                )
        elif args.command == "service":
            response = http.get(f"/services/{args.service_id}")
            response.raise_for_status()
            print(json.dumps(response.json(), indent=2)[:4000])
        elif args.command == "deploys":
            response = http.get(f"/services/{args.service_id}/deploys", params={"limit": 5})
            response.raise_for_status()
            print(json.dumps(response.json(), indent=2)[:4000])
        elif args.command == "deploy":
            body = {"commitId": args.commit} if args.commit else {}
            response = http.post(f"/services/{args.service_id}/deploys", json=body)
            response.raise_for_status()
            print(json.dumps(response.json(), indent=2))
        elif args.command == "status":
            response = http.get(f"/services/{args.service_id}")
            response.raise_for_status()
            service = response.json()
            details = service.get("serviceDetails") or {}
            latest = _latest_deploy(http, args.service_id)
            print(
                f"{service.get('name')} | {details.get('url')} | "
                f"deploy {latest.get('id')} -> {latest.get('status')}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
