from app.load_region import coverage, run_steps, steps


def test_a_source_that_is_down_does_not_stop_the_others():
    ran = []

    def broken():
        raise RuntimeError("down")

    todo = [
        ("one", broken),
        ("two", lambda: ran.append("two") or False),
        ("three", lambda: ran.append("three")),
    ]

    assert run_steps(todo) == ["one", "two"]
    assert ran == ["two", "three"]


def test_every_source_is_a_step():
    names = [name for name, _ in steps("1,2,3,4", "north-america/us/utah")]

    assert names == [
        "map file",
        "trails, parks and official maps",
        "loops",
        "full hikes",
        "descriptions and photos",
        "article views",
        "towns and states",
        "climbs",
        "notices",
        "closures",
    ]


def test_coverage_counts_only_new_trails(session):
    assert coverage(10**9, session) == "0 new trails"
