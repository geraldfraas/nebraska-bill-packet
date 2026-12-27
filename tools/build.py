"""Build index.html: one self-contained file, non-ASCII escaped. Run from anywhere."""
import base64
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def js_ascii(text: str) -> str:
    def esc(match):
        units = match.group(0).encode("utf-16-be")
        return "".join(f"\\u{units[i]:02x}{units[i + 1]:02x}" for i in range(0, len(units), 2))

    return re.sub(r"[^\x00-\x7f]", esc, text)


def main():
    page = (ROOT / "src/template.html").read_text(encoding="utf-8")
    library = (ROOT / "src/pdf-lib.min.js").read_text(encoding="utf-8")
    library = re.sub(r"\n//# sourceMappingURL=.*", "", library)
    app = (ROOT / "src/app.js").read_text(encoding="utf-8")
    for marker, code in (("/*PDFLIB*/", library), ("/*APP*/", app)):
        assert "</script" not in code.lower()
        page = page.replace(marker, js_ascii(code))
    page = page.replace("/*THEMECSS*/", (ROOT / "src/theme/toolkit.css").read_text(encoding="utf-8"))
    page = page.replace("/*THEMEJS*/", js_ascii((ROOT / "src/theme/toolkit.js").read_text(encoding="utf-8")))
    page.encode("ascii")  # fails loudly if anything non-ASCII is left in the template
    (ROOT / "index.html").write_text(page, encoding="ascii")
    print("index.html", len(page), "bytes")

    # Bill Watchlist shares the reading code: everything in app.js above the PDF building.
    watch = (ROOT / "src/watch.html").read_text(encoding="utf-8")
    core = app[: app.index("/* ---------- building the PDF ---------- */")]
    script = core + (ROOT / "src/watch.js").read_text(encoding="utf-8")
    assert "</script" not in script.lower()
    # The home page's theme images are carried inside the page.
    for name, kind in (("body-bg.png", "png"), ("highlight-bg.jpg", "jpeg"), ("hr.png", "png")):
        data = base64.b64encode((ROOT / "src/theme" / name).read_bytes()).decode("ascii")
        watch = watch.replace("__" + name + "__", "data:image/" + kind + ";base64," + data)
    watch = watch.replace("/*APP*/", js_ascii(script))
    watch.encode("ascii")
    (ROOT / "watch.html").write_text(watch, encoding="ascii")
    print("watch.html", len(watch), "bytes")


if __name__ == "__main__":
    main()
