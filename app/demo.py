"""A small fictional clinic website with matching Search Console data, so the tool can be tried
end to end before any client credentials are connected. Served by the app under /demo-site/."""
import gzip
import json
import random
from collections import Counter
from datetime import date, timedelta
from html import escape

from .config import settings

NAME = "Bright Smile Dental (demo)"
PATH = "/demo-site/"
BROKEN = ["old-services"]  # listed in the sitemap but missing, to show the broken-URL check

PAGES = {
    "": {
        "title": "Bright Smile Dental | Family Dentist in Riverton",
        "description": "Friendly family dentist in Riverton offering check-ups, teeth whitening and dental implants. New patients welcome.",
        "h1": ["Your family dentist in Riverton"],
        "sections": [
            ("Check-ups and cleanings", [
                "Regular dental check-ups keep small problems small. During a check-up our dentists examine your teeth and gums, take digital x-rays when needed and look for early signs of decay or gum disease. A professional cleaning removes plaque and tartar that brushing at home cannot reach, and leaves your teeth feeling smooth and fresh.",
                "We recommend a check-up and cleaning every six months for most adults and children. Children's appointments are relaxed and short, and we take time to show young patients how to brush and floss properly.",
            ]),
            ("Cosmetic dentistry", [
                "If you want a brighter smile, our cosmetic dentistry team offers professional teeth whitening, porcelain veneers and tooth-coloured fillings. Teeth whitening is the quickest way to lift stains from coffee, tea and red wine, and most patients see a clear difference after one visit.",
                "Porcelain veneers cover chips, gaps and uneven teeth with thin, natural-looking shells that are made to match your smile.",
            ]),
            ("Dental implants", [
                "Dental implants replace missing teeth with a strong titanium post and a natural-looking crown. Implants look, feel and work like real teeth, and they protect the jawbone from shrinking after a tooth is lost. We also offer implant-supported dentures for patients who are missing several teeth.",
            ]),
            ("New patients welcome", [
                "We are welcoming new patients of all ages. Book online and our team will find a time that suits you. We accept most dental insurance plans and offer flexible payment plans for larger treatments.",
            ]),
        ],
        "schema": {"@context": "https://schema.org", "@type": "Dentist", "name": "Bright Smile Dental",
                   "address": {"@type": "PostalAddress", "streetAddress": "42 Mill Street", "addressLocality": "Riverton"}},
    },
    "teeth-whitening": {
        "title": "Teeth Whitening in Riverton | Bright Smile Dental",
        "description": "Professional in-chair and take-home teeth whitening in Riverton. Safe, fast results from a qualified dentist.",
        "h1": ["Professional teeth whitening"],
        "sections": [
            ("In-chair whitening", [
                "In-chair teeth whitening is the fastest way to a brighter smile. Your dentist protects your gums, applies a professional whitening gel and activates it with a special light. In about an hour your teeth can be several shades lighter.",
                "Because the treatment is carried out by a dentist, the whitening gel is stronger than shop-bought products and the results are more even and longer lasting.",
            ]),
            ("Take-home whitening kits", [
                "Take-home whitening kits use custom trays made from impressions of your teeth. You wear the trays with a gentle whitening gel for an hour a day for two weeks. Take-home whitening is ideal if you prefer gradual results or want to top up after in-chair treatment.",
            ]),
            ("Whitening for sensitive teeth", [
                "Some patients feel mild sensitivity during or after whitening. We use a desensitising gel and can adjust the strength of the treatment so that whitening stays comfortable. Your dentist will check your teeth and gums first to make sure whitening is right for you.",
            ]),
            ("Looking after your results", [
                "Whitening results can last for a year or more. To keep your smile bright, cut down on coffee, tea and red wine, brush twice a day and keep up with regular cleanings.",
            ]),
        ],
        "schema": None,
    },
    "whitening-offers": {
        "title": "Teeth Whitening in Riverton | Bright Smile Dental",
        "description": "Seasonal teeth whitening offers at Bright Smile Dental.",
        "h1": ["Teeth whitening offers"],
        "sections": [
            (None, [
                "This month new patients can add teeth whitening to their first check-up at a reduced price. The offer covers one in-chair whitening session or a take-home whitening kit with custom trays.",
                "Zoom teeth whitening is also available. Ask our team about current offers when you book.",
            ]),
        ],
        "schema": None,
    },
    "dental-implants": {
        "title": "Dental Implants in Riverton | Bright Smile Dental",
        "description": "Replace missing teeth with dental implants that look and feel natural. Implant consultations in Riverton.",
        "h1": ["Dental implants"],
        "sections": [
            ("Replace missing teeth for good", [
                "A dental implant is a small titanium post that is placed in the jawbone to replace the root of a missing tooth. Once the implant has healed, we fit a custom crown on top. The result looks, feels and works like a natural tooth.",
                "Implants are the most stable way to replace missing teeth. Unlike a bridge, an implant does not rely on the teeth next to it, and unlike a removable denture it never slips.",
            ]),
            ("The implant process", [
                "Treatment starts with a consultation and a 3D scan to check the bone in your jaw. The implant is placed under local anaesthetic in a short appointment. Over the next few months the implant bonds with the bone. When it is fully healed, your dentist attaches the final crown.",
                "Most patients are surprised by how comfortable the process is, and many return to work the next day.",
            ]),
            ("Implant-supported dentures", [
                "If you are missing several teeth, implant-supported dentures can replace a whole arch. Four to six implants hold the denture firmly in place, so you can eat and speak with confidence.",
            ]),
            ("Book a consultation", [
                "Every implant journey starts with a consultation. Your dentist will explain the options, show you your scans and give you a written treatment plan.",
            ]),
        ],
        "schema": {"@context": "https://schema.org", "@type": "MedicalProcedure", "name": "Dental implants"},
    },
    "blog/how-long-do-dental-implants-last": {
        "title": "How Long Do Dental Implants Last? | Bright Smile Dental",
        "description": "Dental implants can last 25 years or more. Learn what affects implant lifespan and how to care for an implant.",
        "h1": ["How long do dental implants last?"],
        "sections": [
            ("How long do dental implants last?", [
                "With good care, the implant post itself can last 25 years or more, and often a lifetime. The crown on top usually lasts 10 to 15 years before it needs replacing because of normal wear.",
            ]),
            ("What affects how long an implant lasts?", [
                "The biggest factors are oral hygiene, smoking, gum health and regular dental check-ups. Conditions such as uncontrolled diabetes can slow healing. Grinding your teeth at night puts extra pressure on implants, so a night guard is often recommended.",
            ]),
            ("How do I look after a dental implant?", [
                "Brush twice a day, clean between your teeth with floss or interdental brushes and visit your dentist for regular check-ups and cleanings. Treat an implant just like a natural tooth.",
            ]),
            ("Can a failed implant be replaced?", [
                "In most cases, yes. If an implant fails, your dentist can remove it, let the area heal and place a new implant, sometimes after a bone graft.",
            ]),
        ],
        "schema": {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": "How long do dental implants last?",
             "acceptedAnswer": {"@type": "Answer", "text": "With good care the implant post can last 25 years or more."}},
        ]},
    },
    "about": {
        "title": "About Our Dental Team | Bright Smile Dental",
        "description": "",
        "h1": ["About Bright Smile Dental", "Meet the team"],
        "sections": [
            (None, [
                "Bright Smile Dental has cared for families in Riverton since 2009. Our practice was founded on a simple idea: dental care should be gentle, honest and easy to understand.",
                "Our team includes three general dentists, a hygienist and a friendly front desk team who will help you book appointments and answer questions about treatment and insurance.",
            ]),
            ("Our approach", [
                "We explain every option before treatment starts, give clear written plans and never rush you into a decision. Nervous patients are always welcome, and we offer longer appointments for anyone who feels anxious about visiting the dentist.",
            ]),
        ],
        "schema": None,
    },
    "contact": {
        "title": "Contact | Bright Smile Dental",
        "description": "",
        "h1": [],
        "sections": [
            (None, ["Bright Smile Dental, 42 Mill Street, Riverton. Open Monday to Friday 8am to 6pm and Saturday 9am to 1pm. Book online or visit the practice."]),
        ],
        "schema": None,
    },
    # Gets search traffic but was left out of every sitemap, to show the missing-from-sitemap check.
    "blog/teeth-whitening-myths": {
        "title": "Five Teeth Whitening Myths | Bright Smile Dental",
        "description": "Does whitening damage enamel? Do whitening toothpastes work? Our dentists answer common teeth whitening myths.",
        "h1": ["Five teeth whitening myths"],
        "sections": [
            ("Does whitening damage enamel?", [
                "Professional whitening used as directed does not damage enamel. The gel lifts stains from inside the tooth without wearing away its surface.",
            ]),
            ("Do whitening toothpastes work?", [
                "Whitening toothpastes remove some surface stains, but they cannot change the natural shade of your teeth the way professional whitening can.",
            ]),
            ("Is whitening permanent?", [
                "Results usually last a year or more. Coffee, tea, red wine and smoking bring stains back sooner, and a short top-up treatment restores the shade.",
            ]),
        ],
        "schema": {"@context": "https://schema.org", "@type": "Article", "headline": "Five teeth whitening myths"},
        "in_sitemap": False,
    },
}
# Child sitemaps of the demo's sitemap index. The legacy one is missing, to show the broken-sitemap check.
SITEMAPS = {
    "sitemap-pages.xml": [slug for slug in PAGES if not slug.startswith("blog/")] + BROKEN,
    "sitemap-blog.xml.gz": [slug for slug, page in PAGES.items() if slug.startswith("blog/") and page.get("in_sitemap", True)],
}
MISSING_SITEMAP = "sitemap-legacy.xml"

# (query, page slug, impressions, clicks, average position, impressions in the previous period)
SEARCHES = [
    ("bright smile dental", "", 950, 310, 1.1, 900),
    ("bright smile dental riverton", "", 320, 120, 1.0, 300),
    ("dentist riverton", "", 1800, 30, 6.2, 1700),
    ("dental implants", "dental-implants", 2600, 85, 7.4, 5600),
    ("dental implants cost", "dental-implants", 1500, 14, 12.6, 1300),
    ("how much do dental implants cost", "dental-implants", 420, 4, 14.0, 300),
    ("how long do dental implants last", "blog/how-long-do-dental-implants-last", 780, 66, 3.8, 520),
    ("teeth whitening", "teeth-whitening", 900, 12, 9.6, 850),
    ("teeth whitening", "whitening-offers", 650, 4, 12.1, 0),
    ("teeth whitening riverton", "teeth-whitening", 1200, 22, 3.2, 1100),
    ("how much does teeth whitening cost", "teeth-whitening", 380, 5, 6.8, 250),
    ("emergency dentist near me", "", 2400, 6, 27.5, 950),
    ("emergency dentist riverton", "", 640, 3, 22.0, 300),
    ("invisalign vs braces", "", 700, 2, 24.3, 650),
    ("clear aligners cost", "", 450, 1, 31.0, 400),
    ("root canal pain", "", 310, 0, 38.0, 290),
    ("kids dentist riverton", "", 520, 9, 14.8, 480),
    ("veneers riverton", "", 260, 6, 9.0, 240),
    ("zoom teeth whitening", "whitening-offers", 180, 11, 4.6, 160),
    ("dental check up", "", 410, 12, 8.4, 700),
    ("implant supported dentures", "dental-implants", 230, 9, 6.1, 200),
    ("sedation dentistry riverton", "", 150, 0, 19.0, 0),
    ("teeth whitening myths", "blog/teeth-whitening-myths", 260, 14, 5.2, 180),
]
LONG_TAIL_TOPICS = {
    "teeth whitening": "teeth-whitening", "dental implants": "dental-implants", "dentist": "",
    "invisalign": "", "emergency dentist": "", "teeth cleaning": "", "gum disease": "",
    "wisdom teeth removal": "", "dental crown": "", "veneers": "",
}
LONG_TAIL_MODIFIERS = ["near me", "riverton", "cost", "price", "best", "for kids", "open saturday",
                       "reviews", "before and after", "pain"]


def base_url() -> str:
    return settings.app_base_url + PATH


def _row(query: str, page: str, impressions: int, clicks: int, position: float) -> dict:
    return {"query": query, "page": page, "clicks": clicks, "impressions": impressions,
            "ctr": clicks / impressions if impressions else 0.0, "position": position}


def demo_performance(lookback_days: int) -> dict:
    """Shaped like gsc.fetch_performance. Totals include a share of anonymized searches, as real data does."""
    rows, previous = _demo_rows()
    queries: dict[str, dict] = {}
    pages: dict[str, dict] = {}
    for row in rows:
        for key, bucket in ((row["query"], queries), (row["page"], pages)):
            item = bucket.setdefault(key, {"clicks": 0, "impressions": 0, "pos_weight": 0.0})
            item["clicks"] += row["clicks"]
            item["impressions"] += row["impressions"]
            item["pos_weight"] += row["position"] * row["impressions"]

    def metrics(item: dict) -> dict:
        imps = item["impressions"]
        return {"clicks": item["clicks"], "impressions": imps, "ctr": item["clicks"] / imps if imps else 0.0,
                "position": item["pos_weight"] / imps if imps else 0.0}

    named_clicks = sum(r["clicks"] for r in rows)
    named_imps = sum(r["impressions"] for r in rows)
    position = sum(r["position"] * r["impressions"] for r in rows) / named_imps
    clicks, imps = round(named_clicks * 1.3), round(named_imps * 1.4)
    prev_imps = round(sum(previous.values()) * 1.4)
    end = date.today() - timedelta(days=2)
    start = end - timedelta(days=lookback_days - 1)
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "totals": {"clicks": clicks, "impressions": imps, "ctr": clicks / imps, "position": position},
        "previous_totals": {"clicks": round(clicks * 0.92), "impressions": prev_imps,
                            "ctr": clicks * 0.92 / prev_imps, "position": position + 0.6},
        "queries": [{"query": q, **metrics(v)} for q, v in queries.items()],
        "pages": [{"page": p, **metrics(v)} for p, v in pages.items()],
        "rows": rows,
        "previous": previous,
    }


def _demo_rows() -> tuple[list[dict], dict]:
    base = base_url()
    rows, previous = [], Counter()
    for query, slug, imps, clicks, pos, before in SEARCHES:
        rows.append(_row(query, base + slug, imps, clicks, pos))
        previous[query] += before
    rng = random.Random(7)  # fixed seed: the same demo data every run
    for topic, slug in LONG_TAIL_TOPICS.items():
        for modifier in LONG_TAIL_MODIFIERS:
            query = f"{topic} {modifier}"
            if rng.random() < 0.45 or query in previous:
                continue
            imps = rng.randint(8, 70)
            pos = round(rng.uniform(6, 45), 1)
            clicks = rng.randint(0, imps // 15) if pos < 15 else 0
            rows.append(_row(query, base + slug, imps, clicks, pos))
            previous[query] = max(0, imps + rng.randint(-15, 15))
    return rows, dict(previous)


def sitemap_file(name: str) -> tuple[bytes, str] | None:
    """The demo's sitemap.xml is an index of a pages sitemap, a gzipped blog sitemap and a missing one."""
    xml_head = '<?xml version="1.0" encoding="UTF-8"?>'
    namespace = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
    if name == "sitemap.xml":
        children = "".join(f"<sitemap><loc>{escape(base_url() + child)}</loc></sitemap>"
                           for child in [*SITEMAPS, MISSING_SITEMAP])
        return f"{xml_head}<sitemapindex {namespace}>{children}</sitemapindex>".encode(), "application/xml"
    if name in SITEMAPS:
        entries = "".join(f"<url><loc>{escape(base_url() + slug)}</loc></url>" for slug in SITEMAPS[name])
        xml = f"{xml_head}<urlset {namespace}>{entries}</urlset>".encode()
        return (gzip.compress(xml), "application/gzip") if name.endswith(".gz") else (xml, "application/xml")
    return None


def render_page(slug: str) -> str | None:
    page = PAGES.get(slug.strip("/"))
    if page is None:
        return None
    head = [f"<title>{escape(page['title'])}</title>"]
    if page["description"]:
        head.append(f'<meta name="description" content="{escape(page["description"])}">')
    if page["schema"]:
        head.append(f'<script type="application/ld+json">{json.dumps(page["schema"])}</script>')
    body = "".join(f"<h1>{escape(h)}</h1>" for h in page["h1"])
    for heading, paragraphs in page["sections"]:
        if heading:
            body += f"<h2>{escape(heading)}</h2>"
        body += "".join(f"<p>{escape(p)}</p>" for p in paragraphs)
    nav = " ".join(f'<a href="{PATH}{s}">{label}</a>' for s, label in
                   [("", "Home"), ("teeth-whitening", "Teeth whitening"), ("dental-implants", "Implants"),
                    ("blog/how-long-do-dental-implants-last", "Blog"), ("about", "About"), ("contact", "Contact")])
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'{"".join(head)}<style>body{{font-family:Georgia,serif;max-width:720px;margin:2rem auto;padding:0 1rem;line-height:1.6}}'
        'nav a{margin-right:1rem}footer{margin-top:3rem;color:#666;font-size:.9rem}</style></head><body>'
        f"<header><nav>{nav}</nav></header><main>{body}</main>"
        "<footer>Bright Smile Dental · 42 Mill Street, Riverton · © 2026 Bright Smile Dental. All rights reserved. "
        '<a href="#">Privacy policy</a> · This is a fictional demo site.</footer></body></html>'
    )
