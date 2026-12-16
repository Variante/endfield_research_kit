"""Local-only server for the standalone gallery."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class GalleryServer(ThreadingHTTPServer):
    request_queue_size = 64


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    for required in ("data/catalog.json", "node_modules/three/build/three.module.js"):
        if not (root / required).is_file():
            raise SystemExit(f"Missing {required}. See shoe_gallery/README.md for setup.")
    handler = partial(SimpleHTTPRequestHandler, directory=str(root))
    with GalleryServer(("127.0.0.1", 8774), handler) as server:
        print("Sole Archive at http://127.0.0.1:8774/")
        server.serve_forever()

