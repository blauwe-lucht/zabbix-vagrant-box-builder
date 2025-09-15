import subprocess
from pathlib import Path
from typing import Optional

from output import error, log


def run_command(cmd: list[str], cwd: Optional[Path] = None, capture_output: bool = False) -> subprocess.CompletedProcess[str]:
    """Run command with proper error handling"""
    log(f"Running: {' '.join(cmd)}")
    try:
        result = subprocess.run(
            cmd,
            cwd=cwd,
            check=True,
            capture_output=capture_output,
            text=True
        )
        return result
    except subprocess.CalledProcessError as e:
        error_msg = f"Command failed: {' '.join(cmd)}"
        if capture_output:
            error_msg += f"\nStdout: {e.stdout}\nStderr: {e.stderr}"
        error(error_msg)
        raise
    except FileNotFoundError:
        error(f"Command not found: {cmd[0]}")
        raise