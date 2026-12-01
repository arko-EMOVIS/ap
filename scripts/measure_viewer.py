"""Measure the PDF viewer's scrolling and zoom (dev only, never shipped).

Makes a made-up 20-page PDF in a temp folder, serves ``ui/`` on 127.0.0.1 (mock mode, no Python
bridge), opens the PDF Preview page in Chromium at 1920x1080, loads the PDF through the file input
and reports: time to the first page drawn, frame times while the mouse wheel scrolls top to bottom,
canvases and JS heap, zoom in/out timing.

    .venv/bin/python scripts/measure_viewer.py [--pages 20] [--dpr 1] [--json out.json]

The browser is AP_E2E_BROWSER, else /opt/pw-browsers/chromium if present, else Playwright's own.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import statistics
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pymupdf as fitz
from playwright.sync_api import sync_playwright

UI = Path(__file__).resolve().parents[1] / "ui"
SIZE = (1920, 1080)

WORDS = ("invoice vendor amount payment receipt goods order quantity freight ledger account "
         "approval reference delivery tax total balance remittance contract").split()


def make_pdf(path: Path, pages: int) -> None:
    """Made-up pages: a heading, a block of text lines and a drawn bar on each page."""
    doc = fitz.open()
    for n in range(1, pages + 1):
        p = doc.new_page(width=612, height=792)
        p.insert_text((72, 72), f"Made Up Supplies - Page {n} of {pages}", fontsize=18)
        p.insert_text((72, 100), f"Marker{n:02d} word on page {n}", fontsize=12)
        if n == 18:
            p.insert_text((72, 130), "zebrafish", fontsize=14)
        for row in range(40):
            line = " ".join(WORDS[(row * 3 + k + n) % len(WORDS)] for k in range(8))
            p.insert_text((72, 160 + row * 14), f"{row + 1:02d}  {line}", fontsize=9)
        p.draw_rect(fitz.Rect(72, 140, 540, 150), color=(0.2, 0.2, 0.2), fill=(0.9, 0.9, 0.9))
    doc.save(str(path))


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(UI)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def launch(pw):
    choice = os.environ.get("AP_E2E_BROWSER")
    if choice:
        return pw.chromium.launch(executable_path=choice)
    bundled = Path("/opt/pw-browsers/chromium")
    if bundled.is_file():
        return pw.chromium.launch(executable_path=str(bundled))
    return pw.chromium.launch()


# page-side: poll until page 1's canvas has dark pixels (it is drawn), report ms since t0
FIRST_PAINT = """
(t0) => new Promise((res) => {
  const tick = () => {
    const c = document.querySelector('[data-pdf-page="1"] canvas');
    if (c && c.width) {
      const g = c.getContext('2d'), w = c.width, h = Math.min(c.height, 400);
      const d = g.getImageData(0, 0, w, h).data;
      for (let i = 0; i < d.length; i += 4) if (d[i] < 128) return res(performance.now() - t0);
    }
    requestAnimationFrame(tick);
  };
  tick();
})
"""

FRAMES_START = """
() => { window.__f = []; window.__run = true;
  const tick = (t) => { if (!window.__run) return; window.__f.push(t);
    requestAnimationFrame(tick); };
  requestAnimationFrame(tick); }
"""
FRAMES_STOP = "() => { window.__run = false; return window.__f; }"
STATS = """
() => ({ canvases: document.querySelectorAll('.ap-viewer-pages canvas').length,
         pages: document.querySelectorAll('.ap-viewer-page').length,
         canvas_mpx: [...document.querySelectorAll('.ap-viewer-pages canvas')]
           .reduce((a, c) => a + c.width * c.height, 0) / 1e6,
         heap: performance.memory ? performance.memory.usedJSHeapSize : null })
"""
AREA = "document.querySelector('#preview-viewer .ap-viewer-pages')"


def frame_stats(ts):
    d = [b - a for a, b in zip(ts, ts[1:], strict=False)] or [0]
    d_sorted = sorted(d)
    return {"frames": len(d), "median": statistics.median(d),
            "p95": d_sorted[int(0.95 * (len(d_sorted) - 1))], "max": max(d),
            "over50": sum(1 for x in d if x > 50)}


def measure(base, pdf, pages, dpr):
    out = {}
    with sync_playwright() as pw:
        b = launch(pw)
        ctx = b.new_context(viewport={"width": SIZE[0], "height": SIZE[1]},
                            device_scale_factor=dpr)
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"{base}/index.html?mock")
        pg.wait_for_function("window.AP && AP.viewer && AP.preview")
        pg.wait_for_timeout(1000)
        t0 = pg.evaluate("performance.now()")
        pg.set_input_files("#pdf-input", str(pdf))  # opens the PDF Preview page by itself
        out["first_page_ms"] = pg.evaluate(FIRST_PAINT, t0)
        pg.wait_for_timeout(3000)  # let everything the viewer wants to draw at load settle
        out["after_load"] = pg.evaluate(STATS)

        box = pg.locator("#preview-viewer .ap-viewer-pages").bounding_box()
        pg.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        pg.evaluate(FRAMES_START)
        total = pg.evaluate(f"{AREA}.scrollHeight")
        steps = int(total / 240) + 5
        for _ in range(steps):
            pg.mouse.wheel(0, 240)
            pg.wait_for_timeout(16)
        pg.wait_for_timeout(1500)
        out["scroll"] = frame_stats(pg.evaluate(FRAMES_STOP))
        out["scroll"]["steps"] = steps
        out["after_scroll"] = pg.evaluate(STATS)
        out["last_page_drawn"] = pg.evaluate(
            f"!!document.querySelector('[data-pdf-page=\"{pages}\"] canvas')")

        # zoom: from the middle, 3 zoom-ins and 3 zoom-outs; time until the next frame is shown
        pg.evaluate(f"{AREA}.scrollTop = {AREA}.scrollHeight / 2")
        pg.wait_for_timeout(800)
        zs = []
        for act in ["zoom-in"] * 3 + ["zoom-out"] * 3:
            t = pg.evaluate("performance.now()")
            pg.click(f'#preview-viewer [data-act="{act}"]')
            pg.evaluate("() => new Promise(r => requestAnimationFrame(() => "
                        "requestAnimationFrame(r)))")
            zs.append(pg.evaluate("performance.now()") - t)
            pg.wait_for_timeout(1200)
        out["zoom_ms"] = {"median_to_next_frame": statistics.median(zs), "max": max(zs)}
        out["final"] = pg.evaluate(STATS)
        out["errors"] = errors
        b.close()
    return out


def mb(n):
    return "n/a" if n is None else f"{n / 1e6:.0f}"


def table(r):
    s = r["scroll"]
    rows = [
        ("first page drawn (ms)", f"{r['first_page_ms']:.0f}"),
        ("canvases after load", r["after_load"]["canvases"]),
        ("page boxes", r["after_load"]["pages"]),
        ("canvas pixels after load (Mpx)", f"{r['after_load']['canvas_mpx']:.0f}"),
        ("JS heap after load (MB)", mb(r["after_load"]["heap"])),
        ("scroll frames", s["frames"]),
        ("frame median (ms)", f"{s['median']:.1f}"),
        ("frame p95 (ms)", f"{s['p95']:.1f}"),
        ("frame max (ms)", f"{s['max']:.1f}"),
        ("frames > 50 ms", s["over50"]),
        ("canvases after scroll", r["after_scroll"]["canvases"]),
        ("canvas pixels after scroll (Mpx)", f"{r['after_scroll']['canvas_mpx']:.0f}"),
        ("JS heap after scroll (MB)", mb(r["after_scroll"]["heap"])),
        ("last page drawn", r["last_page_drawn"]),
        ("zoom: median ms to next frame", f"{r['zoom_ms']['median_to_next_frame']:.0f}"),
        ("zoom: max ms to next frame", f"{r['zoom_ms']['max']:.0f}"),
    ]
    w = max(len(a) for a, _ in rows)
    return "\n".join(f"{a:<{w}}  {b}" for a, b in rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=20)
    ap.add_argument("--dpr", type=float, default=1)
    ap.add_argument("--json")
    a = ap.parse_args()
    srv = serve()
    with tempfile.TemporaryDirectory() as d:
        pdf = Path(d) / "made-up.pdf"
        make_pdf(pdf, a.pages)
        r = measure(f"http://127.0.0.1:{srv.server_address[1]}", pdf, a.pages, a.dpr)
    print(table(r))
    if r["errors"]:
        print("PAGE ERRORS:", r["errors"])
    if a.json:
        Path(a.json).write_text(json.dumps(r, indent=2))
    srv.shutdown()


if __name__ == "__main__":
    main()
