"""把核准的草稿套用到 Demo 官網（site/current/index.html）。

這一步取代「GitHub 開 PR、合併上線」：直接改本機的官網檔案，重新整理就能看到結果。
如果之後要接 GitHub，只要把改好的 site/current 推到 GitHub Pages 即可。
"""
import json
import shutil
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, Comment

ROOT = Path(__file__).resolve().parent.parent
ORIGINAL = ROOT / "site" / "original"
CURRENT = ROOT / "site" / "current"


def reset_site() -> None:
    if CURRENT.exists():
        shutil.rmtree(CURRENT)
    shutil.copytree(ORIGINAL, CURRENT)


def ensure_site() -> None:
    if not (CURRENT / "index.html").exists():
        reset_site()


def apply(drafts: list[dict[str, Any]]) -> list[str]:
    ensure_site()
    path = CURRENT / "index.html"
    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
    done = []
    for d in drafts:
        fn = HANDLERS.get(d["type"])
        if fn:
            fn(soup, d)
            done.append(d["id"])
    path.write_text(str(soup), encoding="utf-8")
    return done


def _new(soup: BeautifulSoup, html: str) -> Any:
    return BeautifulSoup(html, "html.parser")


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def set_lang(soup, d):
    soup.html["lang"] = d["content"]


def meta_title(soup, d):
    soup.title.string = d["content"]


def meta_description(soup, d):
    tag = soup.find("meta", attrs={"name": "description"})
    if tag is None:
        tag = soup.new_tag("meta", attrs={"name": "description"})
        soup.title.insert_after(tag)
    tag["content"] = d["content"]


def jsonld(soup, d):
    for old in soup.find_all("script", attrs={"type": "application/ld+json"}):
        old.decompose()
    tag = soup.new_tag("script", attrs={"type": "application/ld+json"})
    tag.string = json.dumps(d["content"], ensure_ascii=False, indent=2)
    soup.head.append(tag)


def heading(soup, d):
    if soup.find("h1"):
        return
    h1 = soup.new_tag("h1", attrs={"class": "brand-name"})
    h1.string = d["content"]
    soup.find("main").insert(0, h1)


def info_block(soup, d):
    block = _new(soup, '<div class="geo-info">' + "".join(f"<p>{_esc(x)}</p>" for x in d["content"]) + "</div>")
    if d["placement"] == "hero":
        soup.select_one(".hero").append(block)
    elif d["placement"] == "footer":
        soup.select_one(".footer").insert(0, block)
    else:
        soup.select_one("#visit").append(block)


def menu_text(soup, d):
    ul = _new(soup, '<ul class="geo-menu-text">' + "".join(f"<li>{_esc(x)}</li>" for x in d["content"]) + "</ul>")
    soup.select_one("#menu").append(ul)


def img_alt(soup, d):
    for img in soup.find_all("img"):
        if img.get("src") in d["content"]:
            img["alt"] = d["content"][img["src"]]


def faq(soup, d):
    items = "".join(f"<dt>{_esc(i['q'])}</dt><dd>{_esc(i['a'])}</dd>" for i in d["content"])
    sec = _new(soup, f'<section id="faq" class="faq"><h2>常見問題</h2><dl>{items}</dl></section>')
    old = soup.find(id="faq")
    if old:
        old.decompose()
    soup.find("main").append(sec)


def remove_hidden(soup, d):
    targets = d["content"]
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        if any(t[:20] in c for t in targets):
            c.extract()
    for tag in soup.find_all(style=True):
        if "display:none" in tag["style"].replace(" ", "") and any(t[:20] in tag.get_text() for t in targets):
            tag.decompose()


HANDLERS = {
    "set_lang": set_lang, "meta_title": meta_title, "meta_description": meta_description, "jsonld": jsonld,
    "heading": heading, "info_block": info_block, "menu_text": menu_text, "img_alt": img_alt, "faq": faq,
    "remove_hidden": remove_hidden,
}
