"""Kontrollü deney: token tazeleme gerçekten çalışıyor mu, refresh token dönüyor mu?

Çalıştırma:
    python tools/auth_probe.py            # sadece rapor, hiçbir şey değiştirmez
    python tools/auth_probe.py --refresh  # yedek alıp bir kez tazeler

Neden ayrı bir betik: tazeleme, Claude Code'un oturumuna dokunan tek işlem.
Bunu widget'ın arka planında ilk kez denemek yerine, kullanıcının gözü
önünde, yedekli ve tek seferlik yapmak istiyoruz.

GÜVENLİK: hiçbir sır ekrana basılmaz. Token'lar yalnızca uzunluk ve SHA-256
öneki olarak gösterilir — bu, "yeni refresh token eskisinden farklı mı"
sorusunu cevaplamaya yeter ve token'ın kendisini açığa çıkarmaz.

BİLEREK YAPILMAYAN ŞEY: eski refresh token tazelemeden sonra tekrar
DENENMEZ. OAuth sunucuları bir refresh token'ın ikinci kez kullanılmasını
sızıntı belirtisi sayıp bütün zinciri iptal edebiliyor; yani o test tam da
korumaya çalıştığımız oturumu bozabilirdi. Bunun yerine güvenli olan soruyu
soruyoruz: sunucu bize YENİ bir refresh token verdi mi?
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import auth  # noqa: E402
from usage_client import USAGE_URL  # noqa: E402


def fingerprint(secret) -> str:
    """Sırrı açığa çıkarmadan karşılaştırılabilir kimlik."""
    if not secret:
        return "(yok)"
    digest = hashlib.sha256(str(secret).encode()).hexdigest()[:12]
    return f"sha256:{digest}… ({len(str(secret))} karakter)"


def describe(oauth: dict) -> None:
    print("  alanlar        :", ", ".join(sorted(oauth.keys())) or "(boş)")
    print("  accessToken    :", fingerprint(oauth.get("accessToken")))
    print("  refreshToken   :", fingerprint(oauth.get("refreshToken")))
    for label, field in (("expiresAt", "expiresAt"),
                         ("refreshTokenExpiresAt", "refreshTokenExpiresAt")):
        expiry = auth.parse_expiry(oauth, field)
        if expiry is None:
            print(f"  {label:15s}: (yok / okunamadı)")
            continue
        left = (expiry - datetime.now(timezone.utc)).total_seconds()
        local = expiry.astimezone().strftime("%Y-%m-%d %H:%M:%S")
        if left > 0:
            print(f"  {label:15s}: {local} (yerel) — {left/3600:.1f} saat kaldı")
        else:
            print(f"  {label:15s}: {local} (yerel) — {-left/3600:.1f} saat ÖNCE DOLDU")

    if auth.refresh_token_dead(oauth):
        print("\n  >>> REFRESH TOKEN DOLMUŞ. Tazeleme hiçbir koşulda çalışmaz.")
        print("  >>> Claude Code'da `/login` yapman gerekiyor.")

    for key in ("subscriptionType", "rateLimitTier", "scopes"):
        if key in oauth:
            print(f"  {key:15s}:", oauth[key])


def print_attempts(attempts: list) -> None:
    """Her URL × biçim denemesinin sonucu.

    Bu döküm olmadan bütün başarısızlıklar tek bir "network" satırına
    iniyordu ve hangi adımın takıldığı görünmüyordu — ilk teşhis turunu
    tam olarak bu kör nokta yavaşlattı.
    """
    if not attempts:
        return
    print("\n  denemeler:")
    for a in attempts:
        host = a["url"].split("/")[2]
        print(f"    {host:26s} {a['encoding']:5s} → {a['outcome']}")


def try_usage(token: str) -> str:
    """Kullanım uç noktasını dener, yalnızca sonucu döndürür."""
    req = urllib.request.Request(USAGE_URL, headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read())
        windows = [k for k in ("five_hour", "seven_day") if payload.get(k)]
        return f"BAŞARILI (dönen pencereler: {', '.join(windows) or 'yok'})"
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001 — teşhis betiği, her şeyi raporla
        return f"hata: {type(e).__name__}"


def main() -> int:
    do_refresh = "--refresh" in sys.argv
    path = auth.CREDENTIALS_PATH

    if "--token-setup" in sys.argv:
        # Token BİLEREK argüman olarak alınmıyor: komut satırına yazılan bir
        # sır kabuk geçmişine, ekrana ve kopyalanan çıktılara sızıyor.
        # Kullanıcı token'ı doğrudan dosyaya yapıştırıyor.
        path = auth.prepare_token_file()
        auth.save_state({})  # uzun ömürlü token varken eski bekleme anlamsız
        print("Token dosyası hazır:\n  ", path)
        print("\n1) `claude setup-token` çalıştır, çıkan sk-ant-oat01-... token'ını KOPYALA")
        print("2) Açılan Not Defteri'ne yapıştır (tek satır), kaydet, kapat")
        print("3) `python tools/auth_probe.py` ile test et")
        print("\nToken'ı komut satırına ya da sohbete yapıştırma — bu dosya yeter.")
        print("Dosyayı silersen widget credentials.json'a geri döner.")
        try:
            os.startfile(path)  # yalnızca Windows
        except Exception:
            print("\n(Not Defteri açılamadı; dosyayı elle aç.)")
        return 0

    if "--reset" in sys.argv:
        # Bekleme durumunu sıfırlar. `/login` yaptıktan sonra eski bir geri
        # çekilme yüzünden boşuna beklememek için.
        auth.save_state({})
        print("Geri çekilme durumu sıfırlandı:", auth.STATE_PATH)
        return 0

    print("=" * 66)
    print("Claude Counter — kimlik teşhisi")
    print("=" * 66)
    if do_refresh:
        print("mod: --refresh (yedek alır, bir kez tazeler, geri yazar)")
    elif "--offline" in sys.argv:
        print("mod: --offline (hiç ağ isteği yok)")
    else:
        print("mod: salt okunur — [2] adımı 1 istek harcar (--offline ile atla)")
    # Hangi kaynağın kullanıldığını en başta söyle: uzun ömürlü bir token
    # varken credentials.json'ın durumu artık ilgisiz, ve bunu bilmeden
    # aşağıdaki satırları yorumlamak yanıltıcı olur.
    env_token = os.environ.get("CLAUDE_COUNTER_TOKEN")
    file_token = auth.read_token_file()
    print("\n[0] Aktif kimlik kaynağı")
    if env_token:
        print("  CLAUDE_COUNTER_TOKEN ortam değişkeni →",
              fingerprint(env_token.strip()))
    elif file_token:
        print("  token.txt (uzun ömürlü) →", fingerprint(file_token))
        print("  konum        :", auth.TOKEN_FILE)
        print("  Tazeleme makinesi devre dışı — bu token'ın süresi bir yıl.")
    else:
        print("  credentials.json (Claude Code'un dosyası)")
        print("  İpucu: `claude setup-token` ile bir yıllık token alıp")
        print("         `auth_probe.py --save-token <token>` ile kaydedebilirsin.")

    active_token = (env_token or file_token or "").strip() or None

    print(f"\ncredentials dosyası: {path}")
    if not os.path.exists(path):
        print("\n  BULUNAMADI. Claude Code'da bir kez `/login` yapman gerekiyor.")
        return 1

    try:
        oauth = auth.read_credentials(path)
    except Exception as e:  # noqa: BLE001
        print(f"\n  OKUNAMADI: {e}")
        return 1

    print("\n[1] Mevcut durum")
    describe(oauth)
    print("  tazeleme gerekli mi:", "EVET" if auth.needs_refresh(oauth) else "hayır")

    print("\n[2] Kullanım uç noktası")
    # Aktif kaynak neyse ONUNLA test et. Uzun ömürlü token varken
    # credentials.json'daki ölü token'ı denemek yanlış soruyu sormak olur.
    token = active_token or oauth.get("accessToken")
    print("  kullanılan     :",
          "uzun ömürlü token" if active_token else "credentials.json accessToken")
    if "--offline" in sys.argv:
        # Rate limit yerken teşhis için bile olsa istek harcamak ters
        # tepiyor: durumu öğrenmenin maliyeti, öğrenmeye çalıştığın sorunu
        # büyütmemeli. Dosya tabanlı bilgi (son kullanma tarihleri, geri
        # çekilme durumu) zaten ağa çıkmadan okunabiliyor.
        print("  atlandı        : --offline (bu adım 1 istek harcar)")
    elif not token:
        print("  sonuç          : accessToken yok")
    else:
        result = try_usage(token)
        print("  sonuç          :", result)
        if active_token and "403" in result:
            # `claude setup-token` ile üretilen token "yalnızca model
            # istekleri" yapabiliyor; kullanım uç noktası model isteği
            # değil, o yüzden 403 dönüyor. Belgelenmiş bir sınır, bizim
            # tarafımızda düzeltilebilecek bir şey yok.
            print("\n  >>> Bu token kullanım uç noktasına yetkili DEĞİL.")
            print("  >>> setup-token yalnızca model isteği yapabiliyor.")
            print("  >>> Çözüm: token dosyasını sil, widget credentials.json'a dönsün:")
            print("  >>>   del", auth.TOKEN_FILE)

    state = auth.load_state()
    left = auth.cooldown_left(state)
    print("\n[3] Geri çekilme durumu")
    if left > 0:
        mins = left / 60
        print(f"  son hata       : {state.get('last_kind')}"
              f" (üst üste {state.get('failures')} kez)")
        print(f"  bekleme        : {mins:.0f} dakika kaldı")
        print("  Widget bu süre boyunca tazelemeyi denemeyecek.")
    else:
        print("  bekleme yok — tazeleme denenebilir")
    if state.get("endpoint"):
        ep = state["endpoint"]
        print(f"  öğrenilen uç   : {ep['url']} ({ep['encoding']})")

    if not do_refresh:
        print("\n" + "-" * 66)
        print("Tazeleme DENENMEDİ (salt okunur çalıştırma).")
        print("Denemek için:  python tools/auth_probe.py --refresh")
        print("Bu, yedek alıp bir kez tazeleyecek ve sonucu geri yazacak.")
        return 0

    if not oauth.get("refreshToken"):
        print("\n  refreshToken yok — tazeleme mümkün değil.")
        return 1

    if left > 0 and "--force" not in sys.argv:
        print("\n  Geri çekilme süresi dolmadan denemek rate limit'i daha da")
        print("  doldurur. Beklemek en iyisi; yine de zorlamak için --force.")
        return 1

    backup = f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
    shutil.copy2(path, backup)
    print(f"\n[4] Yedek alındı: {backup}")
    print("  (bir şey ters giderse bu dosyayı geri kopyalaman yeterli)")

    old_refresh = oauth["refreshToken"]
    print("\n[5] Tazeleme deneniyor")
    print("  client_id      :", auth.CLIENT_ID)
    print("  denenecek       :", len(auth.TOKEN_URLS), "URL ×",
          len(auth.ENCODINGS), "gövde biçimi")
    print("  (başarısız istek refresh token'ı tüketmez; ilk başarıda durulur)")
    attempts = []
    try:
        new_tokens = auth.refresh_tokens(old_refresh, log=attempts)
    except auth.AuthError as e:
        print_attempts(attempts)
        print(f"\n  BAŞARISIZ ({e.kind}): {e.message}")
        print("\n  Dosyaya DOKUNULMADI.")
        if e.kind == "unauthorized":
            print("  Sunucu refresh token'ı reddetti — Claude Code'da `/login` gerekiyor.")
        elif e.kind == "rate_limited":
            print("  Rate limit hesap/IP seviyesinde. Kalan kombinasyonlar")
            print("  DENENMEDİ — denemek limiti daha da doldururdu.")
            print("  Widget'ın açık olmadığından emin ol ve bir süre bekle.")
        else:
            print("  Yukarıdaki satırlar hangi adımda takıldığını gösteriyor.")
        auth.save_state(auth.note_failure(auth.load_state(), e.kind))
        return 1
    print_attempts(attempts)
    endpoint = new_tokens.pop("_endpoint", None)
    if endpoint:
        auth.save_state(auth.note_success(auth.load_state(), **endpoint))

    print("  yeni accessToken :", fingerprint(new_tokens.get("accessToken")))
    rotated = "refreshToken" in new_tokens and new_tokens["refreshToken"] != old_refresh
    if "refreshToken" not in new_tokens:
        print("  yeni refreshToken: sunucu vermedi → ROTASYON YOK")
    elif rotated:
        print("  yeni refreshToken:", fingerprint(new_tokens["refreshToken"]))
        print("  → ROTASYON VAR (eski refresh token artık geçersiz)")
    else:
        print("  yeni refreshToken: eskisiyle aynı → ROTASYON YOK")

    auth.save_credentials(new_tokens, path)
    print("\n[6] Yeni token'lar dosyaya atomik olarak yazıldı")
    if endpoint:
        print(f"  çalışan uç     : {endpoint['url']} ({endpoint['encoding']})")
        print("  Bu kombinasyon hatırlandı; bundan sonra tazeleme tek istek.")

    print("\n[7] Yeni token ile kullanım uç noktası")
    print("  sonuç          :", try_usage(new_tokens["accessToken"]))

    print("\n" + "=" * 66)
    print("SONUÇ")
    print("=" * 66)
    if rotated:
        print("Rotasyon doğrulandı. auth.py'nin geri yazması ZORUNLU ve zaten öyle")
        print("davranıyor. Claude Code aynı anda açıksa nadiren bir kez")
        print("`/login` gerekebilir — yarışı tamamen kapatmak mümkün değil.")
    else:
        print("Rotasyon gözlenmedi. Bu, yarış riskini büyük ölçüde ortadan")
        print("kaldırır: tazelemek Claude Code'un elindeki refresh token'ı")
        print("geçersizleştirmiyor.")
    print("\nHer iki durumda da widget artık Claude Code kapalıyken de çalışır.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
