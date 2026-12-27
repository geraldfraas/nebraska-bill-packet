"""Build index.html: one self-contained file, non-ASCII escaped. Run from anywhere."""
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


if __name__ == "__main__":
    main()
