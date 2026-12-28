"""Telemetry around a moment of interest, measured against commanded values."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from .constants import JOINTS, KT_NM_PER_A
from .features import AlignedRun

INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"
COMMANDED, MEASURED, SHADE = "#f47230", "#257de0", "#efefef"


def plot_run(
    run: AlignedRun, joint: int, start: float, end: float, events: list, out: Path, note: str = ""
) -> Path:
    w = (run.t >= start) & (run.t <= end)
    t = run.t[w]
    state = {k: np.where(run.valid, v[:, joint], np.nan)[w] for k, v in run.state.items()}
    q_cmd = run.command["q_cmd"][w, joint]
    i_cmd = run.command["tau_cmd"][w, joint] / KT_NM_PER_A

    fig, axes = plt.subplots(4, 1, figsize=(10, 8.5), sharex=True, layout="constrained")
    panels = [
        ("Position (rad)", state["q_enc"], q_cmd),
        ("Tracking error (mrad)", 1e3 * (state["q_enc"] - q_cmd), None),
        ("Motor current (A)", state["current_a"], i_cmd),
        ("Winding temperature (°C)", state["temp_c"], None),
    ]
    for ax, (title, measured, commanded) in zip(axes, panels, strict=True):
        ax.plot(t, measured, color=MEASURED, lw=1.4, label="Measured")
        if commanded is not None:
            ax.plot(t, commanded, color=COMMANDED, lw=1.4, ls=(0, (4, 2)), label="Commanded")
        ax.set_title(title, loc="left", fontsize=10, color=INK)
        ax.grid(axis="y", color=GRID, lw=0.7)
        ax.tick_params(colors=MUTED, labelsize=9, length=0)
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.spines["bottom"].set_color(GRID)
        for e in events:
            if e["joint"] == joint and e["end_s"] >= start and e["start_s"] <= end:
                ax.axvspan(max(e["start_s"], start), min(e["end_s"], end), color=SHADE, zorder=0)
    for e in events:
        if e["joint"] == joint and start <= e["end_s"] and e["start_s"] <= end:
            axes[0].annotate(
                e["mode"].replace("_", " "),
                (max(e["start_s"], start), 1.03),
                xycoords=("data", "axes fraction"),
                fontsize=9,
                color=INK,
            )
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside upper right", ncols=2, frameon=False, fontsize=9)
    axes[-1].set_xlabel("Time in run (s, controller clock)", color=MUTED, fontsize=9)
    axes[-1].set_xlim(start, end)
    title = f"{run.run_id} · joint {joint} ({JOINTS[joint]})" + (f" · {note}" if note else "")
    fig.suptitle(title, x=0.01, ha="left", fontsize=12, color=INK)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=130)
    plt.close(fig)
    return out
