import sys

from colors import Colors


def log(message: str, color: str = Colors.GREEN):
    """Print colored log message"""
    print(f"{color}[INFO]{Colors.RESET} {message}")


def warn(message: str):
    """Print warning message"""
    print(f"{Colors.YELLOW}[WARN]{Colors.RESET} {message}")


def error(message: str):
    """Print error message and exit"""
    print(f"{Colors.RED}[ERROR]{Colors.RESET} {message}")
    sys.exit(1)