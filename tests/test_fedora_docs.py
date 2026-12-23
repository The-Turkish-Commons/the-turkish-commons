"""Fedora guides: AsciiDoc inline markup, po4a comments, fetch and pack, and the reader."""

from __future__ import annotations

import json
import tarfile
from datetime import date
from pathlib import Path

import pytest

from the_turkish_commons.core.doc_markup import asciidoc_inline
from the_turkish_commons.core.po import parse_po, skip_reason, translated_pages
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.sources.fedora_docs import (
    SOURCE,
    FedoraDocsReader,
    best_files,
    version_order,
)
from the_turkish_commons.sources.fedora_fetch import (
    GUIDES,
    FedoraFetchError,
    fetch,
    forge_file_url,
    forge_tree_url,
    notice_license,
    pack,
)
from the_turkish_commons.sources.registry import SourceInputs


@pytest.mark.parametrize(
    ("text", "plain"),
    [
        ("bilgi için link:++https://fedoraproject.org/wiki/B++[Hatalar] sayfasına", None),
        ("sitede link:++https://www.theforeman.org/++[] adresinde", None),
        ("Bu nedenle [command]#%ksappend# komutu", "Bu nedenle %ksappend komutu"),
        (
            "[application]*Samba*, _Common Internet File System_ (`CIFS`) ve {MAJOROS}",
            "Samba, Common Internet File System (`CIFS`) ve {MAJOROS}",
        ),
        ("kbd:[Super] tuşuna", "Super tuşuna"),
        ("indexterm:[parola,eskitme]Parola süresi", "Parola süresi"),
        ("xref:Boot_Options.adoc#tabl-sources[Kurulum Kaynakları] bölümü", None),
        ("<<pxe-dhcpd,PXE>> yapılandırması", "PXE yapılandırması"),
        ('`--format="[{blank}]_biçim_pass:attributes[{blank}]"` seçeneği', None),
        ("inst.repo=http://pass:attributes[{blank}]_anamakine_/yol", None),
        ('yazacaktır "`MetaWindowX11`" der', "yazacaktır \u201cMetaWindowX11\u201d der"),
        ("belgeler.footnote:[Özgür, link:https://www.gnu.org/x.html[]]", None),
        ("{nbsp}a{nbsp}b", "a b"),
        ("https://fedoraproject.org[Fedora] sitesi", "Fedora sitesi"),
        ("menu:Etkinlikler[Uygulamalar > Ayarlar] menüsü", None),
        ("* komutunun geçtiği yerler", "* komutunun geçtiği yerler"),
        ("satır bir +\nsatır iki", "satır bir\nsatır iki"),
        ("image:title_logo.svg[Fedora Logosu]", ""),
        ("dosya_adı ve 3*4 kalır", "dosya_adı ve 3*4 kalır"),
    ],
)
def test_asciidoc_inline(text: str, plain: str | None) -> None:
    expected = {
        "bilgi için link:++https://fedoraproject.org/wiki/B++[Hatalar] sayfasına": (
            "bilgi için Hatalar sayfasına"
        ),
        "sitede link:++https://www.theforeman.org/++[] adresinde": (
            "sitede https://www.theforeman.org/ adresinde"
        ),
        "xref:Boot_Options.adoc#tabl-sources[Kurulum Kaynakları] bölümü": (
            "Kurulum Kaynakları bölümü"
        ),
        '`--format="[{blank}]_biçim_pass:attributes[{blank}]"` seçeneği': (
            '`--format="biçim"` seçeneği'
        ),
        "inst.repo=http://pass:attributes[{blank}]_anamakine_/yol": (
            "inst.repo=http://anamakine/yol"
        ),
        "belgeler.footnote:[Özgür, link:https://www.gnu.org/x.html[]]": (
            "belgeler. (Özgür, https://www.gnu.org/x.html)"
        ),
        "menu:Etkinlikler[Uygulamalar > Ayarlar] menüsü": (
            "Etkinlikler > Uygulamalar > Ayarlar menüsü"
        ),
    }
    assert asciidoc_inline(text) == (plain if plain is not None else expected[text])


PO = """\
# Ali Veli <ali@example.org>, 2026.
msgid ""
msgstr ""
"Language: tr\\n"

#. type: Title =
#: ./pages/Kurulum.adoc:1
#, no-wrap
msgid "Installing"
msgstr "Kurulum"

#. type: Plain text
#: ./pages/Kurulum.adoc:3
msgid "Run *dnf* to install the [application]*Anaconda* package."
msgstr ""
"Paketi kurmak için *dnf* çalıştırın; [application]*Anaconda* ve gereken "
"diğer paketler kurulur."

#. type: delimited block -
#: ./pages/Kurulum.adoc:7
#, no-wrap
msgid "# dnf install anaconda\\n"
msgstr "# dnf install anaconda (tr)\\n"

#. type: Target for macro image
#: ./pages/Kurulum.adoc:9
msgid "anaconda.png"
msgstr "anaconda-tr.png"

#. type: Plain text
#: ./pages/Kurulum.adoc:11
msgid "Untranslated."
msgstr ""

#~| msgid "Old text"
#~ msgid "Old"
#~ msgstr "Eski"
"""


def test_po_comments_and_non_prose() -> None:
    entries = parse_po(PO)
    assert entries[1].comments == ("type: Title =",)
    reasons = [skip_reason(entry) for entry in entries]
    assert reasons == ["header", None, None, "non_prose", "non_prose", "untranslated", "obsolete"]
    skipped: dict[str, int] = {}
    pages = translated_pages(entries, skipped)
    assert [len(page.entries) for page in pages] == [2]
    assert skipped == {"header": 1, "non_prose": 2, "untranslated": 1, "obsolete": 1}


NOTICE_40 = """\
msgid ""
msgstr ""

#. type: Plain text
#: ./pages/_partials/Legal_Notice.adoc:2
msgid ""
"The text of and illustrations in this document are licensed by Red Hat under "
"a Creative Commons Attribution\u2013Share Alike 4.0 International license."
msgstr ""
"Bu belgenin metni Red Hat tarafından Creative Commons Atıf-AynıLisanslaPaylaş 4.0 "
"Uluslararası lisansıyla lisanslanmıştır."
"""
NOTICE_30 = NOTICE_40.replace("Share Alike 4.0 International", "Share Alike 3.0 Unported")


def test_notice_license() -> None:
    assert notice_license(NOTICE_40) == "CC-BY-SA-4.0"
    assert notice_license(NOTICE_30) == "CC-BY-SA-3.0"
    assert notice_license("no license here") is None


def fake_site(guide_files: dict[str, dict[str, str]]) -> tuple[dict[str, bytes], list[str]]:
    """Responses by URL for the guides' tree listings and files, and the log of requests."""
    responses: dict[str, bytes] = {}
    for guide, commit in GUIDES.items():
        files = guide_files.get(guide, {})
        tree = [{"path": f"po/tr/{path}", "type": "blob"} for path in files]
        tree += [{"path": "po/tr/f36/nav.po", "type": "blob"}, {"path": "pot", "type": "tree"}]
        responses[forge_tree_url(guide, 1)] = json.dumps({"tree": tree, "truncated": True}).encode()
        responses[forge_tree_url(guide, 2)] = json.dumps(
            {"tree": None, "truncated": False}
        ).encode()
        for path, text in files.items():
            responses[forge_file_url(guide, commit, path)] = text.encode()
    return responses, []


def getter(responses: dict[str, bytes], log: list[str]):  # type: ignore[no-untyped-def]
    def get(url: str, dest: Path) -> None:
        log.append(url)
        if dest.exists():
            return
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(responses[url])

    return get


OLD_PAGE = PO
NEW_PAGE = PO.replace(
    '"Paketi kurmak için *dnf* çalıştırın; [application]*Anaconda* ve gereken "\n'
    '"diğer paketler kurulur."',
    "",
)


@pytest.fixture
def site() -> tuple[dict[str, bytes], list[str]]:
    return fake_site(
        {
            "fedora-install-guide": {
                "f35/pages/Kurulum.po": OLD_PAGE,
                "f36/pages/Kurulum.po": NEW_PAGE,  # newer, but only its title is translated
                "f35/pages/_partials/Legal_Notice.po": NOTICE_30,
                "f36/pages/_partials/Legal_Notice.po": NOTICE_40,
            }
        }
    )


def test_fetch_pack_and_read(tmp_path: Path, site: tuple[dict[str, bytes], list[str]]) -> None:
    responses, log = site
    output = tmp_path / "fetch"
    assert fetch(output, getter(responses, log), limit=1) == {"forge_files": 1, "downloaded": 1}
    counts = fetch(output, getter(responses, log))
    assert counts == {"forge_files": 4, "downloaded": 3}
    assert not any(url.endswith("nav.po") for url in log)

    tar = tmp_path / "raw" / "fedora.tar"
    summary = pack(output, tar, date(2026, 12, 20))
    assert summary["files"] == 4
    again = pack(output, tmp_path / "again.tar", date(2026, 12, 20))
    assert again["sha256"] == summary["sha256"]  # the same files make the same tar
    with tarfile.open(tar) as archive:
        names = archive.getnames()
        manifest = json.loads(archive.extractfile(names[0]).read())  # type: ignore[union-attr]
    assert names[0] == "manifest.json"
    records = {r["path"]: r for r in manifest["files"]}
    old = records["forge/fedora-install-guide/f35/pages/Kurulum.po"]
    assert old["license"] == "CC-BY-SA-3.0"
    assert old["license_evidence"].endswith("/f35/pages/_partials/Legal_Notice.po")
    assert records["forge/fedora-install-guide/f36/pages/Kurulum.po"]["license"] == "CC-BY-SA-4.0"

    paths = tmp_path / "paths.txt"
    paths.write_text("fedora.tar\n", encoding="utf-8")
    reader = SOURCE.build_reader(
        SourceInputs(tmp_path / "raw", ("fedora.tar",), paths), {"source_id": "fedora_docs_tr"}
    )
    assert isinstance(reader, FedoraDocsReader)
    documents = {d.metadata["source_doc_id"]: d for d in reader.read_file("fedora.tar")}
    page = documents["fedora-install-guide/f35/pages/Kurulum.adoc"]
    assert page.text == (
        "Kurulum\n\nPaketi kurmak için dnf çalıştırın; Anaconda ve gereken diğer paketler kurulur."
    )
    assert page.metadata["title"] == "Kurulum"
    assert page.metadata["license"] == "CC-BY-SA-3.0"
    assert page.metadata["is_translation"] is True
    assert "fedora-install-guide/f36/pages/Kurulum.adoc" not in documents
    notices = [d for d in documents.values() if d.metadata["source_doc_id"].endswith("Notice.adoc")]
    assert notices
    assert {d.metadata[REJECTION_KEY]["reason"] for d in notices} == {"legal_notice"}
    assert REJECTION_KEY not in page.metadata


def test_pack_needs_a_notice(tmp_path: Path) -> None:
    responses, log = fake_site({"fedora-install-guide": {"f35/pages/Kurulum.po": PO}})
    output = tmp_path / "fetch"
    fetch(output, getter(responses, log))
    with pytest.raises(FedoraFetchError, match="no Legal Notice"):
        pack(output, tmp_path / "x.tar", date(2026, 12, 20))


def test_best_files() -> None:
    records = [
        {"path": "a", "project": "g", "page": "p.po", "version": "f26"},
        {"path": "b", "project": "g", "page": "p.po", "version": "f40"},
        {"path": "c", "project": "g", "page": "p.po", "version": "rawhide"},
        {"path": "d", "project": "g", "page": "q.po", "version": "f30"},
    ]
    assert [r["path"] for r in best_files(records, {"a": 10, "b": 10, "c": 2, "d": 0})] == [
        "b",
        "d",
    ]
    assert version_order("main") < version_order("f26") < version_order("f9999")
    assert version_order("f40") < version_order("rawhide")


def test_reader_checks_the_manifest(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    with tarfile.open(raw / "bad.tar", "w") as archive:
        info = tarfile.TarInfo("x.po")
        archive.addfile(info)
    paths = tmp_path / "paths.txt"
    paths.write_text("bad.tar\n", encoding="utf-8")
    reader = SOURCE.build_reader(
        SourceInputs(raw, ("bad.tar",), paths), {"source_id": "fedora_docs_tr"}
    )
    assert isinstance(reader, FedoraDocsReader)
    with pytest.raises(ValueError, match=r"manifest\.json"):
        list(reader.read_file("bad.tar"))


STUB = """\
msgid ""
msgstr ""

#. type: Title ===
#: ./pages/Stub.adoc:1
#, no-wrap
msgid "Additional Resources"
msgstr "Ek Kaynaklar"

#. type: Title ====
#: ./pages/Stub.adoc:3
#, no-wrap
msgid "Installed Documentation"
msgstr "Kurulu Belgeler"

#. type: Plain text
#: ./pages/Stub.adoc:5
msgid "For example:"
msgstr "Örneğin:"
"""
INTRO = """\
msgid ""
msgstr ""

#. type: Title =
#: ./pages/Intro.adoc:1
#, no-wrap
msgid "Basic System Configuration"
msgstr "Temel Sistem Yapılandırması"

#. type: Plain text
#: ./pages/Intro.adoc:3
msgid "This part covers basic tasks."
msgstr ""
"Bu bölüm klavye, tarih ve saat yapılandırması gibi temel sistem yönetimi "
"görevlerini kapsar."
"""


def test_headings_only(tmp_path: Path) -> None:
    responses, log = fake_site(
        {
            "fedora-system-administrators-guide": {
                "f40/pages/Stub.po": STUB,
                "f40/pages/Intro.po": INTRO,
                "f40/pages/_partials/Legal_Notice.po": NOTICE_30,
            }
        }
    )
    output = tmp_path / "fetch"
    fetch(output, getter(responses, log))
    pack(output, tmp_path / "raw" / "f.tar", date(2026, 12, 20))
    paths = tmp_path / "paths.txt"
    paths.write_text("f.tar\n", encoding="utf-8")
    reader = SOURCE.build_reader(
        SourceInputs(tmp_path / "raw", ("f.tar",), paths), {"source_id": "fedora_docs_tr"}
    )
    assert isinstance(reader, FedoraDocsReader)
    documents = {
        d.metadata["source_doc_id"].rsplit("/", 1)[-1]: d for d in reader.read_file("f.tar")
    }
    assert documents["Stub.adoc"].metadata[REJECTION_KEY]["reason"] == "headings_only"
    assert REJECTION_KEY not in documents["Intro.adoc"].metadata  # 12 words for 1 title
