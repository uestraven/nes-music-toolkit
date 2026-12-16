; -----------------------------------------------------------------------------
; shim_famistudio.s -- HMP-0 Candidate A: the FamiStudio Sound Engine.
;
; The whole configuration is supplied here rather than by editing the vendored
; engine, which is what FAMISTUDIO_CFG_EXTERNAL exists for. The feature set is
; chosen to match the NES JRPG Engine's constraints, and each decision that
; costs or saves resources says why:
;
;   * NTSC only. The hardware contract is NTSC (HMP-0 §3). PAL support would
;     add a second note table and the dual-region adjust.
;   * No audio expansion. Not authorised (HMP-0 §11).
;   * DPCM OFF by default. The engine's $4012 sample pointer addresses
;     $C000-$FFC0, so a DPCM sample must live in one of the two FIXED banks,
;     and bank 63 is ratified at zero remaining authorised capacity while
;     bank 62 has one 1,507-byte free run. Switching it on is a separate
;     measured configuration (`-D BENCH_DPCM=1`) so that the cost of DPCM is
;     priced on its own, as HMP-0 §11 requires.
;   * Sound effects ON with two streams. HMP-0 §11 requires sound effects,
;     priority and music-channel interruption and restoration; the engine
;     implements all three by mixing SFX over the music output buffer.
;   * FAMISTUDIO_CFG_THREAD OFF. It exists for calling sfx_play from a
;     different thread than the update. The engine integration would call both
;     from the main thread, so it buys nothing and costs four stack bytes and
;     eight cycles per update.
;
; Build variants are selected with -D so that one source file produces every
; measured configuration and the configurations cannot drift apart.
;   BENCH_MINIMAL=1  notes and instruments only
;   BENCH_DPCM=1     add DPCM support
;   BENCH_NO_SFX=1   drop the sound-effect streams
; -----------------------------------------------------------------------------

.include "bench.inc"

FAMISTUDIO_CFG_EXTERNAL = 1

.define FAMISTUDIO_CA65_ZP_SEGMENT   AUDIOZP
.define FAMISTUDIO_CA65_RAM_SEGMENT  AUDIORAM
.define FAMISTUDIO_CA65_CODE_SEGMENT AUDIOCODE

FAMISTUDIO_CFG_NTSC_SUPPORT  = 1
FAMISTUDIO_CFG_PAL_SUPPORT   = 0

.ifdef BENCH_DPCM
    FAMISTUDIO_CFG_DPCM_SUPPORT = 1
.else
    FAMISTUDIO_CFG_DPCM_SUPPORT = 0
.endif

.ifdef BENCH_NO_SFX
    FAMISTUDIO_CFG_SFX_SUPPORT = 0
    FAMISTUDIO_CFG_SFX_STREAMS = 0
.else
    FAMISTUDIO_CFG_SFX_SUPPORT = 1
    FAMISTUDIO_CFG_SFX_STREAMS = 2
.endif

.ifdef BENCH_MINIMAL
    FAMISTUDIO_CFG_SMOOTH_VIBRATO    = 0
    FAMISTUDIO_USE_RELEASE_NOTES     = 0
    FAMISTUDIO_USE_VOLUME_TRACK      = 0
    FAMISTUDIO_USE_PITCH_TRACK       = 0
    FAMISTUDIO_USE_SLIDE_NOTES       = 0
    FAMISTUDIO_USE_VIBRATO           = 0
    FAMISTUDIO_USE_ARPEGGIO          = 0
    FAMISTUDIO_USE_DUTYCYCLE_EFFECT  = 0
.else
    FAMISTUDIO_CFG_SMOOTH_VIBRATO    = 1
    FAMISTUDIO_USE_RELEASE_NOTES     = 1
    FAMISTUDIO_USE_VOLUME_TRACK      = 1
    FAMISTUDIO_USE_PITCH_TRACK       = 1
    FAMISTUDIO_USE_SLIDE_NOTES       = 1
    FAMISTUDIO_USE_VIBRATO           = 1
    FAMISTUDIO_USE_ARPEGGIO          = 1
    FAMISTUDIO_USE_DUTYCYCLE_EFFECT  = 1
.endif

FAMISTUDIO_USE_FAMITRACKER_TEMPO = 0
FAMISTUDIO_USE_VOLUME_SLIDES     = 0
FAMISTUDIO_USE_NOISE_SLIDE_NOTES = 0
FAMISTUDIO_USE_DELTA_COUNTER     = 0
FAMISTUDIO_USE_PHASE_RESET       = 0
FAMISTUDIO_CFG_THREAD            = 0

.include "famistudio_ca65.s"

.import music_data_bench
.ifndef BENCH_NO_SFX
.import sfx_data_bench
.endif

.segment "AUDIOCODE"

.proc bench_audio_init
        lda #1                      ; 1 = NTSC; ignored in an NTSC-only build
        ldx #<music_data_bench
        ldy #>music_data_bench
        jsr famistudio_init
.ifndef BENCH_NO_SFX
        ldx #<sfx_data_bench
        ldy #>sfx_data_bench
        jsr famistudio_sfx_init
.endif
        lda #0                      ; song 0
        jsr famistudio_music_play
        rts
.endproc

.proc bench_audio_update
.ifdef BENCH_SFX_EVERY
.ifndef BENCH_NO_SFX
        ; Scenario 5: concurrent music and sound effects. A sound effect is
        ; started every BENCH_SFX_EVERY frames, alternating between the two
        ; streams, so that the measured frames include BOTH the per-frame
        ; mixing cost of an active effect and the cost of starting one.
        ; Triggered from the ROM rather than injected by the host, because the
        ; cost of `famistudio_sfx_play` belongs inside the measured window.
        inc bench_phase
        lda bench_phase
        cmp #BENCH_SFX_EVERY
        bcc :+
        lda #0
        sta bench_phase
        lda bench_tmp
        eor #$01
        sta bench_tmp               ; alternate the effect number
        beq @stream0
        ldx #FAMISTUDIO_SFX_CH1     ; X is the stream's byte OFFSET, not its
        lda #1                      ; index: the streams are 15 bytes apart
        bne @go
@stream0:
        ldx #FAMISTUDIO_SFX_CH0
        lda #0
@go:
        jsr famistudio_sfx_play
:
.endif
.endif
        ; One tail call, so the measured window is the engine's own work plus
        ; the three cycles this jmp costs. The harness reports the jsr and the
        ; rts separately rather than folding them into the engine's figure.
        jmp famistudio_update
.endproc
