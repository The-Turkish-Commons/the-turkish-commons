"""Detection of Turkish text written without Turkish letters ("ASCII Turkish").

Text such as "bugun hava cok guzel oldugu icin" is Turkish typed on a keyboard
without ç ğ ı ö ş ü. Correctly spelled Turkish has roughly one such letter in
every ten, so a long text with almost none is either not Turkish or ASCII
Turkish. To tell the two apart, the rule counts words that only occur in ASCII
Turkish: the ASCII forms of frequent words that need a Turkish letter
("icin", "degil", "buyuk"). Forms that are also correct Turkish words ("sinir",
"koy", "mudur") or common English words and abbreviations ("gore", "once", "sure",
"isi") are not in the list.

The thresholds are provisional and will be tuned on labelled samples.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from the_turkish_commons.core.decision import KEEP, Decision, reject

_WORD = re.compile(r"[^\W\d_]+")
_TURKISH_LETTER = re.compile("[çğıöşüÇĞİÖŞÜ]")

FOLDED_WORDS: frozenset[str] = frozenset(
    # A word block is easier to review than a list of quoted strings.
    """
    acik agac agir alisveris arasi arasinda arkadas asagi ayri bagli baska baskan baskani
    basladi basari basarili bati bazi bircok bolge bolgesi bolum boyle bugun bulunmaktadir
    butun buyuk buyuksehir calisan calisma cesitli cevre cicek cikan cikis cikti cocuk
    cocuklar cogu cogunlukla cok cunku degerli deger degil degisik disari disinda dogdu dogu
    dogum donem donemi doneminde dort dugun dunya dunyanin dusuk dusunce duzen edilmistir
    egitim eger gecen gecmis gelisme gelmistir gercek gercekten giris gorev gorus gosterdi
    gostermek goz guc gucu guclu guney guvenlik guzel hakkimizda hakkinda hic hicbir hukumet
    icin icinde icinden ilce ilcesi iletisim iliski isci islem isletme kadin kaldi
    kardes karsi karsilik kayit kisa kisi kisiler kisinin kismi kiz kizi kucuk lutfen
    muhendis musteri muzik nufus nufusu odeme odul ogrenci ogrenciler ogretim
    ogretmen oglu olcu oldugu oldugunda oldugundan oldugunu olmaktadir olmus olmustur
    olusan oncesi onemli onunde ornek oyle ozel ozellikle saglamak saglik sarki satis sayisi
    sehir sehri sekilde sey seyler sifre simdi sinif sirasinda sirket sonrasi soyle soyledi
    soz sozlesme tarafindan tesekkur turkce turkiye turlu ucret ucretsiz ulke ulkenin unlu
    universite uretim urun urunler ust uye uyelik uzere uzerinde uzerine yapilan yapilmasi
    yapmistir yapti yasam yasayan yasinda yazi yil yili yilinda yillik yonelik yonetim
    yonunde yuksek yuz
    """.split()  # noqa: SIM905
)
"""ASCII forms of frequent Turkish words that are spelled with ç ğ ı ö ş or ü."""


@dataclass(frozen=True, slots=True)
class AsciiTurkishStats:
    letters: int
    turkish_letters: int
    words: int
    folded_words: int


def ascii_turkish_stats(text: str) -> AsciiTurkishStats:
    words = _WORD.findall(text)
    return AsciiTurkishStats(
        letters=sum(map(len, words)),
        turkish_letters=len(_TURKISH_LETTER.findall(text)),
        words=len(words),
        folded_words=sum(1 for word in words if word.lower() in FOLDED_WORDS),
    )


@dataclass(frozen=True, slots=True)
class AsciiTurkishRule:
    """Reject documents that look like ASCII Turkish.

    A document is rejected when it has at least ``min_letters`` letters, at
    most ``max_turkish_letter_ratio`` of them are Turkish letters, and at least
    ``min_folded_words`` words (and ``min_folded_word_ratio`` of all words) are
    ASCII-only forms from ``FOLDED_WORDS``. Shorter texts are kept: there is
    not enough evidence either way.
    """

    min_letters: int = 100
    max_turkish_letter_ratio: float = 0.01
    min_folded_words: int = 3
    min_folded_word_ratio: float = 0.03

    def __call__(self, text: str) -> Decision:
        stats = ascii_turkish_stats(text)
        if stats.letters < self.min_letters:
            return KEEP
        turkish_ratio = stats.turkish_letters / stats.letters
        folded_ratio = stats.folded_words / stats.words
        if (
            turkish_ratio <= self.max_turkish_letter_ratio
            and stats.folded_words >= self.min_folded_words
            and folded_ratio >= self.min_folded_word_ratio
        ):
            return reject(
                "ascii_turkish",
                f"turkish_letters={turkish_ratio:.4f} folded_words={folded_ratio:.3f}",
            )
        return KEEP
