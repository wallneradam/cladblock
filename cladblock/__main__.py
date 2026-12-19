import argparse
import asyncio
import os
from pathlib import Path
import subprocess

from .integration import HOME, Integration
from .server import init_ca, refresh, report, run


def main():
    parser = argparse.ArgumentParser(description="Local filter for Claude Desktop on macOS")
    parser.add_argument("command", choices=["probe", "verify", "start", "update", "certificate",
                                            "install", "serve", "remove"])
    parser.add_argument("--home", type=Path, default=HOME)
    parser.add_argument("--launch", action="store_true", help="Start a fully quit Claude with a temporary PAC URL")
    parser.add_argument("--port", type=int, default=0, help="Local proxy port (default: automatic)")
    args = parser.parse_args()
    os.umask(0o077)
    if args.command in ("install", "serve", "remove") and (args.launch or args.port):
        parser.error("The persistent integration manages its own ports and never launches Claude.")
    try:
        if args.command == "certificate":
            report(certificate=str(init_ca(args.home)))
        elif args.command == "update":
            report(updated=refresh(args.home, True)["updated"])
        elif args.command == "remove":
            Integration(args.home).remove()
            report(removed=True)
        else:
            asyncio.run(run(args.home, args.command, args.launch, args.port))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        report(error=str(error))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
