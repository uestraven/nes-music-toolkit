#!/usr/bin/env python3
"""NMT Studio -- a local auditioning and inspection application.

HMP-5 WP D. The Executive experience is the requirement: open a .nmt, press
Play, hear the compiled composition, see the arrangement, isolate channels,
compare revisions. Usability over visual sophistication.

WHY A LOCALLY SERVED BROWSER INTERFACE

The framework choice was free (HMP-5 §11) and this one is chosen for a reason
that matters more than looks: **the browser already has the audio device.**
A desktop toolkit would need a Python audio binding -- another dependency, one
more thing to build on macOS, and the exact class of dependency that blocked
HMP-4 for a milestone. An `<audio>` element plays a WAV the server renders,
with no audio library anywhere in the stack.

It also follows from what is already true: this host has no `/dev/snd`, so
nothing here can be heard locally whatever is built. Serving audio over
loopback means the Executive's own machine plays it, which is where the
qualification has to happen anyway.

  * stdlib `http.server` only -- no Flask, no Electron, no npm, no CDN
  * one self-contained HTML page, no external asset of any kind
  * offline after install; nothing is fetched at run time
  * macOS needs only Python and the built playback backend

BOUND TO LOOPBACK, DELIBERATELY

`DEFAULT_HOST = "127.0.0.1"`. This is a single-user desktop application and the
loopback bind is its security boundary: the audience is the person at the
machine. There are no accounts, no remote access and no external service, which
is what §7 requires. The bind default is part of the deliverable, so it is a
constant here rather than something a caller has to remember to pass.

A composition path arrives from the URL, so it is resolved against the known
composition list and rejected if it is not in it. A served file path that comes
from a query string is a path-traversal hole unless it is checked against
something, and "starts with the right directory" is not that check.
"""
import html
import json
import mimetypes
import pathlib
import socketserver
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import compare as compare_mod
from . import ir, mml, playback, produce

ROOT = pathlib.Path(__file__).resolve().parent.parent

# LOOPBACK. See the module docstring: this is the application's security
# boundary and it is not configurable away by accident.
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8731

MUSIC_DIRS = ("music", "compositions")
# Per-instrument diagnostic phrases, generated from each instrument's OWN
# definition by tools/audition.py rather than hand-written -- a hand-written
# demonstration flatters the instrument it was written for. They are rendered
# through the same production path as a composition, so what an instrument
# sounds like here is what it sounds like in a piece.
AUDITION_DIR = "build/gen/auditions"
AUDITIONABLE = ("pulse1", "pulse2", "triangle", "noise")

CHANNEL_LABEL = {"pulse1": "Pulse 1", "pulse2": "Pulse 2",
                 "triangle": "Triangle", "noise": "Noise"}


def compositions():
    """Every .nmt the studio will serve, as repo-relative paths."""
    found = []
    for name in MUSIC_DIRS:
        directory = ROOT / name
        if directory.is_dir():
            found += sorted(p.relative_to(ROOT).as_posix()
                            for p in directory.glob("*.nmt"))
    return found


def auditions():
    """The instrument audition sources, keyed by instrument id.

    Mapped FORWARD from the library, not inferred backwards from filenames.
    `tools/audition.py` names a file by replacing dots with underscores, which
    is not invertible: `perc.hat_closed` becomes `perc_hat_closed`, and
    reversing that gives `perc.hat.closed`. Guessing the id from the filename
    silently lost the audition button for exactly the instruments whose id
    already contains an underscore.
    """
    directory = ROOT / AUDITION_DIR
    if not directory.is_dir():
        return {}
    from . import instrument as inst_mod
    try:
        library = inst_mod.Library.load(ROOT / "instruments")
    except inst_mod.InstrumentError:
        return {}
    out = {}
    for key in library:
        candidate = directory / ("%s.nmt" % key.replace(".", "_"))
        if candidate.exists():
            out[key] = candidate.relative_to(ROOT).as_posix()
    return out


def resolve(source):
    """A composition path from a query string, checked against the list.

    Membership, not a prefix test: `music/../../etc/passwd` starts with
    `music/` and is not a composition.
    """
    allowed = set(compositions()) | set(auditions().values())
    if source not in allowed:
        raise KeyError(source)
    return ROOT / source


def timeline(score):
    """The arrangement, as the piano roll needs it."""
    flat = score.flatten()
    out = {"length_frames": score.length_frames,
           "loop_frame": score.loop_frame,
           "channels": {}}
    for channel in AUDITIONABLE:
        events = flat.get(channel, [])
        notes = []
        current = None
        for event in events:
            if event.kind == "instrument":
                current = event.instrument
            elif event.kind == "note" and event.note is not None:
                notes.append({
                    "frame": event.frame,
                    "duration": max(1, event.duration),
                    "note": event.note,
                    "instrument": event.instrument or current,
                    # The noise channel has no pitch: showing it on a piano
                    # roll as though it had one is a lie the eye believes.
                    "percussive": channel == "noise",
                })
            elif event.kind == "rest":
                notes.append({"frame": event.frame,
                              "duration": max(1, event.duration),
                              "rest": True})
        out["channels"][channel] = notes
    out["phrases"] = sorted(score.phrases)
    return out


def inspect(source):
    path = resolve(source)
    score = mml.parse_file(path)
    flat = score.flatten()
    instruments = []
    for inst in score.instruments:
        instruments.append({
            "name": inst.name,
            "wave": inst.wave,
            "volume": inst.volume.values if inst.volume else None,
            "volume_loop": inst.volume.loop if inst.volume else None,
            "volume_release": inst.volume.release if inst.volume else None,
            "duty": inst.duty.values if inst.duty else None,
            "pitch": inst.pitch.values if inst.pitch else None,
            "arpeggio": inst.arpeggio.values if inst.arpeggio else None,
        })
    return {
        "source": source,
        "title": score.title,
        "author": score.author,
        "asset_id": score.asset_id,
        "revision": score.source_revision,
        "key": score.key,
        "tempo_bpm": score.tempo_bpm,
        "time_signature": score.time_signature,
        "length_frames": score.length_frames,
        "loop_frame": score.loop_frame,
        "seconds": round(score.length_frames / playback.NTSC_FPS, 2),
        "total_notes": sum(1 for evs in flat.values() for e in evs
                           if e.kind == "note"),
        "channels": sorted(c for c in AUDITIONABLE if flat.get(c)),
        "instruments": instruments,
        "timeline": timeline(score),
        "backends": playback.available_backends(),
    }


def qualification(source):
    """Measured qualification, or an explicit statement that there is none.

    HMP-5 WP G: a composition that has not been measured must never show a
    successful badge. The studio reports what it can prove and says "not
    measured" otherwise -- it never computes a verdict of its own.
    """
    path = resolve(source)
    score = mml.parse_file(path)
    from . import emit_famistudio
    emitter = emit_famistudio.FamiStudioEmitter(score, name="studio")
    emitter.emit()
    out = {
        "source": source,
        "source_validated": True,
        "compiler": "ok",
        "data_bytes": emitter.stats.get("total_data_bytes"),
        "instrument_count": len(score.instruments),
        "cpu": None,
        "verdict": "NOT MEASURED",
        "evidence_state": "NONE",
        "audio_provenance": playback.EMULATOR_RENDERED
        if playback.EmulatorBackend.find_library() else
        playback.MODEL_RENDERED,
        "why": "No CPU measurement is cached for this composition. Run "
               "`make cpu` to measure it; until then no production verdict "
               "exists and none is shown.",
    }
    cached = ROOT / "build/gen/cpu_demos.json"
    if cached.exists():
        try:
            rows = json.loads(cached.read_text())
        except ValueError:
            rows = []
        # MATCHED BY FINGERPRINT, NOT BY NAME. A cached measurement is valid
        # only when the source, the instrument libraries it imports, the
        # compiler and the toolchain all match what is loaded now. An asset id
        # does not change when the music does, so matching on it alone would
        # show a figure measured against a composition that no longer exists.
        try:
            key_now, _inputs = produce.cache_key(path)
        except produce.ProduceError:
            key_now = None
        for row in rows if isinstance(rows, list) else []:
            if not (row.get("asset_id")
                    and row["asset_id"] == score.asset_id):
                continue
            recorded = row.get("measurement_key")
            if recorded is None:
                out["verdict"] = "NOT MEASURED"
                out["why"] = (
                    "A measurement exists for this composition but carries no "
                    "fingerprint, so it cannot be confirmed to match the "
                    "source as it is now. Re-run `make cpu` to record one. "
                    "An unconfirmable measurement is treated as no "
                    "measurement.")
                out["evidence_state"] = "UNFINGERPRINTED"
                break
            if key_now is not None and recorded != key_now:
                out["verdict"] = "NOT MEASURED"
                out["why"] = (
                    "The cached measurement was taken against a different "
                    "source, instrument library, compiler or toolchain than "
                    "the one loaded now, so it does not describe this "
                    "composition. Re-run `make cpu`.")
                out["evidence_state"] = "STALE"
                break
            out["evidence_state"] = "CURRENT"
            if True:
                measured = row.get("measured", {})
                out["cpu"] = {
                    "worst_cycles": measured.get("max_including_effects"),
                    "music_only": measured.get("max"),
                    "median": measured.get("median"),
                    "preferred": row.get("budget", {}).get("preferred"),
                    "hard_limit": row.get("budget", {}).get("hard_limit"),
                    "bound_class": row.get("bound_class"),
                }
                out["verdict"] = row.get("verdict", "NOT MEASURED")
                out["why"] = row.get("reason", "")
            break
    return out


def compare_revisions(a, b):
    left = mml.parse_file(resolve(a))
    right = mml.parse_file(resolve(b))
    report = compare_mod.compare(left.flat_score(), right.flat_score())
    from . import emit_famistudio
    sizes = {}
    for label, score in (("a", left), ("b", right)):
        emitter = emit_famistudio.FamiStudioEmitter(score, name="studio")
        emitter.emit()
        sizes[label] = emitter.stats.get("total_data_bytes")
    return {
        "a": a, "b": b,
        "a_title": left.title, "b_title": right.title,
        "a_seconds": round(left.length_frames / playback.NTSC_FPS, 2),
        "b_seconds": round(right.length_frames / playback.NTSC_FPS, 2),
        "a_bytes": sizes["a"], "b_bytes": sizes["b"],
        "a_instruments": [i.name for i in left.instruments],
        "b_instruments": [i.name for i in right.instruments],
        "equivalence": report["equivalence"],
        "summary": report["summary"],
        "material": report["material_differences"][:40],
        "tolerated": report["tolerated_differences"][:20],
        "note": "Structural and semantic comparison of the canonical "
                "representation. PLAYBACK equivalence needs two built ROMs "
                "and is not claimed here.",
    }


def famistudio_export(source):
    """WP K step 3: write FamiStudio Text beside the composition.

    The file is written, its path returned, and NOTHING about the canonical
    source changes. Promotion is a separate, explicit act (see
    `promotion_check`), because the toolkit must never silently replace an
    authoritative NMT source with an imported revision.
    """
    path = resolve(source)
    from . import emit_fstext
    score = mml.parse_file(path)
    # NOT build/interchange: that directory is the qualification interchange
    # set, and tools/make_external_package.py copies it wholesale into the
    # Executive package. An ad-hoc export from the studio landing there added
    # a seventh file to a package whose checksum list is asserted to have
    # eighteen members, which is how it was caught.
    out = ROOT / "build/studio_export"
    out.mkdir(parents=True, exist_ok=True)
    target = out / (path.stem + "_famistudio.txt")
    target.write_text(emit_fstext.emit(score))
    return {
        "source": source,
        "exported": target.relative_to(ROOT).as_posix(),
        "bytes": target.stat().st_size,
        "next": "Edit it in FamiStudio, then bring it back with "
                "`nmt import-fstext`. The canonical source is unchanged and "
                "stays authoritative until a revision is promoted "
                "deliberately.",
        "application_verified": False,
    }


def promotion_check(source, returned):
    """WP K step 6/7: what must be reviewed BEFORE a source is replaced.

    This reports; it never promotes. Material musical differences, unsupported
    features and the change in assembled storage all have to be visible first,
    which is the whole point of the step.
    """
    from . import emit_famistudio, import_fstext
    path = resolve(source)
    original = mml.parse_file(path)
    returned_path = pathlib.Path(returned)
    if not returned_path.is_absolute():
        returned_path = ROOT / returned_path
    result = import_fstext.import_file(returned_path)
    report = compare_mod.compare(original.flat_score(), result.score)
    sizes = {}
    for label, score in (("current", original.flat_score()),
                         ("returned", result.score)):
        emitter = emit_famistudio.FamiStudioEmitter(score, name="studio")
        emitter.emit()
        sizes[label] = emitter.stats.get("total_data_bytes")
    material = report["material_differences"]
    return {
        "source": source,
        "returned": returned_path.name,
        "equivalence": report["equivalence"],
        "material_difference_count": len(material),
        "material": material[:40],
        "unsupported": [d.to_json() for d in result.diagnostics
                        if d.classification == import_fstext.UNSUPPORTED],
        "losses": [d.to_json() for d in result.losses],
        "storage_bytes": sizes,
        "storage_delta": sizes["returned"] - sizes["current"],
        "promoted": False,
        "promotion_rule": "The toolkit does not replace an authoritative NMT "
                          "source automatically. Promotion is a deliberate "
                          "act, taken after these differences have been "
                          "reviewed; until then the .nmt remains the source "
                          "of record.",
    }


def render_audio(source, mute=(), loops=1):
    path = resolve(source)
    render, info = produce.render(path, loops=loops, mute=mute)
    return render, info


class Handler(BaseHTTPRequestHandler):
    server_version = "NMTStudio/1.0"

    def log_message(self, fmt, *args):          # quieter console
        return

    def _send(self, code, body, content_type="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, indent=1).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        # No external resource is ever loaded, so say so.
        self.send_header("Content-Security-Policy",
                         "default-src 'self' 'unsafe-inline' data: blob:")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        route = parsed.path
        try:
            if route == "/":
                return self._send(200, PAGE, "text/html; charset=utf-8")
            if route == "/api/list":
                return self._send(200, {"compositions": compositions(),
                                        "auditions": auditions()})
            if route == "/api/inspect":
                return self._send(200, inspect(query["src"][0]))
            if route == "/api/qualify":
                return self._send(200, qualification(query["src"][0]))
            if route == "/api/compare":
                return self._send(200, compare_revisions(query["a"][0],
                                                         query["b"][0]))
            if route == "/api/famistudio-export":
                return self._send(200,
                                  famistudio_export(query["src"][0]))
            if route == "/api/promotion-check":
                return self._send(200, promotion_check(query["src"][0],
                                                       query["returned"][0]))
            if route == "/api/ab":
                # WP H: one file containing A then B, for switching between
                # revisions without re-rendering. Marked as an audition
                # artifact: it is two compositions spliced for listening and
                # is not either one's audio.
                first, _ = render_audio(query["a"][0],
                                        loops=int(query.get("loops",
                                                            ["1"])[0]))
                second, _ = render_audio(query["b"][0],
                                         loops=int(query.get("loops",
                                                             ["1"])[0]))
                gap = b"\x00\x00" * int(first.rate * first.channels * 0.75)
                import io
                import wave as wave_mod
                buffer = io.BytesIO()
                with wave_mod.open(buffer, "wb") as out:
                    out.setnchannels(first.channels)
                    out.setsampwidth(2)
                    out.setframerate(first.rate)
                    out.writeframes(first.samples + gap + second.samples)
                return self._send(200, buffer.getvalue(), "audio/wav")
            if route == "/api/audio":
                mute = [c for c in query.get("mute", [""])[0].split(",") if c]
                loops = max(1, min(8, int(query.get("loops", ["1"])[0])))
                render, info = render_audio(query["src"][0], mute=mute,
                                            loops=loops)
                import io
                import wave as wave_mod
                buffer = io.BytesIO()
                with wave_mod.open(buffer, "wb") as out:
                    out.setnchannels(render.channels)
                    out.setsampwidth(2)
                    out.setframerate(render.rate)
                    out.writeframes(render.samples)
                return self._send(200, buffer.getvalue(), "audio/wav")
            return self._send(404, {"error": "no such route", "route": route})
        except KeyError as exc:
            return self._send(400, {
                "error": "unknown composition",
                "detail": str(exc),
                "hint": "the studio serves only the compositions in "
                        "/api/list",
            })
        except (mml.MMLError, ir.IRError) as exc:
            return self._send(400, {"error": "the composition does not "
                                             "compile", "detail": str(exc)})
        except (produce.ProduceError, playback.PlaybackError) as exc:
            return self._send(503, {"error": "playback is unavailable",
                                    "detail": str(exc)})


class Server(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(host=DEFAULT_HOST, port=DEFAULT_PORT, background=False):
    httpd = Server((host, port), Handler)
    if background:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        return httpd, thread
    return httpd, None


# The whole interface. One file, no external asset, no framework. Deliberately
# plain: HMP-5 WP D asks for readability and rapid auditioning over decoration,
# and every byte of this has to work offline on a machine that has only Python.
PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>NMT Studio</title>
<style>
 :root{--bg:#14161c;--panel:#1d2029;--line:#2c3140;--ink:#e6e8ee;--dim:#949bb0;
       --p1:#5ec8f2;--p2:#9b8cf2;--tri:#5ee2a0;--noi:#f2a65e;--warn:#f26a5e}
 *{box-sizing:border-box}
 body{margin:0;background:var(--bg);color:var(--ink);
      font:14px/1.5 ui-sans-serif,-apple-system,"Segoe UI",Helvetica,sans-serif}
 header{display:flex;align-items:baseline;gap:14px;padding:12px 18px;
        border-bottom:1px solid var(--line);background:var(--panel)}
 h1{font-size:16px;margin:0;letter-spacing:.02em}
 .tag{color:var(--dim);font-size:12px}
 main{display:grid;grid-template-columns:260px 1fr;gap:0;height:calc(100vh - 49px)}
 aside{border-right:1px solid var(--line);overflow:auto;background:var(--panel)}
 aside button{display:block;width:100%;text-align:left;padding:9px 14px;
   background:none;border:0;border-bottom:1px solid var(--line);
   color:var(--ink);cursor:pointer;font:inherit}
 aside button:hover{background:#252a36}
 aside button.on{background:#2d3444;box-shadow:inset 3px 0 0 var(--p1)}
 section{overflow:auto;padding:16px 18px}
 .row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
 button.act{background:#2b3140;border:1px solid var(--line);color:var(--ink);
   padding:7px 14px;border-radius:5px;cursor:pointer;font:inherit}
 button.act:hover{background:#39415a}
 button.act[disabled]{opacity:.45;cursor:default}
 button.ch{min-width:84px}
 button.ch.muted{opacity:.4;text-decoration:line-through}
 button.ch.solo{outline:2px solid var(--p1)}
 .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));
   gap:10px;margin-bottom:14px}
 .card{background:var(--panel);border:1px solid var(--line);border-radius:6px;
   padding:10px 12px}
 .card .k{color:var(--dim);font-size:11px;text-transform:uppercase;
   letter-spacing:.06em}
 .card .v{font-size:17px;margin-top:2px}
 table{border-collapse:collapse;width:100%;font-size:13px}
 th,td{text-align:left;padding:5px 8px;border-bottom:1px solid var(--line);
   vertical-align:top}
 th{color:var(--dim);font-weight:600;font-size:11px;text-transform:uppercase}
 .roll{background:#0f1116;border:1px solid var(--line);border-radius:6px;
   padding:8px;overflow-x:auto}
 .lane{position:relative;height:38px;margin-bottom:4px}
 .lane .name{position:absolute;left:0;top:10px;width:70px;color:var(--dim);
   font-size:11px}
 .lane .bars{position:absolute;left:76px;right:0;top:0;bottom:0;
   background:#131620;border-radius:3px}
 .n{position:absolute;height:7px;border-radius:2px;top:50%;
    transform:translateY(-50%)}
 .playhead{position:absolute;top:0;bottom:0;width:1px;background:#fff;
   opacity:.8}
 .muted{color:var(--dim)}
 .bad{color:var(--warn)}
 .ok{color:var(--tri)}
 pre{white-space:pre-wrap;font-size:12px;color:var(--dim)}
 .pill{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;
   border:1px solid var(--line)}
 audio{width:100%;margin-top:8px}
 .tabs{display:flex;gap:4px;margin-bottom:12px;border-bottom:1px solid var(--line)}
 .tabs button{background:none;border:0;color:var(--dim);padding:7px 12px;
   cursor:pointer;font:inherit;border-bottom:2px solid transparent}
 .tabs button.on{color:var(--ink);border-bottom-color:var(--p1)}
</style></head><body>
<header>
  <h1>NMT Studio</h1>
  <span class="tag" id="prov">\u2014</span>
  <span class="tag" style="margin-left:auto" id="status">ready</span>
</header>
<main>
  <aside id="list"></aside>
  <section id="work"><p class="muted">Choose a composition on the left.</p></section>
</main>
<script>
const $ = (s,r)=> (r||document).querySelector(s);
const COLOUR = {pulse1:'var(--p1)',pulse2:'var(--p2)',triangle:'var(--tri)',
                noise:'var(--noi)'};
const CHANNELS = ['pulse1','pulse2','triangle','noise'];
let current=null, info=null, muted=new Set(), soloed=null, tab='arrange',
    audio=null, compareWith=null;

function status(t,bad){ const e=$('#status'); e.textContent=t;
  e.className='tag'+(bad?' bad':''); }

async function api(path){
  const r = await fetch(path);
  const t = await r.text();
  let j; try{ j=JSON.parse(t);}catch(e){ throw new Error(t.slice(0,200)); }
  if(!r.ok) throw new Error(j.detail||j.error||'request failed');
  return j;
}

async function boot(){
  const {compositions} = await api('/api/list');
  const list = $('#list'); list.innerHTML='';
  compositions.forEach(src=>{
    const b=document.createElement('button');
    b.textContent=src.split('/').pop().replace(/\\.nmt$/,'');
    b.onclick=()=>open_(src);
    b.dataset.src=src; list.appendChild(b);
  });
  if(compositions.length) open_(compositions[0]);
}

async function open_(src){
  current=src; muted=new Set(); soloed=null;
  [...document.querySelectorAll('aside button')].forEach(b=>
    b.classList.toggle('on', b.dataset.src===src));
  status('loading '+src);
  try{ info = await api('/api/inspect?src='+encodeURIComponent(src)); }
  catch(e){ status(e.message,true); $('#work').innerHTML=
    '<p class="bad">'+e.message+'</p>'; return; }
  const em = info.backends.emulator;
  $('#prov').textContent = em.available
    ? 'audio: EMULATOR-RENDERED' : 'audio unavailable: '+em.why_not;
  status('ready'); draw();
}

function muteList(){
  if(soloed) return CHANNELS.filter(c=>c!==soloed).concat(['dmc']);
  return [...muted];
}

function draw(){
  const w=$('#work'); const t=info;
  w.innerHTML = `
   <div class="tabs">
     ${['arrange','instruments','qualification','compare'].map(k=>
       `<button class="${k===tab?'on':''}" data-tab="${k}">${
        k==='arrange'?'Arrangement':k==='instruments'?'Instruments':
        k==='qualification'?'Qualification':'Compare'}</button>`).join('')}
   </div>
   <div class="row">
     <button class="act" id="play">\u25b6 Play</button>
     <button class="act" id="stop">\u25a0 Stop</button>
     <label class="tag">loops
       <select id="loops"><option>1</option><option>2</option><option>3</option>
       </select></label>
     <span class="tag">|</span>
     ${CHANNELS.map(c=>`<button class="act ch" data-ch="${c}">${
        c==='pulse1'?'Pulse 1':c==='pulse2'?'Pulse 2':
        c==='triangle'?'Triangle':'Noise'}</button>`).join('')}
     <button class="act" id="clear">All channels</button>
   </div>
   <div id="player"></div>
   <div id="body"></div>`;
  w.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{
    tab=b.dataset.tab; draw(); });
  $('#play').onclick=play; $('#stop').onclick=stop;
  $('#clear').onclick=()=>{muted=new Set();soloed=null;draw();};
  w.querySelectorAll('[data-ch]').forEach(b=>{
    const c=b.dataset.ch;
    b.classList.toggle('muted', muted.has(c));
    b.classList.toggle('solo', soloed===c);
    b.onclick=(ev)=>{
      if(ev.shiftKey){ soloed = soloed===c?null:c; }
      else { soloed=null; muted.has(c)?muted.delete(c):muted.add(c); }
      draw();
    };
    b.title='click to mute, shift-click to solo';
  });
  if(tab==='arrange') drawArrange();
  if(tab==='instruments') drawInstruments();
  if(tab==='qualification') drawQualification();
  if(tab==='compare') drawCompare();
}

function drawArrange(){
  const t=info.timeline, L=t.length_frames;
  $('#body').innerHTML = `
    <div class="grid">
      <div class="card"><div class="k">Title</div><div class="v">${
        esc(info.title||'(untitled)')}</div></div>
      <div class="card"><div class="k">Length</div><div class="v">${
        info.seconds}s <span class="tag">${L} frames</span></div></div>
      <div class="card"><div class="k">Tempo</div><div class="v">${
        Math.round(info.tempo_bpm)} BPM <span class="tag">${
        esc(info.time_signature||'')}</span></div></div>
      <div class="card"><div class="k">Notes</div><div class="v">${
        info.total_notes}</div></div>
    </div>
    <div class="roll" id="roll">
      ${CHANNELS.map(c=>`
        <div class="lane"><div class="name">${
          c==='pulse1'?'Pulse 1':c==='pulse2'?'Pulse 2':
          c==='triangle'?'Triangle':'Noise'}</div>
          <div class="bars" data-lane="${c}"></div></div>`).join('')}
      <div class="tag">loop point at frame ${t.loop_frame}${
        t.phrases.length? ' \u00b7 '+t.phrases.length+' reusable phrase(s)':''}</div>
    </div>`;
  CHANNELS.forEach(c=>{
    const lane=$('[data-lane="'+c+'"]'); const notes=t.channels[c]||[];
    const pitched=notes.filter(n=>!n.rest&&!n.percussive);
    const lo=Math.min(...pitched.map(n=>n.note),127);
    const hi=Math.max(...pitched.map(n=>n.note),0);
    notes.forEach(n=>{
      if(n.rest) return;
      const d=document.createElement('div'); d.className='n';
      d.style.left=(100*n.frame/L)+'%';
      d.style.width=Math.max(0.25,100*n.duration/L)+'%';
      d.style.background=COLOUR[c];
      if(n.percussive){ d.style.top='50%'; d.style.height='11px'; }
      else if(hi>lo){ d.style.top=(6+26*(1-(n.note-lo)/(hi-lo)))+'px';
                      d.style.transform='none'; }
      d.title=(n.percussive? 'noise period '+(n.note&15)
               : 'MIDI '+n.note)+' \u00b7 frame '+n.frame+
              ' \u00b7 '+n.duration+' frames'+
              (n.instrument? ' \u00b7 '+n.instrument:'');
      lane.appendChild(d);
    });
  });
}

async function drawInstruments(){
  let auds={}; try{ auds=(await api('/api/list')).auditions||{}; }catch(e){}
  $('#body').innerHTML = '<table><tr><th>Instrument</th><th>Wave</th>'+
    '<th>Volume</th><th>Duty</th><th>Pitch</th><th>Arpeggio</th>'+
    '<th>Audition</th></tr>'+
    info.instruments.map(i=>`<tr><td>${esc(i.name)}</td><td>${esc(i.wave)}</td>
      <td>${env(i.volume,i.volume_loop,i.volume_release)}</td>
      <td>${env(i.duty)}</td><td>${env(i.pitch)}</td>
      <td>${env(i.arpeggio)}</td><td>${auds[i.name]
        ? '<button class="act" data-aud="'+esc(auds[i.name])+'">\u25b6</button>'
        : '<span class="muted">\u2014</span>'}</td></tr>`).join('')+'</table>'+
    '<div id="audplayer"></div>'+
    '<p class="tag">A triangle instrument\u2019s volume envelope is a GATE, not a '+
    'level: the triangle has no volume control. A noise instrument\u2019s duty is '+
    'the mode bit.</p>'+
    '<p class="tag">An audition is generated from the instrument\u2019s own '+
    'definition and rendered through the SAME production path as a '+
    'composition, so what you hear here is what it sounds like in a piece.</p>';
  document.querySelectorAll('[data-aud]').forEach(b2=>
    b2.onclick=()=>playInto('#audplayer', b2.dataset.aud));
}

function env(values,loop,release){
  if(!values) return '<span class="muted">\u2014</span>';
  return '<code>'+values.join(' ')+'</code>'+
    (loop!=null? ' <span class="tag">loop '+loop+'</span>':'')+
    (release!=null? ' <span class="tag">release '+release+'</span>':'');
}

async function drawQualification(){
  $('#body').innerHTML='<p class="muted">measuring\u2026</p>';
  let q; try{ q=await api('/api/qualify?src='+encodeURIComponent(current)); }
  catch(e){ $('#body').innerHTML='<p class="bad">'+esc(e.message)+'</p>';return;}
  const measured = q.cpu && q.cpu.worst_cycles!=null;
  $('#body').innerHTML = `
    <div class="grid">
      <div class="card"><div class="k">Source</div><div class="v ok">validated</div></div>
      <div class="card"><div class="k">Compiler</div><div class="v ok">${esc(q.compiler)}</div></div>
      <div class="card"><div class="k">Data size</div><div class="v">${q.data_bytes} B</div></div>
      <div class="card"><div class="k">Instruments</div><div class="v">${q.instrument_count}</div></div>
      <div class="card"><div class="k">Peak CPU</div><div class="v">${
        measured? q.cpu.worst_cycles+' <span class="tag">/ '+q.cpu.hard_limit+'</span>'
                : '<span class="muted">not measured</span>'}</div></div>
      <div class="card"><div class="k">Bound class</div><div class="v">${
        measured? esc(q.cpu.bound_class||'\u2014') : '<span class="muted">\u2014</span>'}</div></div>
      <div class="card"><div class="k">Audio provenance</div><div class="v">
        <span class="pill">${esc(q.audio_provenance)}</span></div></div>
      <div class="card"><div class="k">Verdict</div><div class="v ${
        q.verdict==='NOT MEASURED'?'muted':(/REJECT/.test(q.verdict)?'bad':'ok')
        }">${esc(q.verdict)}</div></div>
    </div>
    <p class="tag">${esc(q.why||'')}</p>`;
}

async function drawCompare(){
  const {compositions} = await api('/api/list');
  $('#body').innerHTML = '<div class="row"><span class="tag">compare '+
    esc(current)+' with</span><select id="other">'+
    compositions.filter(c=>c!==current).map(c=>
      '<option'+(c===compareWith?' selected':'')+'>'+esc(c)+'</option>'
    ).join('')+'</select><button class="act" id="go">Compare</button></div>'+
    '<div id="cmp"></div>';
  $('#go').onclick=async()=>{
    compareWith=$('#other').value;
    $('#cmp').innerHTML='<p class="muted">comparing\u2026</p>';
    let c; try{ c=await api('/api/compare?a='+encodeURIComponent(current)+
      '&b='+encodeURIComponent(compareWith)); }
    catch(e){ $('#cmp').innerHTML='<p class="bad">'+esc(e.message)+'</p>';return;}
    $('#cmp').innerHTML = `
      <div class="grid">
        <div class="card"><div class="k">Equivalence</div><div class="v">${
          esc(c.equivalence)}</div></div>
        <div class="card"><div class="k">Duration</div><div class="v">${
          c.a_seconds}s \u2192 ${c.b_seconds}s</div></div>
        <div class="card"><div class="k">Data size</div><div class="v">${
          c.a_bytes} B \u2192 ${c.b_bytes} B</div></div>
      </div>
      <p class="tag">${esc(c.summary)}</p>
      <div class="row">
        <button class="act" id="pa">\u25b6 A: ${esc(c.a_title||c.a)}</button>
        <button class="act" id="pb">\u25b6 B: ${esc(c.b_title||c.b)}</button>
        <button class="act" id="pab">\u25b6 A then B</button>
      </div>
      <div id="abplayer"></div>
      ${c.material.length? '<table><tr><th>Material difference</th><th>A</th>'+
        '<th>B</th></tr>'+c.material.map(d=>'<tr><td>'+esc(d.field)+
        '</td><td>'+esc(String(d.left))+'</td><td>'+esc(String(d.right))+
        '</td></tr>').join('')+'</table>'
        : '<p class="ok">No material musical differences.</p>'}
      <p class="tag">${esc(c.note)}</p>`;
    $('#pa').onclick=()=>playInto('#abplayer',current);
    $('#pb').onclick=()=>playInto('#abplayer',compareWith);
    $('#pab').onclick=()=>{
      stop();
      const loops=$('#loops')?$('#loops').value:1;
      const host=$('#abplayer');
      host.innerHTML='<p class="tag">rendering both\u2026</p>';
      audio=new Audio('/api/ab?a='+encodeURIComponent(current)+
        '&b='+encodeURIComponent(compareWith)+'&loops='+loops);
      audio.addEventListener('canplay',()=>{host.innerHTML='';
        host.appendChild(audio);audio.controls=true;
        const n=document.createElement('p');n.className='tag';
        n.textContent='A, then a short gap, then B. This combined file is an '+
          'audition artifact \u2014 it is not either composition\u2019s audio.';
        host.appendChild(n);});
      audio.addEventListener('error',()=>{host.innerHTML=
        '<p class="bad">could not render both</p>';});
      audio.play().catch(()=>{});
    };
  };
}

function stop(){ if(audio){ audio.pause(); audio=null; } }

function playInto(where, src){
  stop();
  const loops = $('#loops') ? $('#loops').value : 1;
  const url='/api/audio?src='+encodeURIComponent(src)+
    '&mute='+muteList().join(',')+'&loops='+loops;
  const host=$(where); host.innerHTML='<p class="tag">rendering\u2026</p>';
  audio=new Audio(url);
  audio.addEventListener('canplay',()=>{
    host.innerHTML=''; host.appendChild(audio); audio.controls=true;
    status('playing '+src.split('/').pop());
  });
  audio.addEventListener('error',()=>{
    host.innerHTML='<p class="bad">the server could not render this audio. '+
      'Is the playback backend built? <code>make gme</code></p>';
    status('render failed',true);
  });
  audio.play().catch(()=>{});
}

function play(){ playInto('#player', current); }
function esc(s){ return String(s==null?'':s).replace(/[&<>"]/g,
  c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
boot();
</script></body></html>
"""
