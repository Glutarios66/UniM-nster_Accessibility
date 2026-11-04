"""pdfa11y - open-source PDF accessibility remediation framework."""

__version__ = "0.1.0"


def main() -> None:  # console entry point
    from pdfa11y.cli import app
    app()
