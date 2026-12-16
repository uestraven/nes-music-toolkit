; -----------------------------------------------------------------------------
; header.s -- NES 2.0 header for the benchmark ROMs.
;
; NES 2.0 rather than iNES, and mapper 4 / NTSC, so that the benchmark cartridge
; is the same KIND of cartridge as the engine's. It differs deliberately in two
; ways, both recorded here rather than left to be discovered:
;
;   * 64 KiB of PRG instead of 512 KiB. Bank count does not change a driver's
;     behaviour; a smaller image builds faster. Per-bank figures from this ROM
;     are comparable with the engine's; total-capacity figures are not.
;   * no PRG-NVRAM. The engine has 8 KiB of battery-backed save RAM; no audio
;     candidate under evaluation wants any of it, so the benchmark declares
;     none and the question is answered by that rather than measured.
;
; Reference: https://www.nesdev.org/wiki/NES_2.0 (read 2026-12-16).
; -----------------------------------------------------------------------------

.segment "HEADER"
        .byte $4E, $45, $53, $1A    ; "NES", $1A
        .byte 4                     ; PRG-ROM: 4 * 16 KiB = 64 KiB
        .byte 1                     ; CHR-ROM: 1 * 8 KiB
        .byte $40                   ; flags 6: mapper low nibble 4, no trainer,
                                    ;          no battery, mapper-controlled
                                    ;          mirroring bit clear
        .byte $08                   ; flags 7: mapper high nibble 0,
                                    ;          bits 3-2 = 10b -> NES 2.0
        .byte $00                   ; mapper high bits and submapper: both 0
        .byte $00                   ; PRG/CHR size MSB nibbles: both 0
        .byte $00                   ; PRG-RAM / PRG-NVRAM shift counts: none
        .byte $00                   ; CHR-RAM / CHR-NVRAM shift counts: none
        .byte $00                   ; CPU/PPU timing: 0 = NTSC
        .byte $00                   ; vs. system / extended console: none
        .byte $00                   ; miscellaneous ROM count: none
        .byte $00                   ; default expansion device: 1 = standard
                                    ;          controller would be $01; this ROM
                                    ;          reads no controller at all
