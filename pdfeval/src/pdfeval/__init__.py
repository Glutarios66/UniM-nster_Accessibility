"""pdfeval – eigenständiges Evaluationsframework für die PDF-Barrierefreiheit (43 Anforderungen)."""

__version__ = "1.0.0"


def main() -> None:
    from pdfeval.cli import app
    app()
