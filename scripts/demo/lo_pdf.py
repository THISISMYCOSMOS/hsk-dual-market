#!/usr/bin/python3
"""Convert a .pptx to PDF with LibreOffice, without its 'space between Asian and non-Asian
text' rule (ParaIsCharacterDistance). LibreOffice turns that on by default and then draws
'HSKSwap보다' as 'HSKSwap 보다' and '합니다.' as '합니다 .'; PowerPoint and Keynote do not.

    /usr/bin/python3 scripts/demo/lo_pdf.py IN.pptx OUT.pdf

Needs the system python with the LibreOffice UNO bridge (`import uno`).
"""
import os
import subprocess
import sys
import tempfile
import time

import uno
from com.sun.star.beans import PropertyValue


def prop(name, value):
    p = PropertyValue()
    p.Name, p.Value = name, value
    return p


def fix_text(obj):
    if not hasattr(obj, "createEnumeration") and hasattr(obj, "getText"):
        obj = obj.getText()
    try:
        en = obj.createEnumeration()
    except Exception:
        return
    while en.hasMoreElements():
        para = en.nextElement()
        try:
            para.ParaIsCharacterDistance = False
        except Exception:
            pass


def main(src, dst):
    src, dst = os.path.abspath(src), os.path.abspath(dst)
    with tempfile.TemporaryDirectory() as tmp:
        pipe = f"lopdf{os.getpid()}"
        proc = subprocess.Popen(
            ["/usr/bin/soffice", f"-env:UserInstallation=file://{tmp}/profile", "--headless",
             "--invisible", "--norestore", f"--accept=pipe,name={pipe};urp;"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            local = uno.getComponentContext()
            resolver = local.ServiceManager.createInstanceWithContext(
                "com.sun.star.bridge.UnoUrlResolver", local)
            ctx = None
            for _ in range(120):
                try:
                    ctx = resolver.resolve(f"uno:pipe,name={pipe};urp;StarOffice.ComponentContext")
                    break
                except Exception:
                    time.sleep(0.5)
            if ctx is None:
                raise SystemExit("LibreOffice did not start")
            desktop = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
            doc = desktop.loadComponentFromURL(uno.systemPathToFileUrl(src), "_blank", 0,
                                               (prop("Hidden", True),))
            pages = doc.getDrawPages()
            for i in range(pages.getCount()):
                page = pages.getByIndex(i)
                for j in range(page.getCount()):
                    shp = page.getByIndex(j)
                    if hasattr(shp, "getText"):
                        fix_text(shp)
            doc.storeToURL(uno.systemPathToFileUrl(dst), (prop("FilterName", "impress_pdf_Export"),))
            doc.close(True)
            try:
                desktop.terminate()
            except Exception:
                pass
        finally:
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
