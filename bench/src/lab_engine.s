; -----------------------------------------------------------------------------
; lab_engine.s -- the vendored playback runtime, configured for the laboratory
;                 ROM.
;
; The configuration is supplied here through FAMISTUDIO_CFG_EXTERNAL rather than
; by editing the vendored engine, which HMP-2 section 4 forbids without
; escalation. It is deliberately the SAME feature set as the qualification
; builds in `shim_famistudio.s`, because a laboratory that auditioned
; instruments under a different configuration from the one the CPU budget was
; measured against would be auditioning something the project cannot ship.
;
; The one difference from the benchmark shim is that this file provides no
; `bench_audio_*` wrapper: the laboratory calls `famistudio_init`,
; `famistudio_music_play`, `famistudio_sfx_play` and `famistudio_update`
; directly, because it has to select songs and fire effects at runtime rather
; than play one fixed song.
;
;   * NTSC only. The hardware contract is NTSC.
;   * No expansion audio and no DPCM. Neither is authorised.
;   * Sound effects ON with two streams, which is what the qualification builds
;     measure and what the effect library is authored against.
;   * SMOOTH VIBRATO OFF. HMP-2 section 4 keeps it disabled, and it is disabled
;     here for the same reason it is disabled there: it moves the pulse period
;     through the sweep unit, leaving $4003 stale, so nothing that reads
;     registers -- an oracle or the host APU model that renders the review
;     audio -- can observe the pitch correctly.
; -----------------------------------------------------------------------------

.include "bench.inc"

FAMISTUDIO_CFG_EXTERNAL = 1

.define FAMISTUDIO_CA65_ZP_SEGMENT   AUDIOZP
.define FAMISTUDIO_CA65_RAM_SEGMENT  AUDIORAM
.define FAMISTUDIO_CA65_CODE_SEGMENT AUDIOCODE

FAMISTUDIO_CFG_NTSC_SUPPORT  = 1
FAMISTUDIO_CFG_PAL_SUPPORT   = 0
FAMISTUDIO_CFG_DPCM_SUPPORT  = 0

FAMISTUDIO_CFG_SFX_SUPPORT   = 1
FAMISTUDIO_CFG_SFX_STREAMS   = 2

FAMISTUDIO_CFG_SMOOTH_VIBRATO = 0

FAMISTUDIO_USE_RELEASE_NOTES     = 1
FAMISTUDIO_USE_VOLUME_TRACK      = 1
FAMISTUDIO_USE_VOLUME_SLIDES     = 1
FAMISTUDIO_USE_PITCH_TRACK       = 1
FAMISTUDIO_USE_SLIDE_NOTES       = 1
FAMISTUDIO_USE_VIBRATO           = 1
FAMISTUDIO_USE_ARPEGGIO          = 1
FAMISTUDIO_USE_DUTYCYCLE_EFFECT  = 1

FAMISTUDIO_USE_FAMITRACKER_TEMPO = 0
FAMISTUDIO_USE_NOISE_SLIDE_NOTES = 0
FAMISTUDIO_USE_DELTA_COUNTER     = 0
FAMISTUDIO_USE_PHASE_RESET       = 0
FAMISTUDIO_CFG_THREAD            = 0

.include "famistudio_ca65.s"

; The laboratory imports these by name. The vendored engine already exports
; them; this file exists to pin the configuration they are built with.
