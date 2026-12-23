"""Niveau 3 — chercher dans la documentation de l'équipe (RAG : Ollama pour les vecteurs, pgvector pour la recherche).

    python -m app.runbooks indexer runbooks/
    python -m app.runbooks chercher "no space left on device"
"""
import hashlib
import pathlib
import re
import sys

import httpx

from . import config

DIMENSIONS = 768       # nomic-embed-text
SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS morceaux (
    id bigserial PRIMARY KEY, source text NOT NULL, titre text NOT NULL, section text NOT NULL, contenu text NOT NULL,
    empreinte text NOT NULL UNIQUE, embedding vector({DIMENSIONS}) NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (setweight(to_tsvector('french', titre || ' ' || section), 'A') ||
                                      setweight(to_tsvector('french', contenu), 'B')) STORED);
CREATE INDEX IF NOT EXISTS morceaux_embedding ON morceaux USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS morceaux_tsv ON morceaux USING gin (tsv);"""
SQL_MOTS = """WITH q AS (SELECT replace(plainto_tsquery('french', %(q)s)::text, '&', '|')::tsquery AS r)
SELECT source, titre, section, contenu FROM morceaux, q WHERE q.r::text <> '' AND tsv @@ q.r ORDER BY ts_rank_cd(tsv, q.r) DESC LIMIT 20"""
SQL_VECTEUR = "SELECT source, titre, section, contenu FROM morceaux ORDER BY embedding <=> %(v)s::vector LIMIT 20"


def _cnx():
    import psycopg
    if not config.RAG_DSN:
        raise RuntimeError("RAG_DSN n'est pas défini")
    return psycopg.connect(config.RAG_DSN, connect_timeout=6, autocommit=True)


def vectoriser(textes: list[str], role: str) -> list[str]:
    """role : search_document (indexation) ou search_query (question), un préfixe attendu par nomic-embed-text."""
    r = httpx.post(f"{config.OLLAMA_URL}/api/embed", timeout=120,
                   json={"model": config.MODELE_EMBEDDING, "input": [f"{role}: {t}" for t in textes]})
    r.raise_for_status()
    return ["[" + ",".join(map(str, v)) + "]" for v in r.json()["embeddings"]]


def decouper(source: str, texte: str) -> list[tuple]:
    """Un morceau par section « ## » : (source, titre, section, contenu, empreinte)."""
    titre = next((l[2:].strip() for l in texte.splitlines() if l.startswith("# ")), source)
    morceaux = []
    for bloc in re.split(r"^## ", texte, flags=re.M)[1:]:
        section, _, corps = bloc.partition("\n")
        if corps.strip():
            morceaux.append((source, titre, section.strip(), corps.strip(),
                             hashlib.sha256(f"{source}|{titre}|{section}|{corps.strip()}".encode()).hexdigest()))
    return morceaux


def indexer(dossier: str) -> dict:
    """Relançable sans risque : un morceau inchangé n'est pas recalculé, un morceau disparu est supprimé."""
    fichiers = sorted(pathlib.Path(dossier).glob("*.md"))
    morceaux = [m for f in fichiers for m in decouper(f.name, f.read_text(encoding="utf-8"))]
    with _cnx() as c:
        c.execute(SCHEMA)
        connus = {e for (e,) in c.execute("SELECT empreinte FROM morceaux")}
        nouveaux = [m for m in morceaux if m[4] not in connus]
        for i in range(0, len(nouveaux), 16):
            lot = nouveaux[i:i + 16]
            for m, v in zip(lot, vectoriser([f"{m[1]}\n{m[2]}\n{m[3]}" for m in lot], "search_document")):
                c.execute("INSERT INTO morceaux (source, titre, section, contenu, empreinte, embedding) VALUES (%s,%s,%s,%s,%s,%s)", (*m, v))
        supprimes = c.execute("DELETE FROM morceaux WHERE NOT (empreinte = ANY(%s))", ([m[4] for m in morceaux],)).rowcount
    return {"fichiers": len(fichiers), "morceaux": len(morceaux), "nouveaux": len(nouveaux), "supprimes": supprimes}


def compter() -> int:
    with _cnx() as c:
        return c.execute("SELECT count(*) FROM morceaux").fetchone()[0]


def chercher(question: str, nombre: int) -> list[dict]:
    """Recherche hybride : par les mots et par le sens, les deux classements sont fusionnés (RRF : 1 / (60 + rang))."""
    scores, lignes = {}, {}
    with _cnx() as c:
        listes = [c.execute(SQL_MOTS, {"q": question}).fetchall(),
                  c.execute(SQL_VECTEUR, {"v": vectoriser([question], "search_query")[0]}).fetchall()]
        for liste in listes:
            for rang, l in enumerate(liste, 1):
                scores[l] = scores.get(l, 0) + 1 / (60 + rang)
        extraits = [dict(zip(("source", "titre", "section", "extrait"), l), score=round(s, 4))
                    for l, s in sorted(scores.items(), key=lambda x: -x[1])[:nombre]]
        # les symptômes font trouver le bon document, mais la règle est dans sa section « Correction »
        if extraits and not any(x["source"] == extraits[0]["source"] and x["section"].startswith("Correction") for x in extraits):
            l = c.execute("SELECT source, titre, section, contenu FROM morceaux WHERE source = %s AND section LIKE 'Correction%%' LIMIT 1",
                          (extraits[0]["source"],)).fetchone()
            if l:
                extraits.append(dict(zip(("source", "titre", "section", "extrait"), l), score=0))
    return extraits


def pour_le_prompt(extraits: list[dict]) -> str:
    return ("RUNBOOKS DE L'ÉQUIPE (trouvés par recherche ; certains peuvent être hors sujet) :\n"
            + "\n\n".join(f"[{x['source']}] {x['section']}\n{x['extrait']}" for x in extraits)
            + "\n\nSi un runbook correspond aux FAITS, applique sa règle : elle prime sur les règles par défaut. Ajoute au JSON le champ "
              "\"runbook\" : le nom du fichier suivi, tel qu'écrit entre crochets, ou null si aucun ne correspond.")


def citation(valeur, extraits: list[dict]) -> str | None:
    """Un modèle peut inventer une source : on ne garde que celles qui lui ont été données."""
    return next((x["source"] for x in extraits if x["source"] in str(valeur or "")), None)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    if sys.argv[1] == "indexer":
        print("Bilan :", indexer(sys.argv[2]))
    else:
        for x in chercher(" ".join(sys.argv[2:]), 3):
            print(f"[{x['score']}] {x['source']} — {x['section']}\n    {x['extrait'][:200]}\n")
