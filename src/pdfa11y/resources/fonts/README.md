# Bundled fonts

Liberation Fonts 2.1.5 (TrueType), metric-compatible substitutes for the PDF standard fonts. pdfa11y embeds a
subset of them in place of a non-embedded Helvetica, Times or Courier (PDF/UA-1 7.21.4.1), and only when every
glyph the document uses has the same advance width (design decision D30).

* Source: <https://github.com/liberationfonts/liberation-fonts/releases> (release 2.1.5,
  `liberation-fonts-ttf-2.1.5.tar.gz`, SHA-256 `7191c669bf38899f73a2094ed00f7b800553364f90e2637010a69c0e268f25d0`),
  downloaded 2026-11-12.
* Licence: SIL Open Font License 1.1, see `LICENSE-OFL.txt` (Reserved Font Names: Liberation; Arimo, Tinos,
  Cousine). The files are unmodified; embedding subsets in documents is permitted by the OFL.

SHA-256 of the files:

```
bd62a0672d0b9b6710b01df434c80ad54fa5f0835207eb7b17b7a761463067bb  LiberationMono-Bold.ttf
79451f3c09fe25116098853b7a2ca6e2436220ccc11af022979adbcf195be130  LiberationMono-BoldItalic.ttf
605c01c711b44480a7508d349dfbf3264e81fa43d69e61cfa7d10b86e764c4d1  LiberationMono-Italic.ttf
f2b83c763e8afd21709333370bed4774337fae82267937e2b5aea7e2fbd922c1  LiberationMono-Regular.ttf
788abee4c806d660e8aee46689dd8540cd4bb98da03dcc9d171ce3efd99a9173  LiberationSans-Bold.ttf
698da70fc191cc5f33ad4d6d3fe830fe4624b898ea2e3169955928b7c491f1ee  LiberationSans-BoldItalic.ttf
e5bae5c4cde31f22142753855f4f8fb86da6ff39955ed3c0a11248b0d16948b0  LiberationSans-Italic.ttf
76d04c18ea243f426b7de1f3ad208e927008f961dc5945e5aad352d0dfde8ee8  LiberationSans-Regular.ttf
d754ba427cfe0bca54ae052384baa8f842da5bd6550ad4da024ac441e7a7d5ce  LiberationSerif-Bold.ttf
f17db8af71e24d2066b587546021d4f0b296be389512b658dec3c09affeb11a7  LiberationSerif-BoldItalic.ttf
0e3dea9f8d613e006ccfa62201f33e265d19167bd0907725c3e145368b04fc2e  LiberationSerif-Italic.ttf
058ea80864aef09a23f45cbec2bb5400bc3dfbdea01c3f10538a21fcb497fb74  LiberationSerif-Regular.ttf
```

## Latin Modern Math (reference shapes, D75)

`latinmodern-math.otf` (Latin Modern Math 1.959, the Computer Modern design with Unicode values) is **not embedded**
in documents. pdfa11y renders its glyphs as reference shapes to identify glyphs of embedded TeX math fonts whose
names or ToUnicode entries are wrong (e.g. `/onequarter` drawing “=”, `01030000000029.pdf`).

* Source: <https://mirrors.ctan.org/fonts/lm-math/opentype/latinmodern-math.otf>, downloaded 2026-11-22,
  SHA-256 `6075562b771f8b82f0c179e363389684f2dd09de30038269e2628e504bd7be0f`.
* Licence: GUST Font License (an instance of the LaTeX Project Public License), see `GUST-FONT-LICENSE.txt`
  (<https://mirrors.ctan.org/fonts/lm-math/doc/GUST-FONT-LICENSE.txt>). The file is unmodified.
