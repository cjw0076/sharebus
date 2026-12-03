"""Exchange a local workspace path for the private WebView session over inherited pipes."""
import sys
from pathlib import Path

from desktop_connection import open_session


def main() -> None:
    workspace = Path(sys.stdin.buffer.readline().decode("utf-8").rstrip("\r\n"))
    url, cookie, token = open_session(workspace)
    sys.stdout.buffer.write(f"{url}\n{cookie}\n{token}\n".encode())


if __name__ == "__main__":
    main()
