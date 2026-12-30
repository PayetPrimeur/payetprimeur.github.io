"""Envoie les notifications « Nouveautés du jour » de l'appli Payet Primeur Pro.

Lancé toutes les 5 minutes par .github/workflows/notifications.yml, avec le jeton du compte de service
(variable FB_AUTH). Les journaux du dépôt sont publics : on n'y écrit jamais de texte ni de clé, seulement des nombres.
- crée la paire de clés VAPID au premier passage (config/vapidPrive n'est lisible par aucun téléphone) ;
- envoie chaque nouveauté pas encore notifiée à tous les téléphones abonnés (push/<id>) ;
- retire les abonnements morts et les nouveautés de plus de 7 jours.
"""
import base64, datetime, json, os, sys
import requests
from py_vapid import Vapid01
from pywebpush import webpush, WebPushException
from cryptography.hazmat.primitives import serialization

BASE = "https://stock-romain-default-rtdb.europe-west1.firebasedatabase.app"
AUTH = os.environ.get("FB_AUTH", "")
if not AUTH:
    sys.exit("Pas de jeton : arrêt.")
url = lambda p: f"{BASE}/{p}.json{AUTH}"
get = lambda p: requests.get(url(p), timeout=30).json()
POUR = {"st-selve": "St Selve", "villenave": "Villenave"}


def cles():
    cfg = get("config") or {}
    if cfg.get("vapidPrive") and cfg.get("vapidPublic"):
        return Vapid01.from_pem(cfg["vapidPrive"].encode())
    v = Vapid01(); v.generate_keys()
    pub = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    requests.patch(url("config"), json={
        "vapidPrive": v.private_pem().decode(),
        "vapidPublic": base64.urlsafe_b64encode(pub).decode().rstrip("="),
    }, timeout=30).raise_for_status()
    print("Clés de notification créées.")
    return v


def main():
    v = cles()
    maintenant = datetime.datetime.now(datetime.timezone.utc)
    nouv = get("nouveautes") or {}
    abonnes = get("push") or {}
    envoyees = morts = 0
    for nid, n in sorted(nouv.items(), key=lambda x: x[1].get("le", "")):
        try:
            le = datetime.datetime.fromisoformat(n.get("le", "").replace("Z", "+00:00"))
        except ValueError:
            le = maintenant
        if (maintenant - le).days >= 7:
            requests.delete(url(f"nouveautes/{nid}"), timeout=30); requests.delete(url(f"nouveautesVues/{nid}"), timeout=30)
            continue
        if n.get("notifie"):
            continue
        if (maintenant - le).total_seconds() < 6 * 3600:  # trop vieille pour sonner : on la marque seulement
            titre = "Nouveauté" + (f" · {POUR[n['b']]}" if n.get("b") in POUR else "")
            corps = n.get("t", "")
            corps = corps if len(corps) <= 180 else corps[:178] + "…"
            charge = json.dumps({"title": titre, "body": corps, "tag": nid, "url": "./"})
            for k, a in list(abonnes.items()):
                try:
                    webpush(json.loads(a["sub"]), charge, vapid_private_key=v,
                            vapid_claims={"sub": "mailto:christophepayetprimeur@gmail.com"}, ttl=6 * 3600)
                    envoyees += 1
                except requests.RequestException:
                    continue  # téléphone injoignable pour l'instant : on garde l'abonnement
                except (WebPushException, ValueError, KeyError) as e:
                    code = getattr(getattr(e, "response", None), "status_code", None)
                    if code in (404, 410) or not isinstance(e, WebPushException):
                        requests.delete(url(f"push/{k}"), timeout=30); abonnes.pop(k, None); morts += 1
        requests.patch(url(f"nouveautes/{nid}"), json={"notifie": True}, timeout=30)
    print(f"{envoyees} notification(s) envoyée(s), {len(abonnes)} téléphone(s) abonné(s), {morts} abonnement(s) retiré(s).")


if __name__ == "__main__":
    main()
