"""auth.py testleri. Ağ ve gerçek credentials dosyası yok — hepsi enjekte.

Bu modülün bozulması kullanıcının Claude Code oturumunu bozmak demek, o
yüzden özellikle şu iki davranış sıkı test ediliyor: gereksiz yere
tazelememek, ve tazeledikten sonra dosyadaki diğer alanları korumak.
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone

import pytest

import auth
from auth import (AuthError, needs_refresh, parse_expiry, read_credentials,
                  refresh_tokens, save_credentials, seconds_left)

NOW = datetime(2026, 8, 10, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def izole_kullanici_durumu(tmp_path_factory, monkeypatch):
    """Testler kullanıcının GERÇEK durum ve token dosyalarına dokunmasın.

    Bunlar modül seviyesinde sabit yollar ve varsayılan argüman olarak
    kullanılıyorlar; izole edilmezse iki şey oluyordu: testler kullanıcının
    geri çekilme durumunu eziyor, ve bir önceki çalıştırmadan kalan
    cooldown sonraki testleri sebepsiz kırıyordu.
    """
    d = tmp_path_factory.mktemp("auth_state")
    monkeypatch.setattr(auth, "STATE_PATH", str(d / "state.json"))
    monkeypatch.setattr(auth, "TOKEN_FILE", str(d / "token.txt"))
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    yield


def creds(**overrides):
    base = {"accessToken": "at-1", "refreshToken": "rt-1",
            "expiresAt": int((NOW + timedelta(hours=8)).timestamp() * 1000)}
    base.update(overrides)
    return base


def write(tmp_path, payload):
    path = tmp_path / ".credentials.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def live_creds(**overrides):
    """GERÇEK saate göre taze kimlik bilgileri.

    creds() sabit bir NOW kullanıyor ve bu, saf fonksiyonları (needs_refresh
    gibi, now= parametresiyle çağrılanlar) test etmek için doğru. Ama
    get_access_token gerçek saati okuyor: sabit tarihli bir fixture, takvim
    o tarihi geçtiği anda "dolmuş" sayılıp testi kırıyordu.
    """
    base = {"accessToken": "at-1", "refreshToken": "rt-1",
            "expiresAt": int((datetime.now(timezone.utc)
                              + timedelta(hours=8)).timestamp() * 1000)}
    base.update(overrides)
    return base


# --- expiresAt ayrıştırma ----------------------------------------------

def test_expiry_milisaniye_okunur():
    ms = int(NOW.timestamp() * 1000)
    assert parse_expiry({"expiresAt": ms}) == NOW


def test_expiry_saniye_de_okunur():
    """Biçim belgelenmiş değil; ikisini de kabul etmek ucuz bir sigorta."""
    assert parse_expiry({"expiresAt": int(NOW.timestamp())}) == NOW


def test_expiry_yok_veya_bozuksa_none():
    assert parse_expiry({}) is None
    assert parse_expiry({"expiresAt": "yarin"}) is None
    assert parse_expiry({"expiresAt": None}) is None


def test_seconds_left():
    assert seconds_left(creds(), now=NOW) == pytest.approx(8 * 3600)


# --- tazeleme kararı ---------------------------------------------------

def test_taze_tokende_tazelemez():
    assert needs_refresh(creds(), now=NOW) is False


def test_dolmus_tokende_tazeler():
    expired = creds(expiresAt=int((NOW - timedelta(hours=1)).timestamp() * 1000))
    assert needs_refresh(expired, now=NOW) is True


def test_pay_icindeyken_tazeler():
    """Son saniyeye kadar beklemek arada bir 401 yemek demekti."""
    soon = creds(expiresAt=int((NOW + timedelta(seconds=60)).timestamp() * 1000))
    assert needs_refresh(soon, margin_s=300, now=NOW) is True


def test_expiry_okunamiyorsa_tazelemez():
    """Bilinmeyen bir sona karşı her seferinde tazelemek, gereksiz rotasyon
    (ve Claude Code ile gereksiz yarış) üretirdi."""
    assert needs_refresh(creds(expiresAt=None), now=NOW) is False


def test_accessToken_yoksa_tazeler():
    assert needs_refresh(creds(accessToken=""), now=NOW) is True


# --- refresh_tokens ----------------------------------------------------

ONE = ("http://x",)
JSON_ONLY = ("json",)


def http_error(url, code, body=b""):
    import io
    import urllib.error
    return urllib.error.HTTPError(url, code, "err", None, io.BytesIO(body))


def test_rotasyonlu_yanit():
    def poster(url, fields, encoding):
        assert fields["grant_type"] == "refresh_token"
        assert fields["refresh_token"] == "rt-1"
        assert fields["client_id"]
        return {"access_token": "at-2", "refresh_token": "rt-2", "expires_in": 3600}

    out = refresh_tokens("rt-1", poster=poster, urls=ONE, encodings=JSON_ONLY)
    assert out["accessToken"] == "at-2"
    assert out["refreshToken"] == "rt-2"
    assert out["expiresAt"] > time.time() * 1000


def test_rotasyonsuz_yanitta_refresh_token_tasinmaz():
    """Sunucu yeni refresh token vermediyse eskisi geçerli kalır; sözlüğe
    boş bir alan koyup dosyadakini ezmemeliyiz."""
    poster = lambda url, fields, encoding: {"access_token": "at-2"}
    out = refresh_tokens("rt-1", poster=poster, urls=ONE, encodings=JSON_ONLY)
    out.pop("_endpoint", None)
    assert out == {"accessToken": "at-2"}


def test_ilk_uc_nokta_dusunce_ikinci_denenir():
    seen = []

    def poster(url, fields, encoding):
        seen.append(url)
        if len(seen) == 1:
            raise TimeoutError()
        return {"access_token": "at-2"}

    out = refresh_tokens("rt-1", poster=poster, encodings=JSON_ONLY,
                         urls=("http://a", "http://b"))
    assert out["accessToken"] == "at-2"
    assert seen == ["http://a", "http://b"]


def test_bicim_yanlissa_digeri_denenir():
    """Yanlış gövde biçimi 400 döndürür. Buna bakıp pes etmek, aslında
    çalışacak olan biçimi hiç denememek demek olurdu — ilk sürümün tam
    olarak yaptığı hata."""
    seen = []

    def poster(url, fields, encoding):
        seen.append(encoding)
        if encoding == "json":
            raise http_error(url, 400, b'{"error":"unsupported_content_type"}')
        return {"access_token": "at-2"}

    out = refresh_tokens("rt-1", poster=poster, urls=ONE,
                         encodings=("json", "form"))
    assert out["accessToken"] == "at-2"
    assert seen == ["json", "form"]


def test_invalid_grant_hemen_durdurur():
    """invalid_grant = token gerçekten ölü. Başka kombinasyon denemek
    anlamsız; kullanıcının yeniden giriş yapması gerekiyor."""
    seen = []

    def poster(url, fields, encoding):
        seen.append((url, encoding))
        raise http_error(url, 400, b'{"error":"invalid_grant"}')

    with pytest.raises(AuthError) as e:
        refresh_tokens("rt-1", poster=poster, urls=("http://a", "http://b"),
                       encodings=("json", "form"))
    assert e.value.kind == "unauthorized"
    assert seen == [("http://a", "json")]


def test_access_token_donmezse_diger_kombinasyon_denenir():
    seen = []

    def poster(url, fields, encoding):
        seen.append(encoding)
        if encoding == "json":
            return {"beklenmedik": 1}
        return {"access_token": "at-2"}

    out = refresh_tokens("rt-1", poster=poster, urls=ONE,
                         encodings=("json", "form"))
    assert out["accessToken"] == "at-2"
    assert seen == ["json", "form"]


def test_hicbiri_calismazsa_network():
    poster = lambda url, fields, encoding: {"beklenmedik": 1}
    with pytest.raises(AuthError) as e:
        refresh_tokens("rt-1", poster=poster, urls=ONE, encodings=JSON_ONLY)
    assert e.value.kind == "network"


def test_log_her_denemeyi_kaydeder():
    """Teşhis dökümü olmadan bütün başarısızlıklar tek bir 'network'
    satırına iniyor ve hangi adımın takıldığı görünmüyordu."""
    def poster(url, fields, encoding):
        if encoding == "json":
            raise http_error(url, 403, b"blocked")
        return {"access_token": "at-2"}

    log = []
    refresh_tokens("rt-1", poster=poster, urls=ONE, encodings=("json", "form"),
                   log=log)
    assert len(log) == 2
    assert "403" in log[0]["outcome"]
    assert log[1]["outcome"] == "BAŞARILI"
    # Sır sızmamalı
    assert all("rt-1" not in str(entry) for entry in log)


def test_user_agent_ve_json_gonderiliyor(monkeypatch):
    """Varsayılan Python user-agent'ı WAF'a takılıyordu; başlığın gerçekten
    gittiğini test etmek, aynı hataya sessizce geri dönmeyi engelliyor."""
    captured = {}

    class FakeResponse:
        def read(self):
            return b'{"access_token": "at-2"}'

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        captured["headers"] = dict(req.headers)
        captured["body"] = req.data
        return FakeResponse()

    monkeypatch.setattr(auth.urllib.request, "urlopen", fake_urlopen)
    auth._post_token("http://x", {"grant_type": "refresh_token"}, "json")
    lowered = {k.lower(): v for k, v in captured["headers"].items()}
    assert lowered["User-agent".lower()] == "anthropic"
    assert lowered["Content-type".lower()] == "application/json"
    assert json.loads(captured["body"])["grant_type"] == "refresh_token"


# --- dosyaya yazma -----------------------------------------------------

def test_save_diger_alanlari_korur(tmp_path):
    """Claude Code claudeAiOauth'a bilmediğimiz alanlar koyabilir; onları
    silmek sessizce bir şeyler bozardı."""
    path = write(tmp_path, {"claudeAiOauth": creds(subscriptionType="max",
                                                  bilinmeyen="korunmali"),
                            "baskaBlok": {"a": 1}})
    save_credentials({"accessToken": "at-2", "refreshToken": "rt-2"}, path)
    data = json.loads(open(path, encoding="utf-8").read())
    oauth = data["claudeAiOauth"]
    assert oauth["accessToken"] == "at-2"
    assert oauth["refreshToken"] == "rt-2"
    assert oauth["subscriptionType"] == "max"
    assert oauth["bilinmeyen"] == "korunmali"
    assert data["baskaBlok"] == {"a": 1}


def test_save_gecici_dosya_birakmaz(tmp_path):
    path = write(tmp_path, {"claudeAiOauth": creds()})
    save_credentials({"accessToken": "at-2"}, path)
    leftovers = [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []


# --- get_access_token zinciri ------------------------------------------

def test_env_degiskeni_her_seyi_gecersiz_kilar(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_COUNTER_TOKEN", "  elle-verilen  ")
    path = write(tmp_path, {"claudeAiOauth": creds()})
    assert auth.get_access_token(path) == "elle-verilen"


def test_taze_token_dogrudan_kullanilir(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    far = int((datetime.now(timezone.utc) + timedelta(hours=8)).timestamp() * 1000)
    path = write(tmp_path, {"claudeAiOauth": creds(expiresAt=far)})

    def boom(*a, **k):
        raise AssertionError("taze tokende tazeleme yapılmamalı")

    monkeypatch.setattr(auth, "refresh_tokens", boom)
    assert auth.get_access_token(path) == "at-1"


def test_dolmus_token_tazelenir_ve_yazilir(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    past = int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp() * 1000)
    path = write(tmp_path, {"claudeAiOauth": creds(expiresAt=past)})
    monkeypatch.setattr(auth, "refresh_tokens",
                        lambda rt, **k: {"accessToken": "at-2", "refreshToken": "rt-2"})
    assert auth.get_access_token(path) == "at-2"
    oauth = json.loads(open(path, encoding="utf-8").read())["claudeAiOauth"]
    assert oauth["accessToken"] == "at-2"
    assert oauth["refreshToken"] == "rt-2"


def test_kilit_beklerken_baskasi_tazelediyse_yeniden_tazelemez(tmp_path, monkeypatch):
    """Yarışı daraltan asıl kontrol: tazelemeden hemen önce dosyayı yeniden
    oku. Claude Code araya girip tazelediyse gereksiz bir rotasyon (ve onun
    getireceği yarış) yapmıyoruz."""
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    past = int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp() * 1000)
    path = write(tmp_path, {"claudeAiOauth": creds(expiresAt=past)})

    future = int((datetime.now(timezone.utc) + timedelta(hours=8)).timestamp() * 1000)
    calls = {"read": 0}
    real_read = auth.read_credentials

    def racing_read(p=auth.CREDENTIALS_PATH):
        calls["read"] += 1
        if calls["read"] == 1:
            return real_read(p)
        # İkinci okuma = kilit alındıktan sonraki kontrol.
        return {"accessToken": "at-cc", "refreshToken": "rt-cc", "expiresAt": future}

    monkeypatch.setattr(auth, "read_credentials", racing_read)
    monkeypatch.setattr(auth, "refresh_tokens",
                        lambda *a, **k: pytest.fail("tazeleme yapılmamalıydı"))
    assert auth.get_access_token(path) == "at-cc"


def test_refresh_token_yoksa_unauthorized(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    past = int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp() * 1000)
    path = write(tmp_path, {"claudeAiOauth": creds(refreshToken="", expiresAt=past)})
    with pytest.raises(AuthError) as e:
        auth.get_access_token(path)
    assert e.value.kind == "unauthorized"


def test_dosya_yoksa_no_credentials(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    with pytest.raises(AuthError) as e:
        auth.get_access_token(str(tmp_path / "yok.json"))
    assert e.value.kind == "no_credentials"


def test_bozuk_json_no_credentials(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    path = tmp_path / ".credentials.json"
    path.write_text("{bozuk", encoding="utf-8")
    with pytest.raises(AuthError) as e:
        auth.get_access_token(str(path))
    assert e.value.kind == "no_credentials"


def test_allow_refresh_false_tazelemez(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    past = int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp() * 1000)
    path = write(tmp_path, {"claudeAiOauth": creds(expiresAt=past)})
    monkeypatch.setattr(auth, "refresh_tokens",
                        lambda *a, **k: pytest.fail("tazeleme yapılmamalıydı"))
    assert auth.get_access_token(path, allow_refresh=False) == "at-1"


def test_read_credentials_blok_yoksa_hata(tmp_path):
    path = write(tmp_path, {"baska": 1})
    with pytest.raises(AuthError):
        read_credentials(path)


# --- 429: matrisi tarama, geri çekil ------------------------------------

def test_429_kalan_kombinasyonlari_denemez():
    """Rate limit hesap/IP seviyesinde. Kalan beş kombinasyonu denemek aynı
    duvara beş kez daha çarpmak ve limiti daha da doldurmak demek — widget'ın
    kendi rate limit'ini doldurmasının asıl sebebi buydu."""
    seen = []

    def poster(url, fields, encoding):
        seen.append((url, encoding))
        raise http_error(url, 429, b'{"error":{"type":"rate_limit_error"}}')

    with pytest.raises(AuthError) as e:
        refresh_tokens("rt-1", poster=poster, urls=("http://a", "http://b"),
                       encodings=("json", "form"))
    assert e.value.kind == "rate_limited"
    assert len(seen) == 1


def test_ogrenilen_uc_nokta_basa_alinir():
    order = auth.attempt_order(urls=("http://a", "http://b"),
                               encodings=("json", "form"),
                               preferred={"url": "http://b", "encoding": "form"})
    assert order[0] == ("http://b", "form")
    assert len(order) == 4  # hiçbiri kaybolmadı


def test_bilinmeyen_tercih_siralamayi_bozmaz():
    order = auth.attempt_order(urls=("http://a",), encodings=("json",),
                               preferred={"url": "http://yok", "encoding": "x"})
    assert order == [("http://a", "json")]


def test_basari_calisan_kombinasyonu_dondurur():
    poster = lambda url, fields, encoding: {"access_token": "at-2"}
    out = refresh_tokens("rt-1", poster=poster, urls=("http://a",),
                         encodings=("json",))
    assert out["_endpoint"] == {"url": "http://a", "encoding": "json"}


# --- geri çekilme durumu -----------------------------------------------

def test_basarisizlik_geri_cekilmeyi_katlar():
    s = auth.note_failure({}, "network", now=0)
    assert s["retry_at"] == auth.BACKOFF_S["network"]
    s2 = auth.note_failure(s, "network", now=0)
    assert s2["retry_at"] == auth.BACKOFF_S["network"] * 2
    assert s2["failures"] == 2


def test_geri_cekilme_tavani_asmaz():
    s = {}
    for _ in range(20):
        s = auth.note_failure(s, "rate_limited", now=0)
    assert s["retry_at"] == auth.MAX_BACKOFF_S


def test_basari_geri_cekilmeyi_sifirlar():
    s = auth.note_failure({}, "rate_limited", now=0)
    s = auth.note_success(s, "http://a", "json")
    assert auth.cooldown_left(s, now=0) == 0
    assert s["failures"] == 0
    assert s["endpoint"] == {"url": "http://a", "encoding": "json"}


def test_cooldown_left_hesabi():
    assert auth.cooldown_left({"retry_at": 100}, now=40) == 60
    assert auth.cooldown_left({"retry_at": 100}, now=200) == 0
    assert auth.cooldown_left({}, now=200) == 0


def test_state_gidis_donus(tmp_path):
    p = str(tmp_path / "state.json")
    assert auth.save_state({"failures": 3}, p) is True
    assert auth.load_state(p)["failures"] == 3


def test_bozuk_state_bos_sozluk(tmp_path):
    p = tmp_path / "state.json"
    p.write_text("{bozuk", encoding="utf-8")
    assert auth.load_state(str(p)) == {}


def test_cooldown_icindeyken_tazeleme_denenmez(tmp_path, monkeypatch):
    """Asıl düzeltme: token dolmuş olsa bile geri çekilme süresi dolmadan
    ağa çıkmıyoruz."""
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    past = int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp() * 1000)
    path = write(tmp_path, {"claudeAiOauth": creds(expiresAt=past)})
    state_path = str(tmp_path / "state.json")
    auth.save_state({"retry_at": time.time() + 600, "last_kind": "rate_limited"},
                    state_path)
    monkeypatch.setattr(auth, "refresh_tokens",
                        lambda *a, **k: pytest.fail("cooldown'da ağa çıkılmamalı"))
    with pytest.raises(AuthError) as e:
        auth.get_access_token(path, state_path=state_path)
    assert e.value.kind == "rate_limited"
    assert e.value.retry_after > 0


def test_basarisiz_tazeleme_cooldown_kurar(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    past = int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp() * 1000)
    path = write(tmp_path, {"claudeAiOauth": creds(expiresAt=past)})
    state_path = str(tmp_path / "state.json")

    def failing(*a, **k):
        raise AuthError("rate_limited", "Rate limited — waiting")

    monkeypatch.setattr(auth, "refresh_tokens", failing)
    with pytest.raises(AuthError):
        auth.get_access_token(path, state_path=state_path)
    assert auth.cooldown_left(auth.load_state(state_path)) > 0


def test_basarili_tazeleme_uc_noktayi_hatirlar(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    past = int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp() * 1000)
    path = write(tmp_path, {"claudeAiOauth": creds(expiresAt=past)})
    state_path = str(tmp_path / "state.json")
    monkeypatch.setattr(auth, "refresh_tokens", lambda rt, **k: {
        "accessToken": "at-2", "refreshToken": "rt-2",
        "_endpoint": {"url": "http://b", "encoding": "form"}})

    assert auth.get_access_token(path, state_path=state_path) == "at-2"
    state = auth.load_state(state_path)
    assert state["endpoint"] == {"url": "http://b", "encoding": "form"}
    # _endpoint credentials.json'a SIZMAMALI
    oauth = json.loads(open(path, encoding="utf-8").read())["claudeAiOauth"]
    assert "_endpoint" not in oauth
    assert oauth["accessToken"] == "at-2"


# --- refresh token'ın kendi ömrü ---------------------------------------

def test_refresh_token_dolmussa_aga_cikilmaz(tmp_path, monkeypatch):
    """Cevabı zaten bildiğimiz bir soruyu sunucuya sormak, rate limit'ten
    başka bir şey kazandırmaz."""
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    past = int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp() * 1000)
    dead = int((datetime.now(timezone.utc) - timedelta(days=2)).timestamp() * 1000)
    path = write(tmp_path, {"claudeAiOauth": creds(expiresAt=past,
                                                   refreshTokenExpiresAt=dead)})
    monkeypatch.setattr(auth, "refresh_tokens",
                        lambda *a, **k: pytest.fail("ağa çıkılmamalıydı"))
    with pytest.raises(AuthError) as e:
        auth.get_access_token(path, state_path=str(tmp_path / "s.json"))
    assert e.value.kind == "unauthorized"
    assert "/login" in e.value.message


def test_refresh_token_tazeyse_tazeleme_denenir(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    past = int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp() * 1000)
    alive = int((datetime.now(timezone.utc) + timedelta(days=20)).timestamp() * 1000)
    path = write(tmp_path, {"claudeAiOauth": creds(expiresAt=past,
                                                   refreshTokenExpiresAt=alive)})
    monkeypatch.setattr(auth, "refresh_tokens",
                        lambda rt, **k: {"accessToken": "at-2"})
    assert auth.get_access_token(path, state_path=str(tmp_path / "s.json")) == "at-2"


def test_alan_yoksa_engellenmez():
    """Bilmediğimiz bir şeye dayanıp tazelemeyi engellemeyiz."""
    assert auth.refresh_token_dead({"refreshToken": "r"}) is False


def test_bekleme_mesaji_gercek_hatadan_ayirt_edilir():
    """İlk sürümde ikisi de "Could not refresh session" diyordu ve hiç
    denenmemiş bir bekleme, az önce patlamış bir istekle aynı görünüyordu."""
    waiting = auth._cooldown_message("network", 1500)
    assert "retrying in" in waiting.lower()
    assert "25m" in waiting
    assert auth._cooldown_message("network", 1500) != "Could not refresh session"
    assert "/login" in auth._cooldown_message("unauthorized", 60)
    assert "Rate limited" in auth._cooldown_message("rate_limited", 600)


# --- uzun ömürlü token (claude setup-token) ----------------------------

def test_token_dosyasi_credentials_i_gecersiz_kilar(tmp_path, monkeypatch):
    """Uzun ömürlü token varsa tazeleme makinesi hiç devreye girmemeli."""
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    tok = tmp_path / "token.txt"
    tok.write_text("  sk-ant-oat01-abc  \n", encoding="utf-8")
    monkeypatch.setattr(auth, "TOKEN_FILE", str(tok))
    past = int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp() * 1000)
    path = write(tmp_path, {"claudeAiOauth": creds(expiresAt=past)})
    monkeypatch.setattr(auth, "refresh_tokens",
                        lambda *a, **k: pytest.fail("tazeleme yapılmamalıydı"))
    assert auth.get_access_token(path) == "sk-ant-oat01-abc"


def test_env_degiskeni_token_dosyasindan_once_gelir(tmp_path, monkeypatch):
    tok = tmp_path / "token.txt"
    tok.write_text("sk-ant-dosya", encoding="utf-8")
    monkeypatch.setattr(auth, "TOKEN_FILE", str(tok))
    monkeypatch.setenv("CLAUDE_COUNTER_TOKEN", "sk-ant-env")
    assert auth.get_access_token(write(tmp_path, {"claudeAiOauth": creds()})) == "sk-ant-env"


def test_bos_token_dosyasi_yok_sayilir(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_COUNTER_TOKEN", raising=False)
    tok = tmp_path / "token.txt"
    tok.write_text("   \n", encoding="utf-8")
    monkeypatch.setattr(auth, "TOKEN_FILE", str(tok))
    path = write(tmp_path, {"claudeAiOauth": live_creds()})
    assert auth.get_access_token(path) == "at-1"


def test_token_dosyasi_yoksa_none(tmp_path):
    assert auth.read_token_file(str(tmp_path / "yok.txt")) is None


def test_save_token_gidis_donus(tmp_path):
    p = str(tmp_path / "sub" / "token.txt")
    assert auth.save_token_file("  sk-ant-oat01-xyz \n", p) is True
    assert auth.read_token_file(p) == "sk-ant-oat01-xyz"


def test_notepad_bom_u_token_i_bozmaz(tmp_path):
    """Notepad dosyayı BOM ile kaydedebiliyor; o görünmez karakter token'ın
    başına yapışıp onu sessizce geçersiz kılardı ve dosyaya bakınca token
    gayet doğru görünürdü."""
    p = tmp_path / "token.txt"
    p.write_text("sk-ant-oat01-abc\n", encoding="utf-8-sig")
    assert p.read_bytes()[:3] == b"\xef\xbb\xbf"   # BOM gerçekten orada
    assert auth.read_token_file(str(p)) == "sk-ant-oat01-abc"


def test_prepare_token_file_dosyayi_yaratir(tmp_path):
    p = str(tmp_path / "yeni" / "token.txt")
    assert auth.prepare_token_file(p) == p
    assert os.path.exists(p)
    assert auth.read_token_file(p) is None       # boş = yok sayılır


def test_prepare_token_file_mevcut_icerigi_silmez(tmp_path):
    p = tmp_path / "token.txt"
    p.write_text("sk-ant-var", encoding="utf-8")
    auth.prepare_token_file(str(p))
    assert auth.read_token_file(str(p)) == "sk-ant-var"
