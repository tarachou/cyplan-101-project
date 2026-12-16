"""Explore the 15-minute walking results used in the final presentation."""

import json
from pathlib import Path

import geopandas as gpd
import matplotlib
import pandas as pd

matplotlib.use("Agg")
from matplotlib import pyplot as plt


ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "data/processed/presentation_walking"
OUTPUT = ROOT / "outputs"
NEARBY_METERS = 400
DESTINATION_FLAGS = ["is_grocery", "is_health", "is_food_drink", "is_general_retail"]
CATEGORIES = [
    "All destinations", "Grocery/convenience", "Pharmacy/health",
    "Food/drink", "General retail",
]
COUNTS = ["recorded_open", "open_if_unknown_hours_open", "reachable_destinations"]
LABELS = ["Recorded open", "If unknown hours are open", "Reachable regardless of hours"]
COLORS = ["#006a67", "#a96606", "#425363"]
GROUP = ["nhood", "income_band", "category", "analysis_day", "time_label"]


def read_snapshot():
    data = pd.read_csv(SOURCE / "walking_baseline_availability_by_origin_time.csv.gz")
    key = ["origin_id", "category", "slot_id"]
    parts = ["recorded_open", "recorded_closed", "unknown_hours"]
    if (
        data.duplicated(key).any()
        or data[parts].lt(0).any().any()
        or not data[parts].sum(axis=1).eq(data["reachable_destinations"]).all()
        or not data[["recorded_open", "unknown_hours"]].sum(axis=1)
        .eq(data["open_if_unknown_hours_open"]).all()
    ):
        raise ValueError("The presentation snapshot has inconsistent origin counts.")
    origins = gpd.read_file(SOURCE / "residential_origins_250m.geojson").to_crs(4326)
    if origins["origin_id"].duplicated().any() or not set(data["origin_id"]).issubset(origins["origin_id"]):
        raise ValueError("The presentation counts do not match the mapped origins.")
    return data, origins


def summarize(data):
    table = data.groupby(GROUP, sort=False)
    result = table[COUNTS].median().add_prefix("median_")
    result["routed_origins"] = table.size()
    for field in COUNTS:
        result[f"pct_with_at_least_one_{field}"] = (
            data[field].gt(0).groupby([data[key] for key in GROUP], sort=False).mean() * 100
        )
    return result.reset_index()


def draw_noon_chart(summary, path):
    noon = summary.query(
        'category == "All destinations" and analysis_day == "Wednesday" and time_label == "12:00"'
    ).sort_values("median_recorded_open", ascending=False)
    labels = [f"{nhood}\n{band} income · {n} origins" for nhood, band, n in
              noon[["nhood", "income_band", "routed_origins"]].itertuples(index=False, name=None)]
    fig, ax = plt.subplots(figsize=(10, 5))
    y = range(len(noon))
    for offset, name, field, color in zip([.23, 0, -.23], LABELS, COUNTS, COLORS):
        bars = ax.barh([i + offset for i in y], noon[f"median_{field}"], .18, color=color, label=name)
        ax.bar_label(bars, fmt="%g", padding=4, fontsize=9, color=color)
    ax.set_yticks(list(y), labels)
    ax.invert_yaxis()
    ax.set_xlim(0, noon["median_reachable_destinations"].max() * 1.15)
    ax.set_axisbelow(True)
    ax.grid(axis="x", color="#e1e6ea")
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0, pad=7)
    ax.set_xlabel("Median destinations per routed residential starting point")
    fig.text(.20, .94, "What’s within a 15-minute walk?", fontsize=18, weight="bold")
    fig.text(.20, .89, "Wednesday noon · all destination categories", fontsize=11, color="#425363")
    ax.legend(loc="lower center", bbox_to_anchor=(.50, -.26), ncol=3, frameon=False)
    fig.subplots_adjust(left=.20, right=.97, bottom=.21, top=.84)
    fig.savefig(path, dpi=200, facecolor="white")
    plt.close(fig)


def nearby_destinations(origins):
    """Count mapped destinations near each origin without using routes or hours."""
    locations = pd.read_csv(SOURCE / "destination_locations.csv.gz")
    locations[CATEGORIES[1:]] = locations[DESTINATION_FLAGS].to_numpy()
    locations[CATEGORIES[0]] = 1
    destinations = gpd.GeoDataFrame(
        locations[CATEGORIES], geometry=gpd.points_from_xy(locations.longitude, locations.latitude),
        crs=4326,
    ).to_crs(26910)
    starts = origins[["origin_id", "geometry"]].to_crs(26910)
    matches = gpd.sjoin(starts, destinations, predicate="dwithin", distance=NEARBY_METERS)
    return (
        matches.groupby("origin_id")[CATEGORIES].sum()
        .reindex(origins["origin_id"], fill_value=0).astype(int)
    )


def analyze_nearby_supply(data, nearby, path):
    noon = data.query('analysis_day == "Wednesday" and time_label == "12:00"')
    local = nearby.rename_axis(columns="category").stack().rename("mapped_within_400m")
    comparison = noon.merge(local, on=["origin_id", "category"], validate="one_to_one")
    comparison = comparison[
        ["origin_id", "nhood", "income_band", "category", "mapped_within_400m", *COUNTS]
    ]
    comparison.to_csv(OUTPUT / "tables/walking_access_nearby_supply.csv", index=False)
    totals = comparison.query('category == "All destinations"')
    groups = list(totals.groupby("nhood", sort=True))
    fig, axes = plt.subplots(2, 3, figsize=(11, 6.8), sharex=True, sharey=True)
    for ax, (name, rows) in zip(axes.flat, groups):
        x = rows["mapped_within_400m"]
        y = rows["reachable_destinations"]
        correlation = x.rank().corr(y.rank())
        summary = f"n = {len(rows)}"
        if pd.notna(correlation):
            summary += f"  ·  rank correlation {correlation:+.2f}"
        ax.set_title(name, loc="left", fontsize=11, weight="bold", pad=8)
        ax.text(.04, .96, summary, transform=ax.transAxes, va="top", fontsize=8.5, color="#425363")
        ax.scatter(x, y, s=20, color="#006a67", alpha=.55, edgecolors="none")
        ax.set_axisbelow(True)
        ax.grid(color="#e1e6ea")
        ax.spines[:].set_visible(False)
        ax.tick_params(length=0, labelsize=9)
    axes[0, 0].set_xlim(left=-4)
    axes[0, 0].set_ylim(bottom=-22, top=totals["reachable_destinations"].max() * 1.15)
    fig.suptitle("Do places with more nearby businesses also have more walking options?",
                 x=.10, ha="left", fontsize=16, weight="bold")
    fig.supxlabel(f"Mapped destinations within {NEARBY_METERS} m straight-line distance", fontsize=10, y=.065)
    fig.supylabel("Mapped destinations reachable within 15 minutes, regardless of hours", fontsize=10)
    fig.subplots_adjust(left=.10, right=.98, bottom=.15, top=.86, hspace=.37, wspace=.16)
    fig.savefig(path, dpi=200, facecolor="white")
    plt.close(fig)


def make_map(data, origins, summary, nearby, path):
    slots = data[["slot_id", "analysis_day", "time_label"]].drop_duplicates()
    if len(data) != data["origin_id"].nunique() * len(CATEGORIES) * len(slots):
        raise ValueError("Expected all category and departure combinations for each routed origin.")
    slots = slots.reset_index(drop=True)
    slot_ids = slots["slot_id"].tolist()
    ordered = data.set_index(["origin_id", "category", "slot_id"]).sort_index()
    points = []
    for row in origins.itertuples():
        counts = None
        if row.origin_id in ordered.index.levels[0]:
            group = ordered.loc[row.origin_id]
            counts = []
            for category in CATEGORIES:
                series = group.loc[category].reindex(slot_ids)
                if series[COUNTS].isna().any().any() or series[COUNTS[2]].nunique() != 1:
                    raise ValueError(f"Incomplete or inconsistent departure data for {row.origin_id}.")
                counts.append([
                    int(series[COUNTS[2]].iat[0]),
                    series[COUNTS[0]].astype(int).tolist(),
                    series[COUNTS[1]].astype(int).tolist(),
                ])
        points.append([
            row.nhood, round(row.geometry.x, 6), round(row.geometry.y, 6),
            counts, nearby.loc[row.origin_id].tolist(),
        ])
    boundaries = gpd.read_file(ROOT / "data/analysis_neighborhoods.geojson").to_crs(26910)
    boundaries["geometry"] = boundaries.geometry.simplify(25, preserve_topology=True)
    shapes = json.loads(boundaries[["nhood", "geometry"]].to_crs(4326).to_json(drop_id=True))
    summary_values = summary.set_index(["nhood", "category", "analysis_day", "time_label"])
    neighborhoods = {}
    routed_ids = ordered.index.levels[0]
    for name, group in origins.groupby("nhood"):
        routed = group.loc[group["origin_id"].isin(routed_ids), "origin_id"]
        neighborhoods[name] = {
            "band": group["income_band"].iat[0],
            "total": len(group),
            "routed": len(routed),
            "nearby": nearby.loc[routed].median().tolist(),
            "medians": [
                summary_values.loc[(name, category), [f"median_{field}" for field in COUNTS]]
                .reindex(pd.MultiIndex.from_frame(slots[["analysis_day", "time_label"]])).values.tolist()
                for category in CATEGORIES
            ],
        }
    payload = {
        "points": points, "shapes": shapes, "neighborhoods": neighborhoods,
        "slots": slots[["analysis_day", "time_label"]].values.tolist(),
        "categories": CATEGORIES, "labels": [*LABELS, f"Mapped within {NEARBY_METERS} m"],
    }
    template = (ROOT / "src/walking_access_map.html").read_text()
    embedded = json.dumps(payload, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    path.write_text(template.replace("{{map_data}}", embedded))


def main():
    data, origins = read_snapshot()
    summary = summarize(data)
    for directory in ("tables", "figures", "maps"):
        (OUTPUT / directory).mkdir(parents=True, exist_ok=True)
    summary.to_csv(OUTPUT / "tables/walking_access_hours_comparison.csv", index=False)
    draw_noon_chart(summary, OUTPUT / "figures/walking_access_hours_comparison.png")
    nearby = nearby_destinations(origins)
    analyze_nearby_supply(data, nearby, OUTPUT / "figures/walking_access_nearby_supply.png")
    make_map(data, origins, summary, nearby, OUTPUT / "maps/walking_access_explorer.html")


if __name__ == "__main__":
    main()
