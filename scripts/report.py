#!/usr/bin/env python3
"""Generate health report chart from health_data.json.

This script reads health data, generates 3 trend charts:
1. Weight (体重)
2. Blood Pressure (血压) - systolic & diastolic
3. Heart Rate (心率)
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
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
HEALTH_DATA_FILE = os.path.join(BASE_DIR, "health_data.json")
OUTPUT_FILE = os.path.join(ASSETS_DIR, "health_report.png")

# Chart settings
WIDTH, HEIGHT = 800, 900  # Taller for 3 subplots
DPI = 100
BG_COLOR = '#0d1117'
GRID_COLOR = '#21262d'
TEXT_COLOR = '#e6edf3'

# 3 charts: weight, blood pressure, heart rate
CHARTS = [
    {'key': 'weight', 'label': '体重', 'unit': 'kg', 'color': '#f97316', 'marker': 'o'},
    {'key': 'bp', 'label': '血压', 'unit': 'mmHg', 'color_high': '#ef4444', 'color_low': '#3b82f6', 'marker': 's'},
    {'key': 'heart_rate', 'label': '心率', 'unit': 'BPM', 'color': '#22c55e', 'marker': '^'},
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


def generate_report():
    """Generate the health report chart with 3 subplots."""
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

    # Prepare dates
    dates = [e['date'] for e in entries]

    # Create figure with 3 subplots
    fig, axes = plt.subplots(3, 1, figsize=(WIDTH / DPI, HEIGHT / DPI), dpi=DPI)
    fig.patch.set_facecolor(BG_COLOR)

    # --- Chart 1: Weight ---
    ax = axes[0]
    ax.set_facecolor(BG_COLOR)
    weight_vals = [e.get('weight') for e in entries]
    if any(v is not None for v in weight_vals):
        ax.plot(dates, weight_vals,
                color=CHARTS[0]['color'], marker=CHARTS[0]['marker'],
                linewidth=2, label=f"体重 ({CHARTS[0]['unit']})")
        ax.legend(loc='upper right', framealpha=0.9,
                  facecolor=BG_COLOR, edgecolor=GRID_COLOR,
                  labelcolor=TEXT_COLOR, fontsize=9)
        # Stats
        valid = [v for v in weight_vals if v is not None]
        if valid:
            ax.text(0.02, 0.95, f"均值: {sum(valid)/len(valid):.1f}kg  范围: {min(valid):.1f}-{max(valid):.1f}kg",
                    transform=ax.transAxes, color=TEXT_COLOR, fontsize=8, va='top')
    else:
        ax.text(0.5, 0.5, '暂无体重数据', transform=ax.transAxes, ha='center', va='center',
                color=TEXT_COLOR, fontsize=10)
    ax.set_title('体重趋势（近30天）', color=TEXT_COLOR, fontsize=11, pad=8)
    ax.tick_params(colors=TEXT_COLOR)
    ax.grid(True, color=GRID_COLOR, alpha=0.5)
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%m-%d'))
    plt.setp(ax.xaxis.get_majorticklabels(), rotation=45, ha='right')
    for spine in ax.spines.values():
        spine.set_color(GRID_COLOR)

    # --- Chart 2: Blood Pressure ---
    ax = axes[1]
    ax.set_facecolor(BG_COLOR)
    bp_high_vals = [e.get('bp_high') for e in entries]
    bp_low_vals = [e.get('bp_low') for e in entries]
    if any(v is not None for v in bp_high_vals) or any(v is not None for v in bp_low_vals):
        if any(v is not None for v in bp_high_vals):
            ax.plot(dates, bp_high_vals,
                    color=CHARTS[1]['color_high'], marker=CHARTS[1]['marker'],
                    linewidth=2, label=f"收缩压 ({CHARTS[1]['unit']})")
        if any(v is not None for v in bp_low_vals):
            ax.plot(dates, bp_low_vals,
                    color=CHARTS[1]['color_low'], marker=CHARTS[1]['marker'],
                    linewidth=2, label=f"舒张压 ({CHARTS[1]['unit']})")
        ax.legend(loc='upper right', framealpha=0.9,
                  facecolor=BG_COLOR, edgecolor=GRID_COLOR,
                  labelcolor=TEXT_COLOR, fontsize=9)
        # Stats
        valid_high = [v for v in bp_high_vals if v is not None]
        valid_low = [v for v in bp_low_vals if v is not None]
        if valid_high:
            ax.text(0.02, 0.95, f"收缩压均值: {sum(valid_high)/len(valid_high):.0f}mmHg",
                    transform=ax.transAxes, color=CHARTS[1]['color_high'], fontsize=8, va='top')
        if valid_low:
            ax.text(0.02, 0.80, f"舒张压均值: {sum(valid_low)/len(valid_low):.0f}mmHg",
                    transform=ax.transAxes, color=CHARTS[1]['color_low'], fontsize=8, va='top')
    else:
        ax.text(0.5, 0.5, '暂无血压数据', transform=ax.transAxes, ha='center', va='center',
                color=TEXT_COLOR, fontsize=10)
    ax.set_title('血压趋势（近30天）', color=TEXT_COLOR, fontsize=11, pad=8)
    ax.tick_params(colors=TEXT_COLOR)
    ax.grid(True, color=GRID_COLOR, alpha=0.5)
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%m-%d'))
    plt.setp(ax.xaxis.get_majorticklabels(), rotation=45, ha='right')
    for spine in ax.spines.values():
        spine.set_color(GRID_COLOR)

    # --- Chart 3: Heart Rate ---
    ax = axes[2]
    ax.set_facecolor(BG_COLOR)
    hr_vals = [e.get('heart_rate') for e in entries]
    if any(v is not None for v in hr_vals):
        ax.plot(dates, hr_vals,
                color=CHARTS[2]['color'], marker=CHARTS[2]['marker'],
                linewidth=2, label=f"心率 ({CHARTS[2]['unit']})")
        ax.legend(loc='upper right', framealpha=0.9,
                  facecolor=BG_COLOR, edgecolor=GRID_COLOR,
                  labelcolor=TEXT_COLOR, fontsize=9)
        # Stats
        valid = [v for v in hr_vals if v is not None]
        if valid:
            ax.text(0.02, 0.95, f"均值: {sum(valid)/len(valid):.0f}BPM  范围: {min(valid):.0f}-{max(valid):.0f}BPM",
                    transform=ax.transAxes, color=TEXT_COLOR, fontsize=8, va='top')
    else:
        ax.text(0.5, 0.5, '暂无心率数据', transform=ax.transAxes, ha='center', va='center',
                color=TEXT_COLOR, fontsize=10)
    ax.set_title('心率趋势（近30天）', color=TEXT_COLOR, fontsize=11, pad=8)
    ax.tick_params(colors=TEXT_COLOR)
    ax.grid(True, color=GRID_COLOR, alpha=0.5)
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%m-%d'))
    plt.setp(ax.xaxis.get_majorticklabels(), rotation=45, ha='right')
    for spine in ax.spines.values():
        spine.set_color(GRID_COLOR)

    # Adjust layout
    plt.tight_layout()
    fig.subplots_adjust(hspace=0.4)

    # Save
    os.makedirs(ASSETS_DIR, exist_ok=True)
    plt.savefig(OUTPUT_FILE, dpi=DPI, facecolor=BG_COLOR, edgecolor='none')
    plt.close()
    print(f"Report saved to {OUTPUT_FILE}")


def create_empty_chart():
    """Create an empty chart placeholder with 3 subplots."""
    fig, axes = plt.subplots(3, 1, figsize=(WIDTH / DPI, HEIGHT / DPI), dpi=DPI)
    fig.patch.set_facecolor(BG_COLOR)

    titles = ['体重趋势（近30天）', '血压趋势（近30天）', '心率趋势（近30天）']
    for ax in axes:
        ax.set_facecolor(BG_COLOR)
        ax.text(0.5, 0.5, '暂无数据', transform=ax.transAxes, ha='center', va='center',
                color=TEXT_COLOR, fontsize=10)
        ax.set_title(titles[axes.index(ax)], color=TEXT_COLOR, fontsize=11, pad=8)
        ax.tick_params(colors=TEXT_COLOR)
        ax.grid(True, color=GRID_COLOR, alpha=0.3)
        ax.axis('off')

    plt.tight_layout()
    fig.subplots_adjust(hspace=0.4)
    os.makedirs(ASSETS_DIR, exist_ok=True)
    plt.savefig(OUTPUT_FILE, dpi=DPI, facecolor=BG_COLOR, edgecolor='none')
    plt.close()
    print(f"Empty chart saved to {OUTPUT_FILE}")


if __name__ == '__main__':
    generate_report()
