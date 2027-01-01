"""Offline CLI. Only freeze writes a file. Invalid or paused races never exit zero."""
import argparse

from . import admit, freeze, load_spec, probe_schedule, score
from .protocol import canonical, read


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("freeze", "probes", "admit", "score"):
        sub = commands.add_parser(name)
        if name == "freeze":
            sub.add_argument("manifest")
        else:
            sub.add_argument("--pin", required=True)
        sub.add_argument("lock")
        if name in ("admit", "score"):
            sub.add_argument("--preflight", required=True)
        if name == "score":
            sub.add_argument("--gate", required=True)
            sub.add_argument("--records", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "freeze":
            print(freeze(read(args.manifest), args.lock))
            return 0
        spec = load_spec(args.lock, args.pin)
        if args.command == "probes":
            report = probe_schedule(spec, args.pin)
        elif args.command == "admit":
            report = admit(spec, args.pin, read(args.preflight))
        else:
            report = score(spec, args.pin, read(args.preflight), args.gate, read(args.records))
        print(canonical(report).decode())
        return 3 if args.command == "score" and report["pauses"] else 0
    except (ValueError, OSError, TypeError, OverflowError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
