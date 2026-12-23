"""Génère index.html : le contenu de tp/enonce.frag.html dans tp/gabarit.html (style, cases à cocher).

{{code app/llm.py moteur}} est remplacé par le vrai code de la fonction (ou de la constante) : l'énoncé ne peut pas
montrer une ancienne version. {{code app/jenkins.py Jenkins.lancer}} : une méthode."""
import ast
import html
import pathlib
import re
import textwrap

RACINE = pathlib.Path(__file__).resolve().parent.parent


def extrait(fichier: str, nom: str) -> str:
    source = (RACINE / fichier).read_text(encoding="utf-8")
    corps = ast.parse(source).body
    for partie in nom.split("."):
        noeud = next((n for n in corps if getattr(n, "name", None) == partie
                      or isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == partie), None)
        if noeud is None:
            raise SystemExit(f"{fichier} : « {nom} » introuvable")
        corps = getattr(noeud, "body", [])
    debut = min([noeud.lineno, *(d.lineno for d in getattr(noeud, "decorator_list", []))])
    lignes = textwrap.dedent("\n".join(source.splitlines()[debut - 1:noeud.end_lineno]))
    return (f'<div class="lignes">{fichier}, lignes {debut} à {noeud.end_lineno}</div>\n'
            f'<div class="bloc"><pre><code>{html.escape(lignes, quote=False)}</code></pre></div>')


gabarit, corps = ((RACINE / "tp" / f).read_text(encoding="utf-8") for f in ("gabarit.html", "enonce.frag.html"))
corps = re.sub(r"\{\{code (\S+) (\S+)\}\}", lambda m: extrait(m[1], m[2]), corps)
(RACINE / "index.html").write_text(gabarit.replace("{{corps}}", corps), encoding="utf-8")
print("index.html généré")
