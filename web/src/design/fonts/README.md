# HM Sans, HM Mono

Latin letters and figures of the user interface. Subsets of IBM Plex Sans (400, 500, 600, 700) and IBM Plex Mono (400, 600),
Copyright IBM Corp., SIL Open Font License 1.1 (`OFL.txt`). "Plex" is a reserved font name, so the modified files carry the
names HM Sans and HM Mono. Chinese characters come from the system font (HarmonyOS Sans SC, PingFang SC, Microsoft YaHei UI).

Rebuild: `npm pack @fontsource/ibm-plex-sans @fontsource/ibm-plex-mono`, then subset U+0020-007E, U+00A0-00FF and the
punctuation listed in `../fonts.css` with fontTools (`pyftsubset`, features kern mark ccmp locl tnum zero case) and set the name table.
