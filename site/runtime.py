"""Python for the browser: Pyodide, the build of CPython that the page "Check your code" runs on.

It is 12 MB, so it is not in git. The build takes the published package of one version, checks its fingerprint and puts
five files of it next to the website, so that a visitor's browser asks nobody else for them.
"""
import base64
import hashlib
import io
import tarfile
import urllib.request
from pathlib import Path

VERSION = "314.0.8"  # 314 stands for Python 3.14
SHA512 = "74Wq1kXOC+CCEzAfxuRAO701nAcCMLjf8NrwvWpu8S41dVMXwXmLQ05dYB+F4e46AdnGo0oq7YHSVUpHsoarLQ=="  # as npm shows it under dist.integrity
SOURCE = f"https://registry.npmjs.org/pyodide/-/pyodide-{VERSION}.tgz"
FOLDER = f"static/pyodide-{VERSION}/"  # a new version gets a new address, so no browser ever mixes two of them
FILES = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json")
KEPT = Path(__file__).resolve().parent / "runtime"


def files() -> dict[str, bytes]:
    """Path in the site -> its content."""
    kept = KEPT / SOURCE.rpartition("/")[2]
    if kept.is_file():
        packed = kept.read_bytes()
    else:
        with urllib.request.urlopen(SOURCE, timeout=60) as answer:
            packed = answer.read(50_000_000)
    if base64.b64encode(hashlib.sha512(packed).digest()).decode() != SHA512:
        raise SystemExit(f"{kept if kept.is_file() else SOURCE} is not the file it should be, so nothing was built")
    if not kept.is_file():
        KEPT.mkdir(exist_ok=True)
        kept.write_bytes(packed)
    with tarfile.open(fileobj=io.BytesIO(packed)) as archive:
        return {FOLDER + name: archive.extractfile(f"package/{name}").read() for name in FILES}
