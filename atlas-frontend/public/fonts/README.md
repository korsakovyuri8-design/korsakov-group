# Atlas self-hosted fonts

Original WOFF2 files from the existing Google Fonts stylesheet, copied without modification.
The CSS retains the same family names, styles, weights, optical sizes, unicode subsets and font-display values. Only source URLs were replaced with /fonts/ paths.

- Instrument Sans: normal 400 / 500 / 600.
- JetBrains Mono: normal 400 / 500.
- Newsreader: normal and italic 400, optical-size axis 6–72.

SOURCES.json records the exact official stylesheet, download URLs, retrieval time and SHA-256 hashes.
The original SIL Open Font License files are included separately for every family. No font conversion, subsetting, renaming or font modification was performed.

The frontend requests these resources from its own origin. Google Fonts CSS/preconnect links are removed from the frontend root. This does not change any separate backend legacy HTML page.
