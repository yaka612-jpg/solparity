"""SolParity HTTP Server entry point."""

from __future__ import annotations

from http.server import ThreadingHTTPServer

from solparity.app import SolParityApp, make_handler
from solparity.config import Settings


def main() -> None:
    settings = Settings.from_env()
    app = SolParityApp(settings)
    server = ThreadingHTTPServer((settings.host, settings.port), make_handler(app))
    print(f"SolParity running at http://{settings.host}:{settings.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
