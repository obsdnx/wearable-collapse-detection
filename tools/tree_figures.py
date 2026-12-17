#!/usr/bin/env python3
"""Diagrams of the deployed decision tree (run tools/fall_model.py first).

  .context/ml-venv/bin/python tools/tree_figures.py
Writes docs/figures/6_decision_tree.png (all 13 leaves, for the report) and
docs/figures/7_tree_main_path.png (the two leaves that decide most events, for slides).
Leaf counts are SisFall events reaching each leaf when the final tree is applied to the
data it was trained on.
"""

import pickle
import sys
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fall_model as fm  # noqa: E402

OUT = Path('docs/figures')
SURFACE, TEXT, TEXT2, MUTED, GRID = '#fcfcfb', '#0b0b0b', '#52514e', '#7a7974', '#e4e3df'
BLUE, ORANGE = '#2a78d6', '#eb6834'  # fall, not a fall (as in model_figures.py)
TINT = {BLUE: '#e3eefb', ORANGE: '#fdebe3'}
MODEL = 'Decision tree, depth 4 (ESP32-sized)'

# Plain-language question for "feature > threshold?" (right branch = yes).
QUESTION = {
    'tilt_change_deg': ('Posture changed\nmore than {:.0f}°?', '{:.0f}'),
    'peak_g': ('Impact stronger\nthan {:.1f} g?', '{:.1f}'),
    'jerk_gps': ('Impact sharper\nthan {:.0f} g/s?', '{:.0f}'),
    'post_std_g': ('Moving afterwards?\n(spread > {:.2f} g)', '{:.2f}'),
    'post_gyro_dps': ('Rotating afterwards?\n(> {:.0f} °/s)', '{:.0f}'),
    'gyro_peak_dps': ('Spun faster than\n{:.0f} °/s?', '{:.0f}'),
    'pre_std_g': ('Moving before?\n(spread > {:.2f} g)', '{:.2f}'),
}

plt.rcParams.update(
    {
        'figure.facecolor': SURFACE,
        'savefig.facecolor': SURFACE,
        'font.family': 'sans-serif',
        'text.color': TEXT,
    }
)


def load():
    bundle = pickle.loads(Path('recordings/fall_models.pkl').read_bytes())
    names, clf = bundle['features'], bundle['models'][MODEL]
    sis = fm.load_sisfall(
        Path('.context/datasets/sisfall'), Path('.context/datasets/sisfall_104hz.pkl')
    )
    X, y, *_ = fm.events(sis)
    leaf = clf.apply(X)
    counts = {
        int(n): (int((y[leaf == n] == 1).sum()), int((y[leaf == n] == 0).sum())) for n in set(leaf)
    }
    return names, clf, counts, len(y)


def question(names, tree, node):
    name = names[tree.feature[node]]
    return QUESTION[name][0].format(tree.threshold[node])


def box(ax, x, y, w, h, text, face, edge, size, weight='normal', color=TEXT):
    ax.add_patch(
        FancyBboxPatch(
            (x - w / 2, y - h / 2),
            w,
            h,
            boxstyle='round,pad=0,rounding_size=0.12',
            facecolor=face,
            edgecolor=edge,
            linewidth=1.2,
        )
    )
    ax.text(
        x,
        y,
        text,
        ha='center',
        va='center',
        fontsize=size,
        fontweight=weight,
        color=color,
        linespacing=1.3,
    )


def full_tree(names, clf, counts, total):
    t = clf.tree_
    pos, order = {}, []

    def layout(node, depth):
        if t.children_left[node] == t.children_right[node]:
            order.append(node)
            pos[node] = (len(order) - 1, depth)
            return
        layout(t.children_left[node], depth + 1)
        layout(t.children_right[node], depth + 1)
        xs = [pos[t.children_left[node]][0], pos[t.children_right[node]][0]]
        pos[node] = (sum(xs) / 2, depth)

    layout(0, 0)
    n_leaves, depth = len(order), max(d for _, d in pos.values())
    sx, sy = 1.85, 1.75
    fig, ax = plt.subplots(figsize=(n_leaves * 1.5, 8.2))
    ax.set_xlim(-1.0, (n_leaves - 1) * sx + 1.0)
    ax.set_ylim(-depth * sy - 1.6, 1.3)
    ax.axis('off')
    P = {n: (x * sx, -d * sy) for n, (x, d) in pos.items()}

    for node in pos:
        if t.children_left[node] == t.children_right[node]:
            continue
        x0, y0 = P[node]
        for child, label in ((t.children_left[node], 'no'), (t.children_right[node], 'yes')):
            x1, y1 = P[child]
            ax.plot(
                [x0, x0, x1, x1],
                [y0 - 0.42, (y0 + y1) / 2, (y0 + y1) / 2, y1 + 0.5],
                color=MUTED,
                lw=1,
                zorder=0,
            )
            ax.text(
                (x0 + x1) / 2,
                (y0 + y1) / 2 + 0.08,
                label,
                ha='center',
                va='bottom',
                fontsize=8,
                color=TEXT2,
            )

    for node, (x, y) in P.items():
        if t.children_left[node] != t.children_right[node]:
            box(ax, x, y, 1.7, 0.84, question(names, t, node), '#ffffff', GRID, 8.5)
            continue
        falls, normal = counts.get(node, (0, 0))
        is_fall = clf.classes_[t.value[node][0].argmax()] == 1
        c = BLUE if is_fall else ORANGE
        big = falls + normal > 0.25 * total
        label = 'FALL' if is_fall else 'not a fall'
        box(
            ax,
            x,
            y,
            1.7,
            1.0,
            f'{label}\n{falls:,} fall{"" if falls == 1 else "s"}\n{normal:,} normal',
            TINT[c],
            c,
            8.5,
            'bold' if big else 'normal',
        )
        ax.add_patch(plt.Rectangle((x - 0.85, y + 0.5 - 0.09), 1.7, 0.09, color=c, lw=0))

    ax.text(
        -1.0,
        1.15,
        'The deployed decision tree: 9 questions, 13 answers',
        fontsize=13,
        fontweight='bold',
        ha='left',
    )
    ax.text(
        -1.0,
        0.78,
        f'Each answer box shows how many of the {total:,} SisFall events end there. '
        'Two answers (bold) handle 96% of all events.',
        fontsize=9.5,
        color=TEXT2,
        ha='left',
    )
    fig.savefig(OUT / '6_decision_tree.png', dpi=200, bbox_inches='tight')
    plt.close(fig)


def main_path(names, clf, counts, total):
    t = clf.tree_
    big = sorted(counts, key=lambda n: -sum(counts[n]))[:2]
    share = sum(sum(counts[n]) for n in big) / total
    fall_leaf = next(n for n in big if clf.classes_[t.value[n][0].argmax()] == 1)
    normal_leaf = next(n for n in big if n != fall_leaf)

    def path_to(target):
        parent = {}
        for n in range(t.node_count):
            for c in (t.children_left[n], t.children_right[n]):
                if c >= 0:
                    parent[c] = n
        steps, n = [], target
        while n in parent:
            p = parent[n]
            steps.append((p, 'yes' if t.children_right[p] == n else 'no'))
            n = p
        return steps[::-1]

    fig, ax = plt.subplots(figsize=(15.2, 8.55))
    ax.set_xlim(0, 15.2)
    ax.set_ylim(0.6, 9.15)
    ax.axis('off')
    ax.text(0.5, 8.4, 'How the decision tree recognises a fall', fontsize=22, fontweight='bold')
    ax.text(
        0.5,
        7.85,
        f'The two most common routes through the tree cover {share:.0%} of the '
        f'{total:,} SisFall events',
        fontsize=13,
        color=TEXT2,
    )

    for row, (leaf, color) in enumerate(((fall_leaf, BLUE), (normal_leaf, ORANGE))):
        y = 6.0 - row * 3.0
        steps = path_to(leaf)
        x = 0.5
        for node, answer in steps:
            box(ax, x + 1.1, y, 2.2, 1.4, question(names, t, node), '#ffffff', GRID, 12)
            ax.annotate(
                '',
                xy=(x + 2.68, y),
                xytext=(x + 2.22, y),
                arrowprops=dict(arrowstyle='-|>', color=MUTED, lw=1.4),
            )
            ax.text(x + 2.45, y + 0.12, answer, ha='center', va='bottom', fontsize=11, color=TEXT2)
            x += 2.7
        falls, normal = counts[leaf]
        label = 'FALL' if color == BLUE else 'NOT A FALL'
        box(
            ax,
            x + 1.75,
            y,
            3.5,
            1.4,
            f'{label}\n{falls:,} falls · {normal:,} normal',
            TINT[color],
            color,
            12,
            'bold',
        )
    fig.savefig(OUT / '7_tree_main_path.png', dpi=200, bbox_inches='tight')
    plt.close(fig)


def main():
    names, clf, counts, total = load()
    full_tree(names, clf, counts, total)
    main_path(names, clf, counts, total)
    print(f'Wrote {OUT}/6_decision_tree.png and {OUT}/7_tree_main_path.png')


if __name__ == '__main__':
    main()
