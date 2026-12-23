"""Génère index.html : le contenu de tp/enonce.frag.html dans tp/gabarit.html (style, cases à cocher)."""
import pathlib

RACINE = pathlib.Path(__file__).resolve().parent.parent
gabarit, corps = ((RACINE / "tp" / f).read_text(encoding="utf-8") for f in ("gabarit.html", "enonce.frag.html"))
(RACINE / "index.html").write_text(gabarit.replace("{{corps}}", corps), encoding="utf-8")
print("index.html généré")
