<#
.SYNOPSIS
    Serves both `demo_site/` and `backend/tests/fixtures/sites/` on a single local HTTP port
    using the unified format `http://127.0.0.1:<Port>/<folder>/<name>`.

.EXAMPLE
    .\deploy\serve-test-sites.ps1
    .\deploy\serve-test-sites.ps1 -Port 8765
#>

param(
    [int]$Port = 8765,
    [string]$Bind = "127.0.0.1"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$DemoDir = Join-Path $RepoRoot "demo_site"
$SitesDir = Join-Path $RepoRoot "backend\tests\fixtures\sites"

if (-not (Test-Path $DemoDir)) {
    throw "Missing demo_site directory at: $DemoDir"
}
if (-not (Test-Path $SitesDir)) {
    throw "Missing fixtures sites directory at: $SitesDir"
}

$ExistingConn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($ExistingConn) {
    $OwningPid = ($ExistingConn | Select-Object -First 1 -ExpandProperty OwningProcess)
    Write-Warning "Port $Port is already in use by PID $OwningPid. Stop it first with: Stop-Process -Id $OwningPid -Force"
    exit 1
}

$BaseUrl = "http://${Bind}:${Port}"

Write-Host ""
Write-Host "=== Unified Local Test Sites Server ===" -ForegroundColor Cyan
Write-Host "Index page : $BaseUrl/" -ForegroundColor Green
Write-Host ""

Write-Host "[demo_site]" -ForegroundColor Yellow
Get-ChildItem -Path $DemoDir -Recurse -File -Filter "*.html" | Sort-Object FullName | ForEach-Object {
    $Rel = $_.FullName.Substring($DemoDir.Length).TrimStart('\', '/').Replace('\', '/')
    Write-Host "  $BaseUrl/$Rel"
    if ($Rel -eq "v2/index.html") {
        Write-Host "  $BaseUrl/${Rel}?bug=1   (seeded validation bug)"
    }
}

Write-Host ""
Write-Host "[sites (10 adversarial benchmark fixtures)]" -ForegroundColor Yellow
Get-ChildItem -Path $SitesDir -File -Filter "*.html" | Sort-Object Name | ForEach-Object {
    Write-Host "  $BaseUrl/sites/$($_.Name)"
}

Write-Host ""
Write-Host "Press Ctrl+C to stop the server." -ForegroundColor DarkGray
Write-Host ""

$PythonServer = @'
import html
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

bind_host = sys.argv[1]
port = int(sys.argv[2])
demo_dir = Path(sys.argv[3]).resolve()
sites_dir = Path(sys.argv[4]).resolve()


def _safe_resolve(base: Path, rel_path: str) -> Path | None:
    cleaned = rel_path.lstrip("/")
    target = (base / cleaned).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return None
    if target.is_dir():
        index = (target / "index.html").resolve()
        try:
            index.relative_to(base)
        except ValueError:
            return None
        return index if index.is_file() else None
    return target if target.is_file() else None


def _render_index() -> bytes:
    demo_links = []
    for item in sorted(demo_dir.rglob("*.html")):
        rel = item.relative_to(demo_dir).as_posix()
        demo_links.append(f'<li><a href="/{html.escape(rel)}">/{html.escape(rel)}</a></li>')
        if rel == "v2/index.html":
            demo_links.append(
                '<li><a href="/v2/index.html?bug=1">/v2/index.html?bug=1</a> (seeded validation bug)</li>'
            )

    site_links = [
        f'<li><a href="/sites/{html.escape(item.name)}">/sites/{html.escape(item.name)}</a></li>'
        for item in sorted(sites_dir.glob("*.html"))
    ]

    page = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<title>Local Test Sites</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:760px;margin:2rem auto;line-height:1.6;}"
        "a{color:#1d4ed8;text-decoration:none;}a:hover{text-decoration:underline;}</style></head><body>"
        "<h1>Local Test Sites</h1>"
        "<h2>Demo Store (<code>demo_site/</code>)</h2><ul>" + "".join(demo_links) + "</ul>"
        "<h2>Adversarial Benchmark Fixtures (<code>sites/</code>)</h2><ul>" + "".join(site_links) + "</ul>"
        "</body></html>"
    )
    return page.encode("utf-8")


class UnifiedSitesHandler(BaseHTTPRequestHandler):
    def _serve(self, send_body: bool) -> None:
        raw_path = unquote(urlsplit(self.path).path)

        if raw_path in ("/", "/index.html"):
            body = _render_index()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if send_body:
                self.wfile.write(body)
            return

        if raw_path == "/sites" or raw_path.startswith("/sites/"):
            rel = raw_path[len("/sites"):].lstrip("/")
            resolved = _safe_resolve(sites_dir, rel)
        elif raw_path == "/demo_site" or raw_path.startswith("/demo_site/"):
            rel = raw_path[len("/demo_site"):].lstrip("/")
            resolved = _safe_resolve(demo_dir, rel)
        else:
            resolved = _safe_resolve(demo_dir, raw_path.lstrip("/"))

        if resolved is None:
            self.send_error(404, "File not found")
            return

        content_type, _ = mimetypes.guess_type(str(resolved))
        if not content_type:
            content_type = "application/octet-stream"
        if content_type.startswith("text/") or content_type == "application/javascript":
            content_type = f"{content_type}; charset=utf-8"

        data = resolved.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if send_body:
            self.wfile.write(data)

    def do_GET(self) -> None:
        self._serve(send_body=True)

    def do_HEAD(self) -> None:
        self._serve(send_body=False)


server = ThreadingHTTPServer((bind_host, port), UnifiedSitesHandler)
try:
    server.serve_forever()
except KeyboardInterrupt:
    pass
finally:
    server.server_close()
'@

$TempScript = Join-Path $env:TEMP ("wta_serve_sites_{0}.py" -f $PID)
try {
    [System.IO.File]::WriteAllText($TempScript, $PythonServer, [System.Text.UTF8Encoding]::new($false))
    python $TempScript $Bind $Port $DemoDir $SitesDir
} finally {
    Remove-Item -Force -ErrorAction SilentlyContinue $TempScript
}
