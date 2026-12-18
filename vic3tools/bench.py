"""A test bench: the game left open in the sandbox VM, steps on it, screenshots, their difference.

The loop "edit a .gui → see it" without a run: ``start`` opens the game in debug mode (a new game or a save) and
leaves it paused; ``step`` sends the mod files changed since (the game in debug mode re-reads them) and takes
``vic3_ui.ps1`` steps in the guest's session (shots, clicks, hovers, console); ``shot`` is a step that takes a
screenshot, cut to a region; ``diff`` tells what changed between two shots; ``stop`` closes the game.

The VM side is ``bridge/vm/Invoke-SandboxRun.ps1`` and the game scripts are ``bridge/game`` of this repo; a project's
hooks (its mod's log lines, commands after loading, screens) come from
``[bench] hooks = '<folder with vic3_hooks.ps1>'`` in ``vic3tools.toml``. Shots live in ``<cache>/bench/<step>/``.
Cutting and comparing images needs Pillow (``pip install vic3tools[img]``).
"""

from __future__ import annotations

import datetime
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from vic3tools.core import paths

VM_RUN = Path(__file__).resolve().parents[1] / "bridge" / "vm" / "Invoke-SandboxRun.ps1"


@dataclass
class Step:
    id: str
    out: Path
    code: int
    log: str  # the tail of the output

    @property
    def shots(self) -> list[Path]:
        return sorted(self.out.glob("*.png"))


def bench_dir() -> Path:
    d = paths.cache_dir() / "bench"
    d.mkdir(parents=True, exist_ok=True)
    return d


GAME_SCRIPTS = Path(__file__).resolve().parents[1] / "bridge" / "game"


def scripts_dir(cfg: paths.Config) -> Path:
    """The game scripts: ``[bench] scripts`` if a project has its own, else this repo's ``bridge/game``."""
    p = Path(cfg.get("bench", "scripts") or GAME_SCRIPTS)
    if not (p / "vic3_ui.ps1").is_file():
        raise FileNotFoundError(f"no vic3_ui.ps1 in {p} ([bench] scripts)")
    return p


def _run(cfg: paths.Config, script: str, params: dict, content_load: Path | None = None, with_game: bool = False,
         start_save: str = "", name: str = "", timeout: int = 1800, scale: str = "", language: str = "",
         theme: str = "") -> Step:
    sid = datetime.datetime.now().strftime("b%m%d_%H%M%S_%f") + (f"_{name}" if name else "")
    out = bench_dir() / sid
    out.mkdir(parents=True, exist_ok=True)
    pj = out / "params.json"
    pj.write_text(json.dumps(params, ensure_ascii=False), encoding="utf-8")
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(VM_RUN),
           "-ScriptDir", str(scripts_dir(cfg)), "-Script", script, "-OutDir", str(out), "-ParamsJson", str(pj)]
    vm = cfg.get("bench", "vm")
    if vm:
        cmd += ["-Name", vm]
    hooks = cfg.get("bench", "hooks")
    if hooks:
        cmd += ["-HooksDir", str(hooks)]
    content_load = content_load or (bench_dir() / "content_load.json")  # a step sends the mods of the last start
    if content_load.is_file():
        cmd += ["-ContentLoad", str(content_load)]
    if with_game:
        cmd.append("-WithGame")
    if start_save:
        cmd += ["-StartSave", start_save]
    if scale:
        cmd += ["-GuiScale", scale]
    if language:
        cmd += ["-Language", language if language.startswith("l_") else f"l_{language}"]
    if theme:
        cmd += ["-Theme", theme if theme.startswith("gui_skin_") else f"gui_skin_{theme}"]
    p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    text = (p.stdout + p.stderr).decode("utf-8", "replace")
    (out / "bench.log").write_text(text, encoding="utf-8")
    return Step(sid, out, p.returncode, "\n".join(text.strip().splitlines()[-15:]))


def content_load_for(mods: list[Path]) -> Path:
    """A content_load.json with these mod folders (the game's format, host paths)."""
    p = bench_dir() / "content_load.json"
    data = {"enabledMods": [{"path": str(Path(m).resolve())} for m in mods], "disabledDLC": [], "enabledUGC": []}
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def start(cfg: paths.Config, mods: list[Path] | None = None, save: str = "", tag: str = "SWI",
          load_wait: int = 400, scale: str = "", language: str = "", theme: str = "") -> Step:
    """Open the game in the VM and leave it paused: a new game as ``tag``, or the host's save ``save``; ``scale`` and
    ``language`` set the guest's interface scale and language instead of the host's, ``theme`` its interface theme
    (a DLC skin: base, votp, ap1, ip2, ip3, ip4, ep2)."""
    params = {"RunMinutes": 0, "AiTag": "", "KeepOpen": True, "Tag": tag, "LoadWaitSec": load_wait}
    if not save:
        params["NewGame"] = True
    cl = content_load_for(mods) if mods else None
    session = bench_dir() / "session.json"
    st = _run(cfg, "run_vic3_sandbox.ps1", params, cl, start_save=save, name="start", scale=scale, language=language,
              theme=theme)
    if not st.code:
        session.write_text(json.dumps({"start": st.id}), encoding="utf-8")
    return st


def step(cfg: paths.Config, do: str, name: str = "") -> Step:
    """``vic3_ui.ps1`` steps on the open game (changed mod files are sent first)."""
    import re
    import shutil

    from vic3tools import ocr

    pending = []
    shots = []
    for action in do.split(";"):
        match = re.fullmatch(r"(click|hover)-text\s+(.+)", action.strip(), re.I)
        if not match:
            pending.append(action)
            continue
        pending.append("shot __ocr")
        st = _run(cfg, "vic3_ui.ps1", {"Do": ";".join(pending)}, with_game=True, name="ocr")
        path = st.out / "__ocr.png"
        if st.code or not path.is_file():
            return Step(st.id, st.out, st.code or 1, st.log or "OCR screenshot missing")
        shots.extend(p for p in st.shots if p != path)
        lang = "ru-RU" if re.search("[А-Яа-яЁё]", match[2]) else "en-US"
        words = ocr.read([path], lang=lang).get(path, [])
        label = match[2].strip('"').casefold().split()
        hits = []
        for i in range(len(words)):
            group = words[i:i + len(label)]
            if group and [w.t.casefold() for w in group] == label and all(
                    abs(w.mid - group[0].mid) <= group[0].h / 2 for w in group):
                hits.append(group)
        if len(hits) != 1:
            return Step(st.id, st.out, 1, f"{match[2]}: {len(hits)} OCR matches, expected one")
        first, last = hits[0][0], hits[0][-1]
        with _pil()[0].open(path) as im:
            x = (first.x + last.x + last.w) / (2 * im.width)
            y = first.mid / im.height
        pending = [f"{match[1]} {x:.6f} {y:.6f}"]
    st = _run(cfg, "vic3_ui.ps1", {"Do": ";".join(pending)}, with_game=True, name=name)
    for path in shots:
        if not (st.out / path.name).exists():
            shutil.copy2(path, st.out)
    return st


def profile(cfg: paths.Config, seconds: int = 60, speed: int = 5) -> tuple[list[Path], str]:
    """The script profiler on the open game (its set must have ``mods/profiler_view``): a capture of ``seconds`` at
    ``speed``, then the window's root and edge views shot — the buttons found by OCR, so any scale works. Returns
    the shots and a problem ("" when fine)."""
    from vic3tools import ocr

    st = step(cfg, f"console Script.Profiling.Start; key {speed}; key space; wait {seconds}; key space; "
                   "console Script.Profiling.Stop; console Script.Profiling.Gui; wait 4; shot prof_open", "prof_open")
    shot = st.out / "prof_open.png"
    if not shot.is_file():
        return [], f"no shot of the profiler window ({st.out})"
    words = ocr.read([shot]).get(shot, [])
    btn = {w.t.lower(): w for w in words if w.t.lower() in ("root", "edge")}
    if not {"root", "callee"} <= {w.t.lower() for w in words} | set(btn):
        return [shot], "the profiler window is not the profiler_view layout: is mods/profiler_view in the set?"
    size = _pil()[0].open(shot).size
    def at(w):
        return f"{(w.x + w.w / 2) / size[0]:.4f} {(w.y + w.h / 2) / size[1]:.4f}"
    st = step(cfg, f"click {at(btn['root'])}; wait 2; shot prof_root; click {at(btn['edge'])}; wait 3; shot prof_edge",
              "prof_views")
    shots = [st.out / n for n in ("prof_root.png", "prof_edge.png") if (st.out / n).is_file()]
    return shots, "" if len(shots) == 2 else f"the views were not shot ({st.out})"


def stop(cfg: paths.Config) -> Step:
    import shutil

    st = _run(cfg, "vic3_ui.ps1", {"Do": "close"}, with_game=True, name="stop")
    session = bench_dir() / "session.json"
    if session.exists() and not st.code:
        first = bench_dir() / Path(json.loads(session.read_text(encoding="utf-8"))["start"]).name
        for kind in ("errparts", "dbgparts"):
            if (first / kind).is_dir():
                shutil.copytree(first / kind, st.out / kind, dirs_exist_ok=True)
        session.unlink()
    return st


# --- images ----------------------------------------------------------------------------------------------------------


def _pil():
    try:
        from PIL import Image, ImageChops
    except ImportError as e:
        raise FileNotFoundError("cutting and comparing shots needs Pillow: pip install vic3tools[img]") from e
    return Image, ImageChops


def box(size: tuple[int, int], crop: str | None) -> tuple[int, int, int, int]:
    """``x0,y0,x1,y1`` in fractions (0..1) or pixels → a pixel box inside ``size``."""
    w, h = size
    if not crop:
        return 0, 0, w, h
    v = [float(x) for x in crop.split(",")]
    if len(v) != 4:
        raise ValueError(f"crop is x0,y0,x1,y1: {crop}")
    if all(x <= 1 for x in v):
        v = [v[0] * w, v[1] * h, v[2] * w, v[3] * h]
    x0, y0, x1, y1 = (round(x) for x in v)
    return max(0, x0), max(0, y0), min(w, x1), min(h, y1)


def cut(src: Path, crop: str | None, dst: Path) -> Path:
    Image, _ = _pil()
    im = Image.open(src)
    im.crop(box(im.size, crop)).save(dst)
    return dst


@dataclass
class Diff:
    changed: float  # share of pixels that differ (0..1)
    bbox: tuple[int, int, int, int] | None  # the changed area, pixels
    image: Path | None  # the two shots side by side with the change marked


def diff(a: Path, b: Path, crop: str | None = None, out: Path | None = None, tolerance: int = 12) -> Diff:
    """What differs between two shots (of the same size): the share of changed pixels and where."""
    Image, ImageChops = _pil()
    ia, ib = Image.open(a).convert("RGB"), Image.open(b).convert("RGB")
    if ia.size != ib.size:
        raise ValueError(f"different sizes: {ia.size} and {ib.size}")
    bx = box(ia.size, crop)
    ia, ib = ia.crop(bx), ib.crop(bx)
    d = ImageChops.difference(ia, ib).convert("L").point(lambda v: 255 if v > tolerance else 0)
    hist = d.histogram()
    changed = hist[255] / max(1, ia.width * ia.height)
    bb = d.getbbox()
    img = None
    if out is not None:
        side = Image.new("RGB", (ia.width * 2 + 8, ia.height), (255, 0, 255))
        side.paste(ia, (0, 0))
        side.paste(ib, (ia.width + 8, 0))
        if bb:
            from PIL import ImageDraw

            dr = ImageDraw.Draw(side)
            for dx in (0, ia.width + 8):
                dr.rectangle((bb[0] + dx, bb[1], bb[2] + dx - 1, bb[3] - 1), outline=(255, 0, 0), width=2)
        side.save(out)
        img = out
    if bb:
        bb = (bb[0] + bx[0], bb[1] + bx[1], bb[2] + bx[0], bb[3] + bx[1])
    return Diff(changed, bb, img)


def log_summary(out: Path) -> dict:
    """Count repeated diagnostics across current and rotated logs, ignoring time stamps."""
    import re
    from collections import Counter

    result = {}
    for kind in ("gui", "error"):
        files = [p for p in out.glob(f"{kind}*.log") if re.fullmatch(fr"{kind}(?:\.\d+)?\.log", p.name)]
        if kind == "error":
            # The stop script also saves the last numbered files under their write ticks.
            parts = list((out / "errparts").glob("*.log"))
            if parts:
                files = parts + [p for p in files if p.name == "error.log"]
        counts = Counter()
        for path in files:
            with path.open(encoding="utf-8-sig", errors="replace") as stream:
                for line in stream:
                    msg = re.sub(r"^\[[\d:.]+\]\s*", "", line).strip()
                    if msg:
                        counts[msg[:500]] += 1
        result[kind + ".log"] = dict(files=len(files), lines=sum(counts.values()), top=counts.most_common(10))
    return result


def matrix(cfg, mods, langs, themes, scales, steps, save="", tag="SWI", crop=None):
    """One paused session per cell. Preserve the report even when a step fails."""
    from itertools import product

    Image, _ = _pil()
    from PIL import ImageDraw

    root = bench_dir() / datetime.datetime.now().strftime("matrix_%Y%m%d_%H%M%S_%f")
    root.mkdir()
    cells = []
    for lang, theme, scale in product(langs, themes, scales):
        cell = dict(label=f"{lang} / {theme} / x{scale}", shots={}, errors=[])
        cells.append(cell)
        first = last = None
        try:
            first = start(cfg, mods, save, tag, scale=scale, language=lang, theme=theme)
            if first.code:
                cell["errors"].append(first.log or "start failed")
            else:
                view = step(cfg, steps, "views")
                cell["shots"] = {p.stem: str(p) for p in view.shots}
                if view.code or not view.shots:
                    cell["errors"].append(view.log or "missing screenshots")
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            cell["errors"].append(str(exc))
        finally:
            # A rejected start may mean someone else owns the open game.
            if first and not first.code:
                try:
                    last = stop(cfg)
                    if last.code:
                        cell["errors"].append(last.log or "stop failed")
                except (OSError, subprocess.SubprocessError) as exc:
                    cell["errors"].append(str(exc))
            if last or first:
                out = (last or first).out
                cell["logs"] = log_summary(out)
                cell["out"] = str(out)
            (root / "report.json").write_text(json.dumps(cells, indent=2, ensure_ascii=False), encoding="utf-8")
        if not last or last.code:
            break

    rows = sorted({key for cell in cells for key in cell["shots"]}) or ["no shots"]
    sheet = Image.new("RGB", (480 * len(cells), 300 * len(rows)), "#20242b")
    draw = ImageDraw.Draw(sheet)
    for col, cell in enumerate(cells):
        for row, key in enumerate(rows):
            x, y = col * 480, row * 300
            src = cell["shots"].get(key)
            draw.text((x + 6, y + 5), f"{cell['label']}    {key}", fill="white" if src else "orange")
            if src:
                with Image.open(src) as im:
                    tile = im.crop(box(im.size, crop))
                    tile.thumbnail((474, 272))
                    sheet.paste(tile, (x + 3, y + 24))
    sheet.save(root / "sheet.png")
    return root, cells
