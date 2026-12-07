"""Allow ``python -m git_mood``."""

import sys

from git_mood.cli import main

if __name__ == "__main__":
    sys.exit(main())
