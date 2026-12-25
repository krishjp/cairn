from datetime import datetime, timedelta

from app.services.gpx import RECORDED_STEP_M, make_track


def test_total_time_counts_the_rests_that_moving_time_leaves_out():
    start = datetime(2026, 1, 1, 9)
    points = [
        (-105.0, 40.0, start),
        (-105.0, 40.001, start + timedelta(minutes=2)),
        # An hour's rest on the spot
        (-105.0, 40.001, start + timedelta(minutes=62)),
        (-105.0, 40.002, start + timedelta(minutes=64)),
    ]
    track = make_track([points])
    assert track.elapsed_time_s == 64 * 60
    assert track.moving_time_s == 4 * 60
    assert make_track([[(x, y, None) for x, y, _ in points]]).elapsed_time_s is None


def test_a_recording_draws_finer_detail_without_adding_distance():
    start = datetime(2026, 1, 1, 9)
    # A step of about 3 m every 3 seconds
    points = [
        (-105.0, 40.0 + i * 0.000027, start + timedelta(seconds=3 * i))
        for i in range(21)
    ]
    # Off the straight line, so that simplifying keeps what was recorded
    points = [(x + 0.00002 * (i % 2), y, t) for i, (x, y, t) in enumerate(points)]
    usual = make_track([points])
    fine = make_track([points], step_m=RECORDED_STEP_M)
    assert len(fine.line.coords) > len(usual.line.coords)
    assert fine.distance_m == usual.distance_m
    assert fine.moving_time_s == usual.moving_time_s
    assert len(fine.times) == len(fine.line.coords)
    assert fine.times == sorted(fine.times)
    assert fine.times[-1] == usual.times[-1]
