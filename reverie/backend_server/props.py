"""The things the owner can put on the map (Dünya tab), one entry each: Turkish name, group, icon
(an emoji the page draws as text), whether one can walk over it (a thing that blocks is an
owner's wall on the maze, outside.py), the line a resident who notices it takes in, the feeling
it seeds (limbic event word, valence, intensity) and its light (radius in tiles; an electric
light goes out in a power cut). A name not in the catalog is the owner's own thing: walkable,
no feeling, no light."""

from persona.turkce import fold

GROUPS = ("oturma", "süs", "duyuru", "olay", "engel", "yiyecek", "ışık")

# (name, group, icon, walk, notice line, seed or None, light radius, electric)
_ROWS = (
    ("bank", "oturma", "🪑", True, "Yakına oturmak için bir bank konmuş", None, 0, False),
    ("sandalye", "oturma", "💺", True, "Yakında boş bir sandalye duruyor", None, 0, False),
    ("çiçek saksısı", "süs", "🪴", True, "Yakına çiçekli bir saksı konmuş",
     ("pleasure", 0.2, 0.2), 0, False),
    ("heykel", "süs", "🗿", False, "Yakına bir heykel dikilmiş", ("surprise", 0.15, 0.25), 0, False),
    ("fıskiye", "süs", "⛲", False, "Yakında bir fıskiye su saçıyor", ("pleasure", 0.2, 0.2), 0, False),
    ("pankart", "duyuru", "🪧", True, "Yakında bir pankart asılı", None, 0, False),
    ("afiş", "duyuru", "📜", True, "Yakında duvara bir afiş yapıştırılmış", None, 0, False),
    ("ilan panosu", "duyuru", "📋", False, "Yakına bir ilan panosu konmuş", None, 0, False),
    ("sandık", "olay", "📦", True, "Yerde sahibi belli olmayan bir sandık duruyor",
     ("surprise", 0.15, 0.3), 0, False),
    ("mektup", "olay", "✉️", True, "Yerde kimin olduğu belli olmayan bir mektup duruyor",
     ("surprise", 0.15, 0.3), 0, False),
    ("kayıp cüzdan", "olay", "👛", True, "Yerde birinin düşürdüğü bir cüzdan duruyor",
     ("surprise", 0.15, 0.35), 0, False),
    ("hediye paketi", "olay", "🎁", True, "Yerde kurdeleli bir hediye paketi duruyor",
     ("joy", 0.3, 0.3), 0, False),
    ("çit", "engel", "🪵", False, "Yola bir çit çekilmiş, oradan geçilmiyor",
     ("annoyance", -0.15, 0.2), 0, False),
    ("bariyer", "engel", "🚧", False, "Yola bir bariyer konmuş, oradan geçilmiyor",
     ("annoyance", -0.15, 0.2), 0, False),
    ("çukur", "engel", "🕳️", False, "Yolda derin bir çukur açılmış, oradan geçilmiyor",
     ("annoyance", -0.2, 0.25), 0, False),
    ("su birikintisi", "engel", "💧", True, "Yolda bir su birikintisi var, ayakkabılar ıslanıyor",
     ("annoyance", -0.1, 0.15), 0, False),
    ("simit tezgâhı", "yiyecek", "🥯", True, "Yakına bir simit tezgâhı kurulmuş",
     ("pleasure", 0.2, 0.2), 0, False),
    ("çay ocağı", "yiyecek", "☕", True, "Yakında bir çay ocağı tütüyor", ("pleasure", 0.2, 0.2), 0, False),
    ("meyve kasası", "yiyecek", "🍎", True, "Yakında bir kasa dolusu meyve duruyor", None, 0, False),
    ("sokak lambası", "ışık", "💡", False, "Yakına bir sokak lambası dikilmiş", None, 4, True),
    ("fener", "ışık", "🏮", True, "Yakında yanan bir fener asılı", None, 2, False),
    ("mum", "ışık", "🕯️", True, "Yakında yanan bir mum duruyor", None, 1, False),
)

CATALOG = {fold(r[0]): {"name": r[0], "group": r[1], "icon": r[2], "walk": r[3], "line": r[4],
                        "seed": r[5], "light": r[6], "electric": r[7]} for r in _ROWS}
OWN = {"name": "", "group": "", "icon": "📍", "walk": True, "line": "", "seed": None, "light": 0,
       "electric": False}


def find(name):
    """The catalog entry of a thing's name, else the owner's own thing (OWN)."""
    return CATALOG.get(fold(name or "")) or OWN


def public():
    """The catalog for the page, in group order."""
    return [{k: e[k] for k in ("name", "group", "icon", "walk", "light")}
            for g in GROUPS for e in CATALOG.values() if e["group"] == g]
