from __future__ import annotations

from pathlib import Path
from typing import Any


def write_task_success_svg(aggregate: dict[str, Any], path: Path) -> Path:
    rows = [(name, data["metrics"].get("task_success", {}).get("mean") or 0) for name, data in aggregate["conditions"].items()]
    width, height = 760, 80 + 55 * len(rows)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">', '<rect width="100%" height="100%" fill="white"/>', '<text x="20" y="30" font-family="sans-serif" font-size="18">CogMemBench task success</text>']
    for i, (name, value) in enumerate(rows):
        y = 55 + i * 55
        parts.append(f'<text x="20" y="{y + 22}" font-family="sans-serif" font-size="13">{name}</text>')
        parts.append(f'<rect x="190" y="{y}" width="{500 * value:.1f}" height="28" fill="#5267a8"/>')
        parts.append(f'<text x="{200 + 500 * value:.1f}" y="{y + 20}" font-family="sans-serif" font-size="12">{value:.3f}</text>')
    parts.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts))
    return path



CURVE_COLORS = ("#5267a8", "#c0504d", "#4f9a5b", "#8064a2", "#d38b2a", "#3a9bb8", "#777777")


def write_budget_curve_svg(report: dict[str, Any], path: Path) -> Path:
    """Accuracy against read budget, one line per arm, from a budget sweep report.

    Budgets are spaced evenly (they usually double). An arm with no score at a budget has a gap.
    """
    budgets = [str(budget) for budget in report["budgets"]]
    left, top, plot_w, plot_h = 60, 50, 480, 260
    width, height = left + plot_w + 260, top + plot_h + 60
    step = plot_w / max(len(budgets) - 1, 1)

    def x(index: int) -> float:
        return left + index * step

    def y(value: float) -> float:
        return top + plot_h * (1 - value)

    title = f"Budget sweep {report['sweep_id']}: {report['metric']} by read budget"
    axis = f'x1="{left}" y1="{top + plot_h}" x2="{left + plot_w}" y2="{top + plot_h}"'
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        + f'viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="20" y="28" font-family="sans-serif" font-size="16">{title}</text>',
        f'<line {axis} stroke="#999"/>',
        f'<line x1="{left}" y1="{top}" x2="{left}" y2="{top + plot_h}" stroke="#999"/>',
    ]
    for tick in (0.0, 0.25, 0.5, 0.75, 1.0):
        parts.append(
            f'<text x="{left - 8}" y="{y(tick) + 4:.1f}" font-family="sans-serif" '
            f'font-size="11" text-anchor="end">{tick:.2f}</text>'
        )
    for index, budget in enumerate(budgets):
        parts.append(
            f'<text x="{x(index):.1f}" y="{top + plot_h + 18}" font-family="sans-serif" '
            f'font-size="11" text-anchor="middle">{int(budget):,}</text>'
        )
    for number, arm in enumerate(report["arms"]):
        color = CURVE_COLORS[number % len(CURVE_COLORS)]
        cells = report["accuracy"][arm["arm"]]
        points = [
            (x(index), y(cells[budget]["mean"]))
            for index, budget in enumerate(budgets)
            if cells.get(budget)
        ]
        if not points:
            continue
        dash = ' stroke-dasharray="5,4"' if arm["kind"] == "free" else ""
        joined = " ".join(f"{px:.1f},{py:.1f}" for px, py in points)
        parts.append(
            f'<polyline points="{joined}" fill="none" stroke="{color}" stroke-width="2"{dash}/>'
        )
        legend_y = top + 16 * number
        parts.append(
            f'<line x1="{left + plot_w + 20}" y1="{legend_y}" x2="{left + plot_w + 40}" '
            f'y2="{legend_y}" stroke="{color}" stroke-width="2"{dash}/>'
        )
        parts.append(
            f'<text x="{left + plot_w + 46}" y="{legend_y + 4}" font-family="sans-serif" '
            f'font-size="11">{arm["label"]}</text>'
        )
    parts.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts))
    return path
