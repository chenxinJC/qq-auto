#!/usr/bin/env python3
"""便捷入口：python run.py [--diagnose|--dry-run|...]

等价于 `python -m qq_auto`。
"""

import sys

from qq_auto.cli import main

if __name__ == "__main__":
    sys.exit(main())
