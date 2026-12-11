"""复现《月亮为什么会缺一块？》—— 做旧纸手绘讲解动画（笔顺写字 + 手绘示意图 + 字幕条）。

用法：
    python scripts/moon_demo.py                    # 渲染成片
    python scripts/moon_demo.py --still 3 12 25    # 只导出指定秒数的静帧对帧检查
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from handdrawn.sketch import (  # noqa: E402
    BLUE, GREY, INK, RED, YELLOW, Painter, Renderer, Scene, Timeline,
    arrow_head, baseline_of, wobble,
)

W, H = 1280, 720
OUT_DIR = ROOT.parent / 'artifacts' / 'xhs-6b127270' / 'repro'


def scene_one() -> Scene:
    """标题 + 太阳与月亮。"""
    scene = Scene(duration=8.6, paper_seed=11)
    scene.title('月亮为什么会缺一块？', 72, baseline_of(46, 64), 64, 0.15,
                per_stroke=0.052, gap=0.03, underline=RED)

    scene.disc(238, 412, 70, 4.3, 1.5, fill=YELLOW, seed=21)
    scene.label_center('太阳', 238, 524, 30, 5.4)

    scene.disc(1014, 392, 62, 4.5, 1.5, fill=YELLOW, half='right', seed=22)
    scene.label_center('月亮', 1014, 492, 30, 5.7)

    scene.arrow((330, 402), (938, 384), 6.2, 0.75, 4.0, INK, seed=5)
    scene.label_center('为什么？', 636, 300, 44, 7.0, color=RED, per_stroke=0.055)

    scene.caption('月亮有时候圆，有时候缺一块。', 4.2, 8.5)
    return scene


def scene_two() -> Scene:
    """日地月关系：月亮反射太阳的光，再照到地球。"""
    scene = Scene(duration=10.4, paper_seed=12)
    scene.label('从地球上看', 72, baseline_of(46, 42), 42, 0.1, per_stroke=0.05)

    scene.disc(150, 424, 62, 1.3, 1.4, fill=YELLOW, seed=31)
    scene.label_center('太阳', 150, 546, 27, 2.3)
    for index, ray_y in enumerate((364, 424, 484)):
        scene.arrow((228, ray_y), (318, ray_y), 2.9 + index * 0.16, 0.3, 3.2, INK, head=10, seed=70 + index)

    scene.circle(668, 424, 288, 2.5, 1.3, 3.4, GREY, ry=134, seed=33)
    scene.disc(668, 424, 44, 3.5, 1.2, fill=BLUE, seed=34)
    scene.label('地球', 726, 444, 27, 4.4)

    scene.disc(956, 424, 20, 4.4, 1.0, fill=YELLOW, seed=35)
    scene.label('月球', 988, 448, 25, 5.2)

    scene.arrow((938, 474), (706, 474), 6.0, 0.6, 3.6, RED, seed=8)
    scene.label('反射', 782, 516, 24, 6.7, color=RED)

    scene.caption('月亮自己不发光，它只反射太阳的光。', 2.0, 9.6)
    return scene


def scene_three() -> Scene:
    """从地球看：月亮走到哪儿，我们看到的亮面就不一样。"""
    scene = Scene(duration=10.8, paper_seed=13)
    scene.label('从地球上看月亮', 72, baseline_of(46, 42), 42, 0.1, per_stroke=0.048)

    cx, cy, radius = 352, 386, 165
    scene.circle(cx, cy, radius, 1.2, 1.4, 4.2, RED, seed=41)
    scene.disc(cx, cy, 16, 2.5, 0.9, fill=BLUE, seed=42)

    scene.disc_lit(cx + radius, cy, 28, 3.1, 0.9, lit=1.0, seed=43)
    scene.label('满月', cx + radius + 40, cy - 10, 22, 3.9)

    scene.disc_lit(cx, cy - radius, 28, 4.3, 0.9, lit=0.5, side='right', seed=44)
    scene.label('上弦月', cx - 54, cy - radius - 40, 22, 5.1)

    scene.disc_lit(cx, cy + radius, 28, 5.5, 0.9, lit=0.5, side='left', seed=45)
    scene.label('下弦月', cx - 54, cy + radius + 62, 22, 6.3)

    scene.disc_lit(cx - radius, cy, 28, 6.5, 0.9, lit=0.0, seed=46)
    scene.label('新月', cx - radius - 78, cy + 62, 22, 7.3)

    scene.label('同样的月亮', 720, baseline_of(226, 38), 38, 4.0, per_stroke=0.05)
    scene.label('不同的朝向', 720, baseline_of(310, 38), 38, 5.6, per_stroke=0.05)
    scene.label('就成了月相', 720, baseline_of(394, 38), 38, 7.2, per_stroke=0.05, color=RED)

    scene.caption('我们看到亮的那一半有多少，就成了月相。', 1.8, 10.6)
    return scene


def scene_four() -> Scene:
    """月相条 + 收尾印章。"""
    scene = Scene(duration=11.2, paper_seed=14)
    scene.title('月相', 72, baseline_of(56, 52), 52, 0.15, per_stroke=0.06, underline=RED)

    row_y, radius = 356, 52
    phases = [('新月', 0.0, 'right'), ('上弦月', 0.5, 'right'), ('满月', 1.0, 'right'),
              ('下弦月', 0.5, 'left'), ('新月', 0.0, 'right')]
    xs = [220, 460, 700, 940, 1162]
    for index, ((name, lit, side), x) in enumerate(zip(phases, xs)):
        start = 1.4 + index * 0.66
        scene.disc_lit(x, row_y, radius, start, 1.0, lit=lit, side=side, seed=51 + index)
        if lit == 0.0:
            scene.stroke(wobble((x - 30, row_y - 30), (x + 30, row_y + 30), 1.2, 60 + index),
                         start + 0.55, 0.3, 3.4, GREY)
            scene.stroke(wobble((x - 30, row_y + 30), (x + 30, row_y - 30), 1.2, 70 + index),
                         start + 0.75, 0.3, 3.4, GREY)
        scene.label_center(name, x, row_y + radius + 48, 22, start + 0.5)

    path = wobble((216, 508), (1156, 502), amp=1.5, seed=81)
    scene.stroke(path, 6.3, 1.1, 4.0, INK)
    scene.stroke(arrow_head((1156, 502), path[-4], 15), 7.35, 0.25, 4.0, INK)

    seal_x, seal_y, side = 1132, 124, 60
    corners = ((seal_x, seal_y), (seal_x + side, seal_y),
               (seal_x + side, seal_y + side), (seal_x, seal_y + side))
    for index in range(4):
        scene.stroke(wobble(corners[index], corners[(index + 1) % 4], 1.2, 88 + index),
                     8.4 + index * 0.18, 0.22, 3.0, RED)
    scene.label('手绘', seal_x + 8, seal_y + 40, 21, 9.1, color=RED, per_stroke=0.055)

    scene.caption('所以月亮从来没有缺过，缺的只是我们看它的角度。', 1.6, 11.1)
    return scene


def build() -> Timeline:
    return Timeline([scene_one(), scene_two(), scene_three(), scene_four()])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', default=str(OUT_DIR / 'moon_why_gap.mp4'))
    parser.add_argument('--scale', type=int, default=2)
    parser.add_argument('--fps', type=int, default=30)
    parser.add_argument('--still', type=float, nargs='*', default=None,
                        help='只导出这些时间点（秒）的静帧，不渲染视频')
    args = parser.parse_args()

    started = time.time()
    timeline = build()
    print(f'剧本时长 {timeline.duration:.1f}s，{len(timeline.scenes)} 幕')

    if args.still:
        painter = Painter(args.scale, (W, H))
        stills = OUT_DIR / 'stills'
        stills.mkdir(parents=True, exist_ok=True)
        for moment in args.still:
            scene, local, index = timeline.at(moment)
            frame = painter.render_scene(scene, local).convert('RGB').resize((W, H), 1)
            path = stills / f'still_{moment:05.1f}.png'
            frame.save(path)
            print('  frame', f'{moment:5.1f}s -> {path.name}')
        print(f'静帧完成，用时 {time.time() - started:.1f}s')
        return

    renderer = Renderer((W, H), scale=args.scale, fps=args.fps)
    last = [0.0]

    def progress(done, total):
        now = time.time()
        if now - last[0] > 4:
            last[0] = now
            print(f'  渲染 {done}/{total} 帧  {done / total * 100:5.1f}%')

    renderer.render(timeline, args.out, progress=progress)
    size = Path(args.out).stat().st_size / 1e6
    print(f'完成：{args.out}  {size:.2f} MB  用时 {time.time() - started:.1f}s')


if __name__ == '__main__':
    main()

