"""Isolated worker for launcher updates and Steam shortcut management."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

# The portable Python ignores script-directory imports under -I.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import qol_update as release
import qol_transaction as transaction
import qol_steam as steam


def emit(data):
    print(json.dumps(data, ensure_ascii=True), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("check", "status", "prepare", "apply", "recover", "steam-accounts", "steam"))
    parser.add_argument("root", type=Path)
    parser.add_argument("args", nargs="*")
    args = parser.parse_args()
    helper_log = None
    try:
        root = release.canonical(args.root)
        if args.command in ("apply", "recover"):
            helper_log = transaction.HelperLogger(root / transaction.LOCAL)
            helper_log.write(f"cli start command={args.command} pid={os.getpid()} args={args.args}")
        if args.command == "check":
            result = transaction.discover(root)
        elif args.command == "status":
            info = transaction.read(root / transaction.LOCAL / "journal.json")
            result = {"code": "update_state", "current": transaction.installed(root)}
            if info is not None:
                result["journal"] = transaction.Journal(root).diagnostics()
        elif args.command == "prepare":
            tag, name, digest, cancel = args.args
            state = transaction.prepare(root, tag, name, digest, Path(cancel).exists,
                lambda phase, done, total: emit({"progress": phase, "done": done, "total": total}))
            result = {"code": "staged", "journal": state}
        elif args.command == "apply":
            result = transaction.update_helper(root, int(args.args[0]))
        elif args.command == "recover":
            result = transaction.recover(root, closed_pid=int(args.args[0]) if args.args else None)
        elif args.command == "steam-accounts":
            result = steam.steam_accounts()
        else:
            result = steam.change(root, *args.args)
        if helper_log is not None:
            helper_log.write(f"cli done command={args.command} result_state={result.get('state') or result.get('code')}")
        emit(result)
    except release.UpdateError as exc:
        if helper_log is not None:
            helper_log.write(f"cli UpdateError code={exc.code} detail={exc.detail}")
        emit({"code": exc.code, "detail": exc.detail})
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        err_code = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
        if helper_log is not None:
            helper_log.write(f"cli {type(exc).__name__} error_code={err_code}: {exc}")
        emit({"code": "operation_failed", "detail": type(exc).__name__, "error_code": err_code})


if __name__ == "__main__":
    main()
