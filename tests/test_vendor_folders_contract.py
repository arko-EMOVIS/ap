from apagent.vendor_folders import FolderDirectory, FolderMatch


def _m(**kw):
    base = dict(company="1391", supplier_id="100200", vendor_name="Acme Tools", folder="Acme",
                how="exact")
    base.update(kw)
    return FolderMatch(**base)


def test_usable_only_when_exact_history_or_approved():
    assert _m().usable
    assert _m(how="history").usable
    assert not _m(how="confirm").usable
    assert _m(how="confirm", approved=True).usable
    assert not _m(how="none", folder=None).usable
    assert not _m(how="exact", folder=None).usable


def test_lookup_by_supplier_id_then_name_and_never_across_companies():
    d = FolderDirectory(matches=(
        _m(),
        _m(company="1279", folder="Acme Tools (US)"),
        _m(supplier_id=None, vendor_name="No Id Vendor", folder="No Id"),
    ))
    assert d.lookup("1391", "100200", "something else").folder == "Acme"
    assert d.lookup("1279", "100200", None).folder == "Acme Tools (US)"
    assert d.lookup("1391", None, "  no id   VENDOR ").folder == "No Id"
    assert d.lookup("1320", "100200", "Acme Tools") is None
    assert d.lookup("1391", None, None) is None
