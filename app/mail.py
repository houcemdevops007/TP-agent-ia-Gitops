"""L'email d'incident : le diagnostic et un lien vers la fiche. L'accord se donne sur la page, après connexion."""
import smtplib
from email.message import EmailMessage

from . import config


def envoyer(inc) -> str:
    if not config.SMTP_HOTE:
        return "email désactivé (SMTP_HOTE vide)"
    d, a = inc.analyse.get("diagnostic") or {}, inc.analyse
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = f"[INCIDENT] {inc.titre}"[:150].replace("\n", " "), "agent-ia@lab.local", config.MAIL_A
    m.set_content("\n".join([
        f"Cause : {d.get('cause') or a.get('erreur') or 'diagnostic impossible'}", "", str(d.get("explication", "")), "",
        f"Action proposée : {d.get('action', 'aucune')} {d.get('parametres') or ''}" + (f"\nREFUSÉE par les garde-fous : {a['refus']}" if a.get("refus") else ""),
        f"À faire à la main : {d.get('correction_manuelle') or '-'}", f"Runbook suivi : {d.get('runbook') or '-'}", "",
        f"Voir l'enquête et décider : {config.URL_PUBLIQUE}/#{inc.id}"]))
    try:
        with smtplib.SMTP(config.SMTP_HOTE, config.SMTP_PORT, timeout=10) as s:
            s.send_message(m)
        return f"envoyé à {config.MAIL_A}"
    except OSError as e:
        return f"échec : {e}"
