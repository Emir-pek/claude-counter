"""Köşe widget'ının PySide6 sürümü: tek şeffaf pencere, tamamen QPainter ile çizilir.

Tk sürümüyle (app.py) arasındaki üç yapısal fark:

1. TEK PENCERE. Orada kart, durum noktası ve reopen sekmesi üç ayrı
   Toplevel'di; nokta ayrıydı çünkü kartın penceresi SetWindowRgn ile
   yuvarlak bir bölgeye kırpılıyordu ve bir çocuk widget bu kırpmanın
   dışına asla taşamaz. Qt'de kartın yuvarlak köşesi bir pencere bölgesi
   değil, sadece bir çizim yolu (QPainterPath) — dolayısıyla noktanın
   köşeden taşması için ayrı pencereye gerek yok, bütün kırpma gerekçesi
   ortadan kalkıyor. DotOverlay ve onun sync() mekanizması tamamen silindi.

2. PENCERE HİÇ BOYUTLANMIYOR. Sabit, en büyük hâlinde. Genişleme animasyonu
   yalnızca `_expansion` (0..1) değerini değiştiriyor; kare başına iş bir
   QPainter redraw'ı. Tk'de her kare gerçek bir Win32 resize + layout +
   SetWindowRgn + ikinci pencere taşıması demekti (ölçülen: kare başına
   ~15ms sabit gider, 40ms hedeflenen tween gerçekte ~150ms sürüyordu).

3. WIDGET YOK, ÇİZİM VAR. CTkFrame/CTkLabel/CTkProgressBar yerine her şey
   paintEvent içinde çiziliyor. Kart büyürken yeniden hesaplanacak bir
   layout ağacı olmadığı için animasyon serbest kalıyor; ayrıca yuvarlak
   köşeler ve nabız halkası antialiasing'li çiziliyor (SetWindowRgn'in
   tırtıklı kenarı ve Tk canvas'ının kesirli opaklık yokluğu gitti).
"""
from __future__ import annotations

import os
import sys
import time
import traceback

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QAction, QColor, QCursor, QFont, QFontMetricsF, QIcon,
                           QPainter, QPainterPath, QPen)
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from card_geometry import corner_position
from formatting import (GREEN, RED, YELLOW, color_for, format_countdown,
                        format_reset_time, worst_color)
from qt_geometry import (card_local_rect, content_alpha, dot_center, fit_threshold,
                         glow_pulse, lerp, max_card_box, ring_pulse, window_rect)
from usage_cache import format_age
from usage_client import UsageData, UsageError

from datetime import datetime, timezone

# Renkler app.py'dekiyle bilerek aynı ve bilerek kopya: app.py modül
# seviyesinde customtkinter import ediyor, oradan import etmek Qt sürümünü
# hâlâ CTk kurulu olmaya mecbur bırakırdı. İki sürümden biri silindiğinde
# bu kopya da tek nüshaya döner.
COLORS = {
    "window": "#1F1E1D",
    "surface": "#262624",
    "border": "#3D3D3A",
    "text_primary": "#FAF9F5",
    "text_secondary": "#B0AEA5",
    "accent": "#D97757",
    "accent_hover": "#C25F42",
    "bar_safe": "#788C5D",
    "bar_mid": "#D4A27F",
    "bar_critical": "#BF4D3B",
    "bar_track": "#3D3D3A",
}

# Eşik mantığının tek sahibi hâlâ formatting.color_for.
_BAR_COLOR = {
    GREEN: COLORS["bar_safe"],
    YELLOW: COLORS["bar_mid"],
    RED: COLORS["bar_critical"],
}

ICON_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "assets", "claude_counter.ico")

# --- Yerleşim/davranış sabitleri ---------------------------------------
# Ayarlar ekranı yok; app.py'de olduğu gibi bu sabitler dosyada düzenlenerek
# değiştirilir.
CORNER = "bottom-right"  # "bottom-right" | "bottom-left" | "top-right" | "top-left"
SCREEN_MARGIN = 16
IDLE_OPACITY = 0.7

CARD_RADIUS = 14
CARD_W_IDLE = 148
# 208 iken en uzun durum satırları ("Session expired — please log in",
# "Rate limited — retry in 4m 23s") ve en uzun geri sayım ("2d 4h · resets
# Wed 05:29") sığmayıp "…" ile kısalıyordu. 232, bu dizelerin hepsini
# Segoe UI'dan belirgin şekilde GENİŞ olan bir yedek fontla ölçüldüğünde
# bile alıyor — yani kullanıcının makinesinde font ölçeklemesi ne olursa
# olsun payı var.
CARD_W_EXPANDED = 232

PAD_X_IDLE, PAD_X_EXPANDED = 10, 12
PAD_TOP_IDLE, PAD_TOP_EXPANDED = 8, 10
PAD_BOTTOM_IDLE, PAD_BOTTOM_EXPANDED = 8, 12

# DÜZELTME: bu kutular eskiden 14px'ti ve 10pt Segoe UI'ın satır yüksekliği
# (~17px) buna sığmıyordu. QPainter.drawText verilen dikdörtgene KIRPAR, yani
# alta taşan kısım — harflerin alt uzantıları (g, y, p) ve "Rate limited —
# retrying" satırının tabanı — sessizce kesiliyordu. İki taraflı çözüldü:
# kutular satır yüksekliğine yetecek kadar büyütüldü VE çizim Qt.TextDontClip
# ile yapılıyor, böylece kullanıcının Windows metin ölçeklemesi fontu daha da
# büyütse bile kesilme olmuyor.
HEADER_H = 20
ROW_H = 18
COUNTDOWN_H = 16
STATUS_H = 16
GAP_HEADER_ROW = 6
GAP_ROWS_IDLE = 6
GAP_ROWS_EXPANDED = 8
GAP_ROW_COUNTDOWN = 2
GAP_STATUS = 4

BAR_H_IDLE, BAR_H_EXPANDED = 5, 7
BAR_RADIUS = 3
LABEL_W = 20
# Geri sayım, satırın çubuğuyla hizalansın diye girintili. LABEL_W + 6
# çubuğun başladığı yer; aynısını kullanmak hizayı tek sayıya bağlıyor.
COUNTDOWN_INDENT = LABEL_W + 6

DOT_SIZE = 8
RING_SIZE = 14
REOPEN_SIZE = 34

# Idle yerleşimi (kartın kendi üst kenarına göre)
ROW1_Y_IDLE = PAD_TOP_IDLE
ROW2_Y_IDLE = ROW1_Y_IDLE + ROW_H + GAP_ROWS_IDLE
H_IDLE = ROW2_Y_IDLE + ROW_H + PAD_BOTTOM_IDLE

# Genişletilmiş yerleşim
HEADER_Y = PAD_TOP_EXPANDED
ROW1_Y_EXPANDED = HEADER_Y + HEADER_H + GAP_HEADER_ROW
CD1_Y = ROW1_Y_EXPANDED + ROW_H + GAP_ROW_COUNTDOWN
ROW2_Y_EXPANDED = CD1_Y + COUNTDOWN_H + GAP_ROWS_EXPANDED
CD2_Y = ROW2_Y_EXPANDED + ROW_H + GAP_ROW_COUNTDOWN
STATUS_Y = CD2_Y + COUNTDOWN_H + GAP_STATUS
H_EXPANDED = CD2_Y + COUNTDOWN_H + PAD_BOTTOM_EXPANDED
H_EXPANDED_STATUS = STATUS_Y + STATUS_H + PAD_BOTTOM_EXPANDED

# Pencere, kartın olabilecek EN BÜYÜK hâline göre kurulur ve bir daha
# boyutlanmaz — bu dosyanın bütün mesele ettiği şey.
MAX_CARD_SIZE = (CARD_W_EXPANDED, H_EXPANDED_STATUS)

# DÜZELTME: eskiden TWEEN_MS=160 + QEasingCurve.OutCubic'ti ve hareket
# "animasyon" değil "anında zıplama" gibi okunuyordu. Sebep kare kaybı
# değil, eğrinin şekli: OutCubic t=0'da en dik yerinde, 1-(1-t)³ ile
# ilk %25'lik sürede mesafenin %58'i, ilk yarıda %87.5'i kat ediliyor.
# Yani göz 40ms'de biten bir sıçrama görüp kalan 120ms'deki oturmayı fark
# etmiyor. (app.py'deki tween yorumu Tk tarafında aynı tuzağı zaten
# tarif ediyordu — oraya adım sayısı olarak yansımıştı, buraya eğri
# olarak.) Çözüm: hem daha uzun süre hem de öne yığılmayan bir eğri.
TWEEN_MS = 240
ANIM_TICK_MS = 16  # ~60fps

# CLAUDE_COUNTER_DEBUG=1 ile çalıştırıldığında her animasyonun kaç kare ve
# kaç ms sürdüğü stderr'e yazılır. qt_baslat.bat konsolsuz pythonw.exe
# kullandığı için görmek isteyen bir konsoldan `python qt_main.py` demeli.
DEBUG = os.environ.get("CLAUDE_COUNTER_DEBUG") == "1"

# Genişletilmiş içerik (başlık, geri sayımlar, durum satırı) kartın kendisiyle
# aynı anda değil, gecikmeli beliriyor. İki gerekçesi var:
#
# 1) Görsel: CSS'te yaygın "stagger" kalıbı — önce kutu büyür, sonra içerik
#    dolar. Hepsi aynı anda değiştiğinde göz bunu bir büyüme değil, bir
#    takas olarak okuyor.
# 2) Zorunluluk: genişletilmiş yığın kartın içine ancak kart yeterince
#    büyüdüğünde sığıyor. Eşik elle yazılmıyor, fit_threshold ile
#    sabitlerden türetiliyor — aksi halde biri bir padding'i değiştirdiğinde
#    sayı sessizce yanlışa düşer ve içerik kartın altından kırpılırdı.
CONTENT_FADE_START = fit_threshold(
    idle_top=ROW2_Y_IDLE,
    expanded_top=ROW2_Y_EXPANDED,
    # Satırın üst kenarından durum satırının alt kenarına kadar olan yığın.
    stack_below=(ROW_H + GAP_ROW_COUNTDOWN + COUNTDOWN_H
                 + GAP_STATUS + STATUS_H),
    idle_h=H_IDLE,
    expanded_h=H_EXPANDED_STATUS,
)

RING_TICK_MS = 33  # ~30fps; nabız yalnız kritik durumda çalışır

# WM_NCHITTEST kancası. Sorun çıkarırsa False yapmak yeterli: pencere o
# zaman şeffaf kenar şeridinde de tıklama yakalar (kozmetik bir gerileme),
# geri kalan her şey aynı çalışır.
CLICK_THROUGH_OUTSIDE_CARD = True
_WM_NCHITTEST = 0x0084
_HTTRANSPARENT = -1

# Tek satır metin, kendi dikdörtgenine kırpılmadan. Kırpılma riski gerçek:
# drawText'in verdiği kutu satır yüksekliğinden kısa kaldığında harflerin
# alt uzantıları sessizce kesiliyor (bkz. HEADER_H/COUNTDOWN_H notu). Taşma
# _paint_card'daki setClipPath sayesinde kartın dışına çıkamıyor.
_TEXT_FLAGS = Qt.TextSingleLine | Qt.TextDontClip


def standard_easing() -> QEasingCurve:
    """CSS'in cubic-bezier(.4, 0, .2, 1) eğrisi — Material'ın "standard" ivmesi.

    Qt'nin hazır eğrileri arasında bunun tam karşılığı yok: OutCubic öne
    yığılıyor (bkz. TWEEN_MS notu), InOutCubic ise ortada fazla yavaşlayıp
    hareketi ağır gösteriyor. BezierSpline ile tarayıcıdaki eğrinin
    birebir aynısını kurabiliyoruz — Claude Design'daki hissin kaynağı
    büyük ölçüde bu eğri.
    """
    curve = QEasingCurve(QEasingCurve.BezierSpline)
    curve.addCubicBezierSegment(QPointF(0.4, 0.0), QPointF(0.2, 1.0),
                                QPointF(1.0, 1.0))
    return curve


def format_wait(seconds: float) -> str:
    """Kalan bekleme süresi: "45s" / "4m 20s" / "12m"."""
    secs = max(0, int(seconds))
    if secs < 60:
        return f"{secs}s"
    mins, rem = divmod(secs, 60)
    if mins < 10 and rem:
        return f"{mins}m {rem}s"
    return f"{mins}m"


def available_rect(widget=None):
    """Görev çubuğu hariç çalışma alanı, Qt'nin mantıksal koordinatlarında.

    win_theme.work_area_rect (SPI_GETWORKAREA) bilerek KULLANILMIYOR: o
    fiziksel pikselde konuşuyor, Qt ise DPI'dan bağımsız mantıksal pikselde.
    %150 ölçekli bir ekranda ikisini karıştırmak kartı köşeden kaydırırdı.
    QScreen.availableGeometry ölçeklemeyi zaten hesaba katıyor.
    """
    screen = None
    try:
        screen = QApplication.screenAt(QCursor.pos())
    except Exception:
        screen = None
    if screen is None and widget is not None:
        screen = widget.screen()
    if screen is None:
        screen = QApplication.primaryScreen()
    if screen is None:
        return (0, 0, 1920, 1080)
    g = screen.availableGeometry()
    return (g.x(), g.y(), g.width(), g.height())


class _RowState:
    """Tek limit satırının verisi. Çizim yapmaz, yalnızca metni hazır tutar.

    app.py'deki _Row bir widget ağacıydı; burada çizim paintEvent'e taşındığı
    için geriye sadece "hangi metin, hangi renk, hangi oran" kalıyor.
    """

    def __init__(self, label: str):
        self.label = label
        self.window = None
        self.fraction = 0.0
        self.color = COLORS["bar_safe"]
        self.pct_text = ""
        self.countdown_text = ""
        self._reset_key = None
        self._reset_text = ""

    def set(self, window):
        self.window = window
        if window is None:
            self.fraction = 0.0
            self.color = COLORS["bar_safe"]
            self.pct_text = ""
            self.countdown_text = ""
            self._reset_key = None
            self._reset_text = ""
            return
        level = color_for(window.utilization)
        self.color = _BAR_COLOR[level]
        self.fraction = max(0.0, min(1.0, window.utilization / 100))
        self.pct_text = f"{window.utilization:.0f}%"
        self.refresh_countdown()

    def refresh_countdown(self, now=None):
        if self.window is None:
            return
        now = now or datetime.now(timezone.utc)
        resets_at = self.window.resets_at
        expired = int((resets_at - now).total_seconds()) <= 0

        # format_reset_time yalnızca gün/tarih değiştiğinde farklı sonuç
        # verir; saniyede bir yeniden hesaplamak yerine anahtarla önbellek.
        key = (resets_at, now.astimezone().date(), expired)
        if key != self._reset_key:
            self._reset_key = key
            self._reset_text = format_reset_time(resets_at, now)

        text = format_countdown(resets_at, now)
        if self._reset_text:
            text += f" · resets {self._reset_text}"
        self.countdown_text = text


class _OverlayWindow(QWidget):
    """Çerçevesiz, her zaman üstte, şeffaf zeminli, odak çalmayan pencere.

    Qt.Tool: görev çubuğunda ve Alt+Tab'da görünmesin.
    WA_TranslucentBackground: pencerenin boyanmamış pikselleri gerçekten
    saydam olsun — Tk'deki -transparentcolor renk anahtarı hilesine ve
    onun magenta sızıntısı sorununa gerek kalmıyor.
    """

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        if os.path.exists(ICON_PATH):
            self.setWindowIcon(QIcon(ICON_PATH))


class ReopenTab(_OverlayWindow):
    """Kart gizlendiğinde köşede kalan küçük 'yeniden aç' sekmesi."""

    def __init__(self, card: "UsageCard"):
        super().__init__()
        self._card = card
        self.resize(REOPEN_SIZE, REOPEN_SIZE)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_menu)

    def place(self):
        work = available_rect(self)
        x, y = corner_position(work, (REOPEN_SIZE, REOPEN_SIZE), CORNER, SCREEN_MARGIN)
        self.move(int(x), int(y))

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setOpacity(0.85)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, REOPEN_SIZE, REOPEN_SIZE), 10, 10)
        p.fillPath(path, QColor(COLORS["window"]))
        p.setPen(QPen(QColor(COLORS["border"]), 1))
        p.drawPath(path)
        p.setOpacity(1.0)
        r = 4
        c = REOPEN_SIZE / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(COLORS["accent"]))
        p.drawEllipse(QPointF(c, c), r, r)
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.hide()
            self._card.reopen()

    def _show_menu(self, pos):
        menu = QMenu(self)
        quit_action = QAction("Quit", menu)
        # Geç bağlama: testler card.quit_app'i monkeypatch'leyebilsin diye
        # metot referansı değil, çağrı anında çözülen bir lambda bağlanıyor
        # (app.py'deki ReopenTab menüsüyle aynı gerekçe).
        quit_action.triggered.connect(lambda: self._card.quit_app())
        menu.addAction(quit_action)
        menu.exec(self.mapToGlobal(pos))


class UsageCard(_OverlayWindow):
    """Kartın kendisi. Sabit boyutlu pencere, içinde animasyonlu çizim."""

    def __init__(self):
        super().__init__()
        self.on_refresh = None
        self.on_quit = None

        self._expansion = 0.0     # 0 = idle, 1 = genişletilmiş
        self._target = 0.0        # animasyonun gitmekte olduğu değer
        self._rect_key = None     # card_rect() önbelleği
        self._rect_cache = QRectF()
        self._hovered = False
        self._level = GREEN
        self._status_text = ""
        self._status_color = COLORS["bar_mid"]
        self._status_kind = None
        # Dolu ise ekrandaki veri önbellekten gelen eski bir okuma;
        # _stale_at o okumanın zamanı, _stale_age insan okunur hâli.
        self._stale_at = None
        self._stale_age = None
        # Kalıcı durumun (hata) üstüne birkaç saniyeliğine binen geçici mesaj.
        # ↻'ye basınca bir şey olduğunu göstermenin tek yolu bu: istek ağ
        # üzerinden dönene kadar geçen sürede kart hiç değişmiyordu ve
        # düğme çalışmıyormuş gibi duruyordu.
        self._notice_text = ""
        self._notice_color = COLORS["text_secondary"]
        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.timeout.connect(self._clear_notice)
        # Rate limit sonrası bir sonraki otomatik denemenin monotonik anı.
        self._retry_at = None
        self._ring_start = 0.0

        self.five = _RowState("5h")
        self.seven = _RowState("7d")

        self._refresh_rect = QRectF()
        self._close_rect = QRectF()
        self._hot_button = None   # "refresh" | "close" | None

        # Fontlar ve metrikleri bir kez kuruluyor. Eskiden her paintEvent
        # yedi QFont + iki QFontMetricsF yaratıyordu; artık kareleri
        # repaint() ile senkron bastığımız için kare başına yapılan iş
        # doğrudan animasyonun akıcılığına yansıyor.
        self._font_title = QFont("Segoe UI", 11, QFont.Bold)
        self._font_icon = QFont("Segoe UI", 12)
        self._font_close = QFont("Segoe UI", 11)
        self._font_label = QFont("Segoe UI", 9)
        self._font_pct = QFont("Segoe UI", 11, QFont.Bold)
        self._font_small = QFont("Segoe UI", 10)
        self._fm_pct = QFontMetricsF(self._font_pct)
        self._fm_small = QFontMetricsF(self._font_small)

        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_menu)

        self._curve = standard_easing()
        self._anim_from = 0.0
        self._anim_to = 0.0
        self._anim_start = 0.0
        self._anim_ms = float(TWEEN_MS)
        self._anim_frames = 0
        # Gerçekten ekrana çıkan kare sayısı. Tick sayısıyla arasındaki fark,
        # "animasyon hesaplanıyor ama görünmüyor" sınıfı hataların tek
        # doğrudan kanıtı (bkz. _on_anim_tick).
        self._paints = 0
        self._anim_paints0 = 0
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(ANIM_TICK_MS)
        # PreciseTimer: varsayılan CoarseTimer Windows'ta ~%5 sapma payıyla
        # çalışıyor ve 16ms'lik bir aralıkta bu, kare aralıklarını gözle
        # görülür şekilde düzensizleştiriyor.
        self._anim_timer.setTimerType(Qt.PreciseTimer)
        self._anim_timer.timeout.connect(self._on_anim_tick)

        self._ring_timer = QTimer(self)
        self._ring_timer.setInterval(RING_TICK_MS)
        self._ring_timer.timeout.connect(self.update)

        # enterEvent/leaveEvent birincil yol — anında tepki verirler. Bu
        # düşük frekanslı yoklama yalnızca emniyet supabı: Windows'ta
        # üstümüze başka bir pencere açıldığında leaveEvent bazen hiç
        # gelmiyor ve kart genişlemiş hâlde asılı kalıyor. 250ms'de bir
        # QCursor.pos() okumak ölçülemeyecek kadar ucuz.
        self._hover_guard = QTimer(self)
        self._hover_guard.setInterval(250)
        self._hover_guard.timeout.connect(self._verify_hover)
        self._hover_guard.start()

        self.reopen_tab = ReopenTab(self)

        self.place()

    # --- yerleşim ------------------------------------------------------

    def place(self):
        """Pencereyi köşesine oturtur. Boyut bir daha değişmez."""
        work = available_rect(self)
        x, y, w, h = window_rect(work, MAX_CARD_SIZE, CORNER, SCREEN_MARGIN)
        self.setFixedSize(w, h)
        self.move(x, y)
        self.reopen_tab.place()

    def _display_status(self) -> tuple[str, str]:
        """Ekrana basılacak durum satırı: geçici bildirim kalıcı hatayı örter."""
        if self._notice_text:
            return (self._notice_text, self._notice_color)
        return (self._status_text, self._status_color)

    def _expanded_height(self) -> float:
        return H_EXPANDED_STATUS if self._display_status()[0] else H_EXPANDED

    def card_rect(self) -> QRectF:
        """Kartın o anki pencere-içi dikdörtgeni.

        Önbellekli, çünkü bu metot yalnızca çizimde değil nativeEvent'te de
        çağrılıyor: Windows fare hareket ederken WM_NCHITTEST'i fare rapor
        hızında (oyuncu fareleriyle saniyede 1000'e kadar) gönderiyor ve her
        birinde bu hesabın baştan yapılması, tam da animasyonun akması
        gereken anda boşuna CPU yakıyordu.
        """
        e = self._expansion
        key = (e, self._expanded_height())
        if key != self._rect_key:
            w = lerp(CARD_W_IDLE, CARD_W_EXPANDED, e)
            h = lerp(H_IDLE, self._expanded_height(), e)
            box = max_card_box(MAX_CARD_SIZE)
            x, y, w, h = card_local_rect(box, (round(w), round(h)), CORNER)
            self._rect_key = key
            self._rect_cache = QRectF(x, y, w, h)
        return self._rect_cache

    # --- animasyon -----------------------------------------------------

    def _set_expanded(self, expanded: bool, animate: bool = True):
        target = 1.0 if expanded else 0.0

        # Erken çıkış anlık DEĞERE değil, HEDEFE bakmalı. Aksi halde şu
        # gerçek senaryo kartı genişlemiş hâlde asılı bırakıyordu: imleç
        # karta girip animasyonun ilk karesi çalışmadan çıkarsa, _expansion
        # hâlâ ~0.0'dır; "zaten 0.0'dayım, yapacak bir şey yok" deyip erken
        # dönmek 1.0'a doğru koşan animasyonu iptal etmez ve kart, imleç
        # çoktan gitmişken açılmaya devam eder.
        running = self._anim_timer.isActive()
        if animate and running and self._target == target:
            return  # zaten oraya gidiyoruz

        self._target = target
        self._anim_timer.stop()

        if not animate or abs(self._expansion - target) < 1e-3:
            self._expansion = target
            self.update()
            return

        self._anim_from = self._expansion
        self._anim_to = target
        # Kalan mesafeye orantılı süre: yarı yoldan dönüşte tam süre
        # beklemek animasyonu tembel gösterirdi.
        self._anim_ms = max(1.0, TWEEN_MS * abs(target - self._expansion))
        self._anim_start = time.perf_counter()
        self._anim_frames = 0
        self._anim_paints0 = self._paints
        self._anim_timer.start()
        self._on_anim_tick()  # ilk kare bir tick beklemesin

    def _on_anim_tick(self):
        """Animasyonun tek karesi. Zamana bağlı, kare sayısına değil.

        Neden QVariantAnimation değil de elle sürülen bir QTimer + repaint():

        Ölçüldü ki QVariantAnimation ara değerleri DOĞRU üretiyordu (240ms'de
        16 farklı değer) — yani "animasyon yok" şikayetinin sebebi hesaplama
        değil, o değerlerin ekrana çıkmaması. update() boyamayı kuyruğa atar
        ve Qt biriken boyama olaylarını tek bir boyamada birleştirir. Fare
        kartın üstünde hareket ederken Windows mesaj kuyruğu WM_MOUSEMOVE ve
        WM_NCHITTEST ile dolu olduğundan, 240ms'lik animasyonun tamamı tek
        kareye inebiliyor — ekranda görülen tam olarak bu: "anında zıplama".
        repaint() ise boyamayı senkron yapar; kuyruk ne kadar dolu olursa
        olsun her tick bir kare demek.

        NOT: bu teşhis muhakemeye dayanıyor, ölçüme değil. Boyama olaylarının
        gerçekten birleşip birleşmediği headless (offscreen) ortamda
        doğrulanamıyor, çünkü o platform hiç boyama olayı teslim etmiyor.
        Şüphe kalırsa CLAUDE_COUNTER_DEBUG=1 ile çalıştır: her animasyonun
        kaç tick ürettiğini ve o tick'lerin kaçının gerçekten boyandığını
        yazar. "16 kare / 2 boyama" görüyorsan teşhis doğru demektir.

        İlerleme duvar saatinden okunuyor, sayaçtan değil: bir kare gecikirse
        animasyon uzamıyor, sadece o kare atlanıyor — süre her makinede aynı.
        """
        elapsed = (time.perf_counter() - self._anim_start) * 1000.0
        t = min(1.0, elapsed / self._anim_ms)
        eased = self._curve.valueForProgress(t)
        self._expansion = lerp(self._anim_from, self._anim_to, eased)
        self._anim_frames += 1

        done = t >= 1.0
        if done:
            self._anim_timer.stop()
            self._expansion = self._anim_to

        if self.isVisible():
            self.repaint()
        else:
            self.update()

        if done and DEBUG:
            painted = self._paints - self._anim_paints0
            print(f"[anim] {self._anim_from:.2f}->{self._anim_to:.2f}  "
                  f"{self._anim_frames} kare / {painted} boyama / {elapsed:.0f}ms",
                  file=sys.stderr)

    # --- hover ---------------------------------------------------------

    def enterEvent(self, _event):
        self._set_hovered(True)

    def leaveEvent(self, _event):
        self._set_hovered(False)
        self._hot_button = None

    def _set_hovered(self, hovered: bool):
        if hovered == self._hovered:
            return
        self._hovered = hovered
        self._set_expanded(hovered)

    def _verify_hover(self):
        """Emniyet supabı: gerçek imleç konumu ile hover durumunu eşitler."""
        if not self.isVisible():
            return
        try:
            local = self.mapFromGlobal(QCursor.pos())
        except Exception:
            return
        inside = self.card_rect().contains(QPointF(local))
        if inside != self._hovered:
            self._set_hovered(inside)

    # --- tıklama -------------------------------------------------------

    def mouseMoveEvent(self, event):
        pos = QPointF(event.position())
        hot = None
        if self._expansion > 0.5:
            if self._refresh_rect.contains(pos):
                hot = "refresh"
            elif self._close_rect.contains(pos):
                hot = "close"
        if hot != self._hot_button:
            self._hot_button = hot
            self.setCursor(Qt.PointingHandCursor if hot else Qt.ArrowCursor)
            self.update()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or self._expansion <= 0.5:
            return
        pos = QPointF(event.position())
        if self._refresh_rect.contains(pos):
            if self.on_refresh:
                self.on_refresh()
        elif self._close_rect.contains(pos):
            self.hide_to_tab()

    def _show_menu(self, pos):
        menu = QMenu(self)
        quit_action = QAction("Quit", menu)
        quit_action.triggered.connect(lambda: self.quit_app())
        menu.addAction(quit_action)
        menu.exec(self.mapToGlobal(pos))

    def hide_to_tab(self):
        self._hovered = False       # gizliyken hover durumu anlamsız
        self._set_expanded(False, animate=False)
        self.hide()
        self.reopen_tab.place()
        self.reopen_tab.show()

    def reopen(self):
        self._set_expanded(False, animate=False)
        self.place()
        self.show()

    def quit_app(self):
        self._ring_timer.stop()
        self._hover_guard.stop()
        self._anim_timer.stop()
        self._notice_timer.stop()
        self.reopen_tab.close()
        self.close()
        if self.on_quit:
            self.on_quit()

    # --- Win32: kart dışını tıklamaya geçirgen yap ----------------------

    def nativeEvent(self, event_type, message):
        """Kart dikdörtgeninin dışındaki pikseller tıklamayı yutmasın.

        Pencere karttan büyük (noktanın taşması için üstte/sağda pay var) ve
        bu pay tamamen saydam. Qt'de saydam piksel yine de fare olayı alır,
        yani o şeritteki tıklama arkadaki uygulamaya gitmez — kullanıcı için
        görünmez bir "ölü bölge" olurdu.

        setMask() ile çözülemez: mask hem girdiyi hem ÇİZİMİ kırpar, yani
        yuvarlak köşelerin antialiasing'i geri giderdi (Tk sürümündeki
        SetWindowRgn'in tırtıklı kenarına dönmek demek). Bunun yerine
        WM_NCHITTEST'e HTTRANSPARENT dönüyoruz: işletim sistemi o noktayı
        bizim penceremiz için "yok" sayıp altındaki pencereye geçiriyor,
        çizim tarafına hiç dokunmadan.

        Yan fayda: imleç kartın dışındayken pencere üzerinde sayılmadığı
        için enterEvent/leaveEvent tam olarak kart sınırında ateşleniyor —
        hover tespiti ayrıca bir isabet testi gerektirmiyor.
        """
        if CLICK_THROUGH_OUTSIDE_CARD and event_type == b"windows_generic_MSG":
            try:
                import ctypes
                import ctypes.wintypes

                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == _WM_NCHITTEST:
                    # lParam: düşük 16 bit ekran X, yüksek 16 bit ekran Y
                    # (ikisi de işaretli).
                    lp = msg.lParam
                    gx = ctypes.c_short(lp & 0xFFFF).value
                    gy = ctypes.c_short((lp >> 16) & 0xFFFF).value
                    local = self.mapFromGlobal(QPoint(gx, gy))
                    if not self.card_rect().contains(QPointF(local)):
                        return True, _HTTRANSPARENT
            except Exception:
                # Diğer win32 sarmalayıcılarıyla aynı yutma kalıbı: kanca
                # çalışmazsa pencere sadece o şeritte tıklama yakalar,
                # uygulama yine açılır.
                pass
        return super().nativeEvent(event_type, message)

    # --- veri ----------------------------------------------------------

    def show_notice(self, text: str, color: str | None = None, ms: int = 2200):
        """Birkaç saniyelik geçici mesaj. ↻'nin görünür tek geri bildirimi."""
        self._notice_text = text
        self._notice_color = color or COLORS["text_secondary"]
        self._notice_timer.start(ms)
        self.update()

    def _clear_notice(self):
        self._notice_text = ""
        self.update()

    def set_next_retry(self, seconds: float | None):
        """Bir sonraki otomatik çekime kalan süre (yalnız rate limit'te anlamlı).

        Rate limit mesajı tek başına bir kara kutuydu: kullanıcı ne zaman
        tekrar deneneceğini bilmediği için ↻'ye basıyor, ↻ de 20 saniyelik
        asgari boşluk yüzünden çoğu zaman sessizce hiçbir şey yapmıyordu —
        "bozuk" hissinin asıl kaynağı bu. Kalan süreyi göstermek hem
        bekleyişi açıklıyor hem de gereksiz ↻ basmayı kesiyor.
        """
        self._retry_at = None if seconds is None else time.monotonic() + seconds
        self._refresh_retry_text()

    def _refresh_stale_text(self):
        """Eski veri rozetini günceller. Gerçek bir hata varsa ona dokunmaz.

        Hata mesajı rozetten daha bilgilendirici ("Session expired" kullanıcıya
        ne yapması gerektiğini söyler, "Son veri · 2 sa önce" söylemez), o
        yüzden hata varken durum satırı hatanındır — kart yine de soluk
        kalır ve çubuklar son bilinen değerleri gösterir.
        """
        if self._stale_at is None:
            self._stale_age = None
            return
        self._stale_age = format_age(self._stale_at)
        if self._status_kind is None:
            self._status_text = f"Son veri · {self._stale_age}"
            self._status_color = COLORS["text_secondary"]

    def _refresh_retry_text(self):
        if self._retry_at is None or self._status_kind != "rate_limited":
            return
        remaining = self._retry_at - time.monotonic()
        if remaining <= 0:
            self._status_text = "Rate limited — retrying now"
        else:
            self._status_text = f"Rate limited — retry in {format_wait(remaining)}"

    def render(self, data: UsageData, stale_at: datetime | None = None):
        """Veriyi basar. stale_at doluysa bu ÖNBELLEKTEN gelen eski bir okuma.

        Eski veriyi işaretsiz göstermek, kullanıcının %91'i güncel sanıp
        limite yürümesi demek olurdu — o yüzden yaş hem durum satırına hem
        de kartın soluklaşmasına yansıyor.
        """
        self._stale_at = stale_at
        self._status_kind = None
        self._retry_at = None
        self._notice_timer.stop()
        self._notice_text = ""
        self._status_text = ""
        self._refresh_stale_text()
        self.five.set(data.five_hour)
        self.seven.set(data.seven_day)
        utils = [w.utilization if w is not None else None
                 for w in (data.five_hour, data.seven_day)]
        self._level = worst_color(*utils)
        self._sync_ring_timer()
        self.update()

    def render_error(self, err: UsageError):
        self._status_kind = err.kind
        if err.kind == "rate_limited":
            self._status_text = "Rate limited — retrying"
            self._status_color = COLORS["bar_mid"]
        else:
            self._status_text = err.message
            self._status_color = COLORS["bar_critical"]
            self._retry_at = None
        # Bir sonuç geldiyse "Refreshing…" bildirimi işini bitirmiştir;
        # üstünde durup gerçek hatayı gizlemesin.
        self._notice_timer.stop()
        self._notice_text = ""
        self.update()

    def tick(self):
        self.five.refresh_countdown()
        self.seven.refresh_countdown()
        self._refresh_stale_text()
        self._refresh_retry_text()
        if self._expansion > 0:
            self.update()

    def _sync_ring_timer(self):
        critical = self._level == RED
        if critical and not self._ring_timer.isActive():
            self._ring_start = time.monotonic()
            self._ring_timer.start()
        elif not critical and self._ring_timer.isActive():
            self._ring_timer.stop()

    # --- çizim ---------------------------------------------------------

    def paintEvent(self, _event):
        self._paints += 1
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setRenderHint(QPainter.TextAntialiasing, True)

            e = self._expansion
            rect = self.card_rect()
            card_alpha = lerp(IDLE_OPACITY, 1.0, e)
            # Eski veri gözle de ayırt edilebilsin: durum satırındaki yaş
            # rozetine ek olarak kartın tamamı soluklaşıyor. Yalnızca metne
            # güvenmek, kullanıcının karta bakıp rakamı okurken rozeti
            # atlaması demek olurdu.
            if self._stale_age:
                card_alpha *= 0.75

            p.setOpacity(card_alpha)
            self._paint_card(p, rect, e)
            p.setOpacity(1.0 if not self._stale_age else 0.75)
            self._paint_dot(p, rect)
        except Exception:
            # try/finally şart: burada sızan bir istisna p.end()'i atlatır,
            # QPainter widget'ın çizim aygıtına bağlı kalır ve BİR SONRAKİ
            # paintEvent'te QPainter(self) sessizce başarısız olur ("a paint
            # device can only be painted by one painter at a time"). O andan
            # itibaren kart hiç yeniden çizilmez — tek bir görünmez hata
            # kalıcı olarak donmuş bir pencere bırakır. pythonw.exe konsolsuz
            # çalıştığı için traceback de hiçbir yere düşmez.
            if DEBUG:
                traceback.print_exc()
        finally:
            p.end()

    def _paint_card(self, p: QPainter, rect: QRectF, e: float):
        path = QPainterPath()
        path.addRoundedRect(rect, CARD_RADIUS, CARD_RADIUS)
        p.fillPath(path, QColor(COLORS["window"]))
        p.setPen(QPen(QColor(COLORS["border"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

        pad_x = lerp(PAD_X_IDLE, PAD_X_EXPANDED, e)
        bar_h = lerp(BAR_H_IDLE, BAR_H_EXPANDED, e)
        left = rect.left() + pad_x
        right = rect.right() - pad_x
        content = content_alpha(e, CONTENT_FADE_START)

        # İçerik kartın dışına taşmasın. Metinler artık Qt.TextDontClip ile
        # çiziliyor (bkz. _paint_small) — kendi kutularını aşabildikleri için
        # üst sınırı kartın kendi silüeti koymalı, yoksa uzun bir satır kartın
        # kenarından dışarı, saydam alana taşabilir.
        p.save()
        p.setClipPath(path)

        # Satırlar animasyon boyunca kayıyor; başlık ve geri sayımlar da
        # onlara BAĞLI hesaplanmalı, sabit CD1_Y/HEADER_Y ofsetleriyle değil.
        # Sabit ofsetlerle çizildiklerinde ara karelerde satırların üstüne
        # biniyor ve kartın altından taşıyorlardı: satırlar lerp'lenmiş
        # konumda, geri sayımlar ise daha kart o boya gelmeden nihai
        # konumundaydı. Aşağıdaki bağıntılar e=1'de tam olarak HEADER_Y /
        # CD1_Y / CD2_Y / STATUS_Y değerlerine oturuyor (bkz. sabitlerin
        # türetildiği zincir), yani nihai yerleşim birebir aynı.
        row1_y = rect.top() + lerp(ROW1_Y_IDLE, ROW1_Y_EXPANDED, e)
        row2_y = rect.top() + lerp(ROW2_Y_IDLE, ROW2_Y_EXPANDED, e)
        header_y = row1_y - GAP_HEADER_ROW - HEADER_H
        cd1_y = row1_y + ROW_H + GAP_ROW_COUNTDOWN
        cd2_y = row2_y + ROW_H + GAP_ROW_COUNTDOWN
        # Durum satırı yığının en altı. Bilerek kelepçelenmiyor: bir ara
        # denemede "kartın alt payını aşma" kelepçesi konmuştu ama bu, satırı
        # yukarı çekip geri sayımın ÜSTÜNE bindiriyordu — taşmayı bir binmeye
        # çevirmek çözüm değil. Doğru yer CONTENT_FADE_START: içerik zaten
        # ancak yığının sığdığı andan sonra görünür oluyor.
        status_y = cd2_y + COUNTDOWN_H + GAP_STATUS

        if content > 0.01:
            base = p.opacity()
            p.setOpacity(base * content)
            self._paint_header(p, left, right, header_y)
            p.setOpacity(base)

        self._paint_row(p, self.five, left, right, row1_y, bar_h)
        self._paint_row(p, self.seven, left, right, row2_y, bar_h)

        if content > 0.01:
            base = p.opacity()
            p.setOpacity(base * content)
            self._paint_small(p, self.five.countdown_text,
                              left + COUNTDOWN_INDENT, right, cd1_y,
                              COLORS["text_secondary"])
            self._paint_small(p, self.seven.countdown_text,
                              left + COUNTDOWN_INDENT, right, cd2_y,
                              COLORS["text_secondary"])
            status_text, status_color = self._display_status()
            if status_text:
                self._paint_small(p, status_text, left, right,
                                  status_y, status_color)
            p.setOpacity(base)

        p.restore()

    def _paint_header(self, p: QPainter, left: float, right: float, y: float):
        p.setFont(self._font_title)
        p.setPen(QColor(COLORS["text_primary"]))
        p.drawText(QRectF(left, y, right - left - 44, HEADER_H),
                   Qt.AlignLeft | Qt.AlignVCenter | _TEXT_FLAGS, "Claude Usage")

        # Tıklama hedefleri bilerek ikonun mürekkebinden geniş: 16px'lik bir
        # hedefe nişan almak, üstelik kartın en üst köşesinde, gereksiz yere
        # zor. Yükseklik de başlık satırının tamamını kaplıyor.
        self._close_rect = QRectF(right - 20, y, 20, HEADER_H)
        self._refresh_rect = QRectF(right - 44, y, 22, HEADER_H)

        p.setFont(self._font_icon)
        p.setPen(QColor(COLORS["accent_hover"] if self._hot_button == "refresh"
                        else COLORS["accent"]))
        p.drawText(self._refresh_rect, Qt.AlignCenter | _TEXT_FLAGS, "↻")

        p.setFont(self._font_close)
        p.setPen(QColor(COLORS["text_primary"] if self._hot_button == "close"
                        else COLORS["text_secondary"]))
        p.drawText(self._close_rect, Qt.AlignCenter | _TEXT_FLAGS, "✕")

    def _paint_row(self, p: QPainter, row: _RowState, left: float, right: float,
                   y: float, bar_h: float):
        p.setFont(self._font_label)
        p.setPen(QColor(COLORS["text_secondary"]))
        p.drawText(QRectF(left, y, LABEL_W, ROW_H),
                   Qt.AlignLeft | Qt.AlignVCenter | _TEXT_FLAGS, row.label)

        p.setFont(self._font_pct)
        # Genişlik sabitlenmiyor, gerçek render edilen fontun gerçek piksel
        # genişliği ölçülüyor: app.py'de sabit width=44 farklı DPI/font
        # ölçeklemesinde metni kırpıyordu, aynı hataya düşmeyelim.
        pct_w = self._fm_pct.horizontalAdvance(row.pct_text or "100%")
        p.setPen(QColor(row.color))
        p.drawText(QRectF(right - pct_w, y, pct_w, ROW_H),
                   Qt.AlignRight | Qt.AlignVCenter | _TEXT_FLAGS, row.pct_text)

        bar_left = left + LABEL_W + 6
        bar_right = right - pct_w - 6
        if bar_right <= bar_left:
            return
        bar_y = y + (ROW_H - bar_h) / 2
        track = QRectF(bar_left, bar_y, bar_right - bar_left, bar_h)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(COLORS["bar_track"]))
        p.drawRoundedRect(track, BAR_RADIUS, BAR_RADIUS)
        if row.fraction > 0:
            fill = QRectF(track)
            fill.setWidth(max(bar_h, track.width() * row.fraction))
            p.setBrush(QColor(row.color))
            p.drawRoundedRect(fill, BAR_RADIUS, BAR_RADIUS)

    def _paint_small(self, p: QPainter, text: str, left: float, right: float,
                     y: float, color: str):
        """Tek satırlık küçük metin. Sığmıyorsa sonu "…" ile kısaltılır.

        Kırpmak yerine elide etmek şart: "2d 4h · resets Wed 05:29" gibi en
        uzun geri sayım, kart 208px'ken 160px'lik alana Segoe UI'da ancak
        sığıyor — kullanıcının makinesindeki farklı DPI/font ölçeklemesinde
        sığmayabilir. drawText tek başına metni sessizce yarısından keser;
        elide en azından kesildiğini gösterir. (app.py'deki sabit width=44
        yüzünden yüzde etiketinin kırpılması aynı sınıf hataydı.)
        """
        if not text:
            return
        p.setFont(self._font_small)
        p.setPen(QColor(color))
        width = right - left
        metrics = self._fm_small
        shown = metrics.elidedText(text, Qt.ElideRight, width)
        # Kutu, fontun gerçek satır yüksekliğinden kısa kalırsa metin dikeyde
        # ortalanmış hâlde kutunun dışına taşar; _TEXT_FLAGS bunun kırpılmasını
        # engelliyor, kutuyu da en az satır yüksekliği kadar açıyoruz ki
        # taşma en baştan olmasın.
        box_h = max(COUNTDOWN_H, metrics.height())
        p.drawText(QRectF(left, y + (COUNTDOWN_H - box_h) / 2, width, box_h),
                   Qt.AlignLeft | Qt.AlignVCenter | _TEXT_FLAGS, shown)

    def _paint_dot(self, p: QPainter, rect: QRectF):
        cx, cy = dot_center((rect.x(), rect.y(), rect.width(), rect.height()))
        center = QPointF(cx, cy)
        color = QColor(_BAR_COLOR[self._level])

        if self._ring_timer.isActive():
            elapsed_ms = (time.monotonic() - self._ring_start) * 1000
            scale, ring_opacity = ring_pulse(elapsed_ms)
            glow = glow_pulse(elapsed_ms)
            if ring_opacity > 0:
                p.setOpacity(ring_opacity)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(COLORS["bar_critical"]), 1.5))
                r = (RING_SIZE / 2) * scale
                p.drawEllipse(center, r, r)
                p.setOpacity(1.0)
            if glow > 0:
                # Nabız, noktanın kendi çapını büyüterek değil, arkasına
                # çizilen ayrı bir halka ile gösteriliyor — çapı büyütmek
                # "parlama" yerine "şişme" gibi okunuyordu (bkz. app.py'deki
                # aynı not).
                p.setOpacity(glow * 0.55)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(color, 1.5))
                glow_r = DOT_SIZE / 2 + glow * 3
                p.drawEllipse(center, glow_r, glow_r)
                p.setOpacity(1.0)

        p.setBrush(color)
        p.setPen(QPen(QColor(COLORS["window"]), 1.5))
        p.drawEllipse(center, DOT_SIZE / 2, DOT_SIZE / 2)
