# HMP-0 baseline, established at the start of HMP-1

Recorded 2026-12-16. HMP-1 section 2 requires the starting revision, working-tree
status, artifact identities and regression baseline be established before work begins.

| Item | Value |
|---|---|
| Starting revision | `80919c3411a1ff74031a33ff0ff7cf6fba191d22` |
| Committed | 2026-12-16 09:50:47 +0000 |
| Working tree at that revision | **clean** |
| Branch | `main` (no upstream; nothing published) |
| HMP-1 development branch | `hmp1-language-and-compiler` |
| Regression baseline | **46 tests, 0 failures, 0 skips**, ~165 s |
| Toolchain | cc65 2.19, tarball SHA-256 `157b8051…de77` |
| Vendored runtime | FamiStudio `5695ff65…`, file SHA-256 `e126a8f3…71fe` |

## HMP-0 artifact identities

Reproduced by `python3 -I tools/run_benchmarks.py` at the starting revision.

```
d539695c10b9c70c31745820b1a6cd2038151498c2dd7d173ff35839bed34f13  build/audio/b1-famistudio.nsf
e2a78291e1f5a17461163ab51c2b1b1464056db408b2594a5d21dba7f9e41bff  build/audio/fs-full-b1.mp3
551cc6d15fe4ab1ca61bf2b78c719ac222fcdf8229dfb6025e68d7911ac900c0  build/audio/fs-full-b1.wav
b366521d4c095379daf78914863ae01ffa726a711e0c9e668f6d9aaaf7d13f18  build/audio/fs-full-b4.mp3
0b0f302e671d15256ded2734f4a21b27b62706c5074cf68e6a150470b46a8a5c  build/audio/fs-full-b4.wav
ef899a6a2899afbc4ac05f7aae29cbe45d5e113b49531c3f3cc5b57af9be14da  build/audio/fs-full-b5-sfx.mp3
6e24cb280b4b8725458f6999cbd2ac456bfb619e0efdaaf3ba28a18735ae6afe  build/audio/fs-full-b5-sfx.wav
233959d7d1e14093096775d752b065010b44a2251586240cd602a309959d6b02  build/audio/fs-full-b6.mp3
56f6986b7084b642dccc3f7567b3fa4be3019a0897721d1a23816ddf58f4fe85  build/audio/fs-full-b6.wav
f4fb83985078da63a522f5c061224b803240d4a6fc6ccfa73d70021ac9982f5c  build/audio/nmtc-b1.mp3
d671c37d87b912ee09dba6ac9a278cc1fec76328cc3265957adf0644ee9a0474  build/audio/nmtc-b1.wav
60d7d4fb7e332879bdcc3cedcd2c52fa280cb550cd910f6ebce3b0cac2dfcd65  build/bench/baseline/baseline.nes
60d7d4fb7e332879bdcc3cedcd2c52fa280cb550cd910f6ebce3b0cac2dfcd65  build/bench/baseline-recheck/baseline-recheck.nes
0ccb183647ae649c68e86d6fc548d4e719b55f7176bb612162241ea005d4361d  build/bench/fs-dpcm-b1/fs-dpcm-b1.nes
0628410efc8de104fedcac520874a4e4ab5576a3049ee7e3ca9d539614e7c541  build/bench/fs-full-b1/fs-full-b1.nes
0a407ddb5c8b5a9979c9e2d1c7d297a9c5ce82024b1600e632bfd55e145482c9  build/bench/fs-full-b2/fs-full-b2.nes
31f576c509c6b2bfa8817a2114cb22c0baf564caaf2474b8b94d7cfbf6bacd01  build/bench/fs-full-b3/fs-full-b3.nes
27a2a377ebd4ce654fd753ee4aee5760064a71e1e368e24c821a86fa2d779f46  build/bench/fs-full-b4/fs-full-b4.nes
aa0d0ddc695e6f4a48c8e5227b1fa9d0912da9792605a076bfcec4ea60039cdd  build/bench/fs-full-b5-sfx/fs-full-b5-sfx.nes
c0d2e78edc2e71a183c32d28fce645279860b4a41c4e29b0ea7d6a3e4450d0df  build/bench/fs-full-b6/fs-full-b6.nes
eb24344f2bfb479993596482321fa40a4c8f9632f8e3d2a56ceb258f352dbfa3  build/bench/fs-min-b1/fs-min-b1.nes
15b64fae3c9d87c6891ea06760d09bc13dc12b6c03e7a3b75d48b60c4599d165  build/bench/fs-nosfx-b1/fs-nosfx-b1.nes
c9be123271ea8b240b475aad73bed554a540ad97d92ae20348f46aebd6e10f87  build/bench/nmtc-b1/nmtc-b1.nes
662b66ff665ec147cf99c6ac93033c7990ba9c1af8134124b2c02e688c179ad9  build/bench/nmtc-b3/nmtc-b3.nes
```

`baseline-recheck.nes` is the determinism control and is byte-identical to
`baseline.nes` by construction.
