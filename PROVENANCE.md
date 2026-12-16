# Content change notes and provenance

Where the pages and media of this repository come from, and what was changed when they were copied. How to work
with the repository is described in [README.md](README.md).

## Repairs of the imported pages (16 November 2026)

- News pages keep their original dates, heading IDs and links to the original articles; a short introduction says
  that they are an archive.
- The contact pages had three maps embedded as inline PNG data, which DokuWiki does not display. The images were
  saved as media files (table below). Two Prague thumbnails that no longer exist were replaced by links to their
  source. The phone number is plain text, because DokuWiki treated the `tel:` link as a missing wiki page.
- The hardware pages say that the data is a snapshot and link to the current MetaCentrum portal.
- The elements showcase marks its sample figures and cards as examples and contains a video and an image example.

### Replaced links

| Previous link | Replacement |
| --- | --- |
| CS/EN contacts: Prague / České Budějovice / Plzeň inline PNG data | `:contacts:prague-map.png` / `:contacts:ceske-budejovice-map.png` / `:contacts:plzen-map.png` |
| EN About links `en:about:meta`, `en:devel`, `en:devel:virtualization`, `en:results` | The corresponding `:start` pages |
| CS About/contact links `cs:vo`, and CS About `cs:vo:auger` | `cs:vo:start`, `cs:vo:auger:start` |
| CS MetaVO grid link `cs:sluzby:grid` | `cs:sluzby:grid:start` |
| CS/EN contact link `tel:420234680222` | Plain text `+420 234 680 222` |

### Media made or extracted for this repository

| File | Origin | SHA-256 |
| --- | --- | --- |
| `:contacts:prague-map.png` | Inline image of the original contact page | `092681b1c9c460f8aa34e6234278011602e24ee6af90581fef22e41e8178be54` |
| `:contacts:ceske-budejovice-map.png` | Inline image of the original contact page | `f180967a86e792233708fbc7085519c5b6df31728dcf956426607119e00a66bd` |
| `:contacts:plzen-map.png` | Inline image of the original contact page | `08f1244fe282496d4d16a394c687c8b8d2ef4b1af75ddb6d731bf7ccd8c5dadf` |
| `:demo:embedding-sample.webm` | Made with FFmpeg: a two-second silent blue frame for the video example | |

The contact maps come from the MetaCentrum website; their original author and licence are not known. The video was
made with:

```sh
ffmpeg -hide_banner -loglevel error -f lavfi \
  -i 'color=c=0x204A70:s=480x270:r=10:d=2' -an -c:v libvpx -b:v 50k \
  data/media/demo/embedding-sample.webm
```

## Local copies of media and news (26 November 2026)

### Media provenance

Downloaded on 2026-11-26 so pages no longer load them from other sites. The bytes are unchanged; this records where
they came from, not a redistribution permission.

| Local media | Used on | Source URL | SHA-256 |
| --- | --- | --- | --- |
| `:resources:metacentrum-hw-map-2016.png` (400×256 PNG) | `cs:start`, `en:start` (HW map) | `https://www.metacentrum.cz/export/sites/metacentrum/images/mapkaMC_2016_oranz.png_20180039.png` | `0ded4a75c2a1fc783bd564bce61c25cf1e970964f929766c3189a0a27edb05c8` |
| `:news:2026:webinar-metacentrum-cloud-banner.png` (1200×240 PNG) | `news:2026-11-12-webinar-metacentrum-cloud` (cs, en) | `https://metavo.metacentrum.cz/export/sites/meta/images/other/Webinar_bannerx12x.png_524804141.png` | `56242690435c0008f9735218087a0012f2a99d3f59a790a92360bbf316788971` |
| `:news:2026:scratch-types-overview.png` (801×447 PNG) | `news:2026-10-16-multijob-scratch` (cs, en) | `https://metavo.metacentrum.cz/export/sites/meta/images/other/image-scratch-en.png_2027164944.png` | `8b2e3bb7d2e7b5e47ee7f5ce17a14b9495824162bbccbfc83dd3c048e0b48615` |
| `:news:2026:webinar-local-software-installation-banner.png` (800×160 PNG) | `news:2026-10-03-webinar-local-software-installation` (cs, en) | `https://metavo.metacentrum.cz/export/sites/meta/images/other/webinar4_banner.png_1380295843.png` | `e8eeb282e57c87b5b3d32d5969e0a43194716da080993a6bf07a0fab6f058ff2` |
| `:news:2026:seminar-metacentrum-2026-cs.png` (800×400 PNG) | `cs:news:2026-09-02-metacentrum-seminar-cesnet-conference-2026` | `https://metavo.metacentrum.cz/export/sites/meta/images/other/seminar-metacentrum5-mensi.png_1380298540.png` | `3f5814bdc2910ba24805be537f696dfb7c0634a95d1b7f5e87b0f793a177b09a` |
| `:news:2026:seminar-metacentrum-2026-en.jpg` (800×400 JPEG) | `en:news:2026-09-02-metacentrum-seminar-cesnet-conference-2026` | `https://metavo.metacentrum.cz/export/sites/meta/images/other/seminar-metacentra5-EN.jpg_1380298540.jpg` | `e6c265664934b68dddd666722950996944dbf09e79317fce139ef039321f2bfa` |

### News text provenance

The six newest articles in each language were taken on 2026-11-26 from the MetaVO news lists
`https://metavo.metacentrum.cz/cs/news/news.jsp` and `https://metavo.metacentrum.cz/en/news/news.jsp`.
Each article is the page `news:YYYY-MM-DD-name` (date from the MetaVO byline) and ends with a link to its original
`https://metavo.metacentrum.cz/{cs,en}/news/novinka_2026_00NN.html`:

| Page name (cs and en) | MetaVO item |
| --- | --- |
| `2026-11-12-webinar-metacentrum-cloud` | `novinka_2026_0027` |
| `2026-10-27-webinar-local-software-installation-recording` | `novinka_2026_0026` |
| `2026-10-16-multijob-scratch` | `novinka_2026_0024` |
| `2026-10-08-metacentrum-seminar-2026-recap` | `novinka_2026_0023` |
| `2026-10-03-webinar-local-software-installation` | `novinka_2026_0022` |
| `2026-09-02-metacentrum-seminar-cesnet-conference-2026` | `novinka_2026_0021` |

The HTML was converted to DokuWiki syntax (inline styles, empty blocks and spacers dropped; headings, lists, bold
text, tables and links kept; relative MetaVO links made absolute). The two embedded YouTube players were left out
because the wiki allows no iframes; the playlist link in the same article remains. Obvious typos fixed: cs
"opatřetn" → "opatřen", "odkazy ne předchozí" → "odkazy na předchozí", "školících" → "školicích", "titulky: ." →
"titulky.", "Ve dne ch" → "Ve dnech"; en "vidorecording" → "video recording", "opertations" → "operations",
"**D**etailed" link text joined; titles of item 0021 "(30. 9. -1. 10. 2026)" → "(30. 9. – 1. 10. 2026)".
Older articles (2010–2013) stay as the historical archive.
