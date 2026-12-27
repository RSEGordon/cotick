"""Compatibility entry point for existing scripts. Use cotick.py for new workflows."""
import sys
sys.dont_write_bytecode = True
from cotick import main

if __name__ == "__main__":
    sys.exit(main())
