"""Allow running as: python -m lm_arena_research <command>"""

import sys

from .cli import main

sys.exit(main())
