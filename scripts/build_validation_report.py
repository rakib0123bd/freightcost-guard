"""Build reports/validation_report.pdf from reports/validation_metrics.json.

    python scripts/run_validation.py            # produces the metrics
    python scripts/build_validation_report.py   # renders the PDF from them

Every number in the PDF is read from the metrics file; nothing is typed in by hand.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.pagesizes import letter  # noqa: E402
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # noqa: E402
from reportlab.lib.units import inch  # noqa: E402
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
METRICS = REPORTS / "validation_metrics.json"
FIGURE = REPORTS / "figures" / "simulation_sensitivity.png"
PDF = REPORTS / "validation_report.pdf"

INK, MUTED, GRID = "#191919", "#666666", "#e7e7e7"
PASS_COLOR, FAIL_COLOR = colors.HexColor("#006c10"), colors.HexColor("#dc3c3d")

LIMITATIONS = [
    "All containers, events and invoices are synthetic, produced by a seeded generator. No real shipment, carrier, "
    "terminal or invoice data was used.",
    "All carriers and tariffs are fictional and illustrative. Real tariffs and contracts contain provisions "
    "(e.g. terminal closures, holds, appointment availability, per-port rules) that are not modelled.",
    "The golden cases, the production code and the reference implementation were written by the same author from "
    "the same written definitions. Agreement shows internal consistency, not correctness of the definitions.",
    "Detection metrics describe deterministic software on generated data with injected, known issues. They are not "
    "estimates of real-world detection performance.",
    "The injected feed issues are of two simple kinds; only a small number of records actually receive the "
    "gate-out feed issue (see table V3). Real data-quality problems are more varied.",
    "The avoidable-cost figures are a SIMULATION whose result is driven mainly by the assumed response probability "
    "and lead time. They are not evidence of real-world savings.",
    "The invoice checklist is an engineering reading of 46 CFR Part 541 and is not legal advice.",
    "No independent review, user study or field deployment has taken place.",
]


def fmt(value: object) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def usd(value: float) -> str:
    return f"${value:,.0f}"


def build_figure(metrics: dict) -> Path:
    """Heatmap of simulated avoided cost (%) over the assumption grid. One sequential hue."""
    grid = metrics["simulation"]["grid"]
    probabilities = sorted({g["p_response"] for g in grid})
    leads = sorted({g["lead_days"] for g in grid})
    cell = {(g["lead_days"], g["p_response"]): g["avoided_pct"] for g in grid}
    values = [[cell[(lead, p)] for p in probabilities] for lead in leads]
    cmap = LinearSegmentedColormap.from_list("blue_seq", ["#cce3fd", "#6aabf1", "#257de0", "#0e3d7e"])
    fig, ax = plt.subplots(figsize=(6.4, 3.3), dpi=200)
    ax.imshow(values, cmap=cmap, vmin=0, vmax=100, aspect="auto")
    for i, lead in enumerate(leads):
        for j, p in enumerate(probabilities):
            v = values[i][j]
            ax.text(j, i, f"{v:.1f}%", ha="center", va="center", fontsize=10, color="#ffffff" if v >= 50 else INK)
    ax.set_xticks(range(len(probabilities)), [f"{p:.2f}" for p in probabilities])
    ax.set_yticks(range(len(leads)), [f"{lead} day{'s' if lead != 1 else ''}" for lead in leads])
    ax.set_xlabel("Assumed response probability p", color=MUTED, fontsize=9)
    ax.set_ylabel("Assumed lead time", color=MUTED, fontsize=9)
    ax.tick_params(colors=MUTED, labelsize=9, length=0)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_xticks([x - 0.5 for x in range(1, len(probabilities))], minor=True)
    ax.set_yticks([y - 0.5 for y in range(1, len(leads))], minor=True)
    ax.grid(which="minor", color="#ffffff", linewidth=2)
    ax.tick_params(which="minor", length=0)
    ax.set_title("SIMULATED avoided D&D cost (% of no-monitoring baseline) - synthetic data",
                 fontsize=10, color=INK, loc="left", pad=10)
    fig.tight_layout()
    FIGURE.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURE, facecolor="#ffffff")
    plt.close(fig)
    return FIGURE


def table(rows: list[list[object]], widths: list[float], header: bool = True) -> Table:
    body = ParagraphStyle("cell", fontName="Helvetica", fontSize=8, leading=10)
    wrapped = [[Paragraph(str(c), body) if not isinstance(c, Paragraph) else c for c in row] for row in rows]
    t = Table(wrapped, colWidths=[w * inch for w in widths], repeatRows=1 if header else 0)
    style = [
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c2c2c2")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#efefef")))
    t.setStyle(TableStyle(style))
    return t


def prf_row(name: str, box: dict) -> list[object]:
    return [name, box["tp"], box["fp"], box["fn"], box["tn"], fmt(box["recall"]), fmt(box["precision"])]


def build_pdf(metrics: dict, figure: Path) -> None:
    styles = getSampleStyleSheet()
    h1, h2, normal = styles["Title"], styles["Heading2"], styles["BodyText"]
    small = ParagraphStyle("small", parent=normal, fontSize=8.5, leading=11)
    banner = ParagraphStyle("banner", parent=normal, fontSize=9.5, leading=12, backColor=colors.HexColor("#fff4d6"),
                            borderPadding=6, spaceAfter=10)
    verdict = {True: Paragraph("<font color='#006c10'><b>PASS</b></font>", small),
               False: Paragraph("<font color='#dc3c3d'><b>FAIL</b></font>", small)}
    p = metrics["protocol"]
    story: list = [
        Paragraph("FreightCostGuard - Validation Report", h1),
        Paragraph(
            "<b>SYNTHETIC DATA. ILLUSTRATIVE TARIFFS. NOT EVIDENCE OF REAL-WORLD PERFORMANCE OR SAVINGS.</b> "
            "Every figure below was produced by scripts/run_validation.py on generated data and read from "
            "reports/validation_metrics.json by scripts/build_validation_report.py.", banner),
        Paragraph(
            f"Report generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}<br/>"
            f"Metrics generated: {metrics['generated_at']}<br/>"
            f"Package version: {metrics['package_version']} | Rule version: {metrics['rule_version']}<br/>"
            f"Data label: {metrics['data_label']} | Scenarios: {p['n_scenarios']:,} | Seed: {p['seed']} | "
            f"Evaluation date: {p['as_of']} | Degraded-feed selection rate: {p['degrade_rate']:.0%}<br/>"
            "Protocol and predefined acceptance criteria: docs/validation_protocol.md", small),
        Spacer(1, 8),
        Paragraph("1. Acceptance criteria (predefined before the first run)", h2),
    ]
    passed = sum(c["passed"] for c in metrics["acceptance_criteria"])
    total = len(metrics["acceptance_criteria"])
    story.append(Paragraph(f"<b>{passed} of {total} criteria passed; {total - passed} failed.</b> "
                           "Failed criteria are reported as failed; criteria were not changed after the run.", small))
    story.append(Spacer(1, 4))
    story.append(table([["ID", "Criterion", "Observed", "Result"]] + [
        [c["id"], c["criterion"], c["observed"], verdict[c["passed"]]] for c in metrics["acceptance_criteria"]
    ], [0.45, 2.7, 3.0, 0.6]))

    g = metrics["deadline_accuracy_golden"]
    a = metrics["reference_agreement"]
    story += [
        Paragraph("2. Deadline calculation accuracy", h2),
        Paragraph(
            f"V1 - hand-worked golden cases (tests/fixtures/golden_freetime_cases.json): <b>{g['matched']} of "
            f"{g['cases']}</b> cases matched on every expected field (accuracy {g['accuracy']:.4f}). "
            f"Cases with mismatches: {', '.join(g['failures']) or 'none'}.<br/>"
            f"V2 - agreement between production code and the independent reference implementation: "
            f"<b>{a['agree']:,} of {a['pairs']:,}</b> (container, charge type) pairs agree "
            f"(agreement {a['agreement']:.4f}).", small),
        Paragraph("3. Risk detection (at-risk = high or critical)", h2),
    ]
    rc, rd = metrics["risk_detection_clean"], metrics["risk_detection_degraded"]
    story.append(table([
        ["Feed", "TP", "FP", "FN", "TN", "Recall", "Precision"],
        prf_row("V3a clean feed (all scenarios)", rc["at_risk"]),
        prf_row("V3b degraded feed (all scenarios)", rd["at_risk"]),
        prf_row(f"V3b degraded records only (n={rd['degraded_records']})", rd["at_risk_degraded_subset"]),
    ], [2.6, 0.55, 0.55, 0.55, 0.6, 0.9, 0.9]))
    issue_text = "; ".join(f"{k}: {v['records']} records, {v['fp']} false positives, {v['fn']} false negatives"
                           for k, v in sorted(rd["by_issue"].items())) or "none"
    story.append(Paragraph(
        f"Truly open clocks: {rc['open_clocks_truth']:,}. Four-level risk classification accuracy on open clocks: "
        f"clean feed {fmt(rc['level_accuracy'])}, degraded feed {fmt(rd['level_accuracy'])}. "
        f"Injected feed issues actually applied: {issue_text}. "
        "Clean-feed false positives arise when a container has been discharged but is not yet available: the record "
        "carries no availability date, the system conservatively assumes the clock started at discharge (and flags "
        "the record), and for very short free-time rules that assumption reaches the 'high' threshold early.", small))

    b = metrics["billing"]
    story.append(Paragraph("4. Billing discrepancy detection and invoice completeness", h2))
    story.append(table([
        ["Check", "TP", "FP", "FN", "TN", "Recall", "Precision"],
        prf_row("Amount/day discrepancy", b["discrepancy"]),
        prf_row("Incomplete invoice (46 CFR 541.6 checklist)", b["incomplete"]),
        prf_row("Late issuance (> 30 calendar days)", b["late_issuance"]),
    ], [2.6, 0.55, 0.55, 0.55, 0.6, 0.9, 0.9]))
    kinds = "; ".join(f"{k}: {v['flagged']} flagged of {v['invoices']} ({v['labelled_discrepant']} labelled discrepant)"
                      for k, v in sorted(b["discrepancy_by_injected_kind"].items()))
    story.append(Paragraph(
        f"Synthetic invoices checked: {b['invoices']:,} (unmatched to a container: {b['unmatched_invoices']}). "
        f"Invoices with injected missing elements: {b['invoices_with_missing_elements']}; reported missing elements "
        f"exactly equal to injected ones: {fmt(b['missing_element_exact_match'])}. Discrepancy false positives on "
        f"records with an injected feed issue: {b['discrepancy_false_positives_on_degraded_records']} of "
        f"{b['discrepancy']['fp']}. By injected kind - {kinds}.", small))

    s = metrics["simulation"]
    h = s["headline"]
    story += [
        Paragraph("5. Simulated avoidable cost (SIMULATION - not evidence of real-world savings)", h2),
        Paragraph(
            f"Headline assumptions (fixed in the protocol): response probability {h['p_response']:.2f}, lead time "
            f"{h['lead_days']} day. Simulated no-monitoring baseline {usd(h['baseline_cost_usd'])}; simulated "
            f"act-on-alerts cost {usd(h['monitored_cost_usd'])}; simulated avoided cost {usd(h['avoided_cost_usd'])} "
            f"({h['avoided_pct']:.2f}%); clocks acted on: {h['clocks_acted_on']:,}. All amounts are synthetic USD "
            "under illustrative tariffs.", small),
        Spacer(1, 4),
        Image(str(figure), width=6.0 * inch, height=6.0 * inch * 3.3 / 6.4),
        Paragraph("Figure 1. Sensitivity of the simulated avoided cost to the two assumed parameters. The result "
                  "rises almost one-for-one with the assumed response probability, i.e. it mostly restates the "
                  "assumption.", small),
        Spacer(1, 4),
        table([["Assumed p", "Lead (days)", "Baseline", "Monitored", "Avoided", "Avoided %", "Clocks acted on"]] + [
            [f"{x['p_response']:.2f}", x["lead_days"], usd(x["baseline_cost_usd"]), usd(x["monitored_cost_usd"]),
             usd(x["avoided_cost_usd"]), f"{x['avoided_pct']:.2f}", f"{x['clocks_acted_on']:,}"] for x in s["grid"]
        ], [0.8, 0.8, 1.05, 1.05, 1.05, 0.85, 1.1]),
        Spacer(1, 4),
        Paragraph("<b>Simulation assumptions</b>", small),
    ]
    story += [Paragraph(f"- {text}", small) for text in s["assumptions"]]
    story.append(Paragraph("6. Limitations", h2))
    story += [Paragraph(f"- {text}", small) for text in LIMITATIONS]
    doc = SimpleDocTemplate(str(PDF), pagesize=letter, leftMargin=0.8 * inch, rightMargin=0.8 * inch,
                            topMargin=0.7 * inch, bottomMargin=0.7 * inch,
                            title="FreightCostGuard Validation Report (synthetic data)", author="Molla Al Rakib Hasan")
    doc.build(story)


def main() -> int:
    metrics = json.loads(METRICS.read_text(encoding="utf-8"))
    build_pdf(metrics, build_figure(metrics))
    print(f"Wrote {PDF} from {METRICS.name} (metrics generated {metrics['generated_at']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
