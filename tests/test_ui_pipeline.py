from types import SimpleNamespace as NS

from PIL import Image

from vic3tools import bench, cli_gfx, ocr
from vic3tools.gfx import cards, dds
from vic3tools.gui import render
from vic3tools.lint import rules


def test_skin_and_texture(tmp_path, monkeypatch):
    mod = NS(path=tmp_path)
    ms = NS(mods=[mod])
    si = NS(ms=ms, mods=[mod])
    monkeypatch.setattr(render.fonts.Fonts, "load", lambda *args: None)
    base = tmp_path / "gfx/interface/backgrounds/test.dds"
    skin = tmp_path / "dlc/pack/gfx/skins/ip4/backgrounds/test.dds"
    for p in (base, skin):
        p.parent.mkdir(parents=True)
        p.touch()
    key = "gfx/interface/backgrounds/test.dds"
    assert render.Renderer(si, theme="ip4").texture(key) == skin
    assert render.Renderer(si, theme="base").texture(key) == base
    (tmp_path / "a.gui").write_text(f'texture = "{key}" # texture = "gfx/no.png"\ntexture="gfx/gone.dds"')
    assert [r.line for r in rules.textures(ms, mod, "a.gui")] == [2]


def test_dds_opaque_and_single_level(tmp_path, monkeypatch):
    src = tmp_path / "src.png"
    Image.new("RGBA", (90, 50), "red").save(src)
    dst = tmp_path / cards.KINDS["timed_modifier"]["folder"] / "test.dds"
    monkeypatch.setattr(dds, "texconv", lambda: None)
    monkeypatch.setattr(cli_gfx, "_game", lambda cfg: tmp_path)
    cli_gfx.cmd_dds(NS(src=src, dst=dst, size="120x120", no_mips=True, format="bc7"))
    assert Image.open(dst).getextrema()[3] == (255, 255)
    assert cli_gfx.cmd_check(NS(files=[dst])) == 0


def test_event(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_gfx, "_game", lambda cfg: tmp_path)
    path = tmp_path / "gfx/event_pictures"
    path.mkdir(parents=True)
    (path / "x.dds").touch()
    card = tmp_path / "event.toml"
    cli_gfx.cmd_new(NS(card=card, kind="event", samples=[], target="gfx/x.dds", prompt="test"), NS(get=lambda *a: None))
    assert cards.Card.load(card).samples == ["gfx/event_pictures/x.dds"]


def test_ocr_step(tmp_path, monkeypatch):
    actions = []

    def run(cfg, script, params, **kwargs):
        actions.append(params["Do"])
        Image.new("RGB", (100, 100)).save(tmp_path / "__ocr.png")
        return bench.Step("a", tmp_path, 0, "")

    monkeypatch.setattr(bench, "_run", run)
    words = [ocr.Word("My", 10, 10, 10, 10), ocr.Word("Tab", 25, 10, 15, 10)]
    monkeypatch.setattr(ocr, "read", lambda paths, **kw: {paths[0]: words})
    assert not bench.step(None, "click-text My Tab;shot result").code
    assert actions[-1] == "click 0.250000 0.150000;shot result"
    assert bench.step(None, "click-text missing").code


def test_texconv_command(tmp_path, monkeypatch):
    import subprocess
    from pathlib import Path

    calls = []
    img = Image.new("RGBA", (16, 16))

    def encode(cmd, check):
        calls.append(cmd[1:5])
        dds.write(img, Path(cmd[-1]).with_suffix(".DDS"))

    monkeypatch.setattr(dds, "texconv", lambda: "texconv.exe")
    monkeypatch.setattr(subprocess, "run", encode)
    assert dds.compress(img, tmp_path / "out.dds", "bc7", True)
    assert dds.compress(img, tmp_path / "out.dds", "dxt5", False)
    assert calls == [["-f", "BC7_UNORM", "-m", "0"], ["-f", "BC3_UNORM", "-m", "1"]]
