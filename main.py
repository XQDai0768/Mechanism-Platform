"""List the local catalog or run a catalog command without seeding any models."""
import sys

from catalog import main


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:] or ["list"]))
