"""Entry point: `python -m viewer` launches the Streamlit app.

    python -m viewer          # browse
    python -m viewer --edit   # also check the unit and topic of each exercise by hand
"""

import sys
from pathlib import Path

from streamlit.web import cli as stcli


def main() -> None:
    app = Path(__file__).with_name("app.py")
    args = sys.argv[1:]
    app_args = [a for a in args if a == "--edit"]           # options for the app itself
    streamlit_args = [a for a in args if a != "--edit"]     # e.g. --server.port 8502
    sys.argv = ["streamlit", "run", str(app), *streamlit_args, "--", *app_args]
    sys.exit(stcli.main())


if __name__ == "__main__":
    main()
