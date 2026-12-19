# Marvel & DC Comics Reader — Android APK

An Android app for reading Marvel and DC comics from
[readcomicsonline.ru](https://readcomicsonline.ru/), with a browsable catalog,
an in-app page reader, and a saved library. Built **entirely without Java,
Gradle, or the Android SDK** — the whole toolchain is pure Python + a single
`aapt2` binary.

**Deliverable:** [`dist/marvel-dc-comics-reader.apk`](dist/marvel-dc-comics-reader.apk)
(signed, v1 + v2, minSdk 21 / targetSdk 34). Install it on any Android device:
allow "install from unknown sources", then open the APK.

## Features

- **Home** — hot comics rail, latest releases, and a *Continue Reading* shelf.
- **Browse Marvel / DC** — publisher catalogs with title filter and paging.
- **Comic detail** — cover, synopsis, status, genres, author, chapter list
  (sortable newest/oldest), *Read First*, *Continue*, *Add to Library*.
- **Reader** — vertical lazy-loaded pages, tap zones (left/right thirds =
  previous/next chapter, center = fullscreen), live page counter, automatic
  position save/restore, end-of-chapter card.
- **Library** — saved comics, continue-reading, and reading history
  (localStorage-backed).

## How it works

The app is a thin native shell (`MainActivity` in hand-assembled Dalvik
bytecode) that hosts a WebView pointed at a self-contained SPA
(`app/src/main/assets/index.html`). The SPA fetches pages from
`readcomicsonline.ru` directly at runtime and parses the HTML with `DOMParser`
(no server of our own):

- `parseCards` — comic cards from category/list pages (slug from `/comic/{slug}`
  links, covers from the CDN `/uploads/manga/{slug}/cover/` path, view counts).
- `parseComic` — detail pages (chapters via `/comic/{slug}/{chapter}` links,
  name/date fallbacks, status/author/genre/synopsis).
- `parseChapter` — reader pages (all chapter images are embedded in page 1's
  DOM; images deduped and sorted by `NN-` prefix into reading order).

These parsers are covered by `tests/test_parsers.js` against fixtures modeled
on the live site's markup (33 assertions).

## Repository layout

| Path | What |
| --- | --- |
| `build.py` | Full build pipeline + verification (see below) |
| `tools/dexasm.py` | Pure-Python Dalvik DEX assembler (DSL) |
| `tools/signer.py` | Pure-Python zip aligner + v1 JAR & v2 APK signer |
| `app/src/dex/activity_def.py` | `MainActivity` bytecode definition |
| `app/src/main/AndroidManifest.xml` | Manifest (package `com.comics.marveldc`) |
| `app/src/main/assets/index.html` | The complete reader SPA |
| `app/src/main/res/` | Launcher icon + strings |
| `keys/` | Release key + self-signed cert (keep for updates!) |
| `tests/test_parsers.js` | Parser test suite (jsdom-based) |
| `dist/marvel-dc-comics-reader.apk` | The signed APK deliverable |

## Building

```sh
python3 -m venv tools/venv
tools/venv/bin/pip install cryptography androguard
tools/venv/bin/python build.py
```

`build.py` will auto-download `aapt2` (from the `aapt2` wheel on PyPI) and the
`android.jar` stubs (from the Sable `android-platforms` mirror) on first run.
It then:

1. `aapt2 compile` + `aapt2 link` the resources and manifest (assets included).
2. Assembles `classes.dex` from `activity_def.build_dex()` with `tools/dexasm.py`
   (bytecode checked against `androguard` disassembly).
3. Packs a 4-byte-aligned APK, signs with **v1** (JAR/PKCS#7, SHA-256) and
   **v2** (APK Signing Block, RSA-2048/SHA-256) using `tools/signer.py`.
4. Verifies the result: androguard structural checks, then an **independent
   cryptographic verification** of both signature schemes (v2 content digest
   recomputed per chunked SHA-256 scheme and RSA-verified; v1 MANIFEST.MF
   digests checked against zip entries, PKCS#7 parsed). Cross-checked with
   `androguard`'s v2 parser and `apksigcopier`.

## Tests

```sh
npm install --prefix /tmp jsdom        # test-only dependency
NODE_PATH=/tmp/node_modules node tests/test_parsers.js
# -> 33 passed, 0 failed
```

## Notes & limitations

- The site is scraped live at runtime; markup drift can break the parsers.
  Search is best-effort (the site's search endpoint returns no suggestions for
  simple params, so the app tries several params and falls back to
  client-side filtering over Marvel/DC listings).
- `usesCleartextTraffic` is enabled so images over plain HTTP still load.
- The release key in `keys/` is self-signed. Keep it if you plan to publish
  updates — Android requires updates to be signed with the same key.
- This project is for personal/educational use; comic content belongs to its
  respective publishers and the source site.
