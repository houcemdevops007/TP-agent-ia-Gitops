"""Niveau 2 — le modèle cherche lui-même les faits avec les outils du serveur MCP (boucle ReAct, LangGraph)."""
import asyncio
import json
import re
import time
import uuid

from . import config, llm

TEXTE_MAX = 4000       # caractères gardés par résultat d'outil
TOTAL_MAX = 14000      # et pour toute l'enquête, dans le message du diagnostic


def recuperer_appels(message, noms: set[str]):
    """Certains modèles écrivent l'appel d'outil en texte, {"name": …, "arguments": …} : on en refait un vrai appel."""
    from langchain_core.messages import AIMessage
    texte, appels, i = llm.texte_de(message.content), [], 0
    while not message.tool_calls and (i := texte.find("{", i)) != -1:
        try:
            objet, fin = json.JSONDecoder(strict=False).raw_decode(texte[i:])
        except json.JSONDecodeError:
            i += 1
            continue
        if isinstance(objet, dict) and objet.get("name") in noms and isinstance(objet.get("arguments"), dict):
            appels.append({"name": objet["name"], "args": objet["arguments"], "id": f"texte-{uuid.uuid4().hex[:8]}"})
        i += fin
    return AIMessage("", tool_calls=appels) if appels else message


def oublis(messages: list, noms: set[str], verifications: list) -> list[str]:
    """Ce que le modèle aurait dû vérifier avant de conclure : (motif lu, outil attendu, ce qui manque)."""
    lu = "\n".join(llm.texte_de(m.content) for m in messages if m.type in ("tool", "human"))
    appeles = {a["name"] for m in messages for a in getattr(m, "tool_calls", None) or []}
    return [manque for motif, outil, manque in verifications if outil in noms and outil not in appeles and re.search(motif, lu, re.I)]


def graphe(moteur, outils, verifications: list):
    """START → modele ⇄ outils → END. Le modèle décide ; le code exécute l'outil et lui rend le résultat."""
    from langchain_core.messages import HumanMessage
    from langgraph.graph import END, START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode
    outille, noms = moteur.bind_tools(outils), {t.name for t in outils}

    async def modele(etat: MessagesState) -> dict:
        reponse = recuperer_appels(await outille.ainvoke(etat["messages"]), noms)
        if not reponse.tool_calls and (manque := oublis(etat["messages"], noms, verifications)):
            relance = [*etat["messages"], reponse, HumanMessage("Avant de conclure, il te manque : " + " ; ".join(manque)
                                                                + ". Appelle les outils qui le donnent, puis conclus.")]
            reponse = recuperer_appels(await outille.ainvoke(relance), noms)
        return {"messages": [reponse]}

    g = StateGraph(MessagesState)
    g.add_node("modele", modele)
    g.add_node("outils", ToolNode(outils, handle_tool_errors=True))
    g.add_edge(START, "modele")
    g.add_conditional_edges("modele", lambda e: "outils" if e["messages"][-1].tool_calls else END, ["outils", END])
    g.add_edge("outils", "modele")
    return g.compile()


def session():
    from langchain_mcp_adapters.client import MultiServerMCPClient
    return MultiServerMCPClient({"mcp": {"transport": "streamable_http", "url": config.MCP_URL}}).session("mcp")


async def outils_en_lecture(s) -> list:
    """Seuls les outils annoncés « lecture seule » par le serveur sont donnés au modèle."""
    from langchain_mcp_adapters.tools import load_mcp_tools
    lecture = {t.name for t in (await s.list_tools()).tools if t.annotations and t.annotations.readOnlyHint}
    return [t for t in await load_mcp_tools(s) if t.name in lecture]


async def _boucle(alerte: dict, methode: str, verifications: list, r: dict, noter, rappels) -> None:
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
    from langgraph.errors import GraphRecursionError
    async with session() as s:
        outils = await outils_en_lecture(s)
        noter({"type": "outils", "noms": sorted(t.name for t in outils)})
        depart = {"messages": [SystemMessage(methode), HumanMessage("ALERTE :\n" + json.dumps(alerte, ensure_ascii=False))]}
        vus = 2
        try:
            async for etat in graphe(llm.moteur(r), outils, verifications).astream(
                    depart, stream_mode="values", config={"recursion_limit": 2 * int(r["tours"]) + 1, "callbacks": rappels or [], "run_name": "enquete"}):
                for m in etat["messages"][vus:]:
                    if isinstance(m, AIMessage) and m.tool_calls:
                        for a in m.tool_calls:
                            noter({"type": "appel", "id": a["id"], "outil": a["name"], "arguments": a["args"]})
                    elif isinstance(m, AIMessage):
                        noter({"type": "fin", "texte": conclusion(llm.texte_de(m.content))[:TEXTE_MAX]})
                    elif isinstance(m, ToolMessage):
                        noter({"type": "resultat", "id": m.tool_call_id, "outil": m.name, "texte": llm.texte_de(m.content)[:TEXTE_MAX]})
                vus = len(etat["messages"])
        except GraphRecursionError:
            noter({"type": "limite", "texte": f"arrêt après {r['tours']} tours : le diagnostic se fait avec ce qui est réuni"})


def conclusion(texte: str) -> str:
    texte = re.sub(r"<(reasoning|think)>.*?</\1>", "", texte, flags=re.S).strip()
    return re.split(r"\**CONCLUSION\s*:\**", texte)[-1].strip() or texte


def cause(e: BaseException) -> str:
    """Les clients MCP emballent leurs erreurs dans des groupes : on descend jusqu'à la vraie cause."""
    while isinstance(e, BaseExceptionGroup) and e.exceptions:
        e = e.exceptions[0]
    return f"enquête arrêtée après {config.ENQUETE_MAX_S} s" if isinstance(e, TimeoutError) else f"{type(e).__name__} : {str(e)[:250]}"


def mener(alerte: dict, methode: str, verifications: list, r: dict, suivre=lambda e: None, rappels: list | None = None) -> dict:
    """L'enquête complète. Lève une exception si elle n'a rien rapporté : l'agent revient alors aux faits du niveau 1."""
    evenements, debut, erreur = [], time.time(), ""

    def noter(e: dict) -> None:
        evenements.append({"t": time.time(), **e})
        suivre(evenements)

    async def limitee():
        async with asyncio.timeout(config.ENQUETE_MAX_S):
            await _boucle(alerte, methode, verifications, r, noter, rappels)
    try:
        asyncio.run(limitee())
    except Exception as e:
        erreur = cause(e)
    res = {"evenements": evenements, "erreur": erreur, "duree_s": round(time.time() - debut, 1),
           "resume": next((e["texte"] for e in evenements if e["type"] == "fin"), "")}
    if not any(e["type"] == "resultat" for e in evenements):
        raise RuntimeError(erreur or "le modèle a conclu sans appeler d'outil")
    return res


def pour_le_diagnostic(res: dict) -> str:
    """Chaque appel avec son résultat, puis la conclusion de l'enquête."""
    appels = {e["id"]: e for e in res["evenements"] if e["type"] == "appel"}
    blocs, reste = [], TOTAL_MAX
    for e in reversed([e for e in res["evenements"] if e["type"] == "resultat"]):
        texte = e["texte"][:max(reste, 200)]
        reste -= len(texte)
        args = ", ".join(f"{k}={v!r}" for k, v in appels.get(e["id"], {}).get("arguments", {}).items())
        blocs.append(f"### {e['outil']}({args})\n{texte}")
    return "\n\n".join(reversed(blocs)) + (f"\n\n### Conclusion de l'enquête\n{res['resume']}" if res["resume"] else "")


async def _essai(argv: list[str]) -> None:
    async with session() as s:
        outils = await outils_en_lecture(s)
        if argv[0] == "outils":
            for o in outils:
                print(f"{o.name}({', '.join(o.args)})\n    {(o.description or '').splitlines()[0]}")
        else:
            r = await s.call_tool(argv[1], json.loads(argv[2] if len(argv) > 2 else "{}"))
            print("\n".join(getattr(c, "text", "") for c in r.content))


if __name__ == "__main__":        # essayer le serveur MCP sans modèle
    import sys
    if len(sys.argv) < 2 or sys.argv[1] not in ("outils", "appeler") or (sys.argv[1] == "appeler" and len(sys.argv) < 3):
        sys.exit("python -m app.enquete outils\npython -m app.enquete appeler NOM_OUTIL '{\"argument\": \"valeur\"}'")
    try:
        asyncio.run(_essai(sys.argv[1:]))
    except Exception as e:
        sys.exit(cause(e))
