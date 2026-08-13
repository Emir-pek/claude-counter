"""Qt kartının saf yerleşim matematiği.

card_geometry.py ile aynı sözleşme: PySide6 import etmez, hiçbir GUI nesnesi
almaz/döndürmez — hepsi sayı. Böylece pencere açmadan doğrudan test edilebilir.

Buradaki modelin Tk sürümünden temel farkı: KONAK PENCERE SABİTTİR.

Tk sürümünde animasyon gerçek bir Win32 pencere resize'ıydı; her kare
geometry() + update_idletasks() + SetWindowRgn + ikinci bir pencerenin
taşınması demekti ve kare başına ~15ms sabit gider getiriyordu. Burada
pencere hep en büyük hâlinde (genişletilmiş kart + noktanın taştığı pay)
duruyor, hiç boyutlanmıyor; animasyon yalnızca kartın PENCERE İÇİNDEKİ
lokal dikdörtgenini değiştiriyor. Kare başına maliyet tek bir QPainter
redraw'ına iniyor.
"""
from __future__ import annotations

from card_geometry import corner_position

# Noktanın/halkanın/parlamanın kartın sağ-üst köşesinden dışarı taştığı pay.
# En büyük kritik halka yarıçapı RING_SIZE/2*1.7 ≈ 11.9px; 16 hem buna hem
# de parlama halosuna yer bırakıyor. SCREEN_MARGIN ile aynı tutulduğunda
# pencerenin dış kenarı tam olarak çalışma alanının kenarına oturur.
OVERFLOW = 16


def window_rect(work_rect, max_card_size, corner: str, margin: int,
                overflow: int = OVERFLOW):
    """Sabit boyutlu şeffaf konak pencerenin ekran dikdörtgeni.

    work_rect: (x, y, genişlik, yükseklik) — görev çubuğu hariç çalışma alanı.
    max_card_size: (genişlik, yükseklik) — kartın EN BÜYÜK hâli. Pencere hep
        bu boyuta göre kurulur; kart küçüldüğünde pencere değil, yalnızca
        kartın içerideki lokal dikdörtgeni küçülür.

    Pay her zaman ÜSTE ve SAĞA ekleniyor, CORNER ne olursa olsun: durum
    noktası tasarımda her zaman kartın sağ-üst köşesinde oturuyor, kartın
    ekranın hangi köşesinde durduğundan bağımsız olarak.
    """
    w, h = max_card_size
    x, y = corner_position(work_rect, (w, h), corner, margin)
    return (int(x), int(y - overflow), int(w + overflow), int(h + overflow))


def max_card_box(max_card_size, overflow: int = OVERFLOW):
    """Kartın en büyük hâlinin pencere-içi (lokal) dikdörtgeni.

    window_rect üstte/sağda pay bıraktığı için kartın kutusu pencerenin sol
    kenarında ve `overflow` kadar aşağıda başlar.
    """
    w, h = max_card_size
    return (0, int(overflow), int(w), int(h))


def card_local_rect(box, size, corner: str):
    """Kartın o anki lokal dikdörtgeni: (x, y, genişlik, yükseklik).

    Kart, büyüyüp küçülürken EKRANDAKİ köşesini sabit tutmalı — yoksa
    genişleme sırasında kart ekran köşesinden kayar. corner_position ekran
    düzleminde neyi yapıyorsa bu da kutu düzleminde aynısını yapıyor:
    kart, CORNER'ın işaret ettiği köşeye yapışık kalır, karşı kenarları
    içeri doğru büyür.
    """
    bx, by, bw, bh = box
    w, h = size
    x = bx + bw - w if "right" in corner else bx
    y = by + bh - h if "bottom" in corner else by
    return (int(x), int(y), int(w), int(h))


def dot_center(card_rect):
    """Durum noktasının pencere-içi merkezi: kartın sağ-üst köşesi.

    Tk sürümündeki dot_overlay_center ile aynı gerekçe (bkz. oradaki uzun
    not): merkez tam köşe noktasında durduğunda, kartın yuvarlatılmış
    silüeti oraya hiçbir zaman ulaşmadığı için nokta CARD_RADIUS'un tam
    değerini bilmeye gerek kalmadan silüetin dışında kalır. Fark şu:
    orada bu, ayrı bir pencerenin ekran koordinatını hesaplamak demekti;
    burada aynı pencerenin içinde bir noktadan ibaret.
    """
    x, y, w, _h = card_rect
    return (float(x + w), float(y))


def lerp(start: float, end: float, t: float) -> float:
    """Düz doğrusal karışım. Yumuşatma BURADA yapılmaz.

    card_geometry.interpolate kendi içinde ease_out_cubic uyguluyordu,
    çünkü orada `t` tween adım sayacıydı. Qt'de yumuşatmayı QEasingCurve
    üstleniyor ve bize zaten yumuşatılmış bir ilerleme değeri geliyor —
    üstüne bir kez daha ease uygulamak eğriyi iki kez bükerdi.
    """
    return start + (end - start) * t


def fit_threshold(idle_top: float, expanded_top: float, stack_below: float,
                  idle_h: float, expanded_h: float, safety: float = 0.03) -> float:
    """İçerik yığınının karta sığmaya başladığı en küçük genişleme oranı.

    Sorun şu: kartın YÜKSEKLİĞİ ile içindeki elemanların KONUMLARI aynı `e`
    ile ilerliyor ama farklı hızlarda. Genişletilmiş yığın (satır → geri
    sayım → durum satırı) tam olarak `expanded_h`'e göre tasarlandığından
    ancak e=1'de tam sığıyor; e<1'de yığının alt ucu kartın alt kenarını
    aşabiliyor. Bu eşik, aşmanın bittiği noktayı sabitlerden TÜREtiyor —
    elle yazılmış bir sayı, biri padding'i değiştirdiği anda sessizce
    yanlış olurdu.

    Çözülen eşitsizlik (üst konum ve yükseklik e ile doğrusal):
        idle_top + (expanded_top - idle_top)·e + stack_below
            <= idle_h + (expanded_h - idle_h)·e
    """
    numerator = idle_top + stack_below - idle_h
    denominator = (expanded_h - idle_h) - (expanded_top - idle_top)
    if denominator <= 0:
        # Yükseklik, yığının aşağı kaymasından daha hızlı büyümüyor: ya
        # baştan sığıyor ya da hiç sığmıyor.
        return 0.0 if numerator <= 0 else 1.0
    return min(1.0, max(0.0, numerator / denominator + safety))


def content_alpha(expansion: float, fade_start: float = 0.35) -> float:
    """Genişletilmiş içeriğin opaklığı: kart büyümeye başladıktan SONRA belirir.

    Doğrudan `expansion`'ı opaklık olarak kullanmak (ilk hâli buydu) hareketi
    bir büyüme değil bir takas gibi gösteriyor: kutu ve içerik aynı anda
    değişince göz ikisini tek bir "yeni görünüm" olarak okuyor. CSS'te bunun
    standart çözümü stagger — önce kutu, sonra içerik. `fade_start`'a kadar
    tamamen saydam, oradan 1.0'a doğrusal.
    """
    # Tam genişlemede içerik HER ZAMAN görünür. Bu kontrol başta olmalı:
    # fit_threshold "yığın hiç sığmıyor" durumunda 1.0 dönebiliyor ve
    # `expansion <= fade_start` önce gelseydi o durumda içerik kart tamamen
    # açıkken bile hiç çizilmezdi — sessizce boş bir kart.
    if expansion >= 1.0:
        return 1.0
    if expansion <= fade_start:
        return 0.0
    return min(1.0, (expansion - fade_start) / (1.0 - fade_start))


def ring_pulse(elapsed_ms: float, period_ms: float = 1800.0) -> tuple[float, float]:
    """CSS pulseRing'in birebir karşılığı: (ölçek, opaklık).

    CSS: 0% scale .9 opacity .9 -> 70% scale 1.7 opacity 0 -> 100% opacity 0.

    card_geometry.ring_phase bunu (ölçek, görünür mü) şeklinde ikili bir
    açık/kapalı olarak yaklaşıklamak zorundaydı, çünkü Tk canvas'ında
    kesirli opaklık yok — halka büyüyor, sonra bir anda kayboluyordu.
    QPainter'da setOpacity var, o yüzden burada gerçek sönümlemeyi
    döndürüyoruz ve animasyon orijinal tasarımdaki gibi yumuşak bitiyor.
    """
    phase = (elapsed_ms % period_ms) / period_ms
    grow_end = 0.70
    if phase >= grow_end:
        return (1.7, 0.0)
    t = phase / grow_end
    return (0.9 + (1.7 - 0.9) * t, 0.9 * (1.0 - t))


def glow_pulse(elapsed_ms: float, period_ms: float = 1800.0) -> float:
    """CSS pulseGlow: 0..1 nabız yoğunluğu, %50'de tepe."""
    phase = (elapsed_ms % period_ms) / period_ms
    return 1.0 - abs(phase - 0.5) * 2.0
