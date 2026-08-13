# Claude Counter

Claude aboneliğinizin ne kadarını kullandığınızı gösteren, her zaman üstte
duran küçük bir Windows masaüstü widget'ı: 5 saatlik ve haftalık dilim, her
biri için renkli bir çubuk, canlı geri sayım ve sıfırlanmanın yerel saati.

*English: [README.md](README.md)*

> ## ⚠️ Bu dal geliştirme aşamasında
>
> Şu an **`qt`** dalındasınız: widget arayüzünün **PySide6 (Qt)** ile yeniden
> yazılmış hâli. Çalışıyor ama bitmedi ve kararlı sürüm değil. Kararlı sürüm
> için [`main`](https://github.com/Emir-pek/claude-counter/tree/main) dalına
> geçin.
>
> **Widget şu anda yalnızca Claude Code üzerinden oturum açabiliyor.** Claude
> Code'un yazdığı oturum dosyasını okuyor ve o oturumu taze tutan şey de yine
> Claude Code'un kendisi. Pratikte şu demek: birkaç saattir Claude Code
> kullanmadıysanız oturum eskir ve siz Claude Code'u tekrar açana kadar widget
> güncellenmeyi durdurur.
>
> **Bu, ölçtüğü şeyin değil, oturum açma biçiminin sınırı.** 5 saatlik ve
> haftalık limitler aboneliğinize ait, dolayısıyla gösterilen rakamlar zaten
> her şeyi kapsıyor: Claude Code, tarayıcıdaki claude.ai, masaüstü uygulaması,
> Cowork ve IDE eklentileri.
>
> **Planlanan:** Claude Code'a bağlı olmadan oturum açabilmek; böylece yalnızca
> masaüstü uygulamasını ya da web'i kullananlarda da çalışsın. Bu çalışma
> başladı ([`auth.py`](auth.py)) ama **askıya alındı ve doğrulanmadı** — bkz.
> [Deneysel: bağımsız oturum açma](#deneysel-bağımsız-oturum-açma).

![Claude Counter](docs/screenshot.png)

## Gereksinimler

- Windows
- [Python 3.10+](https://www.python.org/downloads/) (3.11.9 ile test edildi) —
  kurulumda **"Add python.exe to PATH"** kutusunu işaretleyin
- Kurulu ve giriş yapılmış [Claude Code](https://claude.com/claude-code) —
  widget onun oturumunu okur

> **İhtiyaç duyduğu şeyle gösterdiği şey aynı değil.**
>
> *Oturumu* Claude Code'un oturum dosyasından alır; bu yüzden Claude Code'un
> kurulu ve giriş yapılmış olması gerekir. Claude'u yalnızca web'de
> kullanıyorsanız okuyacağı bir oturum dosyası olmaz ve widget başlayamaz.
>
> *Gösterdiği* şey ise hesabınızın tamamıdır. 5 saatlik ve haftalık limitler
> tek bir uygulamaya değil aboneliğinize aittir; dolayısıyla yaptığınız her
> şey aynı çubuklara yazılır: terminaldeki Claude Code, VS Code ve JetBrains
> eklentileri, tarayıcıdaki claude.ai, masaüstü uygulaması ve Cowork.
> Bunların herhangi birindeki kullanım yüzdeleri hareket ettirir — Claude Code
> kapalıyken bile.

## Bu dalda iki sürüm var

| | Kararlı (Tk) | Yeni (Qt) |
| --- | --- | --- |
| Başlatıcı | `baslat.bat` | `qt_baslat.bat` |
| Giriş noktası | `main.py` | `qt_main.py` |
| Arayüz kütüphanesi | CustomTkinter | PySide6 |
| Durum | Çalışıyor, değişmedi | **Geliştirme aşamasında** |

Tk sürümüne dokunulmadı, ikisini yan yana çalıştırıp karşılaştırabilirsiniz.
Qt'ye geçişin sebebi hover animasyonunun Tk'de takılmasıydı: her kare gerçek
bir Win32 pencere boyutlandırması yapıyordu, yani kare başına tam bir yerleşim
hesabı ve bir `SetWindowRgn` çağrısı (her biri ~15 ms sabit gider). Qt sürümü
pencereyi sabit boyutta tutup yalnızca çizdiği şeyi animasyonluyor; kare
maliyeti tek bir `QPainter` redraw'ına iniyor.

## Kurulum ve çalıştırma

**Qt sürümü (geliştirme aşamasında):** **`qt_baslat.bat`** dosyasına çift
tıklayın. İlk çalıştırma yerel bir `.venv-qt` kurup PySide6'yı indirir; büyük
bir paket olduğu için birkaç dakika sürebilir. Sonraki açılışlar anında.

**Kararlı Tk sürümü:**

1. Kodu indirin: **Code → Download ZIP**, sonra arşivi çıkarın (ya da
   `git clone` yapın).
2. **`baslat.bat`** dosyasına çift tıklayın.
3. İlk çalıştırma yerel bir `.venv` kurup customtkinter'ı indirir. Birkaç
   saniye sürer ve yalnızca bir kez olur — sonraki açılışlar anında.

Widget normal bir pencere değil; ekranın bir köşesine (varsayılan olarak sağ
alt, görev çubuğunun hemen üstünde) yerleşen küçük, çerçevesiz bir karttır.
Boştayken yalnızca iki çubuğu ve yüzdelerini gösteren küçük, yarı saydam bir
hap biçimine küçülür, böylece gözden uzak durur. Üzerine gelindiğinde
etiketler, yenile/kapat düğmeleri ve her pencere için bir sonraki
sıfırlanmaya geri sayımla birlikte genişler; imleç çekildiğinde tekrar küçülür.

Widget 5 dakikada bir kendini yeniler; **↻** düğmesi (yalnızca genişkenken
görünür) elle yeniler. Geri sayımlar saniyede bir kendi kendine işler,
yalnızca yüzdeler bir sonraki sorguyu bekler.

Kartın başlık çubuğu, görev çubuğu simgesi ya da Alt-F4'ü yok — **✕**'e
tıklamak uygulamadan **çıkmaz**, kartı yalnızca aynı köşede kalan küçük bir
"yeniden aç" sekmesine gizler. Kartı geri getirmek için o sekmeye sol
tıklayın. **Gerçekten çıkmak için** sekmeye sağ tıklayıp açılan menüden
**Çıkış**'ı seçin.

Windows açılışında kendiliğinden başlaması için `Win+R` → `shell:startup`
yazın ve açılan klasöre `baslat.bat` kısayolunu koyun.

## Verilerinizle ne yapıyor

Bu program Claude oturum token'ınızı okuyor; çalıştırmadan önce ne yaptığını
tam olarak bilmelisiniz:

- Token'ı `~/.claude/.credentials.json` içindeki `claudeAiOauth.accessToken`
  alanından **her sorguda yeniden** okur. Hiçbir yere kopyalamaz, saklamaz,
  loglamaz.
- Yaptığı tek ağ çağrısı `GET https://api.anthropic.com/api/oauth/usage`.
  Başka hiçbir sunucuya bağlanmaz, telemetri göndermez. Kodu görün:
  [`usage_client.py`](usage_client.py) — 100 satırdan kısa.
- **Bu endpoint dokümante değildir.** Claude Code'un kendi kullandığı özel bir
  uçtur. Anthropic haber vermeden değiştirebilir veya kaldırabilir; o zaman
  widget veri gösteremez.
- **Ücretli API değildir.** İstek model çalıştırmaz, token tüketmez; hiçbir
  ücrete tabi değildir ve faturaya yansımaz. 5 saatlik veya haftalık limitinizi
  de tüketmez, yalnızca raporlar.
- 5 dakikada bir sorgular — saatte 12 istek. Endpoint yine de HTTP 429 (çok
  fazla istek) dönerse widget üstel olarak geri çekilir (30 dakikaya kadar),
  sunucu `Retry-After` başlığı gönderdiyse ona uyar ve ilk başarılı sorguda
  normal aralığına döner. Bu sırada satırlar son geçerli veriyi göstermeye
  devam eder; durum yazısı kırmızı değil amber olur, çünkü bu durum kendi
  kendine geçer.

## Deneysel: bağımsız oturum açma

`auth.py` ve `usage_cache.py`, bu dosyanın başında anlatılan Claude Code
bağımlılığını kaldırmak için yapılmış yarım kalmış bir çalışma. **Henüz
güvenmeyin.**

Fikir şu: `~/.claude/.credentials.json` içinde erişim token'ının yanında bir de
refresh token var, yani widget Claude Code'u beklemek yerine kendi oturumunu
yenileyebilir. `auth.py` bunu yapıyor — yalnızca token gerçekten dolmak
üzereyken yeniliyor, öncesinde dosyayı yeniden okuyup Claude Code'un öne geçip
geçmediğine bakıyor, kilit tutuyor, atomik yazıyor, çalışan uç noktayı
hatırlıyor ve başarısızlıktan sonra geri çekiliyor.

**Doğrulanmayan şey:** OAuth token uç noktası bu istemciden gelen her yenileme
denemesine HTTP 429 dönüyor ve saatlerce beklendikten sonra da dönmeye devam
ediyor — aynı makinede kullanım uç noktası sorunsuz çalışırken. Yani yenileme
yolu uçtan uca bir kez bile başarılı olmadı. Bu bir rate limit değil, uç nokta
düzeyinde bot koruması olabilir; test edilmedi.

**Elenen yol:** `claude setup-token` ile üretilen uzun ömürlü token kullanım
uç noktasında HTTP 403 dönüyor. Anthropic'in dokümanı bu token'ın "yalnızca
model istekleri yapabileceğini" söylüyor ve kullanım okumak model isteği değil.

Bu kod Claude Code oturumunuza dokunduğu için iki güvenlik notu:

- Refresh token'lar kullanıldıkça döner; başarılı bir yenilemenin sonucu
  dosyaya geri **yazılmak zorunda**, yoksa Claude Code'un kendi oturumu bozulur.
  `auth.py` geri yazıyor.
- Claude Code aynı anda çalışıyorsa iki süreç birden yenilemeye kalkabilir. Bu
  daraltıldı ama tamamen kapatılamadı; en kötü ihtimalle bir kez `/login`.

`tools/auth_probe.py` bunların hepsini hiçbir şeye dokunmadan raporluyor
(`--offline` ile hiç ağ isteği bile yapmıyor).

## Geliştirme

```
py -3 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest
```

Başlatıcı olmadan kaynaktan çalıştırma: `pythonw main.py` (Tk) ya da
`pythonw qt_main.py` (Qt; `pip install -r requirements-qt.txt` gerekir).

Qt'ye özgü dosyalar: `qt_main.py` poller'ı ve çekim thread'ini karta bağlar,
`qt_app.py` arayüzün tamamıdır — sabit boyutlu tek bir şeffaf pencere, tamamen
`QPainter` ile çizilir, çocuk widget yoktur — ve `qt_geometry.py` onun saf
yerleşim matematiğini tutar (pencere dikdörtgeni, kartın içindeki dikdörtgeni,
yumuşatma ve nabız eğrileri); pencere açmadan test edilebilir.
`CLAUDE_COUNTER_DEBUG=1` ile her animasyonun kaç kare ürettiğini ve bunların
kaçının gerçekten ekrana çıktığını yazdırabilirsiniz.

Dosya düzeni: `main.py` parçaları birbirine bağlar, `scheduling.py` bir sonraki
sorgunun ne zaman yapılacağına karar verir (aralık, geri çekilme, aynı anda tek
istek), `app.py` CustomTkinter kartı (pencere kurulumu, köşeye yerleşme,
hover ile genişleme/daralma, durum noktası/halkası), `usage_client.py` veri
çekme ve ayrıştırma, `formatting.py` geri sayım ve renk kuralları,
`win_theme.py` Windows'a özgü yardımcılar (yuvarlak pencere bölgesi, çalışma
alanı dikdörtgeni, DWM başlık çubuğu rengi — kartın artık nativ başlık çubuğu
olmadığından kullanılmıyor, ama hâlâ genel amaçlı ve kendi testleriyle
kaplı olduğundan duruyor), `card_geometry.py` köşeye yerleşme ve hover
animasyonlarının arkasındaki saf matematik. `crab_overlay.py` widget'ın önceki
bir sürümünde yer almış süs amaçlı pixel-art yengeç; hâlâ çalışıyor ve hâlâ
test ediliyor, ama `main.py` artık onu kurmuyor, yani bugünkü çalışan
uygulamanın bir parçası değil.

Pencere simgesi elle çizilmedi, üretiliyor: `python -m tools.gen_icon`
komutu `assets/claude_counter.ico` dosyasını yalnızca standart kütüphaneyle
yeniden yazar.

## Sorun giderme

| Sorun | Çözüm |
| --- | --- |
| "Python was not found" | Python 3.10+ kurun, "Add python.exe to PATH" işaretli olsun |
| `Claude oturumu bulunamadı` | Önce Claude Code ile giriş yapın |
| `Oturum doldu` | Oturumunuz bitmiş — Claude Code ile tekrar giriş yapın |
| `Bağlantı yok` | İnternet bağlantısı yok |
| Güncellemeden sonra bozuldu | `.venv` klasörünü silin, `baslat.bat`'a tekrar çift tıklayın |

## Lisans

MIT — bkz. [LICENSE](LICENSE).
