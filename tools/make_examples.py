"""Regenerate the example jobs in convmill/examples/ (run from the repo root).

Three completeness levels (P1a): geometry only, partially programmed and the
fully programmed bracket used as the P2 integration check.
"""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from convmill.core.model import Feature, Job, Operation, Placement  # noqa: E402
from convmill.core.persistence import save_job  # noqa: E402

HERE = os.path.join(os.path.dirname(__file__), "..", "convmill", "examples")


def bracket_geometry(job):
    plate = Feature.new("rectangle", "Plate outline", center_x=2.0, center_y=1.5,
                        width=4.0, height=3.0, corner_radius=0.25)
    pocket = Feature.new("rectangle", "Bearing pocket", center_x=2.0, center_y=1.5,
                         width=2.0, height=1.25, corner_radius=0.25)
    holes = Feature.new("grid", "Mounting holes", origin_x=0.375, origin_y=0.375,
                        columns=2, rows=2, pitch_x=3.25, pitch_y=2.25)
    bore = Feature.new("circle", "Centre bore", center_x=2.0, center_y=1.5, diameter=0.75)
    job.features += [plate, pocket, holes, bore]
    for f, n in zip(job.features, range(4)):
        f.id = f"f-{['plate', 'pocket', 'holes', 'bore'][n]}"
    return {f.id: f for f in job.features}


def op(job, oid, kind, name, feats, tool, top, bottom, feed, plunge, rpm, **params):
    o = Operation.new(kind, name, feature_ids=feats, **params)
    o.id, o.tool = oid, tool
    if o.heights is not None:
        o.heights.surface_z, o.heights.bottom_z = top, bottom
        o.cutting.feed_xy, o.cutting.feed_plunge, o.cutting.rpm = feed, plunge, rpm
    job.operations.append(o)
    return o


def main():
    g = Job.new("Bracket - geometry only")
    g.id = "job-bracket-geometry"
    g.placements[0].id = "pl-1"
    bracket_geometry(g)
    save_job(g, os.path.join(HERE, "bracket-geometry.json"))

    p = Job.new("Bracket - partly programmed")
    p.id = "job-bracket-partial"
    p.placements[0].id = "pl-1"
    bracket_geometry(p)
    op(p, "op-pocket", "pocket", "Bearing pocket", ["f-pocket"], 1, 0.0, -0.25,
       24.0, 8.0, 18000, stepdown=0.0625, wall_allowance=0.005, wall_finish=True)
    inc = op(p, "op-drill", "drill", "Drill mounting holes", ["f-holes"], 2, 0.0, None,
             None, 6.0, None, cycle="peck", peck_depth=0.05)
    del inc
    save_job(p, os.path.join(HERE, "bracket-partial.json"))

    j = Job.new("Bracket OP1")
    j.id = "job-bracket"
    j.notes = "Stockless example. 1/4-20 tapped mounting holes, 1/4 deep bearing pocket."
    j.placements[0].id = "pl-1"
    j.placements.append(Placement(id="pl-2", work_offset="G55", label="Blank 2"))
    bracket_geometry(j)
    op(j, "op-spot", "drill", "Spot mounting holes", ["f-holes", "f-bore"], 4, 0.0, -0.06,
       None, 6.0, 12000, cycle="spot", dwell=0.2)
    op(j, "op-drill", "drill", "Drill mounting holes", ["f-holes"], 2, 0.0, -0.55,
       None, 6.0, 9000, cycle="peck", peck_depth=0.06)
    op(j, "op-pocket", "pocket", "Bearing pocket", ["f-pocket"], 1, 0.0, -0.25,
       24.0, 8.0, 18000, stepdown=0.0625, wall_allowance=0.005, wall_finish=True)
    op(j, "op-bore", "pocket", "Centre bore", ["f-bore"], 1, -0.25, -0.55,
       24.0, 8.0, 18000, stepdown=0.05)
    insp = Operation.new("optional_stop", "Inspect pocket", message="Check pocket depth")
    insp.id = "op-inspect"
    j.operations.append(insp)
    op(j, "op-thread", "thread_mill", "Thread 1/4-20", ["f-holes"], 5, 0.0, -0.45,
       20.0, 10.0, 15000, major_diameter=0.25, pitch=0.05)
    op(j, "op-chamfer", "chamfer", "Chamfer plate edge", ["f-plate"], 6, 0.0, 0.0,
       30.0, 10.0, 15000, side="outside", width=0.02)
    op(j, "op-profile", "profile", "Cut out plate", ["f-plate"], 1, 0.0, -0.52,
       24.0, 8.0, 18000, side="outside", stepdown=0.065, allowance=0.005, finish_pass=True)
    save_job(j, os.path.join(HERE, "bracket.json"))


if __name__ == "__main__":
    main()
