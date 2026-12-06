"""Talk to the Analysis Services engine that Power BI Desktop runs locally.

Power BI Desktop starts a private tabular engine (msmdsrv.exe) on a random
localhost port and writes that port to a text file. Find the file, read the
port, and you can run DAX and DMV queries against the open .pbix from Python.
That is what turns "the dashboard feels slow" into a number you can repeat.

Windows only. Two client libraries work; install either one:
    pip install pywin32          # needs the MSOLAP (amd64) OLE DB provider, a separate
                                 # Microsoft install: learn.microsoft.com/analysis-services/client-libraries
    pip install pyadomd pythonnet  # uses ADOMD.NET

    python src/pbi_connect.py            # show detected instances and catalogs
"""
from __future__ import annotations

import argparse
import glob
import os
import platform
import time
from pathlib import Path

CLEAR_CACHE_XMLA = (
    '<ClearCache xmlns="http://schemas.microsoft.com/analysisservices/2003/engine">'
    "<Object><DatabaseID>{db}</DatabaseID></Object></ClearCache>"
)

WORKSPACE_GLOBS = [
    # Microsoft Store install (the usual one on Windows 11 Home) keeps its
    # workspaces under the user profile, not under LOCALAPPDATA.
    r"{userprofile}\Microsoft\Power BI Desktop Store App\AnalysisServicesWorkspaces\*\Data\msmdsrv.port.txt",
    r"{localappdata}\Microsoft\Power BI Desktop\AnalysisServicesWorkspaces\*\Data\msmdsrv.port.txt",
    r"{localappdata}\Microsoft\Power BI Desktop Store App\AnalysisServicesWorkspaces\*\Data\msmdsrv.port.txt",
    r"{localappdata}\Packages\Microsoft.MicrosoftPowerBIDesktop_8wekyb3d8bbwe\LocalCache"
    r"\Local\Microsoft\Power BI Desktop Store App\AnalysisServicesWorkspaces\*\Data\msmdsrv.port.txt",
]


class NoInstanceFound(RuntimeError):
    pass


def find_ports() -> list[int]:
    """Every Power BI Desktop engine currently listening on this machine."""
    if platform.system() != "Windows":
        raise NoInstanceFound(
            "Power BI Desktop runs on Windows only. On another OS use --dry-run, "
            "or point --port at a reachable tabular instance.")
    local = os.environ.get("LOCALAPPDATA", "")
    profile = os.environ.get("USERPROFILE", "")
    ports: list[int] = []
    for pattern in WORKSPACE_GLOBS:
        for path in glob.glob(pattern.format(localappdata=local, userprofile=profile)):
            try:
                raw = Path(path).read_bytes()
                text = raw.decode("utf-16-le" if b"\x00" in raw[:8] else "utf-8",
                                  errors="ignore")
                port = int("".join(ch for ch in text if ch.isdigit()))
                if port and port not in ports:
                    ports.append(port)
            except (OSError, ValueError):
                continue
    if not ports:
        raise NoInstanceFound(
            "No running Power BI Desktop engine found. Open the .pbix in Power BI "
            "Desktop, wait for the model to load, then run this again.")
    return ports


# --------------------------------------------------------------------- clients

class _AdoClient:
    """ADO over the MSOLAP OLE DB provider (pywin32)."""
    name = "pywin32/MSOLAP"

    def __init__(self, port: int, catalog: str | None):
        import adodbapi
        self._adodbapi = adodbapi
        cs = f"Provider=MSOLAP;Data Source=localhost:{port};"
        if catalog:
            cs += f"Initial Catalog={catalog};"
        self.conn = adodbapi.connect(cs)

    def query(self, statement: str) -> tuple[list[str], list[tuple]]:
        with self.conn.cursor() as cur:
            cur.execute(statement)
            cols = [d[0] for d in (cur.description or [])]
            rows = cur.fetchall() if cols else []
            return cols, [tuple(r) for r in rows]

    def execute_nonquery(self, statement: str) -> None:
        with self.conn.cursor() as cur:
            try:
                cur.execute(statement)
            except Exception as exc:  # XMLA commands return no recordset
                if "rowset" not in str(exc).lower() and "recordset" not in str(exc).lower():
                    raise

    def close(self) -> None:
        self.conn.close()


class _AdomdClient:
    """ADOMD.NET via pyadomd/pythonnet."""
    name = "pyadomd/ADOMD.NET"

    def __init__(self, port: int, catalog: str | None):
        self._load_assembly()
        from pyadomd import Pyadomd
        cs = f"Data Source=localhost:{port};"
        if catalog:
            cs += f"Catalog={catalog};"
        self._cs = cs
        self.conn = Pyadomd(cs)
        self.conn.open()

    @staticmethod
    def _load_assembly() -> None:
        import clr
        for base in (r"C:\Program Files\Microsoft.NET\ADOMD.NET",
                     r"C:\Program Files (x86)\Microsoft.NET\ADOMD.NET"):
            for ver in sorted(glob.glob(os.path.join(base, "*")), reverse=True):
                dll = os.path.join(ver, "Microsoft.AnalysisServices.AdomdClient.dll")
                if os.path.exists(dll):
                    clr.AddReference(dll)
                    return
        clr.AddReference("Microsoft.AnalysisServices.AdomdClient")

    def query(self, statement: str) -> tuple[list[str], list[tuple]]:
        with self.conn.cursor().execute(statement) as cur:
            cols = [c[0] for c in cur.description]
            return cols, [tuple(r) for r in cur.fetchall()]

    def execute_nonquery(self, statement: str) -> None:
        cur = self.conn.cursor()
        try:
            cur.execute(statement)
        finally:
            try:
                cur.close()
            except Exception:
                pass

    def close(self) -> None:
        self.conn.close()


def connect(port: int | None = None, catalog: str | None = None):
    """Return the first client library that imports and connects."""
    port = port or find_ports()[0]
    errors = []
    for cls in (_AdoClient, _AdomdClient):
        try:
            client = cls(port, catalog)
            print(f"  connected to localhost:{port} via {cls.name}")
            return client
        except ImportError as exc:
            errors.append(f"{cls.name}: not installed ({exc})")
        except Exception as exc:
            errors.append(f"{cls.name}: {type(exc).__name__}: {exc}")
    raise RuntimeError(
        "Could not reach the local engine. Tried:\n    " + "\n    ".join(errors) +
        "\n  Install one client: pip install pywin32   (or: pip install pyadomd pythonnet)")


# ------------------------------------------------------------------- utilities

def catalogs(client) -> list[str]:
    _, rows = client.query("SELECT [CATALOG_NAME] FROM $SYSTEM.DBSCHEMA_CATALOGS")
    return [r[0] for r in rows]


def clear_cache(client, catalog: str) -> None:
    """Drop the VertiPaq storage-engine cache, then warm the formula engine.

    Without this every run after the first reads a cached result and the
    numbers look wonderful and mean nothing.
    """
    client.execute_nonquery(CLEAR_CACHE_XMLA.format(db=catalog))
    client.query("EVALUATE ROW(\"warm\", 1)")


def timed_query(client, statement: str) -> tuple[float, list[str], list]:
    """Run a DAX statement, drain every row, return (milliseconds, columns, rows)."""
    start = time.perf_counter()
    cols, rows = client.query(statement)
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    return elapsed_ms, cols, rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=None)
    args = ap.parse_args()
    try:
        ports = [args.port] if args.port else find_ports()
    except NoInstanceFound as exc:
        raise SystemExit(f"  {exc}")
    print(f"  Power BI Desktop engine port(s): {', '.join(map(str, ports))}")
    client = connect(ports[0])
    try:
        for cat in catalogs(client):
            print(f"    catalog: {cat}")
    finally:
        client.close()


if __name__ == "__main__":
    main()
