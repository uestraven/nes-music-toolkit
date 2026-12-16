; -----------------------------------------------------------------------------
; header_lab.s -- NES 2.0 header for the standalone audio laboratory ROM.
;
; It differs from `header.s`, the benchmark header, in exactly two declarations,
; both because the laboratory is a program a person operates rather than a
; measurement harness:
;
;   * the default expansion device is declared as the STANDARD CONTROLLER. The
;     benchmark ROMs read no controller at all and declare none, which is the
;     honest declaration for them and the wrong one here;
;   * the CHR-ROM bank carries a generated text font rather than being
;     zero-filled, so the declaration is load-bearing: a player or emulator that
;     honoured a zero CHR count would render nothing.
;
; Reference: https://www.nesdev.org/wiki/NES_2.0 (read 2026-12-16).
; -----------------------------------------------------------------------------

.segment "HEADER"
        .byte $4E, $45, $53, $1A    ; "NES", $1A
        .byte 4                     ; PRG-ROM: 4 * 16 KiB = 64 KiB
        .byte 1                     ; CHR-ROM: 1 * 8 KiB (the text font)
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
        .byte $01                   ; default expansion device: standard
                                    ;          controller -- this ROM reads one
