#!/usr/bin/env python3
"""Make the figures and tables for the report from the SQLite database.

Every figure and table is built from a SQL query against data/storm_events.db
and saved to output/figures/ (PNG, 200 dpi) and output/tables/ (CSV). The
Quarto report in report/ reads these files; nothing is typed in by hand.

Research questions
  Q1  Which event types cause the most deaths, injuries, and damage, and has
      that changed from 2021 to 2025?
  Q2  How do event counts vary by month, and does that differ by region?
  Q3  Which states have the most tornadoes, and how are tornadoes distributed
      across the EF scale?

Usage:
    python3 scripts/make_figures.py
"""

import sqlite3
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")                     # draw to files; no screen needed on the server
import matplotlib.pyplot as plt          # noqa: E402
import numpy as np                       # noqa: E402
import pandas as pd                      # noqa: E402
from matplotlib.ticker import FuncFormatter, PercentFormatter  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = REPO_ROOT / "data" / "storm_events.db"
FIG_DIR = REPO_ROOT / "output" / "figures"
TAB_DIR = REPO_ROOT / "output" / "tables"

# Colorblind-checked categorical palette, used in this fixed order.
BLUE, ORANGE, AQUA, YELLOW, MAGENTA, GREEN, VIOLET, RED = (
    "#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
GRAY = "#9a9a9a"
TEXT, TEXT_2, GRID = "#191919", "#555555", "#e4e4e4"
# Sequential single-hue ramp (light -> dark blue) for the ordered EF scale.
EF_COLORS = {"EF0": "#c6dbf5", "EF1": "#8fb9eb", "EF2": "#4f92de",
             "EF3": "#2368b8", "EF4": "#173f73", "EF5": "#0b1f3a", "EFU": "#d0d0d0"}

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
STATES_ONLY = "s.location_type IN ('State', 'District')"

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10.5,
    "axes.titlesize": 12.5, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.labelsize": 10.5, "axes.labelcolor": TEXT_2, "axes.edgecolor": "#bbbbbb",
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "xtick.color": TEXT_2, "ytick.color": TEXT_2, "legend.frameon": False,
    "figure.dpi": 100, "savefig.dpi": 200, "savefig.bbox": "tight",
})


def q(con, sql, params=()):
    return pd.read_sql_query(sql, con, params=params)


def save(fig, name, caption_note=None):
    if caption_note:
        fig.text(0.0, -0.02, caption_note, ha="left", va="top", fontsize=8.5, color=TEXT_2,
                 transform=fig.transFigure)
    fig.savefig(FIG_DIR / f"{name}.png")
    plt.close(fig)
    print(f"  figure  output/figures/{name}.png")


def save_table(df, name):
    df.to_csv(TAB_DIR / f"{name}.csv", index=False)
    print(f"  table   output/tables/{name}.csv  ({len(df)} rows)")


def dollars(x, _pos=None):
    return "$0" if x == 0 else f"${x:,.0f}B"


# ---------------------------------------------------------------------------
# Q1  Deaths, injuries, and damage by event type and year
# ---------------------------------------------------------------------------

def q1(con):
    by_type = q(con, """
        SELECT t.event_type, t.category,
               COUNT(*)                                     AS events,
               SUM(e.deaths_direct)                         AS deaths_direct,
               SUM(e.deaths_indirect)                       AS deaths_indirect,
               SUM(e.deaths_direct + e.deaths_indirect)     AS deaths,
               SUM(e.injuries_direct + e.injuries_indirect) AS injuries,
               SUM(e.damage_property)                       AS property_usd,
               SUM(e.damage_crops)                          AS crops_usd
        FROM events e JOIN event_types t ON t.event_type_id = e.event_type_id
        GROUP BY t.event_type, t.category""")
    by_type["damage_musd"] = (by_type.property_usd.fillna(0) + by_type.crops_usd.fillna(0)) / 1e6

    # Table 1: top 10 event types by deaths
    t1 = by_type.sort_values("deaths", ascending=False).head(10).copy()
    t1["deaths_per_1000_events"] = (1000 * t1.deaths / t1.events).round(1)
    t1["damage_musd"] = t1.damage_musd.round(1)
    t1 = t1[["event_type", "category", "events", "deaths", "injuries", "damage_musd",
             "deaths_per_1000_events"]]
    save_table(t1, "table1_top_event_types")

    # Figure 1: deaths by event type, direct vs indirect
    top = by_type.sort_values("deaths", ascending=False).head(12).iloc[::-1]
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    ax.barh(top.event_type, top.deaths_direct, color=BLUE, height=0.68, label="Direct",
            edgecolor="white", linewidth=1)
    ax.barh(top.event_type, top.deaths_indirect, left=top.deaths_direct, color=ORANGE,
            height=0.68, label="Indirect", edgecolor="white", linewidth=1)
    for y, total in enumerate(top.deaths):
        ax.text(total + 15, y, f"{total:,}", va="center", fontsize=9, color=TEXT)
    ax.set_xlabel("Number Of Deaths (People)")
    ax.set_ylabel("Event Type")
    ax.set_title("Deaths By Event Type, 2021–2025")
    ax.grid(axis="y", visible=False)
    ax.set_xlim(0, top.deaths.max() * 1.12)
    ax.legend(loc="lower right", title="Cause of death", title_fontsize=9.5)
    save(fig, "fig1_deaths_by_event_type")

    # Figure 2: reported damage by category and year (stacked, top 4 + other)
    by_cat_year = q(con, """
        SELECT CAST(strftime('%Y', e.begin_datetime) AS INTEGER) AS year, t.category,
               SUM(COALESCE(e.damage_property, 0) + COALESCE(e.damage_crops, 0)) / 1e9 AS damage_busd,
               SUM(e.deaths_direct + e.deaths_indirect) AS deaths
        FROM events e JOIN event_types t ON t.event_type_id = e.event_type_id
        GROUP BY year, t.category""")
    top_cats = (by_cat_year.groupby("category").damage_busd.sum()
                .sort_values(ascending=False).head(4).index.tolist())
    dmg = by_cat_year.assign(group=lambda d: d.category.where(d.category.isin(top_cats), "Other"))
    dmg = dmg.pivot_table(index="year", columns="group", values="damage_busd", aggfunc="sum")
    dmg = dmg[top_cats + ["Other"]]
    colors = [BLUE, ORANGE, AQUA, YELLOW, GRAY]
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    bottom = np.zeros(len(dmg))
    for col, c in zip(dmg.columns, colors):
        ax.bar(dmg.index, dmg[col], bottom=bottom, color=c, width=0.62, label=col,
               edgecolor="white", linewidth=1.5)
        bottom += dmg[col].values
    for x, total in zip(dmg.index, bottom):
        ax.text(x, total + 0.4, f"${total:,.1f}B", ha="center", fontsize=9, color=TEXT)
    ax.set_xlabel("Year")
    ax.set_ylabel("Reported Damage (US$ Billions)")
    ax.yaxis.set_major_formatter(FuncFormatter(dollars))
    ax.set_title("Reported Damage By Event Category And Year, 2021–2025")
    ax.grid(axis="x", visible=False)
    ax.set_ylim(0, bottom.max() * 1.12)
    ax.legend(ncol=5, loc="upper center", bbox_to_anchor=(0.5, -0.17), fontsize=9.5)
    save(fig, "fig2_damage_by_category_year")

    # Figure 3: deaths by category and year (lines)
    deaths = by_cat_year.pivot_table(index="year", columns="category", values="deaths",
                                      aggfunc="sum").fillna(0)
    main = deaths.sum().sort_values(ascending=False).head(4).index.tolist()
    deaths["Other"] = deaths.drop(columns=main).sum(axis=1)
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    for col, c in zip(main + ["Other"], [BLUE, ORANGE, AQUA, YELLOW, GRAY]):
        ax.plot(deaths.index, deaths[col], color=c, linewidth=2.2, marker="o", markersize=6,
                label=col)
        ax.annotate(col, (deaths.index[-1], deaths[col].iloc[-1]), xytext=(8, 0),
                    textcoords="offset points", va="center", fontsize=9.5, color=TEXT)
    ax.set_xticks(deaths.index)
    ax.set_xlim(deaths.index.min() - 0.2, deaths.index.max() + 0.9)
    ax.set_ylim(0, None)
    ax.set_xlabel("Year")
    ax.set_ylabel("Number Of Deaths (Direct + Indirect)")
    ax.set_title("Deaths By Event Category And Year, 2021–2025")
    ax.legend(loc="upper right", fontsize=9, ncol=2)
    save(fig, "fig3_deaths_by_category_year")

    save_table(by_cat_year.round(3), "q1_category_by_year")


# ---------------------------------------------------------------------------
# Q2  Seasonality by month and Census region
# ---------------------------------------------------------------------------

def q2(con):
    df = q(con, f"""
        SELECT s.census_region AS region,
               CAST(strftime('%m', e.begin_datetime) AS INTEGER) AS month,
               t.category, COUNT(*) AS events
        FROM events e
        JOIN episodes p    ON p.episode_id = e.episode_id
        JOIN states s      ON s.state_fips = p.state_fips
        JOIN event_types t ON t.event_type_id = e.event_type_id
        WHERE {STATES_ONLY}
        GROUP BY region, month, t.category""")
    rm = df.pivot_table(index="month", columns="region", values="events", aggfunc="sum")
    share = rm / rm.sum()

    # Figure 4: share of each region's events in each month
    regions = ["Midwest", "Northeast", "South", "West"]
    colors = dict(zip(regions, [BLUE, ORANGE, AQUA, VIOLET]))
    fig, ax = plt.subplots(figsize=(7.5, 4.3))
    for r in regions:
        ax.plot(share.index, share[r], color=colors[r], linewidth=2.2, marker="o",
                markersize=6, label=r)
    ax.set_xticks(range(1, 13), MONTHS)
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_xlabel("Month")
    ax.set_ylabel("Share Of The Region's Events (%)")
    ax.set_title("Monthly Share Of Storm Events By Census Region, 2021–2025")
    ax.set_ylim(0, share.values.max() * 1.15)
    ax.legend(title="Census region", ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.17),
              fontsize=9.5, title_fontsize=9.5)
    save(fig, "fig4_seasonality_by_region")

    # Figure 5 (appendix): which kinds of events drive each month, all regions
    cm = df.pivot_table(index="category", columns="month", values="events", aggfunc="sum").fillna(0)
    cm = cm.loc[cm.sum(axis=1).sort_values(ascending=False).index]
    fig, ax = plt.subplots(figsize=(7.8, 4.8))
    im = ax.imshow(cm.values, aspect="auto", cmap="Blues")
    ax.set_xticks(range(12), MONTHS)
    ax.set_yticks(range(len(cm)), cm.index)
    ax.grid(False)
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            v = cm.values[i, j]
            ax.text(j, i, f"{v / 1000:.1f}" if v >= 100 else "", ha="center", va="center",
                    fontsize=7.5, color="white" if v > cm.values.max() * 0.55 else TEXT)
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
    cb.set_label("Events (Thousands)", color=TEXT_2)
    cb.formatter = FuncFormatter(lambda x, _p: f"{x / 1000:.0f}")
    cb.update_ticks()
    ax.set_xlabel("Month")
    ax.set_ylabel("Event Category")
    ax.set_title("Storm Events By Category And Month, 2021–2025")
    save(fig, "fig5_category_by_month_heatmap")

    # Table 2: seasonality summary by region
    seasons = {"Winter (Dec–Feb)": [12, 1, 2], "Spring (Mar–May)": [3, 4, 5],
               "Summer (Jun–Aug)": [6, 7, 8], "Fall (Sep–Nov)": [9, 10, 11]}
    rows = []
    for r in regions:
        col = rm[r]
        row = {"region": r, "events": int(col.sum()),
               "peak_month": MONTHS[int(col.idxmax()) - 1],
               "peak_month_pct": round(100 * col.max() / col.sum(), 1)}
        for name, months in seasons.items():
            row[name] = round(100 * col.loc[months].sum() / col.sum(), 1)
        top_peak = (df[(df.region == r) & (df.month == col.idxmax())]
                    .sort_values("events", ascending=False).iloc[0])
        row["top_category_in_peak_month"] = top_peak.category
        rows.append(row)
    save_table(pd.DataFrame(rows), "table2_seasonality_by_region")


# ---------------------------------------------------------------------------
# Q3  Tornadoes by state and EF scale
# ---------------------------------------------------------------------------

def q3(con):
    tor = q(con, f"""
        SELECT s.state_name, s.state_abbr, s.location_type,
               CAST(strftime('%Y', e.begin_datetime) AS INTEGER) AS year,
               tr.ef_scale, COUNT(*) AS tornadoes,
               SUM(e.deaths_direct + e.deaths_indirect) AS deaths,
               SUM(COALESCE(e.damage_property, 0)) AS property_usd
        FROM tornadoes tr
        JOIN events e   ON e.event_id = tr.event_id
        JOIN episodes p ON p.episode_id = e.episode_id
        JOIN states s   ON s.state_fips = p.state_fips
        GROUP BY s.state_name, s.state_abbr, s.location_type, year, tr.ef_scale""")
    states = tor[tor.location_type.isin(["State", "District"])]

    # Figure 6: top 15 states, stacked by EF rating
    ef_groups = {"EF0": "EF0", "EF1": "EF1", "EF2": "EF2+", "EF3": "EF2+", "EF4": "EF2+",
                 "EF5": "EF2+", "EFU": "Unrated (EFU)"}
    s = states.assign(ef=states.ef_scale.map(ef_groups))
    by_state = s.pivot_table(index="state_abbr", columns="ef", values="tornadoes",
                             aggfunc="sum").fillna(0)
    by_state["total"] = by_state.sum(axis=1)
    top = by_state.sort_values("total", ascending=False).head(15).iloc[::-1]
    order = ["EF0", "EF1", "EF2+", "Unrated (EFU)"]
    colors = {"EF0": EF_COLORS["EF0"], "EF1": EF_COLORS["EF1"], "EF2+": EF_COLORS["EF3"],
              "Unrated (EFU)": EF_COLORS["EFU"]}
    fig, ax = plt.subplots(figsize=(7.5, 5.0))
    left = np.zeros(len(top))
    for k in order:
        ax.barh(top.index, top[k], left=left, color=colors[k], height=0.7, label=k,
                edgecolor="white", linewidth=1)
        left += top[k].values
    for y, (total, strong) in enumerate(zip(top.total, top["EF2+"])):
        ax.text(total + 6, y, f"{total:,.0f}  ({strong / total:.0%} EF2+)", va="center",
                fontsize=8.5, color=TEXT)
    ax.set_xlabel("Number Of Tornadoes")
    ax.set_ylabel("State")
    ax.set_title("Tornadoes By State And EF Rating, 2021–2025 (Top 15 States)")
    ax.grid(axis="y", visible=False)
    ax.set_xlim(0, top.total.max() * 1.3)
    ax.legend(title="EF rating", loc="lower right", fontsize=9, title_fontsize=9.5)
    save(fig, "fig6_tornadoes_by_state")

    # Figure 7: EF-scale mix by year (100% stacked)
    ef = tor.pivot_table(index="year", columns="ef_scale", values="tornadoes",
                         aggfunc="sum").fillna(0)
    ef = ef.reindex(columns=["EF0", "EF1", "EF2", "EF3", "EF4", "EF5", "EFU"], fill_value=0)
    pct = ef.div(ef.sum(axis=1), axis=0)
    fig, ax = plt.subplots(figsize=(7.5, 3.9))
    left = np.zeros(len(pct))
    for k in pct.columns:
        ax.barh(pct.index.astype(str), pct[k], left=left, color=EF_COLORS[k], height=0.66,
                label=k, edgecolor="white", linewidth=1.2)
        for y, (l0, w) in enumerate(zip(left, pct[k])):
            if w >= 0.06:
                ax.text(l0 + w / 2, y, f"{w:.0%}", ha="center", va="center", fontsize=8.5,
                        color="white" if k in ("EF2", "EF3", "EF4", "EF5") else TEXT)
        left += pct[k].values
    for y, n in enumerate(ef.sum(axis=1)):
        ax.text(1.01, y, f"n = {n:,.0f}", va="center", fontsize=8.5, color=TEXT_2,
                transform=ax.get_yaxis_transform())
    ax.invert_yaxis()
    ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_xlim(0, 1)
    ax.set_xlabel("Share Of The Year's Tornadoes (%)")
    ax.set_ylabel("Year")
    ax.set_title("EF Rating Distribution Of Tornadoes By Year, 2021–2025")
    ax.grid(axis="y", visible=False)
    ax.legend(ncol=7, loc="upper center", bbox_to_anchor=(0.5, -0.2), fontsize=9,
              handlelength=1.2, columnspacing=1.0)
    save(fig, "fig7_ef_scale_by_year")

    # Table 3: EF scale by year with counts and % EF2+
    t3 = ef.astype(int).copy()
    t3["total"] = t3.sum(axis=1)
    t3["pct_EF2_plus"] = (100 * t3[["EF2", "EF3", "EF4", "EF5"]].sum(axis=1) / t3.total).round(1)
    t3 = t3.reset_index()
    total_row = t3.drop(columns=["year", "pct_EF2_plus"]).sum()
    total_row["year"] = "2021–2025"
    total_row["pct_EF2_plus"] = round(100 * total_row[["EF2", "EF3", "EF4", "EF5"]].sum()
                                      / total_row.total, 1)
    t3 = pd.concat([t3.astype({"year": str}), total_row.to_frame().T], ignore_index=True)
    save_table(t3, "table3_tornado_ef_by_year")

    # Table 4 (appendix): top 15 states with strong-tornado share and deaths
    t4 = (states.groupby(["state_name", "state_abbr"])
          .agg(tornadoes=("tornadoes", "sum"), deaths=("deaths", "sum"),
               property_usd=("property_usd", "sum")).reset_index())
    strong = (states[states.ef_scale.isin(["EF2", "EF3", "EF4", "EF5"])]
              .groupby("state_name").tornadoes.sum())
    t4["ef2_plus"] = t4.state_name.map(strong).fillna(0).astype(int)
    t4["pct_ef2_plus"] = (100 * t4.ef2_plus / t4.tornadoes).round(1)
    t4["property_musd"] = (t4.property_usd / 1e6).round(1)
    t4 = (t4.sort_values("tornadoes", ascending=False).head(15)
          [["state_name", "tornadoes", "ef2_plus", "pct_ef2_plus", "deaths", "property_musd"]])
    save_table(t4, "table4_tornado_states")


# ---------------------------------------------------------------------------
# Appendix extras
# ---------------------------------------------------------------------------

def appendix(con):
    # Figure 8: where people died, by event category
    f = q(con, """
        SELECT t.category, COALESCE(f.location, 'Unknown') AS location, COUNT(*) AS fatalities
        FROM fatalities f
        JOIN events e      ON e.event_id = f.event_id
        JOIN event_types t ON t.event_type_id = e.event_type_id
        GROUP BY t.category, location""")
    m = f.pivot_table(index="category", columns="location", values="fatalities",
                      aggfunc="sum").fillna(0)
    m = m.loc[m.sum(axis=1).sort_values(ascending=False).index,
              m.sum().sort_values(ascending=False).index[:9]]
    share = m.div(m.sum(axis=1), axis=0)
    fig, ax = plt.subplots(figsize=(8.2, 4.6))
    im = ax.imshow(share.values, aspect="auto", cmap="Blues", vmin=0, vmax=1)
    ax.set_xticks(range(share.shape[1]), share.columns, rotation=35, ha="right")
    ax.set_yticks(range(share.shape[0]),
                  [f"{c} (n={int(n):,})" for c, n in zip(share.index, m.sum(axis=1))])
    ax.grid(False)
    for i in range(share.shape[0]):
        for j in range(share.shape[1]):
            v = share.values[i, j]
            if v >= 0.05:
                ax.text(j, i, f"{v:.0%}", ha="center", va="center", fontsize=8,
                        color="white" if v > 0.55 else TEXT)
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02, format=PercentFormatter(1, 0))
    cb.set_label("Share Of The Category's Fatality Records", color=TEXT_2)
    ax.set_xlabel("Location At Time Of Death")
    ax.set_ylabel("Event Category (Fatality Records)")
    ax.set_title("Where People Died By Event Category, 2021–2025")
    save(fig, "fig8_fatality_location_heatmap")

    # Table 5: costliest single events
    t5 = q(con, """
        SELECT date(e.begin_datetime) AS date, t.event_type, s.state_name AS state,
               e.cz_name AS county_or_zone,
               ROUND(e.damage_property / 1e6, 0) AS property_musd,
               e.deaths_direct + e.deaths_indirect AS deaths
        FROM events e
        JOIN event_types t ON t.event_type_id = e.event_type_id
        JOIN episodes p    ON p.episode_id = e.episode_id
        JOIN states s      ON s.state_fips = p.state_fips
        WHERE e.damage_property IS NOT NULL
        ORDER BY e.damage_property DESC LIMIT 10""")
    save_table(t5, "table5_costliest_events")

    # Table 6: rows per table and per year (data overview)
    t6 = q(con, """
        SELECT CAST(strftime('%Y', e.begin_datetime) AS INTEGER) AS year,
               COUNT(*) AS events,
               COUNT(DISTINCT e.episode_id) AS episodes,
               (SELECT COUNT(*) FROM fatalities f JOIN events e2 ON e2.event_id = f.event_id
                 WHERE strftime('%Y', e2.begin_datetime) = strftime('%Y', e.begin_datetime)) AS fatality_records,
               ROUND(100.0 * COUNT(e.damage_property) / COUNT(*), 1) AS pct_with_damage_estimate
        FROM events e GROUP BY year ORDER BY year""")
    save_table(t6, "table6_data_overview")


def main() -> int:
    if not DB_PATH.exists():
        sys.exit("ERROR: database not built yet. Run scripts/clean_load.py first.")
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    TAB_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    print("Q1: harm by event type and year")
    q1(con)
    print("Q2: seasonality by region")
    q2(con)
    print("Q3: tornadoes by state and EF scale")
    q3(con)
    print("Appendix")
    appendix(con)
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
