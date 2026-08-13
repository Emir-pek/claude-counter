"""Son başarılı okumayı diskte tutar, böylece çekim başarısızken kart boş kalmaz.

Kimlik doğrulama bir süre çalışmadığında (ya da ağ gittiğinde) kullanıcıya
gösterilecek en iyi şey, ne kadar eski olduğu açıkça belirtilmiş son bilinen
veridir. Boş çubuklar ve tek satırlık bir hata, o an elimizde olan gerçek
bilgiyi de saklıyordu.

Yaş bilgisi ŞART: eski veriyi işaretsiz göstermek, kullanıcının %91'i güncel
sanıp limite yürümesi demek olurdu.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from usage_client import UsageData, Window

CACHE_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.cache"),
    "claude-counter", "last_usage.json",
)


def _window_to_dict(window):
    if window is None:
        return None
    return {"utilization": window.utilization,
            "resets_at": window.resets_at.isoformat()}


def _window_from_dict(raw):
    if not isinstance(raw, dict):
        return None
    try:
        return Window(utilization=float(raw["utilization"]),
                      resets_at=datetime.fromisoformat(raw["resets_at"]))
    except (KeyError, TypeError, ValueError):
        return None


def save(data: UsageData, path: str = CACHE_PATH) -> bool:
    """Okumayı diske yazar. Başarısızlık asla dışarı sızmaz.

    Önbelleğe yazamamak uygulamayı etkilememeli: veri zaten ekranda,
    kaybedilen tek şey bir sonraki açılışta gösterilecek yedek.
    """
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        payload = {
            "five_hour": _window_to_dict(data.five_hour),
            "seven_day": _window_to_dict(data.seven_day),
            "fetched_at": data.fetched_at.isoformat(),
        }
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        os.replace(tmp, path)
        return True
    except Exception:
        return False


def load(path: str = CACHE_PATH) -> UsageData | None:
    """Son okuma, yoksa/bozuksa None."""
    try:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
        fetched_at = datetime.fromisoformat(payload["fetched_at"])
    except Exception:
        return None
    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=timezone.utc)
    five = _window_from_dict(payload.get("five_hour"))
    seven = _window_from_dict(payload.get("seven_day"))
    if five is None and seven is None:
        return None
    return UsageData(five_hour=five, seven_day=seven, fetched_at=fetched_at)


def format_age(fetched_at: datetime, now: datetime | None = None) -> str:
    """Verinin yaşı: "az önce" / "12 dk önce" / "3 sa önce" / "2 gün önce"."""
    now = now or datetime.now(timezone.utc)
    secs = int((now - fetched_at).total_seconds())
    if secs < 60:
        return "az önce"
    mins = secs // 60
    if mins < 60:
        return f"{mins} dk önce"
    hours = mins // 60
    if hours < 24:
        return f"{hours} sa önce"
    return f"{hours // 24} gün önce"
