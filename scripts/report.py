#!/usr/bin/env python3
"""Generate health report chart from health_data.json.

This script reads health data, generates a trend chart with 4 indicators
(weight, systolic BP, diastolic BP, heart rate), and saves it as PNG.
"""

import os
import sys
import json
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from datetime import datetime, timedelta

# Configure Chinese font
plt.rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei', 'Arial']
plt.rcParams['axes.unicode_minus'] = False

# Paths
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(SCRIPT_DIR)
SRC_DIR = os.path.join(BASE_DIR, "src")
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
HEALTH_DATA_FILE = os.path.join(SRC_DIR, "health_data.json")
OUTPUT_FILE = os.path.join(ASSETS_DIR, "health_report.png")

# Chart settings
WIDTH, HEIGHT = 800, 500
DPI = 100
BG_COLOR = '#0d1117'
GRID_COLOR = '#21262d'
TEXT_COLOR = '#e6edf3'

# Line styles
LINES = [
    {'key': 'weight', 'label': '体重', 'unit': 'kg', 'color': '#f97316', 'marker': 'o', 'linestyle': '-'},
    {'key': 'bp_high', 'label': '收缩压', 'unit': 'mmHg', 'color': '#ef4444', 'marker': 's', 'linestyle': '-'},
    {'key': 'bp_low', 'label': '舒张压', 'unit': 'mmHg', 'color': '#3b82f6', 'marker': 's', 'linestyle': '-'},
    {'key': 'heart_rate', 'label': '心率', 'unit': 'BPM', 'color': '#22c55e', 'marker': '^', 'linestyle': '--'},
]


def load_health_data():
    """Load health data from JSON file."""
    if not os.path.exists(HEALTH_DATA_FILE):
        return {}
    with open(HEALTH_DATA_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)


def extract_recent_data(data, days=30):
    """Extract data for the last N days, sorted by date."""
    today = datetime.now().date()
    cutoff = today - timedelta(days=days)

    entries = []
    for date_str, records in data.items():
        try:
            record_date = datetime.strptime(date_str, '%Y-%m-%d').date()
            if record_date >= cutoff:
                # Take the first record for each day (or average if multiple)
                if isinstance(records, list) and records:
                    rec = records[0]
                    if isinstance(rec, dict):
                        entries.append({
                            'date': record_date,
                            'weight': rec.get('weight'),
                            'bp_high': rec.get('bp_high'),
                            'bp_low': rec.get('bp_low'),
                            'heart_rate': rec.get('heart_rate'),
                        })
        except (ValueError, TypeError):
            continue

    # Sort by date
    entries.sort(key=lambda x: x['date'])
    return entries


def compute_stats(entries, key):
    """Compute min, max, avg for a given key."""
    values = [e[key] for e in entries if e.get(key) is not None]
    if not values:
        return None, None, None
    return min(values), max(values), sum(values) / len(values)


def generate_report():
    """Generate the health report chart."""
    data = load_health_data()

    if not data:
        print("No health data found.")
        create_empty_chart()
        return

    entries = extract_recent_data(data)

    if not entries:
        print("No recent data within 30 days.")
        create_empty_chart()
        return

    # Prepare data for plotting
    dates = [e['date'] for e in entries]

    # Create figure with dark background
    fig, ax1 = plt.subplots(figsize=(WIDTH / DPI, HEIGHT / DPI), dpi=DPI)
    fig.patch.set_facecolor(BG_COLOR)
    ax1.set_facecolor(BG_COLOR)

    # Plot weight on primary Y axis
    weight_vals = [e.get('weight') for e in entries]
    if any(v is not None for v in weight_vals):
        ax1.plot(dates, weight_vals,
                 color=LINES[0]['color'], marker=LINES[0]['marker'],
                 linewidth=2, label=f"体重 ({LINES[0]['unit']})")
        ax1.set_xlabel('日期', color=TEXT_COLOR, fontsize=10)
        ax1.set_ylabel('体重 (kg)', color=LINES[0]['color'], fontsize=10)
        ax1.tick_params(axis='y', labelcolor=LINES[0]['color'])

    # Create secondary Y axis for BP and heart rate
    ax2 = ax1.twinx()
    ax2.set_facecolor(BG_COLOR)

    # Plot BP (both lines on same axis)
    bp_high_vals = [e.get('bp_high') for e in entries]
    bp_low_vals = [e.get('bp_low') for e in entries]
    hr_vals = [e.get('heart_rate') for e in entries]

    if any(v is not None for v in bp_high_vals):
        ax2.plot(dates, bp_high_vals,
                 color=LINES[1]['color'], marker=LINES[1]['marker'],
                 linewidth=1.5, label=f"收缩压 ({LINES[1]['unit']})")
    if any(v is not None for v in bp_low_vals):
        ax2.plot(dates, bp_low_vals,
                 color=LINES[2]['color'], marker=LINES[2]['marker'],
                 linewidth=1.5, label=f"舒张压 ({LINES[2]['unit']})")

    # Plot heart rate
    if any(v is not None for v in hr_vals):
        ax2.plot(dates, hr_vals,
                 color=LINES[3]['color'], marker=LINES[3]['marker'],
                 linewidth=1.5, linestyle=LINES[3]['linestyle'],
                 label=f"心率 ({LINES[3]['unit']})")

    ax2.set_ylabel('血压/心率 (mmHg/BPM)', color=TEXT_COLOR, fontsize=10)
    ax2.tick_params(axis='y', labelcolor=TEXT_COLOR)
    ax2.set_ylim(0, 200)

    # Format x-axis dates
    ax1.xaxis.set_major_formatter(mdates.DateFormatter('%m-%d'))
    ax1.xaxis.set_major_locator(mdates.AutoDateLocator())
    plt.setp(ax1.xaxis.get_majorticklabels(), rotation=45, ha='right')
    ax1.tick_params(axis='x', labelcolor=TEXT_COLOR)

    # Style grid
    ax1.grid(True, color=GRID_COLOR, alpha=0.5)

    # Title
    plt.title('健康指标趋势（近30天）', color=TEXT_COLOR, fontsize=12, pad=10)

    # Combined legend
    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, labels1 + labels2,
               loc='upper right', framealpha=0.9,
               facecolor=BG_COLOR, edgecolor=GRID_COLOR,
               labelcolor=TEXT_COLOR, fontsize=8)

    # Style tick labels
    ax1.tick_params(colors=TEXT_COLOR)
    for spine in ax1.spines.values():
        spine.set_color(GRID_COLOR)
    for spine in ax2.spines.values():
        spine.set_color(GRID_COLOR)

    # Add stats summary at bottom
    stats_text = []
    for line in LINES:
        key = line['key']
        label = line['label']
        unit = line['unit']
        vals = [e.get(key) for e in entries if e.get(key) is not None]
        if vals:
            avg = sum(vals) / len(vals)
            stats_text.append(f"{label}: 均值={avg:.1f}{unit}")

    if stats_text:
        stats_str = '  |  '.join(stats_text)
        fig.text(0.5, 0.02, stats_str, ha='center', fontsize=8,
                 color=TEXT_COLOR, style='italic')

    # Adjust layout
    plt.tight_layout()
    fig.subplots_adjust(bottom=0.15)

    # Save
    os.makedirs(ASSETS_DIR, exist_ok=True)
    plt.savefig(OUTPUT_FILE, dpi=DPI, facecolor=BG_COLOR, edgecolor='none')
    plt.close()
    print(f"Report saved to {OUTPUT_FILE}")


def create_empty_chart():
    """Create an empty chart placeholder."""
    fig, ax = plt.subplots(figsize=(WIDTH / DPI, HEIGHT / DPI), dpi=DPI)
    fig.patch.set_facecolor(BG_COLOR)
    ax.set_facecolor(BG_COLOR)

    ax.text(0.5, 0.5, '暂无报表数据\n点击"刷新报表"生成',
            transform=ax.transAxes, ha='center', va='center',
            color=TEXT_COLOR, fontsize=14)
    ax.axis('off')

    os.makedirs(ASSETS_DIR, exist_ok=True)
    plt.savefig(OUTPUT_FILE, dpi=DPI, facecolor=BG_COLOR, edgecolor='none')
    plt.close()
    print(f"Empty chart saved to {OUTPUT_FILE}")


if __name__ == '__main__':
    generate_report()
