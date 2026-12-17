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
    html, done = apply_html(path.read_text(encoding="utf-8"), drafts, replace_images=True)
    path.write_text(html, encoding="utf-8")
    return done


def apply_html(html: str, drafts: list[dict[str, Any]], replace_images: bool = False,
               allow_new_visible: bool = True) -> tuple[str, list[str]]:
    """套用到任意 HTML。缺少 <head>、<main> 等結構時會補上或改放到 <body>。

    原則：盡量不改變原本的外觀。新增的文字用繼承原網頁字體和顏色的低調樣式，
    預設保留原本的圖片（replace_images=True 才會把已改成文字的圖片移除）。
    """
    soup = BeautifulSoup(html, "html.parser")
    _ensure_skeleton(soup)
    state = {"replace_images": replace_images, "allow_new_visible": allow_new_visible}
    done = []
    for d in drafts:
        fn = HANDLERS.get(d["type"])
        if fn and fn(soup, d, state) is not False:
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


def set_lang(soup, d, state=None):
    soup.html["lang"] = d["content"]


def meta_title(soup, d, state=None):
    if soup.title is None:
        soup.head.append(soup.new_tag("title"))
    soup.title.string = d["content"]


def meta_description(soup, d, state=None):
    tag = soup.find("meta", attrs={"name": "description"})
    if tag is None:
        tag = soup.new_tag("meta", attrs={"name": "description"})
        soup.head.append(tag)
    tag["content"] = d["content"]


def jsonld(soup, d, state=None):
    for old in soup.find_all("script", attrs={"type": "application/ld+json"}):
        if any(t in old.get_text() for t in ("CafeOrCoffeeShop", "LocalBusiness", "FoodEstablishment", "Restaurant",
                                            "Bakery", "Store", "Organization")):
            old.decompose()
    tag = soup.new_tag("script", attrs={"type": "application/ld+json"})
    tag.string = json.dumps(d["content"], ensure_ascii=False, indent=2)
    soup.head.append(tag)


GEO_CSS = """
.geo-block{max-width:960px;margin:2.25rem auto;padding:0 1.25rem;font:inherit;color:inherit;line-height:1.75;box-sizing:border-box}
.geo-block h2{font-size:1.15em;font-weight:700;margin:0 0 .6em;font:inherit;font-weight:700}
.geo-block p,.geo-block li{margin:.35em 0}
.geo-block ul{padding-left:1.2em;margin:.4em 0}
.geo-block details{border-top:1px solid rgba(127,127,127,.28);padding:.65em 0}
.geo-block details:last-of-type{border-bottom:1px solid rgba(127,127,127,.28)}
.geo-block summary{cursor:pointer;font-weight:600}
main .geo-block,article .geo-block,section .geo-block{max-width:none;padding:0}
.geo-summary{margin:1.1rem auto}
main .geo-summary{margin:0 0 1.25rem}
.geo-inline{margin:.7rem auto;font-size:.92em;opacity:.9}
.geo-h1{font-size:1.5em;margin:1rem auto;max-width:960px;padding:0 1.25rem;box-sizing:border-box}
"""
INLINE_TAGS = {"a", "span", "img", "strong", "em", "b", "i", "small", "label"}


def _style(soup) -> None:
    """只加一次的共用樣式；全部繼承原網頁的字體與顏色，不覆蓋原本的任何樣式。"""
    if soup.find("style", id="geo-style"):
        return
    tag = soup.new_tag("style", attrs={"id": "geo-style"})
    tag.string = GEO_CSS
    soup.head.append(tag)


def _before_footer(soup, node) -> None:
    """新增的內容放在頁尾之前，不打擾首屏的版面。"""
    footer = soup.find("footer")
    main = soup.find("main")
    if main is not None:          # 放在主要內容的最後，和原本的區塊對齊
        main.append(node)
    elif footer is not None:
        footer.insert_before(node)
    else:
        soup.body.append(node)


BRAND_SELECTORS = (".logo", ".brand", ".site-title", ".site-name", ".navbar-brand", "#logo", "header a", "header .title")


def heading(soup, d, state):
    """沒有 h1 時，優先把「原本就有的品牌標誌或站名」標成 h1，外觀保持不變。"""
    if soup.find("h1"):
        return
    keep = "margin:0;padding:0;font:inherit;color:inherit;letter-spacing:inherit;text-decoration:inherit"
    logo = next((i for i in soup.find_all("img") if "logo" in (i.get("src", "") + " ".join(i.get("class", []))).lower()), None)
    if logo is not None:
        if not logo.get("alt"):
            logo["alt"] = d["content"]
        logo.wrap(soup.new_tag("h1", attrs={"class": "brand-logo", "style": "margin:0;line-height:0"}))
        return
    for sel in BRAND_SELECTORS:
        el = soup.select_one(sel)
        if el is not None and el.get_text(strip=True) and el.find_parent(["h1", "h2", "h3"]) is None:
            display = "inline" if el.name in INLINE_TAGS else "block"
            el.wrap(soup.new_tag("h1", attrs={"class": "brand-name", "style": f"{keep};display:{display}"}))
            return
    # 找不到可以沿用的元素時，才新增一行標題；使用者上傳的網頁不自己加，避免改變版面
    if not state.get("allow_new_visible", True):
        return False
    _style(soup)
    h1 = soup.new_tag("h1", attrs={"class": "geo-h1"})
    h1.string = d["content"]
    _area(soup, "main").insert(0, h1)


def _text_block(soup, d, state, title: str, inner: str, fallback_area) -> None:
    """文字版內容。有對應的圖片時，文字放在原圖的位置：
    預設保留原圖，文字收在圖片下方的摺疊區；replace_images=True 才用文字取代圖片。"""
    _style(soup)
    imgs = [img for img in soup.find_all("img") if img.get("src") in d.get("replaces", [])]
    if imgs and not state["replace_images"]:
        imgs[-1].insert_after(_new(soup, f'<details class="geo-block geo-inline"><summary>{_esc(title)}</summary>{inner}</details>'))
        return
    block = _new(soup, f'<div class="geo-block geo-inline-text">{inner}</div>')
    if imgs:
        imgs[0].insert_before(block)
        for img in imgs:
            img.decompose()
        return
    if d.get("placement") == "footer":
        _area(soup, ".footer", "footer").insert(0, block)
    else:
        fallback_area(block)


def info_block(soup, d, state):
    inner = "".join(f"<p>{_esc(x)}</p>" for x in d["content"])
    def place(block):
        if d.get("placement") == "hero":
            _area(soup, ".hero", "header", "main").append(block)
        else:
            _area(soup, "#visit", "main").append(block)
    _text_block(soup, d, state, "文字版：營業時間與店家資訊", inner, place)


def menu_text(soup, d, state):
    inner = "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in d["content"]) + "</ul>"
    _text_block(soup, d, state, "文字版：菜單與價格", inner, lambda block: _area(soup, "#menu", "main").append(block))


def img_alt(soup, d, state):
    for img in soup.find_all("img"):
        if img.get("src") in d["content"]:
            img["alt"] = d["content"][img["src"]]


def faq(soup, d, state):
    _style(soup)
    items = "".join(f"<details><summary>{_esc(i['q'])}</summary><p>{_esc(i['a'])}</p></details>" for i in d["content"])
    sec = _new(soup, f'<section id="faq" class="geo-block faq"><h2>常見問題</h2>{items}</section>')
    old = soup.find(id="faq")
    if old:
        old.decompose()
    _before_footer(soup, sec)


def remove_hidden(soup, d, state):
    targets = d["content"]
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        if any(t[:20] in c for t in targets):
            c.extract()
    for tag in soup.find_all(style=True):
        if "display:none" in tag["style"].replace(" ", "") and any(t[:20] in tag.get_text() for t in targets):
            tag.decompose()


def geo_summary(soup, d, state):
    _style(soup)
    block = _new(soup, f'<div class="geo-block geo-summary"><p>{_esc(d["content"])}</p></div>')
    h1 = soup.find("h1")
    main = soup.find("main")
    if main is not None:
        main.insert(0, block)
    elif h1 is not None and h1.find_parent("header") is None:
        h1.insert_after(block)
    else:
        soup.body.insert(0, block)


def geo_answers(soup, d, state):
    # 另外加一區（摺疊式），不動網頁原有的常見問題
    _style(soup)
    items = "".join(f"<details><summary>{_esc(i['q'])}</summary><p>{_esc(i['a'])}</p></details>" for i in d["content"])
    _before_footer(soup, _new(soup, f'<section class="geo-block geo-answers"><h2>常見問題</h2>{items}</section>'))


# 套用後會在畫面上多出內容的草稿。上傳的真實網頁版面我們不知道，預設不套用，只提供片段給使用者自己放
VISIBLE_TYPES = {"faq", "geo_answers", "geo_summary", "info_block", "menu_text"}


def snippet_html(d: dict[str, Any]) -> str:
    """不帶任何樣式的 HTML 片段，使用者可以自己放進網頁、套用網站原有的 class。"""
    t, c = d["type"], d["content"]
    if t in ("faq", "geo_answers"):
        return "<section>\n  <h2>常見問題</h2>\n" + "".join(
            f"  <details>\n    <summary>{_esc(i['q'])}</summary>\n    <p>{_esc(i['a'])}</p>\n  </details>\n" for i in c) + "</section>"
    if t == "geo_summary":
        return f"<p>{_esc(c)}</p>"
    if t == "menu_text":
        return "<ul>\n" + "".join(f"  <li>{_esc(x)}</li>\n" for x in c) + "</ul>"
    if t == "info_block":
        return "<div>\n" + "".join(f"  <p>{_esc(x)}</p>\n" for x in c) + "</div>"
    return ""


HANDLERS = {"geo_summary": geo_summary, "geo_answers": geo_answers,
    "set_lang": set_lang, "meta_title": meta_title, "meta_description": meta_description, "jsonld": jsonld,
    "heading": heading, "info_block": info_block, "menu_text": menu_text, "img_alt": img_alt, "faq": faq,
    "remove_hidden": remove_hidden,
}
