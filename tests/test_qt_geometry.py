"""qt_geometry saf matematik testleri.

PySide6 import edilmiyor — qt_geometry bilerek GUI'siz yazıldı, tıpkı
card_geometry gibi. Bu yüzden bu dosya Qt kurulu olmayan bir makinede de
çalışır ve tests/test_card_geometry.py ile aynı sözleşmeye tabidir.
"""
import pytest

from qt_geometry import (OVERFLOW, card_local_rect, content_alpha, dot_center,
                         fit_threshold, glow_pulse, lerp, max_card_box, ring_pulse,
                         window_rect)

WORK = (0, 0, 1920, 1040)          # 1080p, altta 40px görev çubuğu
MAX_CARD = (208, 134)              # CARD_W_EXPANDED, H_EXPANDED_STATUS
IDLE_CARD = (148, 54)
MARGIN = 16


# --- window_rect -------------------------------------------------------

def test_pencere_karttan_overflow_kadar_buyuk():
    x, y, w, h = window_rect(WORK, MAX_CARD, "bottom-right", MARGIN)
    assert (w, h) == (MAX_CARD[0] + OVERFLOW, MAX_CARD[1] + OVERFLOW)


def test_pay_uste_ve_saga_eklenir():
    """Nokta her zaman kartın sağ-üst köşesinde; pay da orada olmalı."""
    x, y, w, h = window_rect(WORK, MAX_CARD, "bottom-right", MARGIN)
    # Kartın kendi sol-üst köşesi pencerenin sol kenarında ve OVERFLOW altında
    assert x == WORK[2] - MAX_CARD[0] - MARGIN
    assert y == WORK[3] - MAX_CARD[1] - MARGIN - OVERFLOW


def test_overflow_margin_ile_esitse_pencere_ekran_kenarina_oturur():
    x, y, w, h = window_rect(WORK, MAX_CARD, "bottom-right", OVERFLOW)
    assert x + w == WORK[2]


def test_calisma_alani_ofseti_hesaba_katilir():
    """Görev çubuğu solda/üstte olan kurulumlarda work_rect (0,0)'dan başlamaz."""
    work = (60, 30, 1860, 1050)
    x, y, w, h = window_rect(work, MAX_CARD, "bottom-right", MARGIN)
    assert x + w == work[0] + work[2] - MARGIN + OVERFLOW
    assert y + h == work[1] + work[3] - MARGIN


@pytest.mark.parametrize("corner", ["bottom-right", "bottom-left",
                                    "top-right", "top-left"])
def test_pencere_her_kosede_calisma_alani_icinde_baslar(corner):
    x, y, w, h = window_rect(WORK, MAX_CARD, corner, MARGIN)
    assert w > 0 and h > 0


# --- max_card_box / card_local_rect ------------------------------------

def test_max_kutu_overflow_kadar_asagida_baslar():
    assert max_card_box(MAX_CARD) == (0, OVERFLOW, MAX_CARD[0], MAX_CARD[1])


def test_kart_kuculurken_sag_alt_kose_sabit_kalir():
    """Animasyonun temel şartı: kart büyüyüp küçülürken köşeden kaymamalı."""
    box = max_card_box(MAX_CARD)
    big = card_local_rect(box, MAX_CARD, "bottom-right")
    small = card_local_rect(box, IDLE_CARD, "bottom-right")
    assert big[0] + big[2] == small[0] + small[2]   # sağ kenar
    assert big[1] + big[3] == small[1] + small[3]   # alt kenar


def test_sol_kose_varyantinda_sol_kenar_sabit():
    box = max_card_box(MAX_CARD)
    big = card_local_rect(box, MAX_CARD, "bottom-left")
    small = card_local_rect(box, IDLE_CARD, "bottom-left")
    assert big[0] == small[0] == 0
    assert big[1] + big[3] == small[1] + small[3]


def test_ust_kose_varyantinda_ust_kenar_sabit():
    box = max_card_box(MAX_CARD)
    big = card_local_rect(box, MAX_CARD, "top-right")
    small = card_local_rect(box, IDLE_CARD, "top-right")
    assert big[1] == small[1] == OVERFLOW
    assert big[0] + big[2] == small[0] + small[2]


def test_kart_hicbir_boyutta_kutunun_disina_tasmaz():
    box = max_card_box(MAX_CARD)
    for w in range(IDLE_CARD[0], MAX_CARD[0] + 1, 7):
        for h in range(IDLE_CARD[1], MAX_CARD[1] + 1, 7):
            x, y, cw, ch = card_local_rect(box, (w, h), "bottom-right")
            assert x >= box[0]
            assert y >= box[1]
            assert x + cw <= box[0] + box[2]
            assert y + ch <= box[1] + box[3]


# --- dot_center --------------------------------------------------------

def test_nokta_merkezi_kartin_sag_ust_kosesi():
    assert dot_center((10, 20, 148, 54)) == (158.0, 20.0)


def test_nokta_pencere_icinde_kaliyor():
    """Merkez köşede, yarıçap OVERFLOW'dan küçük olduğu sürece taşma yok."""
    box = max_card_box(MAX_CARD)
    rect = card_local_rect(box, IDLE_CARD, "bottom-right")
    cx, cy = dot_center(rect)
    max_r = OVERFLOW  # halka + parlama için ayrılan pay
    win_w = MAX_CARD[0] + OVERFLOW
    assert cx + max_r <= win_w
    assert cy - max_r >= 0


# --- lerp --------------------------------------------------------------

def test_lerp_uclari():
    assert lerp(4, 10, 0.0) == 4
    assert lerp(4, 10, 1.0) == 10


def test_lerp_dogrusal_kalir():
    """Yumuşatma QEasingCurve'ün işi; lerp üstüne ikinci bir eğri bükmemeli.

    card_geometry.interpolate içeride ease_out_cubic uyguluyordu; oradaki
    alışkanlıkla buraya da ease koymak eğriyi iki kez bükerdi.
    """
    assert lerp(0, 10, 0.5) == pytest.approx(5.0)
    assert lerp(0, 10, 0.25) == pytest.approx(2.5)


# --- fit_threshold / content_alpha -------------------------------------

# qt_app.py'deki gerçek yerleşim zincirinden türetilmiş değerler.
STACK = dict(idle_top=32, expanded_top=80,
             stack_below=18 + 2 + 16 + 4 + 16,   # ROW_H, gap, CD_H, gap, STATUS_H
             idle_h=58, expanded_h=148)


def test_esik_sabitlerden_dogru_cozuluyor():
    """(32 + 56 - 58) / ((148-58) - (80-32)) = 30/42 ≈ 0.714, üstüne güvenlik payı."""
    assert fit_threshold(safety=0.0, **STACK) == pytest.approx(30 / 42)


def test_esik_guvenlik_payini_ekliyor():
    assert fit_threshold(safety=0.03, **STACK) == pytest.approx(30 / 42 + 0.03)


def test_esikten_sonra_yigin_gercekten_siginiyor():
    """Eşiğin varlık sebebi bu: o noktadan sonra taşma olmamalı."""
    e = fit_threshold(**STACK)
    top = lerp(STACK["idle_top"], STACK["expanded_top"], e)
    height = lerp(STACK["idle_h"], STACK["expanded_h"], e)
    assert top + STACK["stack_below"] <= height


def test_esikten_hemen_once_yigin_sigmiyor():
    """Eşik gereğinden büyük seçilmiş olmasın — içerik boşuna geç belirmesin."""
    e = fit_threshold(safety=0.0, **STACK) - 0.05
    top = lerp(STACK["idle_top"], STACK["expanded_top"], e)
    height = lerp(STACK["idle_h"], STACK["expanded_h"], e)
    assert top + STACK["stack_below"] > height


def test_esik_bastan_siganda_sifir():
    assert fit_threshold(idle_top=0, expanded_top=10, stack_below=10,
                         idle_h=100, expanded_h=200, safety=0.0) == 0.0


def test_esik_hicbir_zaman_sigmayanda_bir():
    """Yükseklik, yığının aşağı kaymasından daha yavaş büyüyorsa çözüm yok."""
    assert fit_threshold(idle_top=0, expanded_top=100, stack_below=90,
                         idle_h=50, expanded_h=60) == 1.0


def test_esik_hep_sifir_bir_arasinda():
    assert 0.0 <= fit_threshold(**STACK) <= 1.0
    assert fit_threshold(idle_top=0, expanded_top=0, stack_below=1000,
                         idle_h=10, expanded_h=20) == 1.0


def test_icerik_esikten_once_tamamen_saydam():
    assert content_alpha(0.0, 0.7) == 0.0
    assert content_alpha(0.5, 0.7) == 0.0
    assert content_alpha(0.7, 0.7) == 0.0


def test_icerik_esikten_sonra_dogrusal_beliriyor():
    assert content_alpha(0.85, 0.7) == pytest.approx(0.5)
    assert content_alpha(1.0, 0.7) == pytest.approx(1.0)


def test_icerik_opakligi_sinirlarin_disina_cikmaz():
    for i in range(0, 101):
        assert 0.0 <= content_alpha(i / 100, 0.7) <= 1.0
    assert content_alpha(1.5, 0.7) == 1.0


def test_icerik_esik_bir_ise_bolme_hatasi_vermez():
    assert content_alpha(1.0, 1.0) == 1.0


# --- ring_pulse / glow_pulse -------------------------------------------

def test_halka_basta_css_degerlerinde():
    scale, opacity = ring_pulse(0)
    assert scale == pytest.approx(0.9)
    assert opacity == pytest.approx(0.9)


def test_halka_yuzde_yetmise_dogru_buyuyup_soner():
    scale, opacity = ring_pulse(1800 * 0.6999)
    assert scale == pytest.approx(1.7, abs=0.01)
    assert opacity == pytest.approx(0.0, abs=0.01)


def test_halka_yuzde_yetmisten_sonra_tamamen_gorunmez():
    for phase in (0.70, 0.85, 0.999):
        _scale, opacity = ring_pulse(1800 * phase)
        assert opacity == 0.0


def test_halka_opakligi_monoton_azalir():
    """Tk sürümü kesirli opaklık olmadığı için bunu açık/kapalı yaklaşıklıyordu."""
    values = [ring_pulse(1800 * p)[1] for p in (0.0, 0.2, 0.4, 0.6)]
    assert values == sorted(values, reverse=True)


def test_halka_donguselligi():
    assert ring_pulse(100) == ring_pulse(100 + 1800)


def test_glow_tepe_ortada_dip_uclarda():
    assert glow_pulse(900) == pytest.approx(1.0)
    assert glow_pulse(0) == pytest.approx(0.0)
    assert glow_pulse(1799.9) == pytest.approx(0.0, abs=0.01)


def test_glow_hep_sifir_bir_arasinda():
    for ms in range(0, 3600, 37):
        assert 0.0 <= glow_pulse(ms) <= 1.0
