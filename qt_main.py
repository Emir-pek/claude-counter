"""PySide6 sürümünün giriş noktası. Çalıştırmak için: python qt_main.py

⚠️ GELİŞTİRME AŞAMASINDA. Kararlı sürüm hâlâ Tk tabanlı main.py; o dosyaya
dokunulmadı ve ikisi yan yana çalışabilir. Ayrıca widget şu anda yalnızca
Claude Code üzerinden oturum açabiliyor: Claude Code'un yazdığı oturum
dosyasını okuyoruz ve o oturumu taze tutan da yine Claude Code. Diğer Claude
yüzeylerinden bağımsız çalışması planlanıyor (bkz. auth.py, askıda).


main.py ile aynı iskelet — safe_fetch, Poller ve saniyelik geri sayım tick'i
aynen korunuyor. Değişen tek şey zamanlayıcı ve thread→GUI köprüsü:
Tk'nin after()/after_cancel'ı yerine QTimer, app.after(0, ...) ile ana
thread'e atlamak yerine Qt sinyali.
"""
from __future__ import annotations

import sys
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

import auth
import usage_cache
from qt_app import UsageCard
from scheduling import Poller
from usage_client import UsageData, UsageError, fetch_usage

TICK_MS = 1_000


def safe_fetch(fetch=fetch_usage):
    """fetch_usage'ı hiçbir istisnanın dışarı sızmayacağı şekilde sarar.

    Sızan bir istisna çekim thread'ini sonucu postalayamadan öldürür; o
    zaman poller "fetching" durumunda asılı kalır, yeni timer kurulmaz ve
    widget ↻ dahil kalıcı olarak ölür. (main.py'deki aynı gerekçe.)
    """
    try:
        return fetch()
    except Exception:
        return UsageError("network", "Beklenmedik hata")


class QtScheduler(QObject):
    """Poller'ın beklediği after/after_cancel arayüzünü QTimer ile sağlar.

    Poller bilerek Tk'ye değil, yalnızca bu iki metoda bağımlı yazılmıştı
    (bkz. scheduling.py sınıf docstring'i) — o yüzden zamanlayıcıyı
    değiştirmek Poller'a hiç dokunmadan mümkün.

    QTimer.singleShot kullanılmıyor: iptal edilebilir bir tutamaç
    döndürmüyor, Poller ise _cancel() ile bekleyen timer'ı iptal etmeye
    güveniyor (↻ ile zamanlayıcının çakışıp istek hızını sessizce ikiye
    katlamasını engelleyen şey tam olarak o).
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._timers = {}
        self._next_id = 1

    def after(self, ms: int, fn):
        token = self._next_id
        self._next_id += 1

        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(max(0, int(ms)))

        def fired():
            self._timers.pop(token, None)
            fn()

        timer.timeout.connect(fired)
        self._timers[token] = timer
        timer.start()
        return token

    def after_cancel(self, token) -> None:
        timer = self._timers.pop(token, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()

    def stop_all(self) -> None:
        for timer in list(self._timers.values()):
            timer.stop()
            timer.deleteLater()
        self._timers.clear()


class _Bridge(QObject):
    """Çekim thread'inden GUI thread'ine tek yönlü sonuç köprüsü.

    Qt sinyalleri thread'ler arasında kuyruklanarak teslim edilir, yani
    slot ana thread'de çalışır — main.py'deki app.after(0, ...) hilesinin
    Qt'deki doğal karşılığı.
    """

    result = Signal(object)


def build_apply(card, poller):
    """Sonucu ekrana basar ve her hâlükârda zinciri sürdürür."""

    def apply(result):
        try:
            if isinstance(result, UsageData):
                card.render(result)
                usage_cache.save(result)
            else:
                # Hata hâlinde bile elimizde bir şey varsa onu göster.
                # Boş çubuklar + tek satır hata, o an gerçekten bildiğimiz
                # bilgiyi de saklıyordu. Önce önbellek basılıyor (çubuklar
                # dolsun, kart soluklaşsın), sonra render_error durum
                # satırını gerçek sebeple değiştiriyor — kullanıcıya hem
                # son bilinen rakam hem ne yapması gerektiği gösteriliyor.
                cached = usage_cache.load()
                if cached is not None:
                    card.render(cached, stale_at=cached.fetched_at)
                card.render_error(result)
        finally:
            # Zinciri yeniden kuran tek yer burası: render patlarsa
            # atlanmamalı, yoksa bir daha hiç yoklama yapılmaz.
            poller.finished(result)
            # finished() bir sonraki çekimi zamanladı ve poller.delay_ms
            # artık o gecikmeyi tutuyor. Rate limit hâlinde bu 5-30 dakika
            # olabiliyor; kullanıcı bunu görmediği sürece kart donmuş gibi
            # duruyor ve ↻'ye basıp duruyordu.
            card.set_next_retry(poller.delay_ms / 1000.0)

    return apply


def build_refresh(card, poller):
    """↻'nin görünür bir karşılığı olsun diye manual_request'i sarar.

    Çıplak manual_request sessiz: istek başlarsa sonuç ağdan dönene kadar
    kartta hiçbir şey değişmiyor, başlamazsa (uçuşta istek var ya da iki ↻
    arasındaki 20 saniyelik asgari boşluk dolmamış) hiç değişmiyor. İki
    durum kullanıcı için ayırt edilemediğinden düğme bozuk görünüyordu.
    """

    def refresh():
        if poller.manual_request():
            card.show_notice("Refreshing…")
        elif poller.fetching:
            card.show_notice("Already refreshing…")
        else:
            # request() reddedildi ve uçuşta istek yok: kalan tek sebep
            # MANUAL_MIN_GAP_MS. Bu boşluk rate limit'i kötüleştirmemek
            # için var, kaldırılmamalı — sadece açıklanmalı.
            card.show_notice("Just refreshed — try again in a moment")

    return refresh


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    card = UsageCard()
    scheduler = QtScheduler(card)
    bridge = _Bridge()

    def fetch():
        # Kimlik zinciri burada devreye giriyor: auth.get_access_token
        # gerekiyorsa token'ı tazeleyip .credentials.json'a geri yazar,
        # böylece widget Claude Code kapalıyken de çalışır.
        return fetch_usage(token_provider=auth.get_access_token)

    def do_fetch():
        bridge.result.emit(safe_fetch(fetch))

    def start_fetch():
        threading.Thread(target=do_fetch, daemon=True).start()

    poller = Poller(scheduler, start_fetch)
    bridge.result.connect(build_apply(card, poller))

    card.on_refresh = build_refresh(card, poller)

    def quit_all():
        scheduler.stop_all()
        app.quit()

    card.on_quit = quit_all

    tick = QTimer(card)
    tick.setInterval(TICK_MS)
    tick.timeout.connect(card.tick)
    tick.start()

    # İlk çekim ağdan dönene kadar kart boş durmasın: varsa son bilinen
    # okumayı hemen bas. Açılışta birkaç saniye boş çubuk görmek, veri
    # zaten diskteyken gereksiz.
    cached = usage_cache.load()
    if cached is not None:
        card.render(cached, stale_at=cached.fetched_at)

    card.show()
    poller.start()  # açılışta ilk çekim
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
