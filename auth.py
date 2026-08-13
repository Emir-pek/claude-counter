"""Kullanım uç noktası için geçerli bir erişim token'ı bulur.

    ⚠️ DENEYSEL — DOĞRULANMADI, ASKIYA ALINDI.

    Bu modülün tazeleme yolu uçtan uca bir kez bile başarılı olmadı: OAuth
    token uç noktası bu istemciden gelen her denemeye HTTP 429 dönüyor ve
    saatler sonra da dönmeye devam ediyor — aynı makinede kullanım uç noktası
    sorunsuz çalışırken. Bunun gerçekten bir rate limit mi yoksa uç nokta
    düzeyinde bot koruması mı olduğu bilinmiyor.

    Bugün çalışan yol hâlâ şu: Claude Code oturumu tazeliyor, biz
    credentials.json'dan taze token'ı okuyoruz. Yani widget hâlâ Claude
    Code'a bağımlı. Buradaki kod o bağımlılığı kaldırmak içindi ve
    bitmedi; ayrıntılar için README'deki "Experimental: standalone
    authentication" bölümüne bakın.


Neden bu dosya var: widget, Claude Code kapalıyken çalışmıyordu. Sebebi
kullanım havuzunun yüzeye özel olması DEĞİL — 5 saatlik ve haftalık limitler
Claude Code, claude.ai sohbet ve Cowork arasında zaten ortak, yani
/api/oauth/usage'ın verdiği sayı en baştan dört yüzeyin toplamı. Sorun tamamen
kimlik ömrüyle ilgiliydi: ~/.claude/.credentials.json içindeki accessToken
birkaç saatte doluyor ve onu tazeleyip dosyaya geri yazan şey Claude Code'un
kendisi. Claude Code kapalıyken kimse tazelemiyor, token ölüyor, biz 401
alıyorduk. Burada o tazelemeyi kendimiz yapıyoruz.

Refresh token'lar KULLANILDIKÇA DÖNÜYOR (sunucu yeni bir tane verip eskisini
iptal ediyor). Bunun iki sonucu var:

1. Geri yazma zorunlu. Yeni refresh token'ı .credentials.json'a yazmazsak
   Claude Code elindeki artık ölü token'la tazelemeye çalışır ve kullanıcıyı
   /login'e zorlarız. "Dosyaya dokunmadan tazeleme" bu yüzden seçenek değil.

2. Eski bir refresh token'ı bir daha KULLANMAYIZ. OAuth sunucuları bunu
   sızıntı belirtisi sayıp bütün zinciri iptal edebiliyor — yani "eski token
   hâlâ çalışıyor mu" diye denemek, korumaya çalıştığımız şeyi bozabilir.

Claude Code aynı anda açıkken ikimizin birden tazelemesi bir yarış yaratır.
Tamamen kapatılamaz (Claude Code'un kendi eşzamanlı oturumları arasında bile
bilinen bir sorun), ama üç şeyle daraltılıyor: yalnızca gerçekten gerekliyken
tazeliyoruz, tazelemeden hemen önce dosyayı yeniden okuyup Claude Code'un bizi
öne geçip geçmediğine bakıyoruz, ve yazma sırasında bir kilit dosyası tutuyoruz.

NOT: kullanılan uç noktalar Anthropic'in belgelenmemiş OAuth uçları. Haber
verilmeden değişebilirler; o yüzden her başarısızlık, kullanıcıya "Claude
Code'u açıp giriş yap" demeye düşen yumuşak bir hataya çevriliyor.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

CREDENTIALS_PATH = os.path.expanduser("~/.claude/.credentials.json")

# Claude Code'un OAuth istemci kimliği. Bir client_id ile alınmış token
# başka bir client_id ile tazelenemiyor, o yüzden token'ı kim verdiyse onun
# kimliğiyle tazelemek zorundayız. Ortam değişkeniyle geçersiz kılınabilir:
# Anthropic bunu değiştirirse kod değişikliği gerekmesin.
CLIENT_ID = os.environ.get("CLAUDE_COUNTER_CLIENT_ID",
                           "9d1c250a-e61b-44d9-88ed-5944d1962f5e")

# Sırayla denenir. console.anthropic.com kanonik olan; diğerleri uç nokta
# taşınırsa diye yedek.
TOKEN_URLS = (
    "https://console.anthropic.com/v1/oauth/token",
    "https://platform.claude.com/v1/oauth/token",
    "https://claude.ai/v1/oauth/token",
)

# Her URL için sırayla denenen gövde biçimleri. JSON önce, çünkü bu uç
# noktanın belgelenen biçimi o.
ENCODINGS = ("json", "form")

# User-Agent ŞART. Python'ın varsayılanı ("Python-urllib/3.x") uç noktanın
# önündeki WAF tarafından engelleniyor ve ortaya çıkan hata bir OAuth hatası
# gibi görünmüyor — bağlantı/biçim hatası gibi görünüyor, ki teşhisi tam da
# bu zorlaştırmıştı.
TOKEN_HEADERS = {
    "User-Agent": "anthropic",
    "Accept": "application/json",
}

# Refresh istekleri için belgelenen üst sınır.
TOKEN_TIMEOUT_S = 30.0

# Token'ın bitmesine bu kadar kalınca tazele. Sıfır olsaydı her seferinde
# son ana kadar bekleyip arada bir 401 yerdik; çok büyük olsaydı gereksiz
# yere tazeleyip refresh token'ı boş yere döndürürdük (her rotasyon,
# Claude Code ile yarışmak için yeni bir fırsat demek).
REFRESH_MARGIN_S = 300

LOCK_TIMEOUT_S = 5.0
LOCK_STALE_S = 30.0

# Başarısız tazelemeden sonra ne kadar beklenecek. Bu olmadan widget, token
# dolmuşken HER yoklamada (5 dakikada bir) tazelemeye kalkıyor ve URL ×
# biçim matrisi yüzünden her seferinde altı istek atıyordu — saatte ~72
# istek. Rate limit'i tam olarak bu doldurdu; yani başarısızlığa verilen
# tepki, başarısızlığın sebebini büyütüyordu.
BACKOFF_S = {
    "rate_limited": 1800,     # 30 dk; zaten "yavaşla" diyorlar
    "unauthorized": 21600,    # 6 sa; /login gerekiyor, denemek çözmez
    "network": 600,           # 10 dk
}
MAX_BACKOFF_S = 21600

# Çalışan uç nokta/biçim kombinasyonu ve geri çekilme durumu burada tutulur.
# credentials.json'a YAZILMAZ: orası Claude Code'un dosyası, kendi
# durumumuzu oraya karıştırmak yanlış olurdu.
STATE_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.cache"),
    "claude-counter", "auth_state.json",
)

# `claude setup-token` ile üretilen uzun ömürlü (bir yıllık) token buraya
# yazılabilir. Ortam değişkeni yerine dosya: widget çift tıklamayla
# başlatılıyor ve o süreç, bir PowerShell oturumunda set edilmiş değişkeni
# görmez — kalıcı ortam değişkeni tanımlamak ise gereksiz zahmet.
TOKEN_FILE = os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.cache"),
    "claude-counter", "token.txt",
)


def read_token_file(path: str = TOKEN_FILE) -> str | None:
    """Token dosyasını okur. Yoksa/boşsa None.

    encoding="utf-8-sig": Notepad dosyayı BOM ile kaydedebiliyor ve o
    görünmez karakter token'ın başına yapışıp onu sessizce geçersiz kılardı
    — teşhis edilmesi çok can sıkıcı bir hata, çünkü dosyaya bakınca token
    gayet doğru görünür. "-sig" varsa BOM'u atar, yoksa hiçbir şey yapmaz.
    """
    try:
        with open(path, encoding="utf-8-sig") as f:
            token = f.read().strip()
        return token or None
    except OSError:
        return None


def prepare_token_file(path: str = TOKEN_FILE) -> str:
    """Token dosyasını (yoksa) 0600 izinle boş olarak yaratır, yolunu döner.

    Token'ı komut satırı argümanı olarak almanın yerine bu var: argüman
    olarak verilen bir sır, kabuk geçmişine ve ekrana yazılıyor. Kullanıcı
    token'ı doğrudan bu dosyaya yapıştırıyor, hiçbir yerde iz bırakmıyor.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        fd = os.open(path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
    return path


def save_token_file(token: str, path: str = TOKEN_FILE) -> bool:
    """Uzun ömürlü token'ı diske yazar. Bu bir SIR — dosya kullanıcıya özel."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        # Önce 0600 ile aç, sonra yaz: dosyayı yaratıp sonra chmod'lamak
        # arada kısa bir pencerede herkese okunur bırakırdı.
        fd = os.open(path, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(token.strip())
        return True
    except OSError:
        return False


class AuthError(Exception):
    """Kimlik alınamadı. kind, usage_client.UsageError.kind ile aynı sözlükten."""

    def __init__(self, kind: str, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retry_after = retry_after


# --- geri çekilme / öğrenilen uç nokta ---------------------------------

def load_state(path: str = STATE_PATH) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
        return state if isinstance(state, dict) else {}
    except Exception:
        return {}


def save_state(state: dict, path: str = STATE_PATH) -> bool:
    try:
        _write_atomic(path, state)
        return True
    except Exception:
        return False


def cooldown_left(state: dict, now: float | None = None) -> float:
    """Bir sonraki tazeleme denemesine kalan saniye. 0 ise deneyebiliriz."""
    now = now if now is not None else time.time()
    return max(0.0, float(state.get("retry_at") or 0) - now)


def note_failure(state: dict, kind: str, now: float | None = None) -> dict:
    """Başarısızlığı kaydeder ve geri çekilme süresini katlar.

    Katlama şart: aynı hata sürekli tekrar ediyorsa her seferinde aynı kısa
    aralıkla yeniden denemek, sunucuya "beni engelle" demenin uzun yolu.
    """
    now = now if now is not None else time.time()
    base = BACKOFF_S.get(kind, BACKOFF_S["network"])
    failures = int(state.get("failures") or 0) + 1
    delay = min(MAX_BACKOFF_S, base * (2 ** (failures - 1)))
    state = dict(state)
    state["failures"] = failures
    state["last_kind"] = kind
    state["retry_at"] = now + delay
    return state


def note_success(state: dict, url: str, encoding: str) -> dict:
    """Çalışan kombinasyonu hatırlar, geri çekilmeyi sıfırlar.

    Hatırlamak önemli: bir sonraki tazelemede altı kombinasyonu baştan
    denemek yerine doğrudan çalışanı kullanıyoruz — yani normal işleyişte
    tazeleme başına tek istek.
    """
    state = dict(state)
    state["endpoint"] = {"url": url, "encoding": encoding}
    state["failures"] = 0
    state.pop("retry_at", None)
    state.pop("last_kind", None)
    return state


# --- credentials.json okuma/yazma --------------------------------------

def read_credentials(path: str = CREDENTIALS_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    oauth = data.get("claudeAiOauth")
    if not isinstance(oauth, dict):
        raise AuthError("no_credentials", "No Claude session found")
    return oauth


def parse_expiry(oauth: dict, field: str = "expiresAt") -> datetime | None:
    """expiresAt → aware datetime. Saniye de milisaniye de kabul edilir.

    Claude Code bunu milisaniye olarak yazıyor ama biçim belgelenmiş değil.
    Eşik olarak yıl 3000'i alıyoruz: saniye cinsinden makul hiçbir zaman
    damgası oraya ulaşmıyor, milisaniye cinsinden her makul damga aşıyor.
    """
    raw = oauth.get(field)
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value > 32_503_680_000:  # ~3000-01-01, saniye cinsinden
        value /= 1000.0
    try:
        return datetime.fromtimestamp(value, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def seconds_left(oauth: dict, now: datetime | None = None) -> float | None:
    """Erişim token'ının ömründen kalan saniye. expiresAt yoksa None."""
    expiry = parse_expiry(oauth)
    if expiry is None:
        return None
    now = now or datetime.now(timezone.utc)
    return (expiry - now).total_seconds()


def needs_refresh(oauth: dict, margin_s: float = REFRESH_MARGIN_S,
                  now: datetime | None = None) -> bool:
    """Tazeleme gerekiyor mu?

    expiresAt okunamıyorsa tazelemiyoruz: elimizdeki token'ı deneyip 401
    almak, ne zaman dolduğunu bilmediğimiz bir token için her seferinde
    gereksiz bir rotasyon tetiklemekten iyi.
    """
    if not oauth.get("accessToken"):
        return True
    left = seconds_left(oauth, now)
    if left is None:
        return False
    return left < margin_s


def refresh_token_dead(oauth: dict, now: datetime | None = None) -> bool:
    """Refresh token'ın KENDİSİ dolmuş mu?

    Claude Code dosyaya refreshTokenExpiresAt diye ayrı bir alan yazıyor.
    Dolmuşsa tazeleme hiçbir koşulda çalışmaz; ağa çıkmak yalnızca bir istek
    daha harcayıp aynı cevabı almak olur. Bunu önden bilmek hem rate limit'i
    korur hem kullanıcıya doğru talimatı verir: sorun geçici değil, Claude
    Code'da `/login` gerekiyor.

    Alan yoksa False: bilmediğimiz bir şeye dayanıp tazelemeyi engellemeyiz.
    """
    expiry = parse_expiry(oauth, "refreshTokenExpiresAt")
    if expiry is None:
        return False
    return expiry <= (now or datetime.now(timezone.utc))


def _write_atomic(path: str, payload: dict) -> None:
    """Aynı dizine geçici dosya yazıp os.replace ile yerine koyar.

    Doğrudan üstüne yazmak, süreç tam o anda ölürse yarım bir
    .credentials.json bırakır — yani hem bizi hem Claude Code'u kilitler.
    os.replace aynı dosya sistemi içinde atomik.
    """
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def save_credentials(oauth: dict, path: str = CREDENTIALS_PATH) -> None:
    """Yeni token'ları dosyaya işler. Diğer anahtarlar korunur.

    Dosyanın tamamını değil yalnızca claudeAiOauth bloğunu güncelliyoruz:
    Claude Code oraya bilmediğimiz başka alanlar koyabilir ve onları silmek
    sessizce bir şeyler bozardı.
    """
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    existing = data.get("claudeAiOauth")
    merged = dict(existing) if isinstance(existing, dict) else {}
    merged.update(oauth)
    data["claudeAiOauth"] = merged
    _write_atomic(path, data)


class _FileLock:
    """Kaba ama yeterli kilit: O_EXCL ile bir .lock dosyası.

    Claude Code bu kilidi bilmiyor, dolayısıyla onunla olan yarışı tamamen
    çözmüyor — çözdüğü şey, widget'ın kendi örneklerinin (ör. kullanıcı iki
    kez başlatırsa) aynı anda tazeleyip birbirinin refresh token'ını
    geçersiz kılması.
    """

    def __init__(self, path: str, timeout: float = LOCK_TIMEOUT_S):
        self.path = path + ".lock"
        self.timeout = timeout
        self.fd = None

    def __enter__(self):
        deadline = time.monotonic() + self.timeout
        while True:
            # Sahibi çökmüş bayat bir kilit sonsuza kadar bloklamamalı.
            try:
                age = time.time() - os.path.getmtime(self.path)
                if age > LOCK_STALE_S:
                    os.unlink(self.path)
            except OSError:
                pass
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                return self
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise AuthError("locked", "Token busy — retrying")
                time.sleep(0.05)

    def __exit__(self, *exc):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        try:
            os.unlink(self.path)
        except OSError:
            pass
        return False


# --- tazeleme ----------------------------------------------------------

def _post_token(url: str, fields: dict, encoding: str = "json",
                timeout: float = TOKEN_TIMEOUT_S) -> dict:
    if encoding == "json":
        body = json.dumps(fields).encode()
        content_type = "application/json"
    else:
        body = urllib.parse.urlencode(fields).encode()
        content_type = "application/x-www-form-urlencoded"
    headers = dict(TOKEN_HEADERS)
    headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def _retry_after(error) -> float | None:
    """429 yanıtındaki Retry-After başlığı, varsa saniye cinsinden."""
    try:
        value = error.headers.get("Retry-After")
        return max(0.0, float(int(str(value).strip())))
    except Exception:
        return None


def _is_dead_token(body: str) -> bool:
    """Sunucunun cevabı "bu refresh token gerçekten geçersiz" mi diyor?

    Sırf HTTP 400'e bakıp pes edemeyiz: yanlış gövde biçimiyle yapılan bir
    istek de 400 döndürür ve o durumda pes etmek, aslında çalışabilecek bir
    kombinasyonu hiç denememek demek olurdu. invalid_grant ise OAuth'un
    "bu token ölü" demek için kullandığı standart koddur — asıl durmamız
    gereken yer orası.
    """
    lowered = (body or "").lower()
    return "invalid_grant" in lowered or "invalid_request_token" in lowered


def attempt_order(urls=TOKEN_URLS, encodings=ENCODINGS, preferred=None):
    """(url, biçim) denemelerinin sırası; daha önce çalışan kombinasyon başa.

    Öğrenilen kombinasyon başa alınmazsa her tazeleme yine matrisin başından
    başlar ve çalışan kombinasyon listenin sonundaysa her seferinde boşuna
    beş fazladan istek atılır.
    """
    combos = [(u, e) for u in urls for e in encodings]
    if preferred:
        key = (preferred.get("url"), preferred.get("encoding"))
        if key in combos:
            combos.remove(key)
            combos.insert(0, key)
    return combos


def refresh_tokens(refresh_token: str, client_id: str = CLIENT_ID,
                   urls=TOKEN_URLS, encodings=ENCODINGS, poster=_post_token,
                   log=None, preferred=None) -> dict:
    """refresh_token'ı bozdurup yeni token seti alır.

    URL × gövde biçimi kombinasyonlarını sırayla dener. Bu güvenli: başarısız
    bir istek refresh token'ı TÜKETMEZ, yalnızca başarılı olan tüketir — o
    yüzden ilk başarıda hemen duruyoruz.

    log: verilirse her denemenin sonucu (sırsız) buraya eklenir. Teşhis
    betiği bunu basıyor; "network hatası" gibi tek satırlık bir özet, hangi
    URL'in hangi biçimde ne döndürdüğünü sakladığı için teşhisi imkânsız
    kılıyordu.

    Dönen sözlük credentials.json'daki alan adlarına çevrilmiş hâlde:
    accessToken / refreshToken / expiresAt.
    """
    fields = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": client_id,
    }

    def note(url, encoding, outcome):
        if log is not None:
            log.append({"url": url, "encoding": encoding, "outcome": outcome})

    for url, encoding in attempt_order(urls, encodings, preferred):
        try:
            payload = poster(url, fields, encoding)
        except urllib.error.HTTPError as e:
            try:
                body = e.read().decode("utf-8", "replace")[:200]
            except Exception:
                body = ""
            note(url, encoding, f"HTTP {e.code} {body}".strip())
            if e.code == 429:
                # Rate limit hesap/IP seviyesinde. Kalan kombinasyonları
                # denemek aynı duvara beş kez daha çarpmak ve limiti daha da
                # doldurmak demek — başarısızlığa verilen tepkinin
                # başarısızlığın sebebini büyüttüğü yer tam olarak burasıydı.
                raise AuthError("rate_limited", "Rate limited — waiting",
                                retry_after=_retry_after(e))
            if _is_dead_token(body):
                raise AuthError("unauthorized",
                                "Session expired — please log in")
            continue
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            note(url, encoding, f"{type(e).__name__}: {e}"[:200])
            continue

        access = payload.get("access_token")
        if not access:
            note(url, encoding,
                 f"200 ama access_token yok (alanlar: {sorted(payload)})")
            continue

        note(url, encoding, "BAŞARILI")
        result = {"accessToken": access, "_endpoint": {"url": url,
                                                       "encoding": encoding}}
        # Rotasyon: sunucu yeni bir refresh token verdiyse ARTIK GEÇERLİ
        # OLAN odur, eskisi iptal edilmiştir. Vermediyse eskisi geçerli.
        if payload.get("refresh_token"):
            result["refreshToken"] = payload["refresh_token"]
        expires_in = payload.get("expires_in")
        if expires_in:
            try:
                result["expiresAt"] = int(
                    (time.time() + float(expires_in)) * 1000)
            except (TypeError, ValueError):
                pass
        return result

    raise AuthError("network", "Could not refresh session")


# --- dışarıya açık tek fonksiyon ---------------------------------------

def get_access_token(path: str = CREDENTIALS_PATH,
                     allow_refresh: bool = True,
                     state_path: str | None = None) -> str:
    """Kullanılabilir bir erişim token'ı. Hiçbir sır loglanmaz.

    Sıra:
      1. CLAUDE_COUNTER_TOKEN ortam değişkeni — kaçış valfi.
      2. token.txt — `claude setup-token` ile üretilen bir yıllık token.
         Varsa bütün tazeleme makinesi devre dışı kalır: ne rotasyon, ne
         Claude Code ile yarış, ne de token ucunun bot koruması. Anthropic'in
         bu iş için belgelediği yol bu.
      3. .credentials.json'daki token, hâlâ tazeyse.
      4. Tazelenmiş token (ve dosyaya geri yazılır).
    """
    # STATE_PATH ve TOKEN_FILE bilerek çağrı anında çözülüyor, varsayılan
    # argümana bırakılmıyor: varsayılanlar tanım anında bağlanır, yani modül
    # değişkenini sonradan değiştirmek (testler, farklı bir kurulum) etkisiz
    # kalırdı — sessizce yanlış dosyaya bakan bir kod.
    if state_path is None:
        state_path = STATE_PATH

    manual = os.environ.get("CLAUDE_COUNTER_TOKEN")
    if manual:
        return manual.strip()

    # TOKEN_FILE bilerek çağrı anında okunuyor (varsayılan argümana
    # bırakılmıyor): varsayılanlar tanım anında bağlanır ve modül
    # değişkenini sonradan değiştirmek etkisiz kalırdı.
    long_lived = read_token_file(TOKEN_FILE)
    if long_lived:
        return long_lived

    try:
        oauth = read_credentials(path)
    except AuthError:
        raise
    except (OSError, ValueError) as e:
        raise AuthError("no_credentials", "No Claude session found") from e

    if not needs_refresh(oauth):
        return oauth["accessToken"]

    if not allow_refresh:
        token = oauth.get("accessToken")
        if token:
            return token
        raise AuthError("unauthorized", "Session expired — please log in")

    refresh_token = oauth.get("refreshToken")
    if not refresh_token:
        raise AuthError("unauthorized", "Session expired — please log in")

    if refresh_token_dead(oauth):
        # Ağa hiç çıkmıyoruz: cevabı zaten biliyoruz.
        raise AuthError("unauthorized", "Login required — run /login in Claude Code")

    # Geri çekilme kontrolü. Bu olmadan widget, token dolmuş hâldeyken her
    # yoklamada (5 dk) tazelemeyi yeniden deniyordu; başarısız her deneme de
    # rate limit'i biraz daha dolduruyordu.
    state = load_state(state_path)
    left = cooldown_left(state)
    if left > 0:
        kind = state.get("last_kind") or "network"
        raise AuthError(kind, _cooldown_message(kind, left), retry_after=left)

    with _FileLock(path):
        # Kilidi beklerken Claude Code bizden önce tazelemiş olabilir.
        # Dosyayı yeniden okumak, gereksiz bir rotasyondan ve onunla
        # gelen yarıştan kurtarıyor — yarışı daraltan asıl şey bu kontrol.
        try:
            fresh = read_credentials(path)
        except Exception:
            fresh = oauth
        if not needs_refresh(fresh):
            return fresh["accessToken"]

        try:
            new_tokens = refresh_tokens(fresh.get("refreshToken") or refresh_token,
                                        preferred=state.get("endpoint"))
        except AuthError as e:
            save_state(note_failure(state, e.kind), state_path)
            raise

        endpoint = new_tokens.pop("_endpoint", None)
        save_credentials(new_tokens, path)
        if endpoint:
            save_state(note_success(state, **endpoint), state_path)
        return new_tokens["accessToken"]


def _cooldown_message(kind: str, seconds_left: float) -> str:
    """Bekleme mesajı, gerçek bir başarısızlıktan AYIRT EDİLEBİLİR olmalı.

    İlk sürümde geri çekilme sırasında da "Could not refresh session"
    yazıyordu — yani hiç denenmemiş bir bekleme, az önce denenip patlamış
    bir istekle birebir aynı görünüyordu ve teşhis edilemiyordu.
    """
    if kind == "unauthorized":
        return "Login required — run /login in Claude Code"
    mins = max(1, int(seconds_left / 60))
    if kind == "rate_limited":
        return f"Rate limited — retrying in {mins}m"
    return f"Refresh failed — retrying in {mins}m"
