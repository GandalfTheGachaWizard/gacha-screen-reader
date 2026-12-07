"""Genshin catalogs scraped from Prydwen: artifact sets (icon + bonuses) and weapons (icon + type)."""

import re
from typing import Dict, List

from .scraper import BASE, PrydwenScraper, _clean, cdn_url

GI = f"{BASE}/genshin-impact"


class CatalogScraper(PrydwenScraper):
    def artifact_sets(self) -> List[Dict]:
        soup = self.fetch(f"{GI}/artifacts")
        out = {}
        for a in soup.find_all("a", href=re.compile(r"^/genshin-impact/artifacts/[^/]+$")):
            slug = a["href"].rsplit("/", 1)[1]
            img = a.find("img")
            nm = a.find(class_=re.compile("card-name"))
            name = _clean(nm.get_text()) if nm else (img.get("alt", "") if img else "")
            rar = re.search(r"rarity-(\d)", " ".join(a.get("class") or []))
            if slug not in out and name:
                out[slug] = {"slug": slug, "name": name, "image": cdn_url(img["src"]) if img else "",
                             "rarity": rar.group(1) if rar else "", "bonuses": {}}
        return list(out.values())

    def artifact_set_bonuses(self, slug: str) -> Dict[str, str]:
        soup = self.fetch(f"{GI}/artifacts/{slug}")
        bonuses = {}
        for card in soup.select(".artifact-bonus-card"):
            head = _clean(card.find("span").get_text()) if card.find("span") else ""
            body = card.select_one(".artifact-bonus-copy")
            m = re.match(r"(\d)-Piece", head)
            if m and body:
                bonuses[m.group(1)] = _clean(body.get_text())
        return bonuses

    def weapons(self) -> List[Dict]:
        soup = self.fetch(f"{GI}/weapons")
        out = {}
        for a in soup.find_all("a", href=re.compile(r"^/genshin-impact/weapons/[^/]+$")):
            slug = a["href"].rsplit("/", 1)[1]
            imgs = a.find_all("img")
            nm = a.find(class_=re.compile("card-name"))
            name = _clean(nm.get_text()) if nm else (imgs[0].get("alt", "") if imgs else "")
            rar = re.search(r"rarity-(\d)", " ".join(a.get("class") or []))
            typ = ""
            for im in imgs:
                m = re.search(r"weapon_(\w+)\.webp", im.get("src", ""))
                if m:
                    typ = m.group(1).capitalize()
            if slug not in out and name and imgs:
                out[slug] = {"slug": slug, "name": name, "image": cdn_url(imgs[0]["src"]),
                             "rarity": rar.group(1) if rar else "", "type": typ}
        return list(out.values())


WW = f"{BASE}/wuthering-waves"


class EchoCatalog(PrydwenScraper):
    def echoes(self) -> List[Dict]:
        """Every Wuthering Waves echo: name, icon, cost, class and the Sonata set icons it can carry."""
        soup = self.fetch(f"{WW}/echoes")
        out = {}
        for box in soup.select(".ww-echo-box"):
            h = box.find("h4")
            img = box.select_one(".ww-header img")
            if not h or not img:
                continue
            name = _clean(h.get_text())
            strong = [_clean(x.get_text()) for x in box.select(".ww-info strong")]
            sets = [cdn_url(i["src"]) for i in box.select(".ww-sets img") if i.get("src")]
            cost = next((int(x) for x in strong if x.isdigit()), 0)
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            if name and slug not in out:
                out[slug] = {"slug": slug, "name": name, "image": cdn_url(img["src"]), "cost": cost,
                             "class": next((x for x in strong if not x.isdigit()), ""), "set_icons": sets}
        return list(out.values())
