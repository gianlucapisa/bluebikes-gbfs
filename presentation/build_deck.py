"""Build the 5-minute final presentation. Run from the repo root, after model.slide_charts:

    .venv/bin/python -m model.slide_charts
    .venv/bin/python presentation/build_deck.py

Writes presentation/bluebikes_final_presentation.pptx. Charts come from presentation/figures/ (model/slide_charts.py),
route maps from report/figures/ (model/charts.py), used as they are (only their numbered report title is cropped).
Click builds are written as <p:timing> XML: python-pptx has no animation API. Every number on a slide comes from
results/*.csv (7 test days, Nov 17-25, 2026) unless its source line says otherwise.
"""
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parent.parent
FIGS, MAPS = ROOT / "presentation" / "figures", ROOT / "report" / "figures"
OUT = ROOT / "presentation" / "bluebikes_final_presentation.pptx"

FONT = "Arial"
INK, MUTED, LIGHT, PANEL = (RGBColor.from_string(c) for c in ("191919", "6B6B6B", "D9D9D9", "F4F4F4"))
FAM = {k: RGBColor.from_string(v) for k, v in {
    "bluebikes": "8A8A8A", "greedy": "F2A600", "deterministic": "257DE0", "robust": "F47230",
    "stochastic": "00A383", "adaptive": "6A4CE2", "hindsight": "191919"}.items()}

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
BLANK = prs.slide_layouts[6]
L, CW = Inches(0.6), Inches(12.1)          # left margin, content width
CHART_TOP = Inches(1.7)


# ---------------------------------------------------------------- helpers
def text(slide, x, y, w, h, runs, size=18, color=INK, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
         spacing=1.0):
    """runs: a string, or a list of paragraphs; each paragraph a string or a list of (text, {size,color,bold})."""
    tb = slide.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    paras = [runs] if isinstance(runs, str) else runs
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = spacing
        for t, fmt in ([(para, {})] if isinstance(para, str) else para):
            r = p.add_run()
            r.text = t
            f = r.font
            f.name, f.size = FONT, Pt(fmt.get("size", size))
            f.bold = fmt.get("bold", bold)
            f.color.rgb = fmt.get("color", color)
    return tb


def headline(slide, t, size=30):
    return text(slide, L, Inches(0.45), CW, Inches(1.1), t, size=size, bold=True, anchor=MSO_ANCHOR.TOP,
                spacing=0.95)


def source(slide, t):
    return text(slide, L, Inches(6.88), Inches(11.4), Inches(0.5), t, size=12, color=MUTED, anchor=MSO_ANCHOR.TOP)


def number(slide, n):
    text(slide, Inches(12.25), Inches(7.0), Inches(0.5), Inches(0.3), str(n), size=12, color=MUTED,
         align=PP_ALIGN.RIGHT)


def picture(slide, path, x, y, w=None, h=None, crop=None):
    pic = slide.shapes.add_picture(str(path), x, y, w, h)
    if crop:     # (left, top, right, bottom) fractions; resize the frame so the kept part is not stretched
        cl, ct, cr, cb = crop
        pic.crop_left, pic.crop_top, pic.crop_right, pic.crop_bottom = crop
        fx, fy = 1 - cl - cr, 1 - ct - cb
        if h is not None and w is None:
            pic.width = int(pic.width * fx / fy)
        else:
            pic.height = int(pic.height * fy / fx)
    return pic


def box(slide, x, y, w, h, fill=PANEL, line=None):
    s = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h)
    s.adjustments[0] = 0.06
    s.fill.solid()
    s.fill.fore_color.rgb = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line
    s.shadow.inherit = False
    return s


def notes(slide, t):
    slide.notes_slide.notes_text_frame.text = t.strip()


P = "http://schemas.openxmlformats.org/presentationml/2006/main"


def builds(slide, shapes):
    """One click per shape (picture, text box or group), in order, with a 0.3 s fade."""
    ids = iter(range(3, 10_000))
    clicks = []
    for sh in shapes:
        a, b, c, d, e = (next(ids) for _ in range(5))
        clicks.append(f"""
<p:par><p:cTn id="{a}" fill="hold"><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst><p:childTnLst>
 <p:par><p:cTn id="{b}" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>
  <p:par><p:cTn id="{c}" presetID="10" presetClass="entr" presetSubtype="0" fill="hold" nodeType="clickEffect">
   <p:stCondLst><p:cond delay="0"/></p:stCondLst><p:childTnLst>
    <p:set><p:cBhvr><p:cTn id="{d}" dur="1" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst></p:cTn>
     <p:tgtEl><p:spTgt spid="{sh.shape_id}"/></p:tgtEl><p:attrNameLst><p:attrName>style.visibility</p:attrName>
     </p:attrNameLst></p:cBhvr><p:to><p:strVal val="visible"/></p:to></p:set>
    <p:animEffect transition="in" filter="fade"><p:cBhvr><p:cTn id="{e}" dur="300"/>
     <p:tgtEl><p:spTgt spid="{sh.shape_id}"/></p:tgtEl></p:cBhvr></p:animEffect>
   </p:childTnLst></p:cTn></p:par>
 </p:childTnLst></p:cTn></p:par>
</p:childTnLst></p:cTn></p:par>""")
    xml = f"""<p:timing xmlns:p="{P}"><p:tnLst><p:par>
<p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst>
<p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq"><p:childTnLst>
{''.join(clicks)}
</p:childTnLst></p:cTn>
<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>
<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>
</p:seq></p:childTnLst></p:cTn></p:par></p:tnLst></p:timing>"""
    sld = slide._element
    ext = sld.find(f"{{{P}}}extLst")
    el = etree.fromstring(xml)
    if ext is not None:
        ext.addprevious(el)
    else:
        sld.append(el)


def chart_steps(slide, stem, n, shown=1):
    """Stack the step images of one chart; the first `shown` are visible at once, the rest build on clicks."""
    pics = [picture(slide, FIGS / f"{stem}_{i}.png", L, CHART_TOP, w=CW) for i in range(1, n + 1)]
    return pics[shown:]


def new(n):
    s = prs.slides.add_slide(BLANK)
    if n:
        number(s, n)
    return s


# ================================================================ 1. title: the recommendation and the ask
s = new(0)
picture(s, MAPS / "01_routes_slp_night.png", Inches(7.15), Inches(0.5), h=Inches(6.0),
        crop=(0.0, 0.035, 0.29, 0.075))
text(s, L, Inches(0.9), Inches(6.4), Inches(2.6),
     "Same 4 vans, smarter plan: fewer riders find an empty or full station", size=36, bold=True,
     spacing=0.95)
text(s, L, Inches(3.75), Inches(6.3), Inches(1.6),
     [[("Our recommendation to Bluebikes Boston: ", {"bold": True}),
       ("move van hours to the night, plan them with a stochastic LP, and re-plan several times a day.", {})]],
     size=20)
text(s, L, Inches(5.75), Inches(6.3), Inches(0.9),
     ["Gianluca Pisa · James Wreh",
      [("MIT 15.C57 Optimization Methods · Final project · December 2026", {"size": 14, "color": MUTED})]],
     size=18)
text(s, Inches(7.15), Inches(6.6), Inches(5.85), Inches(0.5),
     "Our night plan for Tue Nov 17: 4 vans, 198 bikes moved at 108 stations (red = picked up, green = dropped)",
     size=11, color=MUTED)
notes(s, """
Every weekday morning in Boston, hundreds of Bluebikes riders find no bike, or no free dock. We show that the vans
Bluebikes already has can fix much of this, if they work at night and an optimization model decides where they go.

[Transition] Let's start with the problem.

NOTE: the map on the right is our real plan for one night (Nov 17). No need to explain it here; backup slide B3 has it
full size.
""")

# ================================================================ 2. the problem
s = new(2)
headline(s, "Every morning about 580 riders find a station empty or full, while the vans sit idle at night")
steps = chart_steps(s, "s02_problem", 2, shown=0)
source(s, "Bluebikes replay, 7 test mornings (Nov 17–25, 2026), 06–10: 1,699 failed pickups + 2,388 failed returns, "
          "÷ 7 (results/main_table.csv). Night vans: our 5-minute station log, 0–2 van-sized jumps 01:00–05:00 in "
          "two weeks (report §2).")
builds(s, steps)
notes(s, """
[CLICK] This is one weekday. In the morning rush, commuters empty the stations in residential areas and fill the
ones near offices. In our test week, about 580 riders every morning found a station empty or full. Empty is the worse
one: that rider loses the whole trip.

[CLICK] Meanwhile, our own 5-minute log shows that Bluebikes' vans basically don't work at night. The roads and the
stations are quiet: the perfect time to get ready for the morning.

[Transition] So where should the vans go?

NOTE: 580 = 4,087 failures / 7 mornings (243 no bike + 341 no dock). It includes the hidden demand we add back when a
station was empty or full. The night-van fact comes from our logs, not from results/*.csv.
""")

# ================================================================ 3. data and method
s = new(3)
headline(s, "We pick each station's 6 am target, route the vans, and test the plan on real days")
bw, bh, gap, top = Inches(3.75), Inches(3.05), Inches(0.425), Inches(1.75)
cards = [("1", "Target", "How many bikes each of 578 stations should hold at 06:00",
          "LP · network flow · robust · stochastic over 245 past mornings"),
         ("2", "Routes", "4 vans × 20 bikes, 00:00–06:00, on real road travel times",
          "5 min per stop + 30 s per bike; the vans reach only part of the plan"),
         ("3", "Replay", "Real 5-minute log of every station on 7 test weekdays",
          "We built the scraper; Bluebikes only publishes the live state")]
groups = []
for i, (k, title, body, small) in enumerate(cards):
    x = L + i * (bw + gap)
    g = s.shapes.add_group_shape()
    b = box(g, x, top, bw, bh)
    text(g, x + Inches(0.3), top + Inches(0.25), bw - Inches(0.6), Inches(0.7),
         [[(k + "  ", {"color": FAM["deterministic"]}), (title, {})]], size=28, bold=True)
    text(g, x + Inches(0.3), top + Inches(1.05), bw - Inches(0.6), Inches(1.1), body, size=19)
    text(g, x + Inches(0.3), top + Inches(2.2), bw - Inches(0.6), Inches(0.75), small, size=14, color=MUTED)
    if i:
        a = g.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, x - gap + Inches(0.06), top + bh / 2 - Inches(0.18),
                               gap - Inches(0.12), Inches(0.36))
        a.fill.solid(), setattr(a.fill.fore_color, "rgb", LIGHT), a.line.fill.background()
    groups.append(g)
g = s.shapes.add_group_shape()
box(g, L, Inches(5.1), CW, Inches(1.45), fill=RGBColor.from_string("FFFFFF"), line=LIGHT)
text(g, L + Inches(0.3), Inches(5.22), CW - Inches(0.6), Inches(1.25),
     [[("One score for every plan, lower is better", {"size": 15, "color": MUTED})],
      [("3 × ", {"bold": True}), ("rider with no bike", {}), ("   +   1 × ", {"bold": True}), ("rider with no dock", {}),
       ("   +   $1 × ", {"bold": True}), ("bike moved", {})]],
     size=24, anchor=MSO_ANCHOR.MIDDLE, spacing=1.1)
groups.append(g)
source(s, "Data: our GBFS scraper (every station, every 5 min, from Nov 10, 2026); Bluebikes trips Nov 2025–Oct 2026 "
          "(4.6 M) for the forecast and scenarios; Open-Meteo weather; OSRM road times. Settings tuned on Nov 12, 13, "
          "16; all results on 7 other days.")
builds(s, groups)
notes(s, """
[CLICK] First, an optimization model picks a target: how many bikes each of the 578 stations should hold at 6 am.
Our models differ only here; the best is a stochastic LP that plans over 245 past mornings at once.

[CLICK] Second, a routing heuristic turns the targets into routes for 4 vans with 20 bikes each.

[CLICK] Third, we replay real days, using a scraper we built that logs every station every 5 minutes, on 7 days the
models never saw.

[CLICK] Every plan gets one score: 3 per rider with no bike, 1 per rider with no dock, and a dollar per bike moved.

[Transition] So what happens in the morning?
""")

# ================================================================ 4. morning result
s = new(4)
headline(s, "Moving the same 4 vans to the night cuts the morning cost by 15%, and failed rides by a third")
steps = chart_steps(s, "s04_morning", 3, shown=1)
source(s, "Full objective = 3 × failed pickups + failed returns + $1 per bike moved, 06–10, sum of 7 test mornings. "
          "Failed rides: 4,087 → 2,757 (−33%). results/main_table.csv.")
builds(s, steps)
notes(s, """
Grey is what really happened over our 7 test mornings, with no night moves.

[CLICK] A simple rule, fill the 50 stations that lose the most bikes and empty the 50 that gain the most, with the
same 4 vans at night: only minus 3%, once we count the cost of the bikes it moves.

[CLICK] Our stochastic LP, same vans: minus 15% on the same score. In riders, that is about 190 fewer failed rides
every morning, a third fewer. The rule pushes stations to full or empty; the stochastic LP plans for many possible
mornings and often picks a middle level that serves both.

[Transition] So do we just need more vans?

NOTE: the report's "35%" is the failure cost without the $1 moving cost (greedy: 15%); backup B1 shows it.
190 = (4,087 − 2,757) failures / 7 mornings, a raw count (−33%).
""")

# ================================================================ 5. fleet size
s = new(5)
headline(s, "A smarter plan beats a bigger fleet: our robust LP with 2 vans beats the simple rule with 8")
steps = chart_steps(s, "s05_fleet", 2, shown=1)
source(s, "Full objective (failures + $1 per bike moved), 06–10, 7 test mornings; fleet sweep run with the robust LP "
          "(k = 1). results/sweeps.csv.")
builds(s, steps)
notes(s, """
Here we change the night fleet from 2 to 8 vans. The simple rule barely moves: it works on a fixed list of
stations, so extra vans have nothing more to do.

[CLICK] Our robust LP, in orange, with only 2 vans already beats the rule with 8. Its gains flatten after 4 to 6
vans, because the most useful moves come first. A better plan is cheaper than a bigger fleet.

[Transition] One technical point on how we solve it.

NOTE: this sweep was run with the robust LP (k = 1), not the stochastic LP. Orange = robust in every chart.
Full objective: ours 6,966 / 6,766 / 6,711 / 6,708; rule 7,340 / 7,235 / 7,270 / 7,297 (2 / 4 / 6 / 8 vans).
""")

# ================================================================ 6. LP = network flow
s = new(6)
headline(s, "The LP and the min-cost network flow reach exactly the same optimum")
cw, ch, gap = Inches(3.75), Inches(3.0), Inches(0.425)
solvers = [("LP solver", "HiGHS", "0.06 s"), ("Network simplex", "networkx", "1.8 s"),
           ("Shortest paths", "our own algorithm", "4.7 s")]
groups = []
for i, (name, who, secs) in enumerate(solvers):
    x = L + i * (cw + gap)
    g = s.shapes.add_group_shape()
    box(g, x, Inches(1.8), cw, ch)
    text(g, x + Inches(0.3), Inches(2.0), cw - Inches(0.6), Inches(0.9),
         [[(name, {"bold": True})], [(who, {"size": 15, "color": MUTED})]], size=21)
    text(g, x + Inches(0.3), Inches(3.0), cw - Inches(0.6), Inches(0.8), "6,222.23", size=40, bold=True,
         color=FAM["stochastic"])
    text(g, x + Inches(0.3), Inches(3.85), cw - Inches(0.6), Inches(0.8),
         ["same optimum, all 7 test nights", [(f"{secs} per night", {"color": MUTED})]], size=15)
    groups.append(g)
groups.append(text(s, L, Inches(5.2), CW, Inches(1.2),
                   [[("Each bike is one unit of flow", {"bold": True}),
                     (" → the network is totally unimodular → a whole number of bikes at every station, "
                      "no rounding.", {})]], size=20))
source(s, "Stochastic target problem, no bike budget, objective summed over the 7 test nights (results/netflow.csv). "
          "Also equal with a 240-bike budget (6,422.96). On one night networkx returned a different plan with the "
          "same cost.")
builds(s, groups)
notes(s, """
[CLICK] The target problem is an LP, solved here with HiGHS.

[CLICK] It is also a min-cost network flow, where each bike is one unit of flow. We solved it with network simplex,

[CLICK] and with our own shortest-path algorithm: the same optimum, every night.

[CLICK] And total unimodularity means a whole number of bikes at every station, with no rounding.

[Transition] Now the full day.
""")

# ================================================================ 7. full day
s = new(7)
headline(s, "Over a full day, re-planning more often matters most: 4 decisions beat 2 by 5.9%")
picture(s, FIGS / "s07_full_day.png", L, CHART_TOP, w=CW)
source(s, "Full objective 06–24, 7 test days; approximate dynamic program (ADP), % vs 2 decisions. Same 6 h night + "
          "6 h day of van time in all three (results/adp_table_final.csv).")
notes(s, """
About 70% of the day's failure cost comes after 10 am, so the same vans also work a 6-hour day shift. The van hours
are fixed; we only change how often an approximate dynamic program re-plans. Compared with one noon re-plan, two
shorter day shifts give minus 4%, and three give minus 5.9%. Changing the model moved the cost by only 1 to 2%: when
you decide matters more than how you model uncertainty.

[Transition] So what does this mean for Bluebikes?

NOTE: the report's "−9.1%" compares 4 decisions with the night-only robust LP, which has no day shift, so it mixes
more van time with more re-planning. Model choice: night-only models within 1.6% of each other (43,079–43,764); 2-step stochastic vs deterministic
−1.0% (41,642 vs 42,083). 70% = 69–74% across policies (day_table_all_cases.csv).
""")

# ================================================================ 8. close: reasons, limit, next week, the ask
s = new(8)
headline(s, "Bluebikes can serve more riders with the vans it has today")
colw = Inches(5.85)
text(s, L, Inches(1.65), colw, Inches(0.4), "What we found", size=16, color=MUTED, bold=True)
text(s, L + colw + Inches(0.4), Inches(1.65), colw, Inches(0.4), "Biggest limit, and our next week", size=16,
     color=MUTED, bold=True)


def item(x, y, w, big, rest, color):
    return text(s, x, y, w, Inches(1.3), [[(big + "  ", {"bold": True, "color": color, "size": 24}), (rest, {})]],
                size=18, spacing=1.05)


items = [
    item(L, Inches(2.15), colw, "−15%", "morning cost with the same 4 vans at night: ≈190 fewer failed rides a morning",
         FAM["stochastic"]),
    item(L, Inches(3.25), colw, "2 > 8", "2 vans with our robust LP beat 8 vans with a simple rule", FAM["robust"]),
    item(L, Inches(4.35), colw, "−5.9%", "full-day cost with 4 decisions instead of 2, same van hours", FAM["adaptive"]),
    item(L + colw + Inches(0.4), Inches(2.15), colw, "Limit",
         "7 November weekdays, and the vans reach only about 75% of the moves the stochastic LP asks for", INK),
    item(L + colw + Inches(0.4), Inches(3.6), colw, "Next",
         "one fixed-charge MIP that picks targets and routes together; re-test on the days logged since Nov 25",
         FAM["deterministic"]),
]
g = s.shapes.add_group_shape()
box(g, L, Inches(5.45), CW, Inches(1.15), fill=INK)
text(g, L + Inches(0.35), Inches(5.45), CW - Inches(0.7), Inches(1.15),
     [[("Our recommendation: ", {"bold": True}),
       ("move van hours to the night and re-optimize every few hours from the live station feed.", {})]],
     size=21, color=RGBColor.from_string("FFFFFF"), anchor=MSO_ANCHOR.MIDDLE)
items.append(g)
source(s, "results/main_table.csv, sweeps.csv, adp_table_final.csv (7 test days). 75% = share of planned moves the "
          "routing delivered for the stochastic LP (main_table.csv, share_delivered).")
builds(s, items)
notes(s, """
[CLICK] The same 4 vans at night with the stochastic LP: a 15% lower morning cost, about 190 fewer failed rides
every morning.

[CLICK] A smarter plan beats a bigger fleet.

[CLICK] And re-planning more often, with the same van hours, saves another 6% over the full day.

[CLICK] Our biggest limit: 7 November weekdays, and the vans deliver only about three quarters of the planned moves,
because the target model ignores the time each stop takes.

[CLICK] With another week: one fixed-charge MIP for targets and routes together, and a re-test on newer days.

[CLICK] Our recommendation: move van hours to the night, and re-optimize every few hours from the live feed. Every
solve takes under a second for the whole city. Thank you; we're happy to take questions.
""")

# ================================================================ appendix
s = new("B1")
headline(s, "Leaving out the moving cost, the stochastic LP cuts the morning failure cost by 35%", size=26)
picture(s, FIGS / "b01_failure_cost.png", L, Inches(1.55), w=CW)
source(s, "Failure cost = 3 × failed pickups + failed returns, no $1 per bike moved, 06–10, 7 test mornings "
          "(results/main_table.csv, column failure_cost). This is the 35% quoted in the report.")
notes(s, """
Q: Your report says 35%. Why does the slide say 15%?
A: The 35% is the failure cost alone. The slide uses our full score, which also charges $1 for every bike moved.
R: Bluebikes today moves no bikes at night, so the moving cost counts only against our plans; including it is the
fair comparison. On failure cost alone: greedy −15%, deterministic LP −26%, robust LP −32%, stochastic LP −35%.
Extra: the black bar is hindsight, the best plan with perfect knowledge of each morning (−50%). Most of the cost that
is left comes from not knowing the future (EVPI 34% of the stochastic cost), not from the model.
""")

s = new("B2")
headline(s, "The basic model is a linear program with one target per station", size=26)
picture(s, FIGS / "b02_formulation.png", L, Inches(1.55), w=CW)
source(s, "Report §4.2 (deterministic LP) and §4.5 (stochastic LP). About 2,300 variables; HiGHS solves it in 0.05 s.")
notes(s, """
Q: What exactly do you optimize?
A: The bikes y_i at each station at 6 am. u and v are the failed pickups and returns; they sit above the two
shortages and come down to them at the optimum. w counts bikes moved, so the 1/2 charges $1 per bike.
R: The max() and the absolute value are linearized with the usual epigraph trick, so the whole thing is an LP.
The stochastic LP keeps the same constraints, and replaces the forecast terms with G_i(y_i), the average failure cost
over 245 past mornings. G_i is convex and piecewise linear, so it is still an LP, and still a min-cost flow.
""")

s = new("B3")
headline(s, "One night of our plan: 4 vans move 198 bikes at 108 stations", size=26)
picture(s, MAPS / "01_routes_slp_night.png", Inches(2.9), Inches(1.35), h=Inches(5.45), crop=(0, 0.035, 0, 0.075))
source(s, "Stochastic LP night shift, Tue Nov 17, 2026 (results/runs.csv: 198 bikes, 108 stations, 1,416 of 1,440 "
          "van-minutes, 77% of planned moves). Basemap: Esri, HERE, Garmin, © OpenStreetMap contributors.")
notes(s, """
Q: What do the vans actually do?
A: On Nov 17 the 4 vans move 198 bikes at 108 stations and use 1,416 of their 1,440 minutes.
R: Each van runs a chain of short pick-up then drop-off hops nearby, not one long trip across the city. Red = bikes
picked up, green = bikes dropped, dot size = number of bikes. Lines only show the order; vans drive on streets.
""")

s = new("B4")
headline(s, "Each van fills and empties all night, moving bikes between nearby stations", size=26)
picture(s, MAPS / "14_route_van2.png", Inches(2.3), Inches(1.35), h=Inches(5.45))
picture(s, MAPS / "15_route_van3.png", Inches(6.9), Inches(1.35), h=Inches(5.45))
source(s, "Stochastic LP, night of Nov 17: van 2 makes 31 stops and moves 56 bikes, van 3 makes 29 stops and moves 51. "
          "Numbers = stop order; below each map, bikes on board (capacity 20).")
notes(s, """
Q: Is the routing realistic?
A: Yes: each van alternates between nearby stations with too many bikes and stations short of bikes, so its load
goes up and down between 0 and 20 all night, and it is back at the depot a few minutes before 6.
R: Our routing is a randomized heuristic (1,000 plans, keep the best), not exact vehicle routing; it reaches about 75%
of the stochastic LP's planned moves. Integrating targets and routes is our next step.
""")

s = new("B5")
headline(s, "The noon re-plan fixes what the morning actually unbalanced", size=26)
picture(s, MAPS / "03_routes_adp_two_steps.png", Inches(2.1), Inches(1.4), h=Inches(5.4),
        crop=(0, 0.03, 0, 0.0))
source(s, "ADP with 2 decisions, Nov 17: night shift 194 bikes, noon shift 203 bikes (results/adp_runs_final.csv). "
          "Same 4 vans; the noon plan starts from the inventory actually found at 12:00.")
notes(s, """
Q: Why does re-planning help so much?
A: Because the noon plan starts from the real inventory after the morning, not from a forecast made the night before.
R: The two maps go to different places: at noon the vans fix the imbalance the morning actually created. About 70% of
the day's failure cost comes after 10 am, which a night plan cannot reach.
""")

s = new("B6")
headline(s, "Sources and how every number was produced", size=26)
text(s, L, Inches(1.6), CW, Inches(5.0), [
    [("Results: ", {"bold": True}), ("results/*.csv, 7 test weekdays (Nov 17–20, 23–25, 2026); settings tuned on Nov 12, "
                                      "13, 16. No experiment was re-run for the slides.", {})],
    [("Station log: ", {"bold": True}), ("our GBFS scraper on GitHub Actions, every station every 5 minutes from Nov 10, "
                                          "2026; Bluebikes' own van moves (≥ 8 bikes in 5 min) removed; 2 valet "
                                          "stations excluded → 578 stations.", {})],
    [("Trips: ", {"bold": True}), ("Bluebikes public trip histories, Nov 2025–Oct 2026 (4.6 M trips): forecast and 245 "
                                    "scenario mornings. Hidden demand added when a station was empty or full.", {})],
    [("Other inputs: ", {"bold": True}), ("Open-Meteo weather forecasts, school-term flag, OSRM road travel times.", {})],
    [("Costs: ", {"bold": True}), ("3 per failed pickup, 1 per failed return, $1 per bike moved (results barely change "
                                    "for 2–5 and $0.5–2).", {})],
    [("Charts: ", {"bold": True}), ("model/slide_charts.py (slides) and model/charts.py (route maps). Full details in "
                                     "the written report.", {})],
], size=17, spacing=1.15)
notes(s, "Sources slide, for Q&A only.")

prs.save(OUT)
print("saved", OUT)
for i, sl in enumerate(prs.slides, 1):
    marks = sl.notes_slide.notes_text_frame.text.count("[CLICK]")
    clicks = etree.tostring(sl._element).decode().count('nodeType="clickEffect"')
    print(f"slide {i:2d}: clicks in XML = {clicks}, [CLICK] in notes = {marks}")
