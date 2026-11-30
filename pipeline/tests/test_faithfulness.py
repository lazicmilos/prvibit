import pytest

from aitracker.faithfulness import Finding, check, connectives, hedges, numbers


def test_izgubljena_ograda_navodno_se_broji() -> None:
    # v1, događaj 63: izvor ima dve ograde, sažetak je zadržao jednu („navodno provalili“ → „ušli“).
    source = "Officers reportedly sprayed the crowd. Activists allegedly entered the building."
    assert hedges(source, "Policija navodno prskala okupljene\nAktivisti su navodno ušli.") == []
    (finding,) = hedges(source, "Policija navodno prskala okupljene\nAktivisti su ušli.")
    assert finding.kind == "hedge" and "2×, sažetak 1×" in finding.reason
    assert "allegedly, reportedly" in finding.reason


def test_pripisivanje_trazi_bilo_koju_ogradu_u_sazetku() -> None:
    source = "The filing accuses the rival of pressuring suppliers."
    assert hedges(source, "Tužba optužuje konkurenta za pritisak.") == []
    assert hedges(source, "Prema tužbi, konkurent je vršio pritisak.") == []
    (finding,) = hedges(source, "Konkurent je vršio pritisak na dobavljače.")
    assert "„accuses“" in finding.reason


def test_izvor_bez_ograde_ne_daje_nalaz() -> None:
    assert hedges("Nvidia paused server shipments.", "Nvidia je pauzirala isporuke.") == []


def test_broj_sa_drugim_separatorom_je_isti_broj() -> None:
    source = "Crews blew up 68 drums holding 9,700 pounds (4.4 tons)."
    text = "Uništeno je 68 bačvi sa 9.700 funti (4,4 tone)."
    assert numbers(source, text) == []
    assert numbers("It costs $59.96 and charges at 20W.", "Košta 59,96 dolara, puni do 20 W.") == []
    assert numbers("10,000mAh or two 5,000mAh chargers", "10.000 mAh ili dva od 5.000 mAh") == []
    assert numbers("Update to version 3.1.4 now.", "Ažuriranje na verziju 3.1.4.") == []


def test_promenjen_broj_daje_nalaz_po_broju() -> None:
    source = "Crews blew up 68 drums holding 9,700 pounds."
    assert numbers(source, "Uništeno je 86 bačvi sa 7.900 funti.") == [
        Finding("number", "86", "broja 86 nema u izvoru"),
        Finding("number", "7.900", "broja 7.900 nema u izvoru")]


def test_godina_mora_biti_u_izvoru() -> None:
    assert numbers("The impact happened in September 2022.", "Sudar je bio 2022. godine.") == []
    (finding,) = numbers("The impact happened in September.", "Sudar je bio 2022. godine.")
    assert finding.fragment == "2022"


def test_broj_recima_u_izvoru_podrzava_cifru() -> None:
    assert numbers("Lab tests found binding across five targets.", "Vezivanje za 5 meta.") == []


def test_ime_sa_cifrom_se_proverava_kao_broj() -> None:
    assert numbers("Volvo XC60 and GPT-6", "Volvo XC60 i GPT-6") == []
    assert [f.fragment for f in numbers("Volvo XC60", "Volvo XC90")] == ["90"]


def test_izmisljena_vremenska_veza_daje_recenicu() -> None:
    # v1, događaj 33: izvor kaže samo „as“, sažetak „usledila je nakon“.
    source = "The state banned chatbot toys as a new study found safety gaps."
    text = "Zabrana igračaka\nDržava je zabranila igračke. Odluka je usledila nakon " \
           "što je objavljeno istraživanje."
    (finding,) = connectives(source, text)
    assert finding.fragment == "Odluka je usledila nakon što je objavljeno istraživanje."
    assert "vremensku" in finding.reason


def test_izmisljen_uzrok_daje_nalaz() -> None:
    (finding,) = connectives("The firm will add one meter as it merges two apps.",
                             "Firma uvodi merač zbog toga što spaja dve aplikacije.")
    assert "„zbog“ uvodi uzročnu" in finding.reason


def test_veza_koju_izvor_ima_nije_nalaz() -> None:
    assert connectives("After the rival sued, the company filed a countersuit.",
                       "Kompanija je uzvratila nakon što ju je konkurent tužio.") == []
    assert connectives("The agency rejected objections because they were outside its remit.",
                       "Agencija je odbacila prigovore jer nisu u njenoj nadležnosti.") == []


def test_uzrok_ne_opravdava_vremensku_vezu() -> None:
    (finding,) = connectives("The ban came because of the research.",
                             "Zabrana je usledila posle istraživanja.")
    assert "vremensku" in finding.reason


def test_check_spaja_sve_provere_nad_naslovom_i_sazetkom() -> None:
    source = "Officers reportedly sprayed 12 activists."
    findings = check(source, "Policija prskala aktiviste", "Poprskana je 21 osoba.")
    assert [f.kind for f in findings] == ["hedge", "number"]
    assert check(source, "Policija navodno prskala aktiviste", "Poprskano je 12 aktivista.") == []


# --- nalazi mutacionog testiranja: zapis broja i ceo nalaz, ne samo deo poruke -------------



@pytest.mark.parametrize("source, text, missing", [
    pytest.param("It weighs 9700 pounds.", "Teži 9.700 funti.", [],
                 id="EP-separator-hiljada-prema-broju-bez-separatora"),
    pytest.param("It weighs 4.4 tons.", "Teži 44 tone.", ["44"],
                 id="EG-izgubljen-decimalni-zarez-je-drugi-broj"),
    pytest.param("Revenue was 1234.5 million.", "Prihod je 1.234,5 miliona.", [],
                 id="EP-oba-separatora-poslednji-je-decimalni"),
    pytest.param("Revenue was 1,234.5 million.", "Prihod je 1234,5 miliona.", [],
                 id="EP-decimalni-zarez-bez-separatora-hiljada"),
])
def test_numbers_zapis_broja_sa_separatorima(source: str, text: str, missing: list[str]) -> None:
    findings = numbers(source, text)

    assert [f.fragment for f in findings] == missing


def test_hedges_izgubljena_ograda_daje_nalaz_bez_fragmenta() -> None:
    findings = hedges("Officers reportedly sprayed the crowd.", "Policija je prskala okupljene.")

    assert findings == [Finding("hedge", "", "izvor ima ogradu tipa „navodno“ (reportedly) "
                                             "1×, sažetak 0×")]


def test_hedges_izgubljeno_pripisivanje_daje_ceo_nalaz() -> None:
    findings = hedges("The filing accuses the rival.", "Konkurent je kriv.")

    assert findings == [Finding("hedge", "", "izvor pripisuje tvrdnju („accuses“), a sažetak "
                                             "nema nijednu ogradu ni pripisivanje")]


def test_connectives_izmisljen_uzrok_daje_ceo_nalaz() -> None:
    sentence = "Firma uvodi merač zbog spajanja."

    findings = connectives("The firm adds a meter.", sentence)

    assert findings == [Finding("connective", sentence, "„zbog“ uvodi uzročnu vezu, a izvor "
                                                        "nema nijedan veznik te vrste")]


def test_connectives_izmisljen_sled_imenuje_vremensku_vezu() -> None:
    sentence = "Zabrana je usledila posle studije."

    findings = connectives("The state banned toys.", sentence)

    assert [(f.kind, f.reason) for f in findings] == [
        ("connective", "„usledila“ uvodi vremensku vezu, a izvor nema nijedan veznik te vrste")]
