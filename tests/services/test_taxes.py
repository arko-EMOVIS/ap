"""GST and QST from a PDF's text. All vendors and numbers are made up."""

import pytest

from ap.taxes import Found, amounts_of, find, lines_of, settle


def read(text, amount=1149.75):
    r = settle(find("Fictional Vendor Ltd, invoice for services\n" + text), amount)
    return r.state, r.gst, r.qst, r.hst, r.other


BOTH = ("certain", 50.0, 99.75, 0.0, 0.0)


@pytest.mark.parametrize(
    "text",
    [
        "Subtotal 1,000.00\nGST 5% 50.00\nQST 9.975% 99.75\nTotal 1,149.75",
        "Sous-total 1 000,00 $\nTPS (5 %) 50,00 $\nTVQ (9,975 %) 99,75 $\nTotal 1 149,75 $",
        "Sous-total : 1\u00a0000,00\nT.P.S. : 50,00\nT.V.Q. : 99,75\nMontant dû 1\u202f149,75",
        "Montant avant taxes 1.000,00\nTPS 50,00\nTVQ 99,75\nTotal 1.149,75",
        # nothing says the net: both match their rates on it
        "Consulting 1,000.00\nGST 50.00\nQST 99.75\nTotal due CAD$1,149.75",
        "GST 5.00% 50.00   QST 9.975% 99.75   Total 1,149.75",
        "GST/TPS 50.00\nQST/TVQ 99.75\nTotal 1,149.75",
        "GST/HST 5% 50.00\nPST/QST 9.975% 99.75\nTotal 1,149.75".replace("PST/", ""),
        # the registration number on the same line
        "GST (123456789 RT0001) 50.00\nQST (1234567890 TQ0001) 99.75\nTotal 1,149.75",
        "GST # 123 456 789 RT 0001  50.00\nQST # 1234567890 TQ 0001  99.75\nTotal 1,149.75",
        # and by itself
        "GST No. 123456789 RT0001\nQST No. 1234567890 TQ0001\nSubtotal 1,000.00\nGST 50.00\n"
        "QST 99.75\nTotal 1,149.75",
        # the base is printed too
        "GST 5% on 1,000.00 50.00\nQST 9.975% on 1,000.00 99.75\nTotal 1,149.75",
        "TPS 5% de 1 000,00  50,00\nTVQ 9,975% de 1 000,00  99,75\nTotal 1 149,75",
        # in columns
        "Subtotal  GST  QST  Total\n1,000.00  50.00  99.75  1,149.75",
        "Subtotal GST QST Total\n1,000.00 50.00 99.75 1,149.75",
        "Subtotal\nGST 5%\nQST 9.975%\nTotal\n1,000.00\n50.00\n99.75\n1,149.75",
        "Subtotal\n1,000.00\nGST\n50.00\nQST\n99.75\nTotal\nCAD\n1,149.75",
        "50.00 GST\n99.75 QST\n1,149.75 Total",
        # several lines
        "GST 20.00\nQST 39.90\nGST 30.00\nQST 59.85\nSubtotal 1,000.00\nTotal 1,149.75",
        "Total GST 50.00\nTotal QST 99.75\nTotal 1,149.75",
        "GST total: 50.00\nQST total: 99.75\nInvoice total: 1,149.75",
        # printed twice
        "GST 50.00\nQST 99.75\nTotal 1,149.75\nRemittance\nGST 50.00\nQST 99.75\nTotal 1,149.75",
        # included
        "Total (taxes included) 1,149.75\nGST included 50.00\nQST included 99.75",
        "Total taxes incluses 1 149,75\nDont TPS 50,00\nDont TVQ 99,75",
        "Goods and Services Tax (GST) 50.00\nQuebec Sales Tax (QST) 99.75\nTotal 1,149.75",
        "Taxe sur les produits et services 50,00\nTaxe de vente du Québec 99,75\nTotal 1 149,75",
    ],
)
def test_certain_when_the_arithmetic_agrees(text):
    assert read(text) == BOTH


@pytest.mark.parametrize(
    "text",
    [
        "Subtotal (1,000.00)\nGST (50.00)\nQST (99.75)\nTotal (1,149.75)",
        "Subtotal -1,000.00\nGST -50.00\nQST -$99.75\nTotal -$1,149.75",
        "Credit memo\nSubtotal 1,000.00\nGST 50.00\nQST 99.75\nTotal credit 1,149.75 CR",
    ],
)
def test_credit_memos_print_the_sign_in_many_ways(text):
    assert read(text, -1149.75) == BOTH


def test_two_cents_off_is_the_vendors_rounding_and_three_is_not():
    text = "Subtotal 1,000.00\nGST 50.0{}\nQST 99.75\nTotal 1,149.75"
    assert read(text.format(2))[0] == "certain"
    assert read(text.format(3))[0] == "likely"


def test_only_gst():
    text = "Subtotal 1,000.00\nGST 50.00\nTotal 1,050.00"
    assert read(text, 1050) == ("certain", 50.0, 0.0, 0.0, 0.0)
    assert read("GST 50.00\nTotal 1,050.00", 1050) == ("certain", 50.0, 0.0, 0.0, 0.0)
    # the tracker's total has more in it than GST explains: a tax was not read
    assert read("GST 50.00\nQST: see below\nTotal 1,149.75") == ("likely", 50.0, None, None, None)


def test_hst_is_never_called_gst():
    want = ("certain", 0.0, 0.0, 130.0, 0.0)
    assert read("Subtotal 1,000.00\nHST 13% 130.00\nTotal 1,130.00", 1130) == want
    assert read("Subtotal 1,000.00\nGST/HST 130.00\nTotal 1,130.00", 1130) == want
    assert read("TPS/TVH 13 % 130,00\nTotal 1 130,00", 1130) == want


def test_a_net_that_is_printed_does_not_say_which_tax_it_is():
    """HST on a part of the invoice: the sum is right, and it is still not GST."""
    text = "Subtotal 1,200.00\nGST/HST {}130.00\nTotal 1,330.00"
    assert read(text.format("13% "), 1330)[1:4] == (0.0, 0.0, 130.0)
    r = settle(find("Fictional Vendor Ltd services\n" + text.format("")), 1330)
    assert (r.state, r.gst, r.hst, r.joint) == ("likely", None, 130.0, True)
    assert read(text.format("13% ").replace("/HST", ""), 1330)[1:4] == (0.0, 0.0, 130.0)
    # plain GST that is not 5% of anything on the PDF
    assert read("Subtotal 1,200.00\nGST 45.00\nTotal 1,245.00", 1245)[0] == "likely"
    # both at their rates on one part of the subtotal
    text = "Subtotal 1,200.00\nGST 50.00\nQST 99.75\nTotal 1,349.75"
    assert read(text, 1349.75) == BOTH
    assert read("Subtotal 1,000.00\nGST/HST 5% 50.00\nTotal 1,050.00", 1050)[:2] == (
        "certain", 50.0)  # fmt: skip


def test_every_amount_of_a_tax_is_accounted_for():
    text = "Services 1,000.00\nGST 50.00\nQST 99.75\nBooks 400.00\nGST 20.00\nTotal 1,569.75"
    assert read(text, 1569.75) == ("likely", 70.0, 99.75, None, None)
    # the second one without cents: not read, so the first proves nothing
    assert read(text.replace("20.00", "20"), 1569.75)[0] != "certain"
    one = "Fees without tax 420.00\nGST 50.00 20.00\nQST 99.75\nTotal 1,569.75"
    assert read(one, 1569.75)[0] != "certain"
    lines = "GST 20.00\nQST 39.90\nGST 30.00\nQST 59.85\n"
    assert read(lines + "Total GST 50.00\nTotal QST 99.75\nTotal 1,149.75") == BOTH
    again = "GST 50.00\nQST 99.75\nTotal 1,149.75\n"
    assert read("Sub-total 1,000.00\n" + again * 3) == BOTH


@pytest.mark.parametrize(
    "line", ["Taxes 149.75", "Taxes included", "Sales tax 149.75", "Total TTC 1,149.75",
             "Total including tax 1,149.75", "GST: see below"],
)  # fmt: skip
def test_a_tax_that_is_named_is_never_no_tax(line):
    for net in ("1,000.00", "1,149.75"):
        text = f"Subtotal {net}\n{line}\nTotal 1,149.75"
        assert read(text)[0] == "unclear", net


def test_a_tax_invoice_is_only_a_title():
    text = "Tax Invoice\nSubtotal 500.00\nTotal 500.00"
    assert read(text, 500) == ("certain", 0.0, 0.0, 0.0, 0.0)


def test_an_amount_no_invoice_has():
    assert amounts_of("9" * 400 + ".00") == []
    assert read("GST " + "9" * 5000 + ".00\nTotal 1,149.75")[0] == "unclear"


def test_a_scan_with_a_line_of_text_below_it():
    footer = "Scanned by the made-up office printer on the second floor"
    assert settle(find(footer), 100).state == "scan"
    assert settle(find(footer + "\nTotal 500"), 100).state == "silent"


def test_another_provinces_tax():
    text = "Subtotal 1,000.00\nGST 50.00\nPST 7% 70.00\nTotal 1,120.00"
    assert read(text, 1120) == ("certain", 50.0, 0.0, 0.0, 70.0)
    assert read(text.replace("PST", "TVP"), 1120) == ("certain", 50.0, 0.0, 0.0, 70.0)


def test_part_of_the_invoice_has_no_tax():
    text = "Work 1,000.00\nFees without tax 200.00\nGST 50.00\nQST 99.75\nTotal 1,349.75"
    assert read(text, 1349.75) == BOTH
    # but not when the tracker has another total than the PDF
    assert read(text, 1400.00)[0] == "likely"


def test_the_trackers_amount_is_not_the_pdfs_total():
    assert read("Subtotal 1,000.00\nGST 50.00\nQST 99.75\nTotal 1,149.75", 1000)[0] == "likely"


def test_without_an_amount_in_the_tracker_the_printed_total_counts():
    assert read("Subtotal 1,000.00\nGST 50.00\nQST 99.75\nTotal 1,149.75", None) == BOTH


def test_no_tax():
    none = ("certain", 0.0, 0.0, 0.0, 0.0)
    assert read("Subtotal 500.00\nGST 0.00\nQST 0.00\nTotal 500.00", 500) == none
    assert read("Subtotal 500.00\nTotal 500.00", 500) == none
    assert read("Advice 500.00\nTotal 500.00", 500)[0] == "silent"


def test_a_registration_number_alone_does_not_prove_that_there_is_no_tax():
    text = "GST No. 123456789 RT0001\nSubtotal 500.00\nTotal 500.00"
    assert read(text, 500)[0] == "unclear"
    assert read("Call before 3.30 PST\nGST 50.00\nQST 99.75\nTotal 1,149.75") == BOTH


def test_named_without_an_amount_is_not_readable():
    assert read("GST No. 123456789 RT0001\nPay by 12/31/2026\nTotal 1,149.75")[0] == "unclear"
    assert read("Taxes included\nTotal 1,149.75")[0] == "unclear"
    r = settle(find("Fictional Vendor Ltd services\nGST/QST 149.75\nTotal 1,149.75"), 1149.75)
    assert (r.state, r.together) == ("unclear", True)


def test_two_answers_are_none():
    """Two different amounts beside one label, and no total to tell which."""
    assert read("GST 50.00\nGST 12.00\nQST 99.75\nTotal 900.00", 900)[0] == "unclear"


def test_a_rate_and_a_registration_number_are_never_amounts():
    f = find("Made up vendor of many things\nGST 5.00% 123456789 RT0001\nQST 9.975 % 1234567890")
    assert f.amounts == {}
    assert f.named == ["gst", "qst"]


def test_labels_inside_other_words_do_not_count():
    f = find("See https://example.test/gstock for 50.00\nSubtotally 12.00, quantity 3")
    assert (f.named, f.amounts) == ([], {})


def test_a_scan():
    assert settle(find(" \n \n"), 100).state == "scan"
    assert settle(find("SAP 5500000001\nSAP"), 100).state == "scan"
    assert settle(Found(damaged=True), 100).state == "damaged"


def test_an_amount_with_a_quantity_before_it():
    assert amounts_of("2 150.00") == [150.0, 2150.0]
    assert amounts_of("1 234,56") == [234.56, 1234.56]
    assert amounts_of("1,234.56") == [1234.56]
    assert read("TPS 2 50.00\nTVQ 99.75\nTotal 1149.75") == BOTH


def test_words_of_a_page_become_lines():
    words = [
        (300, 10, 340, 20, "50.00"), (10, 10.5, 30, 20.5, "GST"), (33, 10, 45, 20, "5%"),
        (10, 30, 30, 40, "QST"), (300, 30, 340, 40, "99.75"),
    ]  # fmt: skip
    assert lines_of(words) == "GST 5%  50.00\nQST  99.75"
