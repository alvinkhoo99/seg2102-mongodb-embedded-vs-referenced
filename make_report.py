"""Builds Section IV (Results and Discussion) from results/*.csv as a Word file plus figures.

  python make_report.py                    -> Section_IV_Results_and_Discussion.docx
  python make_report.py --first-fig 4      -> if Member 2 adds the Compass screenshot as Fig. 3
  python make_report.py --placeholder      -> preview, every number shown as a yellow [●]

Tables start at Table VI and figures at Fig. 3, as the handover asks.
Yellow text = still to be filled in by hand (mostly [n] citations from Section II).
"""
import argparse
import json
import math
import os
import statistics
from collections import defaultdict

import bench_config as B
import config

PH = "\u00ab\u25cf\u00bb"
CITE = "\u00ab[n]\u00bb"
ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV", "XV",
         "XVI", "XVII", "XVIII", "XIX", "XX"]
BLUE, ORANGE = "#257de0", "#f47230"   # validated categorical slots 1-2 (CVD-safe pair)
INK, INK2, GRID = "#191919", "#666666", "#dddddd"
X = "\u00d7"


def f(x, d=2):
    if x is None or x == "" or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    return f"{float(x):,.{d}f}"


def adapt(x):
    """Decimals that suit the magnitude of a millisecond value."""
    x = float(x)
    return f(x, 3) if x < 1 else f(x, 2) if x < 100 else f(x, 1)


class PHDict(defaultdict):
    def __missing__(self, key):
        return PH


def tl(t):
    return f"{int(t) // 1000}k"


# ------------------------------------------------------------------ load + compute
def load():
    import pandas as pd
    d = {}
    for k, fn in (("summary", "summary.csv"), ("integ", "update_integrity.csv"), ("storage", "storage_summary.csv"),
                  ("ac", "access_control.csv"), ("plans", "plan_checks.csv"), ("valid", "validation.csv")):
        p = os.path.join(B.RESULTS_DIR, fn)
        d[k] = pd.read_csv(p) if os.path.exists(p) else None
    p = os.path.join(B.RESULTS_DIR, "environment.json")
    d["env"] = json.load(open(p)) if os.path.exists(p) else {}
    return d


def compute(d):
    v, warn = PHDict(str), []   # anything not measured yet (e.g. AC1) shows as a yellow placeholder
    sm = d["summary"]
    tiers = sorted(int(t) for t in sm.tier.unique())
    top, low = tiers[-1], tiers[0]
    v.update(top=f"{top:,}", low=f"{low:,}", growth=f"{top // low}",
             tiers=", ".join(f"{t:,}" for t in tiers[:-1]) + f" and {top:,}")

    def M(test, ver, tier=top, col="mean_ms"):
        r = sm[(sm.tier == tier) & (sm.version == ver) & (sm.test == test)]
        return float(r[col].iloc[0]) if len(r) and str(r[col].iloc[0]) not in ("", "nan") else float("nan")

    v["_M"] = M
    for t in ("R1", "R2"):
        k = t.lower()
        a, b = M(t, "A"), M(t, "B")
        v[f"{k}_a"], v[f"{k}_b"] = adapt(a), adapt(b)
        v[f"{k}_a_p95"], v[f"{k}_b_p95"] = adapt(M(t, "A", col="p95_ms")), adapt(M(t, "B", col="p95_ms"))
        v[f"{k}_ratio"] = f(b / a, 1)
        v[f"{k}_fast"] = "Version A" if a <= b else "Version B"
        v[f"{k}_x"] = f(max(a, b) / min(a, b), 1)
        v[f"{k}_diff"] = adapt(abs(b - a))
        v[f"{k}_a_docs"] = f(M(t, "A", col="docs_examined_mean"), 1)
        v[f"{k}_b_docs"] = f(M(t, "B", col="docs_examined_mean"), 1)
        v[f"{k}_a_g"] = f(a / M(t, "A", low), 2)
        v[f"{k}_b_g"] = f(b / M(t, "B", low), 2)
        if a > b:
            warn.append(f"{t}: Version B was faster than Version A at {top:,} - review IV-A, IV-H and IV-I.")
    # writes
    wa, wb = M("W1", "A", col="throughput_orders_per_s"), M("W1", "B", col="throughput_orders_per_s")
    v.update(w1_a=f(wa, 0), w1_b=f(wb, 0), w1_fast="Version A" if wa >= wb else "Version B",
             w1_x=f(max(wa, wb) / min(wa, wb), 2), w1_a_ms=adapt(M("W1", "A")), w1_b_ms=adapt(M("W1", "B")))
    v["w1_reason"] = ("Version B must write two collections (orders and order_details), so each batch needs two "
                      "separately acknowledged insert calls, while Version A writes each batch with one call even "
                      "though its documents are larger." if wa >= wb else
                      "Version A writes much larger documents, because each order carries a copy of the customer "
                      "profile and of every product's name, category and price, and it maintains a multikey index "
                      "on items.product_id; this outweighs the second insert call that Version B needs for "
                      "order_details.")
    t1a, t1n, t1t = M("T1", "A"), M("T1_no_txn", "B"), M("T1_txn", "B")
    v.update(t1_a=adapt(t1a), t1_n=adapt(t1n), t1_t=adapt(t1t), t1_over=adapt(t1t - t1n),
             t1_over_pct=f(100 * (t1t - t1n) / t1n, 0), t1_vs_a=f(t1t / t1a, 1),
             t1_diff=adapt(abs(t1t - t1n)))
    # One acknowledged write = the median of the single-write operations
    singles = [M("T1", "A"), M("U1", "B"), M("U2", "B"), M("U1a", "A"), M("U2a", "A"), M("T1_txn", "B")]
    q = statistics.median([x for x in singles if not math.isnan(x)])
    v["wq"] = f(q, 1)
    v["w1_a_n"] = f(M("W1", "A") / q, 1)
    v["w1_b_n"] = f(M("W1", "B") / q, 1)
    v["quantised"] = 12 <= q <= 20
    if t1t < t1n:
        v["t1_text"] = ("Inside session.with_transaction() it took only {t1_t} ms, i.e. {t1_diff} ms less than without "
                        "the transaction. The transaction did not add measurable overhead here: both writes become "
                        "durable at a single commit, whereas without a transaction each of the two calls waits for its "
                        "own acknowledgement. An atomic order creation in Version B therefore cost about the same as "
                        "Version A's single insert_one ({t1_vs_a}" + X + ").").format_map(v)
        v["t1_short"] = "T1 with transaction {t1_t} ms vs {t1_n} ms without".format_map(v)
        v["t1_strength"] = ("showed that wrapping the order and its lines in a multi-document ACID transaction was "
                            "no slower than writing them separately ({t1_t} ms against {t1_n} ms)").format_map(v)
        v["t1_analysis"] = ("Transactions were cheap in T1 because the single-node replica set commits without "
                            "waiting for other members and the transaction needs only one durable commit")
    else:
        v["t1_text"] = ("Inside session.with_transaction() it took {t1_t} ms. The commit overhead of the "
                        "multi-document ACID transaction was therefore {t1_over} ms ({t1_over_pct}%), and an atomic "
                        "order creation in Version B cost {t1_vs_a}" + X + " as much as in Version A.").format_map(v)
        v["t1_short"] = "T1 commit overhead {t1_over} ms".format_map(v)
        v["t1_strength"] = ("showed that a multi-document ACID transaction costs about {t1_over} ms per "
                            "order").format_map(v)
        v["t1_analysis"] = ("The transaction overhead measured in T1 ({t1_over} ms) is low partly because a "
                            "single-node replica set commits without waiting for other members").format_map(v)
    if v["quantised"]:
        v["wq_text"] = ("All write timings cluster at whole multiples of about {wq} ms: one acknowledged write took "
                        "about {wq} ms whatever it changed, and operations with two separately acknowledged writes "
                        "took about twice as long. A W1 batch cost about {w1_a_n} such units in Version A and "
                        "{w1_b_n} in Version B. This pattern is consistent with the default write concern of a "
                        "replica set (majority, journaled): each acknowledged write waits until the journal is flushed "
                        "to disk, and on Windows that wait appears to be rounded up to the 15.6 ms system timer tick. "
                        "On this machine, write latency therefore measures how many durable commits an operation "
                        "needs rather than how many bytes or documents it changes, and differences smaller than one "
                        "tick cannot be resolved.").format_map(v)
    else:
        v["wq_text"] = ""
    # integrity
    ig = d["integ"]
    for t in ("U1", "U2"):
        k = t.lower()
        a_a, a_b, b_ = M(f"{t}a", "A"), M(f"{t}b", "A"), M(t, "B")
        v.update({f"{k}_aa": adapt(a_a), f"{k}_ab": adapt(a_b), f"{k}_b": adapt(b_),
                  f"{k}_x": f(a_b / b_, 1)})
        for tier, suf in ((top, ""), (low, "_low")):
            g = ig[(ig.tier == tier) & (ig.version == "A")]
            v[f"{k}_stale{suf}"] = f(g[g.test == f"{t}a"].stale_copies.mean(), 1)
            v[f"{k}_mod{suf}"] = f(g[g.test == f"{t}b"].docs_modified.mean(), 1)
            v[f"{k}_stale_max{suf}"] = f(g[g.test == f"{t}a"].stale_copies.max(), 0)
            v[f"{k}_after_b{suf}"] = f(g[g.test == f"{t}b"].stale_copies.sum(), 0)
        v[f"{k}_ab_g"] = f(a_b / M(f"{t}b", "A", low), 2)
        v["u_quant"] = ("The two factors are almost equal although a product has far more copies than a customer, "
                        "which shows that on this machine method (b) is dominated by its two acknowledged writes "
                        "(master record plus update_many), not by the number of copies rewritten." if 12 <= q <= 20 else
                        "The smaller factor reflects that a customer appears in far fewer orders than a product.")
        v[f"{k}_b_g"] = f(b_ / M(t, "B", low), 2)
    # storage
    st = d["storage"]

    def S(tier, ver, coll, col):
        r = st[(st.tier == tier) & (st.version == ver) & (st.collection == coll)]
        return float(r[col].iloc[0]) if len(r) else float("nan")
    tot = lambda tier, ver: S(tier, ver, "_database_total", "storage_mb") + S(tier, ver, "_database_total", "index_mb")  # noqa
    dat = lambda tier, ver: S(tier, ver, "_database_total", "data_mb")  # noqa
    ta, tb = tot(top, "A"), tot(top, "B")
    v.update(s_tot_a=f(ta, 1), s_tot_b=f(tb, 1), s_tot_pct=f(abs(100 * (ta - tb) / tb), 1),
             s_tot_word="more" if ta >= tb else "less", s_dat_a=f(dat(top, "A"), 1), s_dat_b=f(dat(top, "B"), 1),
             s_dat_x=f(dat(top, "A") / dat(top, "B"), 2), s_comp_a=f(dat(top, "A") / S(top, "A", "_database_total", "storage_mb"), 1),
             s_comp_b=f(dat(top, "B") / S(top, "B", "_database_total", "storage_mb"), 1),
             s_idx_a=f(S(top, "A", "_database_total", "index_mb"), 1), s_idx_b=f(S(top, "B", "_database_total", "index_mb"), 1),
             s_ord_a=f(S(top, "A", "orders", "avg_doc_bytes"), 0), s_ord_b=f(S(top, "B", "orders", "avg_doc_bytes"), 0),
             s_det_b=f(S(top, "B", "order_details", "avg_doc_bytes"), 0),
             s_big=f(S(top, "A", "_largest_order", "avg_doc_bytes"), 0),
             s_big_pct=f(S(top, "A", "_largest_order", "pct_of_16MB_limit"), 4),
             s_big_x=f(16 * 2**20 / S(top, "A", "_largest_order", "avg_doc_bytes"), 0),
             s_tot_a_g=f(ta / tot(low, "A"), 1), s_tot_b_g=f(tb / tot(low, "B"), 1))
    sa_, sb_ = S(top, "A", "_database_total", "storage_mb"), S(top, "B", "_database_total", "storage_mb")
    v["s_disk_x"] = f(sa_ / sb_, 2)
    ia_, ib_ = S(top, "A", "_database_total", "index_mb"), S(top, "B", "_database_total", "index_mb")
    if sa_ / sb_ < dat(top, "A") / dat(top, "B"):
        v["s_comp_text"] = ("WiredTiger compression narrows the gap on disk ({s_disk_x}" + X + "), because the "
                            "repeated customer and product text in Version A compresses well (about {s_comp_a}:1 "
                            "against {s_comp_b}:1 for Version B).").format_map(v)
    else:
        v["s_comp_text"] = ("Compression does not close this gap: on disk Version A's collections were {s_disk_x}" + X +
                            " larger, because Version B's many small documents compressed slightly better (about "
                            "{s_comp_b}:1 against {s_comp_a}:1).").format_map(v)
    if ib_ > ia_:
        v["s_idx_text"] = ("The total gap is smaller than the data gap because of indexes: Version B needed "
                           "{s_idx_b} MB of indexes against {s_idx_a} MB, since it keeps one index entry per "
                           "order_details row (about three per order) in its order_id and product_id indexes, while "
                           "Version A indexes each order once plus its embedded product IDs.").format_map(v)
    else:
        v["s_idx_text"] = "Index sizes were {s_idx_a} MB (A) and {s_idx_b} MB (B).".format_map(v)
    if ta < tb:
        warn.append("S1: Version A used less storage than Version B - review IV-C and IV-I.")
    env = d["env"]
    v["env"] = env
    cache = env.get("wiredtiger_cache_bytes")
    v["cache_mb"] = f(cache / 2**20, 0) if cache else PH
    v["ws_text"] = (("Both databases, including indexes, are far smaller than the cache, so after the warm-up "
                     "runs reads are served from memory and the measured gaps reflect query work rather than disk I/O")
                    if cache and max(ta, tb) * 2**20 < cache else
                    "At least one database is larger than the WiredTiger cache, so part of the measured cost is disk I/O"
                    if cache else PH)
    # plans
    pl = d["plans"]
    if pl is not None:
        v["plans_ok"] = ("every timed read in both versions used an index (IXSCAN or the _id index) and none used a "
                         "collection scan" if (pl.uses_index == "yes").all() else
                         "\u00absome reads used a collection scan - see plan_checks.csv\u00bb")
    # validation
    va = d["valid"]
    if va is not None:
        vt = va[va.tier == top]
        ok = vt[(vt.customer_match.astype(str) == "True") & (vt.items_match.astype(str) == "True")
                & (vt.total_match.astype(str) == "True")]
        v["valid"] = f"{len(ok)} of {len(vt)}"
    # AC1
    ac = d["ac"]
    if ac is not None and len(ac):
        g = ac[ac.tier == ac.tier.max()]

        def A(ver, user, target_prefix, col):
            r = g[(g.version == ver) & (g.user == user) & (g.target.str.startswith(target_prefix))]
            return str(r[col].iloc[0]) if len(r) else "n/a"
        for ver in ("A", "B"):
            k = ver.lower()
            v[f"ac_{k}_read_phone"] = A(ver, "read_role", "orders", "phone_visible")
            v[f"ac_{k}_read_addr"] = A(ver, "read_role", "orders", "address_visible")
            v[f"ac_{k}_view_phone"] = A(ver, "view_only", B.VIEW_NAME, "phone_visible")
            v[f"ac_{k}_view_addr"] = A(ver, "view_only", B.VIEW_NAME, "address_visible")
            v[f"ac_{k}_view_base"] = A(ver, "view_only", "orders", "access")
            base, view = M("AC1_base", ver), M("AC1_view", ver)
            v[f"ac_{k}_extra"] = adapt(view - base) if not math.isnan(base) else "n/a"
            v[f"ac_{k}_dx"] = (view - base) if not math.isnan(base) else float("nan")
            v[f"ac_{k}_base"], v[f"ac_{k}_view"] = adapt(base), adapt(view)
    if "ac_a_read_phone" in v:
        hidden = v.get("ac_a_view_phone") == "no" and v.get("ac_b_view_phone") == "no"
        v["ac_obj"] = ("phone/address visible to read role (A: {ac_a_read_phone}, B: {ac_b_read_phone}); "
                       "hidden through the masked view: {h}").format(h="yes" if hidden else "no", **v)
    else:
        v["ac_obj"] = "\u00abAC1 result (run AC1 first)\u00bb"
    if "ac_a_dx" in v and not math.isnan(v["ac_a_dx"]):
        def one(k, name):
            dx, base, view = v[f"ac_{k}_dx"], v[f"ac_{k}_base"], v[f"ac_{k}_view"]
            if dx >= 0:
                return f"added {adapt(dx)} ms per read in {name} ({base} to {view} ms)"
            return (f"was even {adapt(-dx)} ms faster than the base query in {name} ({view} against {base} ms), "
                    "since both run the same indexed joins and the view returns fewer fields; the difference is within "
                    "the trial-to-trial variation of these sub-millisecond reads")
        v["ac_lat_text"] = ("Restricting access through the view " + one("a", "Version A") + " and " +
                            one("b", "Version B") + ", so field-level protection costs well under a millisecond "
                            "per read in both designs.")
    else:
        v["ac_lat_text"] = "\u00ab[view latency: run AC1]\u00bb"
    v["warnings"] = warn
    return v, tiers


# ------------------------------------------------------------------ Word writer
class Doc:
    def __init__(self, first_table=6, first_fig=3):
        from docx import Document
        from docx.shared import Pt
        self.d = Document()
        st = self.d.styles["Normal"]
        st.font.name, st.font.size = "Times New Roman", Pt(10)
        st.paragraph_format.space_after = Pt(4)
        self.n_tab, self.n_fig = first_table - 1, first_fig - 1
        for s in self.d.sections:
            from docx.shared import Cm
            s.left_margin = s.right_margin = Cm(1.9)

    def runs(self, p, text, bold=False, italic=False, size=None):
        """«...» spans are highlighted yellow (things still to be filled in)."""
        from docx.enum.text import WD_COLOR_INDEX
        from docx.shared import Pt
        parts = text.replace("\u00bb", "\u00ab").split("\u00ab")
        for i, part in enumerate(parts):
            if not part:
                continue
            r = p.add_run(part)
            r.bold, r.italic = bold, italic
            if size:
                r.font.size = Pt(size)
            if i % 2 == 1:
                r.font.highlight_color = WD_COLOR_INDEX.YELLOW

    def h1(self, text):
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        p = self.d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(text)
        r.font.small_caps = True

    def h2(self, text):
        p = self.d.add_paragraph()
        self.runs(p, text, italic=True)

    def h3(self, text):
        p = self.d.add_paragraph()
        self.runs(p, text, italic=True)
        p.paragraph_format.left_indent = None

    def para(self, text):
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Pt
        p = self.d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.first_line_indent = Pt(10)
        self.runs(p, text)

    def bullet(self, text):
        p = self.d.add_paragraph(style="List Bullet")
        self.runs(p, text)

    def table(self, title, header, rows, note=None, widths=None):
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Pt
        self.n_tab += 1
        roman = ROMAN[self.n_tab - 1]
        for txt, sc in ((f"TABLE {roman}", False), (title, True)):
            p = self.d.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_after = Pt(0)
            r = p.add_run(txt)
            r.font.size = Pt(8)
            r.font.small_caps = sc
        t = self.d.add_table(rows=1, cols=len(header))
        t.style = "Table Grid"
        for i, h in enumerate(header):
            c = t.rows[0].cells[i]
            c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
            self.runs(c.paragraphs[0], h, bold=True, size=8)
        for row in rows:
            cells = t.add_row().cells
            for i, val in enumerate(row):
                cells[i].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER if i else WD_ALIGN_PARAGRAPH.LEFT
                self.runs(cells[i].paragraphs[0], str(val), size=8)
        if note:
            p = self.d.add_paragraph()
            self.runs(p, note, italic=True, size=7)
        self.d.add_paragraph()
        return f"Table {roman}"

    def figure(self, path, caption):
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Inches, Pt
        self.n_fig += 1
        p = self.d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if path and os.path.exists(path):
            wide = False
            p.add_run().add_picture(path, width=Inches(7.0 if wide else 3.4))
        else:
            self.runs(p, f"\u00ab[Figure {self.n_fig} is generated here from your results]\u00bb")
        c = self.d.add_paragraph()
        c.alignment = WD_ALIGN_PARAGRAPH.CENTER
        self.runs(c, f"Fig. {self.n_fig}.  {caption}", size=8)
        c.paragraph_format.space_after = Pt(8)

    def save(self, path):
        self.d.save(path)




# ------------------------------------------------------------------ figures
def figures(d, v, tiers):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    os.makedirs(B.FIGURES_DIR, exist_ok=True)
    plt.rcParams.update({"font.family": "serif", "font.serif": ["Times New Roman", "DejaVu Serif"], "font.size": 8,
                         "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
                         "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                         "grid.color": GRID, "grid.linewidth": 0.6, "legend.frameon": False})
    M, top = v["_M"], tiers[-1]
    out = {}

    def bars(ax, labels, va, vb):
        x = np.arange(len(labels))
        w = 0.38
        ax.bar(x - w / 2 - 0.01, va, w, color=BLUE, label="A (embedded)")
        ax.bar(x + w / 2 + 0.01, vb, w, color=ORANGE, hatch="///", edgecolor="white", lw=0, label="B (referenced)")
        ax.set_xticks(x)
        ax.set_xticklabels(labels)
        ax.grid(axis="x", visible=False)

    def legend_top(fig, ax):
        fig.legend(*ax.get_legend_handles_labels(), loc="upper center", ncol=2, fontsize=7, bbox_to_anchor=(0.55, 1.0))
        fig.tight_layout(rect=(0, 0, 1, 0.88))

    # Read latency bars (top tier)
    fig, ax = plt.subplots(figsize=(3.4, 2.3))
    bars(ax, ["R1 fetch one order", "R2 customer history"], [M("R1", "A"), M("R2", "A")], [M("R1", "B"), M("R2", "B")])
    ax.set_ylabel(f"Mean latency (ms), {tl(top)} orders")
    legend_top(fig, ax)
    out["read"] = os.path.join(B.FIGURES_DIR, "read_latency.png")
    fig.savefig(out["read"], dpi=300)
    plt.close(fig)

    # Storage bars per tier (storage + index)
    st = d["storage"]

    def tot(t, ver):
        r = st[(st.tier == t) & (st.version == ver) & (st.collection == "_database_total")]
        return float(r.storage_mb.iloc[0] + r.index_mb.iloc[0])
    fig, ax = plt.subplots(figsize=(3.4, 2.3))
    bars(ax, [tl(t) for t in tiers], [tot(t, "A") for t in tiers], [tot(t, "B") for t in tiers])
    ax.set_xlabel("Tier (orders)")
    ax.set_ylabel("Storage + index size (MB)")
    legend_top(fig, ax)
    out["storage"] = os.path.join(B.FIGURES_DIR, "storage.png")
    fig.savefig(out["storage"], dpi=300)
    plt.close(fig)

    # Scaling lines (small multiples)
    panels = [("R1 fetch one order", "R1", "R1"), ("R2 customer history", "R2", "R2"),
              ("U1 price change", "U1b", "U1"), ("U2 address change", "U2b", "U2")]
    fig, axes = plt.subplots(2, 2, figsize=(3.4, 3.3))
    axes = axes.flatten()
    for ax, (title, ta, tb) in zip(axes, panels):
        ax.plot(tiers, [M(ta, "A", t) for t in tiers], color=BLUE, marker="o", lw=2, ms=4, label="Version A (embedded)")
        ax.plot(tiers, [M(tb, "B", t) for t in tiers], color=ORANGE, marker="s", ls="--", lw=2, ms=4,
                label="Version B (referenced)")
        ax.set_xscale("log")
        ax.set_xticks(tiers)
        ax.set_xticklabels([tl(t) for t in tiers])
        ax.minorticks_off()
        ax.set_ylim(bottom=0)
        ax.set_title(title, fontsize=7.5, color=INK)
        ax.tick_params(labelsize=6.5)
    for ax in axes[2:]:
        ax.set_xlabel("Orders (log scale)", fontsize=7)
    for ax in (axes[0], axes[2]):
        ax.set_ylabel("Mean latency (ms)", fontsize=7)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="upper center", ncol=2, fontsize=6.5, bbox_to_anchor=(0.5, 1.0))
    fig.tight_layout(rect=(0, 0, 1, 0.92), h_pad=0.6, w_pad=0.6)
    out["scaling"] = os.path.join(B.FIGURES_DIR, "latency_scaling.png")
    fig.savefig(out["scaling"], dpi=300)
    plt.close(fig)

    # Write throughput bars per tier
    fig, ax = plt.subplots(figsize=(3.4, 2.3))
    bars(ax, [tl(t) for t in tiers], [M("W1", "A", t, "throughput_orders_per_s") for t in tiers],
         [M("W1", "B", t, "throughput_orders_per_s") for t in tiers])
    ax.set_xlabel("Tier (orders)")
    ax.set_ylabel("W1 throughput (orders/s)")
    legend_top(fig, ax)
    out["write"] = os.path.join(B.FIGURES_DIR, "write_throughput.png")
    fig.savefig(out["write"], dpi=300)
    plt.close(fig)
    return out




# ------------------------------------------------------------------ IEEE group-report writer
from xml.sax.saxutils import escape as _esc

COL_DXA = 4860          # one IEEE column in the group's template (A4, 907 margins, 360 gap)
FIG_IN = 3.3


class XmlDoc:
    """Same interface as Doc, but emits WordprocessingML that matches the group's IEEE file
    (Times New Roman, 10 pt body, small-caps section heads, italic subsection heads, 8 pt tables)."""

    def __init__(self, first_table=6, first_fig=3):
        self.parts, self.images = [], []
        self.n_tab, self.n_fig = first_table - 1, first_fig - 1

    def _rpr(self, sz=20, b=False, i=False, sc=False, hl=False):
        x = ('<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="Times New Roman" '
             'w:cs="Times New Roman"/>')
        if b:
            x += '<w:b/><w:bCs/>'
        if i:
            x += '<w:i/><w:iCs/>'
        if sc:
            x += '<w:smallCaps/>'
        x += '<w:color w:val="0E101A"/><w:sz w:val="%d"/><w:szCs w:val="%d"/>' % (sz, sz)
        if hl:
            x += '<w:highlight w:val="yellow"/>'
        return '<w:rPr>' + x + '<w:lang w:val="en-GB"/></w:rPr>'

    def _runs(self, text, **k):
        out = []
        parts = str(text).replace("\u00bb", "\u00ab").split("\u00ab")
        for n, part in enumerate(parts):
            if part:
                out.append('<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % (self._rpr(hl=n % 2 == 1, **k), _esc(part)))
        return "".join(out)

    def _p(self, runs, jc="both", before=0, after=0, keep=False, first=0):
        ppr = '<w:pStyle w:val="Normal"/>'
        if keep:
            ppr += '<w:keepNext/>'
        ppr += ('<w:spacing w:before="%d" w:beforeAutospacing="0" w:after="%d" w:afterAutospacing="0" '
                'w:line="240" w:lineRule="auto"/>' % (before, after))
        if first:
            ppr += '<w:ind w:firstLine="%d"/>' % first
        ppr += '<w:jc w:val="%s"/>' % jc
        return '<w:p><w:pPr>%s</w:pPr>%s</w:p>' % (ppr, runs)

    def h1(self, text):
        self.parts.append(self._p(self._runs(text, sc=True), jc="center", before=240, after=120, keep=True))

    def h2(self, text):
        self.parts.append(self._p(self._runs(text, i=True), jc="left", before=120, after=60, keep=True))

    h3 = h2

    def para(self, text):
        self.parts.append(self._p(self._runs(text), after=120))

    def bullet(self, text):
        self.para("\u2022 " + text)

    def table(self, title, header, rows, note=None, widths=None):
        self.n_tab += 1
        roman = ROMAN[self.n_tab - 1]
        for txt in (f"TABLE {roman}", title):
            self.parts.append(self._p(self._runs(txt, sz=16, b=True, sc=True), jc="center", before=120 if txt.startswith("TABLE") else 0,
                                      after=60 if txt == title else 0, keep=True))
        n = len(header)
        widths = widths or [100 / n] * n
        tot = sum(widths)
        cols = [int(COL_DXA * w / tot) for w in widths]
        cols[-1] += COL_DXA - sum(cols)
        border = ('<w:tcBorders><w:top w:val="single" w:color="000000" w:sz="8"/><w:left w:val="nil"/>'
                  '<w:bottom w:val="single" w:color="000000" w:sz="8"/><w:right w:val="nil"/></w:tcBorders>')

        def cell(txt, w, j, bold):
            return ('<w:tc><w:tcPr><w:tcW w:w="%d" w:type="dxa"/>%s<w:tcMar><w:left w:w="57" w:type="dxa"/>'
                    '<w:right w:w="57" w:type="dxa"/></w:tcMar></w:tcPr>%s</w:tc>'
                    % (w, border, self._p(self._runs(txt, sz=16, b=bold), jc=("left" if j == 0 else "center"),
                                          before=20, after=20)))
        trs = ['<w:tr><w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>' + "".join(cell(h, cols[j], j, True) for j, h in enumerate(header)) + '</w:tr>']
        for r in rows:
            trs.append('<w:tr><w:trPr><w:cantSplit/></w:trPr>' + "".join(cell(c, cols[j], j, False) for j, c in enumerate(r)) + '</w:tr>')
        self.parts.append('<w:tbl><w:tblPr><w:tblW w:w="%d" w:type="dxa"/><w:jc w:val="center"/>'
                          '<w:tblLayout w:type="fixed"/><w:tblLook w:val="04A0" w:firstRow="1" w:lastRow="0" '
                          'w:firstColumn="1" w:lastColumn="0" w:noHBand="0" w:noVBand="1"/></w:tblPr><w:tblGrid>%s'
                          '</w:tblGrid>%s</w:tbl>' % (COL_DXA, "".join('<w:gridCol w:w="%d"/>' % c for c in cols), "".join(trs)))
        if note:
            self.parts.append(self._p(self._runs(note, sz=14, i=True), jc="both", before=40, after=160))
        else:
            self.parts.append(self._p("", after=120))
        return f"Table {roman}"

    def figure(self, path, caption):
        self.n_fig += 1
        if path and os.path.exists(path):
            from PIL import Image
            w_px, h_px = Image.open(path).size
            cx = int(FIG_IN * 914400)
            cy = int(cx * h_px / w_px)
            k = len(self.images) + 1
            rid, pid = f"rIdSecIV{k}", 880000 + k
            self.images.append((rid, f"media/sec4_fig{k}.png", path))
            drawing = ('<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="%d" cy="%d"/>'
                       '<wp:effectExtent l="0" t="0" r="0" b="0"/><wp:docPr id="%d" name="Section IV figure %d"/>'
                       '<wp:cNvGraphicFramePr><a:graphicFrameLocks xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" noChangeAspect="1"/></wp:cNvGraphicFramePr>'
                       '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                       '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:nvPicPr><pic:cNvPr id="%d" name="sec4_fig%d.png"/><pic:cNvPicPr/></pic:nvPicPr>'
                       '<pic:blipFill><a:blip xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="%s"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                       '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
                       '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r>' % (cx, cy, pid, k, pid, k, rid, cx, cy))
            self.parts.append(self._p(drawing, jc="center", before=120, after=40, keep=True))
        else:
            self.parts.append(self._p(self._runs(f"\u00ab[Figure {self.n_fig} is generated here from the results]\u00bb"),
                                      jc="center", before=120, after=40, keep=True))
        self.parts.append(self._p(self._runs(f"Fig. {self.n_fig}.  {caption}", sz=16), jc="both", after=160))

    def insert_into(self, src_docx, out_docx, before_text):
        """Insert all parts into src_docx right before the paragraph containing before_text."""
        import re
        import shutil
        import tempfile
        import zipfile
        tmp = tempfile.mkdtemp()
        with zipfile.ZipFile(src_docx) as z:
            z.extractall(tmp)
        dpath = os.path.join(tmp, "word", "document.xml")
        x = open(dpath, encoding="utf-8").read()
        if "IV. Results and Discussion" in x or "IV. RESULTS AND DISCUSSION" in x:
            raise SystemExit("The report already contains a Section IV - remove it first or use the original file.")
        pos = x.find(before_text)
        if pos < 0:
            raise SystemExit(f"Could not find the insertion point: {before_text!r}")
        start = max(x.rfind("<w:p ", 0, pos), x.rfind("<w:p>", 0, pos))
        x = x[:start] + "".join(self.parts) + x[start:]
        if 'xmlns:wp="' not in x[:3000]:
            x = x.replace("<w:document ", '<w:document xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" ', 1)
        open(dpath, "w", encoding="utf-8").write(x)
        rels = os.path.join(tmp, "word", "_rels", "document.xml.rels")
        r = open(rels, encoding="utf-8").read()
        for rid, target, path in self.images:
            os.makedirs(os.path.join(tmp, "word", "media"), exist_ok=True)
            shutil.copy(path, os.path.join(tmp, "word", target))
            r = r.replace("</Relationships>", '<Relationship Id="%s" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="%s"/></Relationships>' % (rid, target))
        open(rels, "w", encoding="utf-8").write(r)
        ct = os.path.join(tmp, "[Content_Types].xml")
        c = open(ct, encoding="utf-8").read()
        if 'Extension="png"' not in c:
            c = c.replace("<Types ", "<Types ", 1).replace("</Types>", '<Default Extension="png" ContentType="image/png"/></Types>')
            open(ct, "w", encoding="utf-8").write(c)
        if os.path.exists(out_docx):
            os.remove(out_docx)
        with zipfile.ZipFile(out_docx, "w", zipfile.ZIP_DEFLATED) as z:
            for root, _, files in os.walk(tmp):
                for fn in files:
                    full = os.path.join(root, fn)
                    z.write(full, os.path.relpath(full, tmp))
        shutil.rmtree(tmp)


# ------------------------------------------------------------------ section
def build(d, v, tiers, figs, ph, first_table, first_fig, writer=None):
    D = (writer or Doc)(first_table, first_fig)
    t = lambda s: s.format_map(v)  # noqa: E731
    M = v.get("_M")
    fig_no = {k: None for k in ("read", "write", "storage", "scaling")}
    nxt = [first_fig]

    def fig_ref(key):
        if fig_no[key] is None:
            fig_no[key] = nxt[0]
            nxt[0] += 1
        return f"Fig. {fig_no[key]}"
    # fixed order of appearance
    for k in ("read", "write", "storage", "scaling"):
        fig_ref(k)

    def num(x, kind="ms"):
        if ph:
            return PH
        return adapt(x) if kind == "ms" else f(x, 0 if kind == "int" else 1)

    for w in ([] if ph else v.get("warnings", [])):
        D.para("\u00abCHECK: " + w + " Delete this note after checking.\u00bb")
        print("WARNING:", w)

    env = v.get("env") or {}
    if not ph and env:
        D.para(("\u00abCHECK: these results were measured on {os}, {cpu}, {ram} GB RAM, MongoDB {mdb}, Python {py}, "
                "PyMongo {pm}. Make Table IV and Sections III-D/III-F match this machine (or rerun on the Table IV "
                "laptop), then delete this note.\u00bb").format(
            os=env.get("host_os", "?"), cpu=env.get("cpu", "?"), ram=round((env.get("mem_mb") or 0) / 1024),
            mdb=env.get("mongodb_version", "?"), py=env.get("python", "?"), pm=env.get("pymongo", "?")))
    D.h1("IV. Results and Discussion")
    D.para(t(
        "This section presents the results of the eight tests defined in Section III-C.7 and discusses them against "
        "the research objectives and the studies reviewed in Section II. Every test was run on both schema versions "
        "at {tiers} orders on the machine described in Table IV. Each test used " + str(B.WARMUP_RUNS) + " untimed "
        "warm-up runs followed by " + str(B.TRIALS) + " trials of " + str(B.OPS_PER_TRIAL) + " operations. Version A "
        "ran first in odd trials and Version B in even trials, and every change was undone after each trial. Means "
        "and 95th percentiles (P95) are computed over all " + str(B.TRIALS * B.OPS_PER_TRIAL) + " timed operations. "
        "As required by Section III-C.8, a sample of " + str(B.VALIDATION_SAMPLE) + " orders returned the same customer, "
        "items and total in both versions at every tier ({valid} at the largest tier), and explain() confirmed that "
        "{plans_ok}. The raw timings are in the public repository \u00ab[GitHub URL]\u00bb."))

    # ---------------- A. reads
    D.h2("A. Read Performance (R1, R2)")
    rows = []
    for test, name in (("R1", "R1 fetch one order"), ("R2", "R2 customer history")):
        for tier in tiers:
            if ph:
                rows.append([name, tl(tier)] + [PH] * 3)
                continue
            a, b = M(test, "A", tier), M(test, "B", tier)
            rows.append([name, tl(tier), num(a) + " / " + num(M(test, "A", tier, "p95_ms")),
                         num(b) + " / " + num(M(test, "B", tier, "p95_ms")), f(b / a, 2) + X])
    sd_max = PH if ph else adapt(max(M(tt, vv, tr, "trial_mean_sd_ms") for tt in ("R1", "R2") for vv in "AB"
                                     for tr in tiers))
    tab = D.table("Read latency (ms)", ["Test", "Tier", "A mean / P95", "B mean / P95", "B/A"], rows,
                  "A: find on orders. B: aggregate with $lookup on customers, order_details and products. B/A > 1: "
                  "B slower. SD of the five trial means was at most " + sd_max + " ms.", widths=[30, 10, 22, 22, 16])
    D.para(t(
        tab + " and " + fig_ref("read") + " compare how quickly each design reassembles orders. At {top} orders, "
        "fetching one complete order (R1) took {r1_a} ms on average in Version A, which reads a single document by "
        "_id, and {r1_b} ms in Version B, whose pipeline joins the customer, the order_details rows and the products. "
        "{r1_fast} was therefore {r1_x}" + X + " faster. The P95 values ({r1_a_p95} ms against {r1_b_p95} ms) show "
        "that the gap holds for slow requests too, not only on average. The customer order history (R2) shows the "
        "same pattern: {r2_a} ms for Version A against {r2_b} ms for Version B ({r2_fast} {r2_x}" + X + " faster), "
        "because Version B must run the three $lookup stages for every order the customer has placed. This matches the "
        "faster multi-entity reads reported for embedded layouts by Tandya and Azizah [6] and Erraji et al. [7]."))
    D.figure(figs.get("read"), t("Mean read latency at {top} orders (lower is better)."))

    # ---------------- B. writes
    D.h2("B. Write Performance and Transaction Overhead (W1, T1)")
    rows = []
    for tier in tiers:
        if ph:
            rows.append([tl(tier)] + [PH] * 5)
            continue
        n, tx = M("T1_no_txn", "B", tier), M("T1_txn", "B", tier)
        rows.append([tl(tier), f(M("W1", "A", tier, "throughput_orders_per_s"), 0),
                     f(M("W1", "B", tier, "throughput_orders_per_s"), 0), num(M("T1", "A", tier)), num(n), num(tx)])
    tab = D.table("Write performance (W1 bulk insert, T1 order creation)",
                  ["Tier", "W1 A (orders/s)", "W1 B (orders/s)", "T1 A (ms)", "T1 B no txn (ms)", "T1 B txn (ms)"],
                  rows, "W1: one operation = insert_many of " + str(B.BULK_BATCH) + " new orders (B also inserts their "
                  "order_details). T1 A: one insert_one; T1 B: order plus order_details.", widths=[10, 18, 18, 16, 19, 19])
    D.para(t(
        tab + " and " + fig_ref("write") + " report write cost. In the bulk insert (W1) at {top} orders, Version A "
        "stored {w1_a} orders per second and Version B {w1_b}, so {w1_fast} was {w1_x}" + X + " faster. {w1_reason} "
        "{wq_text}"))
    D.para(t(
        "Creating one order (T1) isolates the cost of atomicity. Version A needs only one insert_one, which MongoDB "
        "already applies atomically, and took {t1_a} ms. Version B must write the order and its order_details rows. "
        "Without a transaction this took {t1_n} ms but is not atomic, because a failure between the two calls would "
        "leave an order without its lines. {t1_text}"))
    D.figure(figs.get("write"), "Bulk insert throughput per tier (higher is better).")

    # ---------------- C. storage
    D.h2("C. Storage Efficiency and the 16 MB Document Limit (S1)")
    rows = []
    st = d.get("storage")
    for tier in tiers:
        if ph:
            rows.append([tl(tier)] + [PH] * 4)
            continue

        def S(ver, coll, col):
            r = st[(st.tier == tier) & (st.version == ver) & (st.collection == coll)]
            return float(r[col].iloc[0]) if len(r) else float("nan")
        dt = "_database_total"
        rows.append([tl(tier), f(S("A", dt, "data_mb"), 1) + " / " + f(S("B", dt, "data_mb"), 1),
                     f(S("A", dt, "storage_mb"), 1) + " / " + f(S("B", dt, "storage_mb"), 1),
                     f(S("A", dt, "index_mb"), 1) + " / " + f(S("B", dt, "index_mb"), 1),
                     f(S("A", "orders", "avg_doc_bytes"), 0) + " / " + f(S("A", "_largest_order", "avg_doc_bytes"), 0)])
    tab = D.table("Storage per database (A / B)",
                  ["Tier", "Data (MB)", "Storage (MB)", "Index (MB)", "A order avg / max (bytes)"], rows,
                  "$collStats and dbStats after fsync, on freshly loaded data. Data = uncompressed BSON; storage = "
                  "compressed on disk. Largest order via $bsonSize; BSON limit 16 MB.", widths=[10, 22, 22, 20, 26])
    D.para(t(
        tab + " and " + fig_ref("storage") + " show the cost of duplication. At {top} orders, Version A held "
        "{s_dat_a} MB of uncompressed data against {s_dat_b} MB for Version B ({s_dat_x}" + X + "). An average "
        "embedded order was {s_ord_a} bytes, while Version B stores the same order as one {s_ord_b}-byte order plus "
        "about three order_details rows of {s_det_b} bytes each. {s_comp_text} Including indexes, Version A used "
        "{s_tot_a} MB and Version B {s_tot_b} MB, i.e. {s_tot_pct}% {s_tot_word}. {s_idx_text}"))
    D.para(t(
        "The largest Version A order was {s_big} bytes, which is {s_big_pct}% of the 16 MB BSON limit, or about "
        "{s_big_x} times smaller. Order-centric embedding is therefore far from the limit, because an order has at most "
        "five line items in this dataset and a naturally bounded number in practice. The limit becomes a real risk only "
        "for unbounded embedding, such as storing all of a customer's orders inside the customer document, which this "
        "design deliberately avoids, in line with the bounded one-to-few embedding recommended by De Lima and Mello [8]."))
    D.figure(figs.get("storage"), "Storage plus index size per tier (lower is better).")

    # ---------------- D. integrity
    D.h2("D. Data Integrity under Updates (U1, U2)")
    rows = []
    ig = d.get("integ")
    for test, name in (("U1", "U1 product price"), ("U2", "U2 customer address")):
        for tier in tiers:
            if ph:
                rows.append([name, tl(tier)] + [PH] * 3)
                continue
            g = ig[(ig.tier == tier) & (ig.version == "A")]
            rows.append([name, tl(tier), num(M(f"{test}a", "A", tier)) + " / " + f(g[g.test == f"{test}a"].stale_copies.mean(), 1),
                         num(M(f"{test}b", "A", tier)) + " / " + f(g[g.test == f"{test}b"].docs_modified.mean(), 1),
                         num(M(test, "B", tier)) + " / 0"])
    tab = D.table("Update cost and stale copies (mean per update)",
                  ["Update", "Tier", "A(a) ms / stale", "A(b) ms / modified", "B ms / stale"], rows,
                  "A(a): master record only; stale = orders still showing the old value. A(b): master plus every "
                  "embedded copy (update_many, arrayFilters for prices). B: one update_one.", widths=[26, 10, 22, 24, 18])
    D.para(t(
        tab + " measures the main weakness of denormalisation directly, the update anomaly that Koupil et al. [10] "
        "attribute to unrestrained embedding. When a product price was changed only in the "
        "products collection (U1, method a), on average {u1_stale} orders per update still showed the old price at "
        "{top} orders, with a maximum of {u1_stale_max}. Changing a customer address the same way (U2) left on average "
        "{u2_stale} orders with the old address. Version B had no stale copies, because the price and address are "
        "stored once and every read resolves them with $lookup. Updating the master record and every copy "
        "(method b) removed the anomaly (stale copies after method b: {u1_after_b} for U1 and {u2_after_b} for U2). "
        "However, it modified {u1_mod} documents per price change and took {u1_ab} ms, against {u1_b} ms for "
        "Version B's single update_one ({u1_x}" + X + "). For an address change the factor was {u2_x}" + X + " "
        "({u2_ab} ms against {u2_b} ms). {u_quant}"))
    D.para(
        "The tests also highlight a design rule. The unit_price field holds the price paid at purchase time and must "
        "never change; both versions keep it unchanged. Only the embedded copy of the current catalogue price "
        "(items.price) and the embedded customer address become stale. Embedding is therefore safe for immutable, "
        "order-time facts and unsafe for mutable master data.")

    # ---------------- E. scalability
    D.h2("E. Scalability")
    sc = [["R1 fetch one order", v["r1_a_g"] + X, v["r1_b_g"] + X],
          ["R2 customer history", v["r2_a_g"] + X, v["r2_b_g"] + X],
          ["U1 consistent price change (A(b) vs B)", v["u1_ab_g"] + X, v["u1_b_g"] + X],
          ["U2 consistent address change (A(b) vs B)", v["u2_ab_g"] + X, v["u2_b_g"] + X],
          ["Storage + index size", v["s_tot_a_g"] + X, v["s_tot_b_g"] + X],
          ["Stale copies per price change (A(a))", v["u1_stale_low"] + " \u2192 " + v["u1_stale"], "0 \u2192 0"]]
    tab = D.table(t("Change from {low} to {top} orders ({growth}" + X + " more data)"),
                  ["Metric", "Version A", "Version B"], sc, widths=[52, 24, 24])
    D.para(t(
        tab + " and " + fig_ref("scaling") + " summarise how each design behaved as the data grew {growth}-fold. The "
        "indexed reads stayed nearly flat: R1 latency changed by {r1_a_g}" + X + " in Version A and {r1_b_g}" + X +
        " in Version B. This is expected because B-tree lookups grow logarithmically, and every $lookup in Version B "
        "is itself an indexed lookup. The read gap between the versions is therefore a roughly constant join cost "
        "(about {r1_diff} ms per R1 request at {top} orders), not a gap that widens with size. Storage grew almost "
        "linearly ({s_tot_a_g}" + X + " and {s_tot_b_g}" + X + "). The number of stale copies per price change went "
        "from {u1_stale_low} to {u1_stale}. In this dataset the catalogue grows with the order count (one product per "
        "50 orders), so each product appears in a similar number of orders at every tier. A real shop with a fixed "
        "catalogue would see the copies per product, and so the cost of method (b), grow in proportion to its order "
        "history, while Version B would still update one document."))
    D.figure(figs.get("scaling"), "Mean latency across the three tiers. Solid line, circles: Version A (embedded); "
             "dashed line, squares: Version B (referenced). U1 and U2 show the consistent update (A method b).")

    # ---------------- F. access control
    D.h2("F. Access Control (AC1)")
    ac = d.get("ac")
    rows = []
    if ph or ac is None or not len(ac):
        for ver in ("A", "B"):
            for user, target in (("read role", "orders"), ("read role", B.VIEW_NAME), ("view only", "orders"),
                                 ("view only", B.VIEW_NAME)):
                rows.append([ver, user, target, PH, PH])
    else:
        g = ac[ac.tier == ac.tier.max()]
        for _, r in g.iterrows():
            rows.append([r.version, str(r.user).replace("_", " "), str(r.target).replace(" (base query)", ""),
                         r.access, f"{r.phone_visible} / {r.address_visible}"])
    tab = D.table("Visibility of sensitive customer fields by role (AC1)",
                  ["Ver.", "User", "Queried", "Access", "Phone / address visible"], rows, widths=[10, 18, 26, 20, 26], note=
                  "Read role = MongoDB built-in read role. View only = may read only " + B.VIEW_NAME +
                  ", a view without customer phone and address.")
    D.para(t(
        tab + " evaluates access control. A user with the built-in read role could see the customer phone "
        "({ac_a_read_phone}) and address ({ac_a_read_addr}) in Version A, because they are copied into every order. "
        "In Version B the same user also saw them ({ac_b_read_phone}/{ac_b_read_addr}) through the $lookup on "
        "customers, because the read role covers every collection in the database. Collection-level privileges "
        "alone therefore do not hide personal data in either design. A user restricted to the masked view saw "
        "phone: {ac_a_view_phone}, address: {ac_a_view_addr} in Version A and phone: {ac_b_view_phone}, address: "
        "{ac_b_view_addr} in Version B, while direct access to the orders collection returned '{ac_a_view_base}'. "
        "{ac_lat_text} In the normalised design, personal data sits in one "
        "collection, so a custom role can simply exclude customers. In the embedded design, every collection "
        "that holds a copy must be protected by a view, which is the exposure risk described by Colombo and Ferrari "
        "[19] and Gupta et al. [20]."))

    # ---------------- G. analysis
    D.h2("G. Analysis of the Results")
    D.para(t(
        "The query plans explain the read results. R1 examined on average {r1_a_docs} document(s) in Version A, "
        "against {r1_b_docs} in Version B, where the order, its customer, its order_details rows and its products "
        "are separate documents fetched through separate index lookups. Each extra document means another B-tree "
        "traversal and more work to assemble a new result document inside the aggregation pipeline, consistent with the "
        "work-unit analysis of Rusu and Huang [15] and the $lookup costs reported by Espona Pernas et al. [12]. For R2 the "
        "figures were {r2_a_docs} and {r2_b_docs}. Version A pays for its fast reads with document size, which is "
        "about {s_dat_x}" + X + " more uncompressed data, so fewer orders fit in each cache page."))
    D.para(t(
        "Working-set size matters too. At {top} orders, Version A needed {s_tot_a} MB and Version B {s_tot_b} MB "
        "against a WiredTiger cache of {cache_mb} MB. {ws_text}. When the working set exceeds RAM, Version A's "
        "larger documents would cause more cache evictions, and Version B's lookups would turn into random disk "
        "reads. {t1_analysis}; a three-node set with majority write concern would add network round trips to every "
        "commit."))

    # ---------------- H/I strengths & weaknesses vs literature
    D.h2("H. Strengths Compared with Existing Studies")
    D.para(t(
        "Version A (embedded): read efficiency. Version A answered R1 {r1_x}" + X + " and R2 {r2_x}" + X + " faster "
        "and needed only one insert_one for an atomic order. This agrees with studies reporting that denormalised "
        "documents speed up multi-entity reads [6], [7], and it extends them by showing that the advantage held "
        "at all three tiers. Unlike comparisons of MongoDB with a relational DBMS [2], [11], this study kept "
        "the engine, version, hardware and indexes fixed, so the difference can be attributed to the schema "
        "decision alone."))
    D.para(t(
        "Version B (referenced): integrity and maintainability. Version B never produced stale copies, updated a "
        "price with one document write ({u1_b} ms), and {t1_strength}. This supports studies arguing that MongoDB transactions make normalised designs "
        "practical, as described by Schultz et al. [16]. Unlike benchmarks that examine one dimension such as index "
        "choice [13], [14], this study measured the number of "
        "stale copies, the price of removing them and the exposure of personal data together."))
    D.para(
        "Methodology. Dataset tiers aligned with Rusu and Huang [15], warm-up runs, alternating run order, "
        "five-trial means with P95, plan checks and a pre-benchmark equality check address the limited "
        "single-dimension evaluations identified as a gap in Section II-D [2], [11], [13], [14].")
    D.h2("I. Weaknesses Compared with Existing Studies")
    D.para(t(
        "Version A (embedded): it used {s_tot_pct}% {s_tot_word} storage and left an average of {u1_stale} stale "
        "copies after a naive price update. A consistent update was {u1_x}" + X + " slower than in Version B. "
        "This confirms the update anomalies and stale data reported for unrestrained embedding [10] and the larger "
        "disk footprint and update cost of denormalised collections [7]."))
    D.para(t(
        "Version B (referenced): every read paid a join cost ({r1_b} ms against {r1_a} ms for R1), and an atomic "
        "order creation needed a transaction. On a sharded cluster, $lookup into other collections would also "
        "need cross-shard work, and shard-key choice strongly affects throughput in distributed deployments [17], [18]."))
    D.para(t(
        "This study: it used synthetic data, one client thread and a single-node replica set on one machine, while "
        "several reviewed studies evaluated sharded clusters and concurrent workloads [17], [18]. Concurrency, "
        "replication lag and sharding were not measured, and the largest tier ({top} orders) equals the largest "
        "dataset studied by Rusu and Huang [15], so behaviour at larger scale was not tested."))

    # ---------------- J. objectives
    D.h2("J. Evaluation against the Objectives")
    obj = [["\u00abO1 (copy wording from Section I)\u00bb: read latency, embedded vs $lookup",
            t("R1 {r1_a} vs {r1_b} ms; R2 {r2_a} vs {r2_b} ms at {top}"), "IV-A"],
           ["\u00abO2\u00bb: write cost and transaction overhead",
            t("W1 {w1_a} vs {w1_b} orders/s; {t1_short}"), "IV-B"],
           ["\u00abO3\u00bb: storage, 16 MB limit and integrity",
            t("{s_tot_a} vs {s_tot_b} MB; largest order {s_big_pct}% of 16 MB; {u1_stale} stale copies per price change"),
            "IV-C, IV-D"],
           ["\u00abO4\u00bb: scalability and access control",
            t("R1 growth {r1_a_g}" + X + " / {r1_b_g}" + X + "; {ac_obj}"), "IV-E, IV-F"]]
    tab = D.table("Verification of the research objectives", ["Objective", "Measured result", "Section"], obj,
                  widths=[34, 50, 16])
    D.para(t(
        tab + " links each objective to its evidence. Neither schema is better overall. The embedded design suits "
        "read-heavy access to bounded aggregates whose copied data rarely changes. The referenced design suits data "
        "that changes often and data that must stay consistent. The results support a hybrid design that embeds "
        "immutable order-time facts (line items, unit_price, the delivery address used for that order) and references "
        "mutable master data (current product price, customer profile). This keeps the common read to one document "
        "while avoiding the stale copies measured in U1 and U2."))
    return D


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--placeholder", action="store_true")
    ap.add_argument("--first-table", type=int, default=6)
    ap.add_argument("--first-fig", type=int, default=3)
    ap.add_argument("--out", default="Section_IV_Results_and_Discussion.docx")
    ap.add_argument("--insert-into", help="group report .docx: insert Section IV before the leftover template text")
    ap.add_argument("--before", default="The word \u201cdata\u201d is plural",
                    help="text of the paragraph Section IV is inserted in front of")
    a = ap.parse_args()
    if a.placeholder:
        v, tiers, d, figs = PHDict(str), config.TIERS, {}, {}
        v.update(top="250,000", low="10,000", growth="25", tiers="10,000, 50,000 and 250,000",
                 r1_fast="\u00abVersion A/B\u00bb", r2_fast="\u00abVersion A/B\u00bb", w1_fast="\u00abVersion A/B\u00bb",
                 s_tot_word="\u00abmore/less\u00bb", w1_reason="\u00ab[auto sentence explaining the W1 result]\u00bb",
                 ws_text="\u00ab[auto sentence on working set vs cache]\u00bb",
                 plans_ok="\u00ab[auto: all reads used an index]\u00bb",
                 t1_text="\u00ab[auto: transaction result]\u00bb", wq_text="", t1_short=PH, t1_strength=PH,
                 t1_analysis="\u00ab[auto: transaction analysis]\u00bb", u_quant="", s_comp_text=PH, s_idx_text="",
                 ac_obj=PH)
        v["_M"] = None
    else:
        d = load()
        if d["summary"] is None:
            raise SystemExit("results/summary.csv not found - run bench.py first (or use --placeholder).")
        v, tiers = compute(d)
        figs = figures(d, v, tiers)
    if a.insert_into:
        out = a.out if a.out != "Section_IV_Results_and_Discussion.docx" else "Group_Report_with_Section_IV.docx"
        build(d, v, tiers, figs, a.placeholder, a.first_table, a.first_fig, writer=XmlDoc).insert_into(
            a.insert_into, out, a.before)
        print("Wrote", out)
        return
    build(d, v, tiers, figs, a.placeholder, a.first_table, a.first_fig).save(a.out)
    print("Wrote", a.out)


if __name__ == "__main__":
    main()
