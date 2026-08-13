"""usage_cache testleri: gidiş-dönüş, bozuk dosyaya dayanıklılık, yaş metni."""
from datetime import datetime, timedelta, timezone

import pytest

import usage_cache
from usage_cache import format_age, load, save
from usage_client import UsageData, Window

NOW = datetime(2026, 8, 10, 12, 0, tzinfo=timezone.utc)


def sample(fetched_at=NOW):
    return UsageData(
        five_hour=Window(utilization=42.5, resets_at=NOW + timedelta(hours=3)),
        seven_day=Window(utilization=91.0, resets_at=NOW + timedelta(days=2)),
        fetched_at=fetched_at,
    )


def test_gidis_donus(tmp_path):
    path = str(tmp_path / "c.json")
    assert save(sample(), path) is True
    out = load(path)
    assert out.five_hour.utilization == 42.5
    assert out.seven_day.utilization == 91.0
    assert out.five_hour.resets_at == NOW + timedelta(hours=3)
    assert out.fetched_at == NOW


def test_bos_pencereler_korunur(tmp_path):
    path = str(tmp_path / "c.json")
    save(UsageData(five_hour=sample().five_hour, seven_day=None, fetched_at=NOW), path)
    out = load(path)
    assert out.seven_day is None
    assert out.five_hour is not None


def test_ikisi_de_bossa_none(tmp_path):
    """İçi boş bir önbellek, önbellek yokmuş gibi ele alınmalı."""
    path = str(tmp_path / "c.json")
    save(UsageData(five_hour=None, seven_day=None, fetched_at=NOW), path)
    assert load(path) is None


def test_dosya_yoksa_none(tmp_path):
    assert load(str(tmp_path / "yok.json")) is None


def test_bozuk_dosya_none(tmp_path):
    """Bozuk önbellek uygulamayı açılışta çökertmemeli."""
    path = tmp_path / "c.json"
    path.write_text("{yarim", encoding="utf-8")
    assert load(str(path)) is None


def test_yazilamayan_yol_sessizce_false(tmp_path):
    """Önbelleğe yazamamak akışı bozmamalı: veri zaten ekranda."""
    assert save(sample(), str(tmp_path / "yok" / "\0" / "c.json")) is False


def test_gecici_dosya_birakmaz(tmp_path):
    path = str(tmp_path / "c.json")
    save(sample(), path)
    assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")] == []


def test_naive_fetched_at_utc_sayilir(tmp_path):
    """Eski bir önbellek dosyası tz'siz yazılmış olabilir; aware olmayan bir
    datetime ile aritmetik TypeError atardı."""
    path = tmp_path / "c.json"
    path.write_text(
        '{"five_hour": {"utilization": 1.0, "resets_at": "2026-08-10T15:00:00+00:00"},'
        ' "seven_day": null, "fetched_at": "2026-08-10T12:00:00"}', encoding="utf-8")
    out = load(str(path))
    assert out.fetched_at.tzinfo is not None
    assert format_age(out.fetched_at, now=NOW) == "az önce"


@pytest.mark.parametrize("delta,expected", [
    (timedelta(seconds=0), "az önce"),
    (timedelta(seconds=59), "az önce"),
    (timedelta(minutes=1), "1 dk önce"),
    (timedelta(minutes=59), "59 dk önce"),
    (timedelta(hours=1), "1 sa önce"),
    (timedelta(hours=23), "23 sa önce"),
    (timedelta(days=1), "1 gün önce"),
    (timedelta(days=9), "9 gün önce"),
])
def test_yas_metni(delta, expected):
    assert format_age(NOW - delta, now=NOW) == expected


def test_varsayilan_yol_makul():
    assert usage_cache.CACHE_PATH.endswith("last_usage.json")
    assert "claude-counter" in usage_cache.CACHE_PATH
