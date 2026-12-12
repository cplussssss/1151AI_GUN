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
    html, done = apply_html(path.read_text(encoding="utf-8"), drafts)
    path.write_text(html, encoding="utf-8")
    return done


def apply_html(html: str, drafts: list[dict[str, Any]]) -> tuple[str, list[str]]:
    """套用到任意 HTML。缺少 <head>、<main> 等結構時會補上或改放到 <body>。"""
    soup = BeautifulSoup(html, "html.parser")
    _ensure_skeleton(soup)
    done = []
    for d in drafts:
        fn = HANDLERS.get(d["type"])
        if fn:
            fn(soup, d)
            done.append(d["id"])
    return str(soup), done


def _ensure_skeleton(soup: BeautifulSoup) -> None:
    if soup.html is None:
        root, body = soup.new_tag("html"), soup.new_tag("body")
        for node in list(soup.contents):
            if getattr(node, "name", None) != "head" and type(node).__name__ != "Doctype":
                body.append(node.extract())
        head = soup.find("head", recursive=False)
        if head is not None:
            root.append(head.extract())
        root.append(body)
        soup.append(root)
    if soup.head is None:
        soup.html.insert(0, soup.new_tag("head"))
    for meta in soup.find_all("meta"):
        if meta.get("charset") or (meta.get("http-equiv") or "").lower() == "content-type":
            meta.decompose()
    soup.head.insert(0, soup.new_tag("meta", attrs={"charset": "utf-8"}))
    if soup.body is None:
        soup.html.append(soup.new_tag("body"))


def _area(soup: BeautifulSoup, *selectors: str) -> Any:
    for sel in selectors:
        found = soup.select_one(sel)
        if found is not None:
            return found
    return soup.body


def _new(soup: BeautifulSoup, html: str) -> Any:
    return BeautifulSoup(html, "html.parser")


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def set_lang(soup, d):
    soup.html["lang"] = d["content"]


def meta_title(soup, d):
    if soup.title is None:
        soup.head.append(soup.new_tag("title"))
    soup.title.string = d["content"]


def meta_description(soup, d):
    tag = soup.find("meta", attrs={"name": "description"})
    if tag is None:
        tag = soup.new_tag("meta", attrs={"name": "description"})
        soup.head.append(tag)
    tag["content"] = d["content"]


def jsonld(soup, d):
    for old in soup.find_all("script", attrs={"type": "application/ld+json"}):
        if any(t in old.get_text() for t in ("CafeOrCoffeeShop", "LocalBusiness", "FoodEstablishment", "Restaurant",
                                            "Bakery", "Store", "Organization")):
            old.decompose()
    tag = soup.new_tag("script", attrs={"type": "application/ld+json"})
    tag.string = json.dumps(d["content"], ensure_ascii=False, indent=2)
    soup.head.append(tag)


def heading(soup, d):
    if soup.find("h1"):
        return
    logo = next((i for i in soup.find_all("img") if "logo" in (i.get("src", "") + " ".join(i.get("class", []))).lower()), None)
    if logo is not None:
        logo["alt"] = d["content"]
        logo.wrap(soup.new_tag("h1", attrs={"class": "brand-logo", "style": "margin:0;line-height:0"}))
        return
    h1 = soup.new_tag("h1", attrs={"class": "brand-name"})
    h1.string = d["content"]
    _area(soup, "main").insert(0, h1)


def _remove_replaced(soup, d):
    for img in soup.find_all("img"):
        if img.get("src") in d.get("replaces", []):
            img.decompose()


def info_block(soup, d):
    _remove_replaced(soup, d)
    block = _new(soup, '<div class="geo-info">' + "".join(f"<p>{_esc(x)}</p>" for x in d["content"]) + "</div>")
    if d["placement"] == "hero":
        _area(soup, ".hero", "header", "main").append(block)
    elif d["placement"] == "footer":
        _area(soup, ".footer", "footer").insert(0, block)
    else:
        _area(soup, "#visit", "main").append(block)


def menu_text(soup, d):
    _remove_replaced(soup, d)
    ul = _new(soup, '<ul class="geo-menu-text">' + "".join(f"<li>{_esc(x)}</li>" for x in d["content"]) + "</ul>")
    _area(soup, "#menu", "main").append(ul)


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
    _area(soup, "main").append(sec)


def remove_hidden(soup, d):
    targets = d["content"]
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        if any(t[:20] in c for t in targets):
            c.extract()
    for tag in soup.find_all(style=True):
        if "display:none" in tag["style"].replace(" ", "") and any(t[:20] in tag.get_text() for t in targets):
            tag.decompose()


def geo_summary(soup, d):
    p = soup.new_tag("p", attrs={"class": "geo-summary"})
    p.string = d["content"]
    h1 = soup.find("h1")
    if h1:
        h1.insert_after(p)
    else:
        _area(soup, "main").insert(0, p)


def geo_answers(soup, d):
    # 另外加一區，不動網頁原有的常見問題
    items = "".join(f"<h3>{_esc(i['q'])}</h3><p>{_esc(i['a'])}</p>" for i in d["content"])
    _area(soup, "main").append(_new(soup, f'<section class="geo-answers"><h2>常見問題</h2>{items}</section>'))


HANDLERS = {"geo_summary": geo_summary, "geo_answers": geo_answers,
    "set_lang": set_lang, "meta_title": meta_title, "meta_description": meta_description, "jsonld": jsonld,
    "heading": heading, "info_block": info_block, "menu_text": menu_text, "img_alt": img_alt, "faq": faq,
    "remove_hidden": remove_hidden,
}
