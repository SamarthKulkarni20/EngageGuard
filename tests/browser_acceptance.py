"""Opt-in real browser acceptance, using only isolated profiles and Chrome test media."""
import os
from pathlib import Path
import sys
import re
import json
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from EngageGuard_Host.access import issue
from playwright.sync_api import sync_playwright

BASE="http://127.0.0.1:8541"
GUEST="http://127.0.0.1:8765/"
TIMEOUT=140000


def run():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome",headless=True,args=[
            "--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream",
            "--auto-select-desktop-capture-source=Entire screen"])
        host=browser.new_page(viewport={"width":1400,"height":900})
        host.goto(BASE+"/Meetings?entry="+issue())
        host.get_by_role("button",name="Start meeting",exact=True).wait_for()
        # Verify the actual retained history and both analytical navigation routes.
        for link,title in (("Observed sessions","Saved sessions"),("Live analytics","Live analytics"),
                           ("Session analytics","Session analytics"),("Meetings","Meetings")):
            host.get_by_role("link",name=link,exact=True).click()
            host.get_by_role("heading",name=title,exact=True).first.wait_for()
            print("Page:",link,flush=True)
        host.get_by_role("button",name="Start meeting",exact=True).click()
        try:
            teacher=host.get_by_role("link",name="Enter as instructor")
            teacher.wait_for(timeout=TIMEOUT)
            pupil=host.get_by_role("link",name="Join on this computer").first
            room_id=re.search(r"eg-meet-[0-9a-f]{12}",host.locator(".eg-notice").inner_text()).group()
            urls=[teacher.get_attribute("href"),pupil.get_attribute("href"),pupil.get_attribute("href")]
            clients=[]
            for url,name,width in zip(urls,("Presenter test","Guest test","Guest two"),(1280,390,1000)):
                ctx=browser.new_context(viewport={"width":width,"height":850},
                                        permissions=["camera","microphone"])
                tab=ctx.new_page()
                tab.goto(url)
                tab.get_by_label("Display name").fill(name)
                tab.locator("#adult").check()
                tab.locator("#join").click()
                tab.locator("#meeting").wait_for(timeout=45000)
                assert tab.locator("#connection").inner_text()=="Connected"
                clients.append(tab)
                print("Browser joined",name,flush=True)
            teacher,student,student2=clients
            assert not student.locator("#share").is_visible()
            assert not student2.locator("#share").is_visible()
            teacher.locator("#cam").click()
            student.locator("#focus").click()
            student.locator("#focus-message").filter(has_text=re.compile("^Instructor camera$")).wait_for(timeout=25000)
            student.locator("#egr-fullscreen").click()
            student.get_by_role("button",name="Exit fullscreen").wait_for()
            student.locator("#egr-fullscreen").click()
            print("Camera spotlight and fullscreen toggle passed",flush=True)
            teacher.locator("#share").click()
            student.locator("#focus-message").filter(has_text="Instructor presentation").wait_for(timeout=25000)
            student.locator("#feed").select_option("camera")
            teacher.locator("#share").click()
            student.locator("#focus").click()
            student.locator("#tiles").wait_for()
            print("Screen share, camera selection and grid restore passed",flush=True)
            student.locator("#cam").click()
            student.locator("#mic").click()
            student.locator("#allow").click()
            student.get_by_text("Permission granted — local analysis permitted",exact=True).wait_for()
            student.locator("#withdraw").click()
            student.get_by_text("Not granted — no analysis permitted",exact=True).wait_for()
            student.locator("#leave").click()
            student.locator("#lobby").wait_for()
            student2.locator("#leave").click()
            student2.locator("#lobby").wait_for()
            print("Guest media, grant, withdrawal, leave passed",flush=True)
        finally:
            end=host.get_by_role("button",name="End meeting",exact=True)
            if end.is_visible():
                end.click()
                host.get_by_role("button",name="End for everyone").click()
                host.get_by_text("Meeting ended.",exact=True).wait_for(timeout=45000)
                print("Browser meeting ended",flush=True)
                host.get_by_role("link",name="Observed sessions",exact=True).click()
                host.get_by_role("heading",name="Saved sessions").wait_for()
                with host.expect_download() as download:
                    host.get_by_text("Export session JSON",exact=True).click()
                report=json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
                assert report["room"]==room_id and report["lifecycle"]["state"]=="ended"
                print("History export matched finalized cloud room",flush=True)
            browser.close()


if __name__=="__main__":
    try: run()
    except Exception as exc:
        # Browser exceptions can contain a private invitation URL.
        print("Browser acceptance stopped:",type(exc).__name__,
              "at line",__import__("traceback").extract_tb(exc.__traceback__)[1].lineno,flush=True)
        raise SystemExit(1)
