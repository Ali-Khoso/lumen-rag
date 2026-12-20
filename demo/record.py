"""Record the 30-second demo video of the real UI.

    python demo/record.py http://localhost:8000      # server must be running with an EMPTY library

Playwright films the live app; demo/overlay.js adds the title card, captions, cursor and outro.
The raw .webm is then trimmed to exactly 30 s and encoded to H.264 by ffmpeg.
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"
OUT = HERE / "lumen-rag-demo.mp4"
W, H, TOTAL = 1280, 720, 30.0


def main() -> None:
    RAW.mkdir(exist_ok=True)
    for f in RAW.glob("*.webm"):
        f.unlink()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        t_ctx = time.monotonic()
        ctx = browser.new_context(viewport={"width": W, "height": H}, color_scheme="light", device_scale_factor=1,
                                  record_video_dir=str(RAW), record_video_size={"width": W, "height": H})
        ctx.add_init_script(path=str(HERE / "overlay.js"))
        page = ctx.new_page()
        page.goto(URL)
        page.evaluate("window.__lumenCharsPerFrame = 2")
        page.wait_for_selector("#dm-title")
        t0 = time.monotonic()           # the storyboard clock starts when the title card is on screen
        lead = t0 - t_ctx               # video seconds before the storyboard starts

        def at(t: float) -> None:
            time.sleep(max(0.0, t0 + t - time.monotonic()))

        def center(sel: str) -> tuple[float, float]:
            b = page.locator(sel).first.bounding_box()
            return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

        def point_and_click(sel: str) -> None:
            x, y = center(sel)
            page.evaluate("([x,y]) => window.__demo.cursor(x, y)", [x, y])
            time.sleep(0.85)
            page.evaluate("([x,y]) => window.__demo.click(x, y)", [x, y])
            page.locator(sel).first.click()

        def type_question(q: str) -> None:
            point_and_click("#composer-input")
            page.keyboard.type(q, delay=48)
            time.sleep(0.35)
            page.keyboard.press("Enter")

        # 0 – 3.6  title card
        at(3.4)
        page.evaluate("window.__demo.hideTitle()")
        # 1 · add documents
        at(4.2)
        page.evaluate("window.__demo.caption(1, 'Add your documents')")
        at(4.6)
        point_and_click(".suggestion")
        page.wait_for_selector(".doc", timeout=8000)
        # 2 · ask
        at(8.0)
        page.evaluate("window.__demo.caption(2, 'Ask in plain English')")
        at(8.3)
        type_question("How much does the Business plan cost?")
        page.wait_for_selector(".meta .ok", timeout=15000)
        at(15.0)
        page.evaluate("window.__demo.caption(3, 'Every claim links to its source')")
        at(15.5)
        point_and_click(".msg.assistant .cite")
        # 4 · abstain
        at(20.0)
        page.evaluate("window.__demo.caption(4, 'It says “I don’t know” instead of guessing')")
        at(20.5)
        type_question("Who is the CEO of Northwind Studio?")
        page.wait_for_selector(".abstain", timeout=15000)
        at(25.0)
        page.evaluate("window.__demo.caption(0, '')")
        page.evaluate("window.__demo.outro()")
        at(TOTAL + 1.0)
        ctx.close()
        browser.close()

    raw = max(RAW.glob("*.webm"), key=lambda f: f.stat().st_mtime)
    start = lead + 0.15
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", str(raw), "-t", str(TOTAL),
         "-vf", "fps=30,scale=1280:720:flags=lanczos,format=yuv420p", "-c:v", "libx264", "-preset", "slow", "-crf", "18",
         "-movflags", "+faststart", "-an", str(OUT)], check=True)
    print("wrote", OUT, f"({OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
