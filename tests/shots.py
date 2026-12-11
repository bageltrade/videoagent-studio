"""Visual test: screenshot the redesigned UI (welcome, chat, settings, mobile)."""
import asyncio
from playwright.async_api import async_playwright

BASE = "http://127.0.0.1:8000"
OUT = "/home/user/video-agent/tests"


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        # ---------- desktop ----------
        pg = await browser.new_page(viewport={"width": 1280, "height": 860})
        await pg.goto(BASE, wait_until="networkidle")
        await pg.wait_for_timeout(1200)
        await pg.screenshot(path=f"{OUT}/ui_desktop_welcome.png")

        # settings modal
        await pg.click("#settingsBtn")
        await pg.wait_for_timeout(500)
        await pg.click('[data-acc="accConn"]')
        await pg.wait_for_timeout(400)
        await pg.screenshot(path=f"{OUT}/ui_desktop_settings.png")
        await pg.click("#closeSettings")
        await pg.wait_for_timeout(300)

        # open the black-hole session (has messages + tool cards)
        items = await pg.query_selector_all(".session-item")
        for it in items:
            txt = await it.inner_text()
            if "black hole" in txt.lower() or "e2e" in txt.lower():
                await it.click()
                break
        else:
            if items:
                await items[0].click()
        await pg.wait_for_timeout(1200)
        await pg.screenshot(path=f"{OUT}/ui_desktop_chat.png")

        # gallery
        await pg.click('.nav-item[data-view="videos"]')
        await pg.wait_for_timeout(900)
        await pg.screenshot(path=f"{OUT}/ui_desktop_gallery.png")
        await pg.keyboard.press("Escape")
        await pg.evaluate("document.getElementById('galleryModal')?.remove()")

        # dark mode
        await pg.click("#settingsBtn")
        await pg.wait_for_timeout(300)
        await pg.click('#themeSeg button[data-theme="dark"]')
        await pg.wait_for_timeout(300)
        await pg.click("#saveSettings")
        await pg.wait_for_timeout(500)
        await pg.screenshot(path=f"{OUT}/ui_desktop_dark.png")
        # restore light
        await pg.click("#settingsBtn")
        await pg.wait_for_timeout(250)
        await pg.click('#themeSeg button[data-theme="light"]')
        await pg.click("#saveSettings")
        await pg.close()

        # ---------- mobile ----------
        m = await browser.new_page(viewport={"width": 390, "height": 844})
        await m.goto(BASE, wait_until="networkidle")
        await m.wait_for_timeout(1000)
        await m.screenshot(path=f"{OUT}/ui_mobile_chat.png")
        await m.click("#menuBtn")
        await m.wait_for_timeout(500)
        await m.screenshot(path=f"{OUT}/ui_mobile_sidebar.png")
        await m.close()
        await browser.close()
    print("screenshots OK")


asyncio.run(main())
