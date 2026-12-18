from PIL import Image

from vic3tools import bench


def test_matrix(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "bench_dir", lambda: tmp_path)
    calls = []

    def run(cfg, script, params, *args, name="", **kwargs):
        calls.append(name)
        out = tmp_path / str(len(calls))
        out.mkdir()
        if name == "views":
            Image.new("RGB", (50, 50)).save(out / "hud.png")
        if name == "stop":
            (out / "gui.log").write_text("[12:00] duplicate\n[13:00] duplicate")
        return bench.Step(name, out, int(len(calls) == 2), "failure")

    monkeypatch.setattr(bench, "_run", run)
    root, cells = bench.matrix(None, [], ["english"], ["base", "ip4"], ["1"], "shot hud")
    assert calls == ["start", "views", "stop"] * 2
    assert cells[0]["errors"] and not cells[1]["errors"]
    assert cells[1]["logs"]["gui.log"]["top"] == [("duplicate", 2)]
    assert (root / "report.json").exists()
    assert Image.open(root / "sheet.png").size == (960, 300)


def test_busy_guest_not_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "bench_dir", lambda: tmp_path)
    calls = []

    def run(cfg, script, params, *args, name="", **kwargs):
        calls.append(name)
        return bench.Step(name, tmp_path, 1, "busy")

    monkeypatch.setattr(bench, "_run", run)
    root, cells = bench.matrix(None, [], ["english"], ["base"], ["1"], "shot hud")
    assert calls == ["start"]
    assert cells[0]["errors"] == ["busy"]
